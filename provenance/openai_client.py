"""Client for OpenAI's synchronous content provenance check endpoint.

The request is multipart with a single `file` part.  All work receives a
README-style result object; expected network failures never escape to the
plugin handlers.  Reference:
https://developers.openai.com/zh-Hans/api/docs/guides/content-provenance
"""

from __future__ import annotations

import asyncio, json, math, time
from email.utils import parsedate_to_datetime
from datetime import timezone
from typing import Any, Callable, Optional

from .http_client import HttpReply, TransportFailure, send_multipart
from .image_utils import OPENAI_FILE_LIMIT_BYTES, filename_for_mime, sniff_image_mime
from .models import OpenAIResult, SignalFinding
from .settings import OpenAISettings

_RESPONSE_LIMIT = 1024 * 1024
_WAIT_CAP = 1800.0
_DEFAULT_RATE_LIMIT_WAIT = 60.0
_SERVER_ERROR_WAIT = 20.0
_SIGNAL_KINDS = frozenset(("c2pa", "synthid"))

NO_API_KEY = "还没有填写 OpenAI API Key。请在插件设置「OpenAI 内容溯源」中补上 openai.api_key。"
BAD_API_KEY = "OpenAI 认为这个 API Key 无效（401）；请核对 openai.api_key 后重试。"
NO_PERMISSION = "OpenAI 拒绝了这个 Key（403），可能缺少调用来源检查所需的权限。"
NO_PROVENANCE_ACCESS = "这个 OpenAI 账号或组织还没有开通 Content Provenance API（404）。"
BAD_REQUEST = "OpenAI 拒绝处理这张图片（400）：文件可能损坏、格式不合要求，或被策略拦截。"
BAD_IMAGE_FORMAT = "读取到的不是受支持的图片；需要 PNG、JPEG、WebP 或 GIF。"
IMAGE_TOO_BIG = "文件体积超过 OpenAI 的 50 MB 单文件限制。"
EMPTY_IMAGE = "这张图片没有可上传的内容。"
WAITED_TOO_LONG = "等待 OpenAI 回复时超时了。"
NO_CONNECTION = "连接 OpenAI 失败；请检查网络或代理。"
TLS_PROBLEM = "连接 OpenAI 时 TLS 证书校验没有通过。"
REPLY_TOO_BIG = "OpenAI 的响应体超出大小上限，已停止读取。"
BROKEN_JSON = "OpenAI 的响应不是可解析的 JSON。"
MISSING_RESULTS = "OpenAI 的响应中没有 results 列表。"
MALFORMED_RESULTS = "OpenAI 返回的 results 内容不符合预期。"
NO_KNOWN_RESULTS = "OpenAI 的响应里没有当前插件能识别的来源信号条目。"


def humanize_delay(seconds: float) -> str:
    total = max(1, math.ceil(seconds))
    if total < 60:
        return f"{total} 秒"
    minutes = math.ceil(total / 60)
    if minutes < 60:
        return f"{minutes} 分钟"
    hours = minutes // 60
    rest = minutes % 60
    return f"{hours} 小时 {rest} 分钟" if rest else f"{hours} 小时"


def _as_positive_float(token: str) -> Optional[float]:
    try:
        number = float(token)
    except ValueError:
        return None
    return number if number > 0 else None


def parse_retry_wait(raw: Optional[str]) -> float:
    if not raw:
        return 0.0
    token = str(raw).strip()
    amount = _as_positive_float(token)
    if amount is not None:
        return min(amount, _WAIT_CAP)
    try:
        moment = parsedate_to_datetime(token)
    except Exception:
        return 0.0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = moment.timestamp() - time.time()
    if delta <= 0:
        return 0.0
    return min(delta, _WAIT_CAP)


def _clean_text(value: Any) -> Optional[str]:
    if isinstance(value, str):
        trimmed = value.strip()
        if trimmed:
            return trimmed
    return None


def _parse_signal(item: dict[str, Any]) -> Optional[SignalFinding]:
    kind = str(item.get("type") or "").strip().lower()
    if kind not in _SIGNAL_KINDS:
        return None
    outcome = str(item.get("outcome") or "").strip().lower()
    if outcome not in {"detected", "not_detected"}:
        raise ValueError("unexpected outcome")
    extras = {
        field: _clean_text(item.get(field))
        for field in ("validation_state", "issuer", "model", "generated_at")
    }
    return SignalFinding(kind=kind, outcome=outcome, **extras)


class OpenAIClient:
    """Async facade around one synchronous multipart upload."""

    def __init__(
        self,
        settings: OpenAISettings,
        *,
        transport: Optional[Callable[..., HttpReply]] = None,
    ) -> None:
        self.settings = settings
        self._transport = transport or send_multipart

    @staticmethod
    def _from_http(reply: HttpReply) -> OpenAIResult:
        code = int(reply.status)
        if code == 200:
            return OpenAIClient._decode_body(reply.body)

        lookup = {
            400: (BAD_REQUEST, "http_400"),
            401: (BAD_API_KEY, "http_401"),
            403: (NO_PERMISSION, "http_403"),
            404: (NO_PROVENANCE_ACCESS, "http_404"),
        }
        if code in lookup:
            notice, error = lookup[code]
            return OpenAIResult(notice=notice, error=error)

        header_map = {str(k).lower(): str(v) for k, v in reply.headers.items()}
        if code == 429:
            delay = parse_retry_wait(header_map.get("retry-after"))
            if delay <= 0:
                delay = _DEFAULT_RATE_LIMIT_WAIT
            return OpenAIResult(
                error="http_429",
                notice=f"OpenAI 当前限流（429）；建议约 {humanize_delay(delay)}后再试。",
                cooldown_seconds=delay,
            )
        if code >= 500:
            return OpenAIResult(
                error=f"http_{code}",
                notice=f"OpenAI 的服务器暂时出错（HTTP {code}）；请稍后再试。",
                cooldown_seconds=_SERVER_ERROR_WAIT,
            )
        return OpenAIResult(
            error=f"http_{code}",
            notice=f"OpenAI 返回了一个插件无法处理的 HTTP 状态：{code}。",
        )

    @staticmethod
    def _decode_body(body: bytes) -> OpenAIResult:
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return OpenAIResult(notice=BROKEN_JSON, error="bad_json")
        if not isinstance(parsed, dict) or parsed.get("error"):
            return OpenAIResult(notice=MALFORMED_RESULTS, error="bad_payload")

        batch = parsed.get("results")
        if not isinstance(batch, list) or len(batch) == 0:
            return OpenAIResult(notice=MISSING_RESULTS, error="no_results")

        findings: list[SignalFinding] = []
        for entry in batch:
            if not isinstance(entry, dict):
                return OpenAIResult(notice=MALFORMED_RESULTS, error="bad_payload")
            try:
                finding = _parse_signal(entry)
            except ValueError:
                return OpenAIResult(notice=MALFORMED_RESULTS, error="bad_payload")
            if finding is not None:
                findings.append(finding)
        if not findings:
            return OpenAIResult(notice=NO_KNOWN_RESULTS, error="no_known_signals")
        return OpenAIResult(signals=findings)

    @staticmethod
    def _from_transport(reason: str) -> OpenAIResult:
        table = {
            "timeout": ("transport_timeout", WAITED_TOO_LONG),
            "ssl": ("transport_ssl", TLS_PROBLEM),
            "response_too_large": ("transport_response_too_large", REPLY_TOO_BIG),
            "network": ("transport_network", NO_CONNECTION),
        }
        error, notice = table.get(reason, ("transport_unknown", NO_CONNECTION))
        return OpenAIResult(notice=notice, error=error)

    async def check_image(self, data: bytes) -> OpenAIResult:
        """Check one image; expected failures come back as a result object."""

        if not data:
            return OpenAIResult(notice=EMPTY_IMAGE, error="empty_image")
        if len(data) > OPENAI_FILE_LIMIT_BYTES:
            return OpenAIResult(notice=IMAGE_TOO_BIG, error="image_too_large")
        mime = sniff_image_mime(data)
        if mime is None:
            return OpenAIResult(notice=BAD_IMAGE_FORMAT, error="invalid_image")

        key = str(self.settings.api_key or "").strip()
        if not key:
            return OpenAIResult(notice=NO_API_KEY, error="missing_api_key")

        root = str(self.settings.api_base or "").strip().rstrip("/")
        endpoint = f"{root}/content_provenance_checks"
        worker = asyncio.to_thread
        try:
            reply = await worker(
                self._transport,
                endpoint,
                fields=[],
                file_field="file",
                filename=filename_for_mime(mime),
                data=data,
                content_type=mime,
                extra_headers={"Authorization": f"Bearer {key}"},
                timeout=float(self.settings.timeout_seconds),
                proxy=str(self.settings.proxy or ""),
                use_env_proxy=bool(self.settings.use_env_proxy),
                ca_bundle=str(self.settings.ca_bundle or ""),
                ssl_verify=bool(self.settings.ssl_verify),
                max_response_bytes=_RESPONSE_LIMIT,
            )
        except TransportFailure as err:
            return self._from_transport(err.reason)
        except Exception:
            return self._from_transport("network")
        return self._from_http(reply)
