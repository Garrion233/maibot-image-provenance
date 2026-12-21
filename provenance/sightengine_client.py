"""Optional Sightengine genai score client.

The orchestrator calls this only after OpenAI has answered successfully
without detecting a source signal.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Optional

from .http_client import HttpReply, TransportFailure, send_multipart
from .image_utils import (
    SIGHTENGINE_FILE_LIMIT_BYTES,
    filename_for_mime,
    sniff_image_mime,
)
from .models import SightengineScore
from .settings import SightengineSettings, SIGHTENGINE_ENDPOINT, SIGHTENGINE_MODEL

_RESPONSE_LIMIT = 1024 * 1024
_WAIT_CAP = 1800.0
_DEFAULT_WAIT = 60.0

DISABLED = "Sightengine 补充评分当前没有启用。"
MISSING_KEYS = "Sightengine 已启用，不过 api_user 或 api_secret 仍是空的。"
DENIED = "Sightengine 不接受这组 api_user / api_secret，请检查凭据。"
WRONG_IMAGE = "该图片不符合 Sightengine 的输入格式要求。"
TOO_LARGE = "图片超出 Sightengine 的 12 MB 输入上限，本次跳过补充评分。"
TIMED_OUT = "等待 Sightengine 评分时超时了。"
UNREACHABLE = "无法连接到 Sightengine。"
TLS_REJECTED = "连接 Sightengine 时 TLS 证书校验没有通过。"
REPLY_TOO_LARGE = "Sightengine 的响应体过大，已停止读取。"
NOT_JSON = "Sightengine 的响应不是有效 JSON。"
UNEXPECTED_BODY = "Sightengine 的响应状态或结构不符合预期。"
NO_SCORE_FIELD = "Sightengine 响应中没有可用的 ai_generated 分数。"


def _unwrap_candidate(raw: Any) -> Any:
    if isinstance(raw, dict):
        return raw.get("score", raw.get("ai_generated"))
    return raw


def _unit_interval(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except Exception:
        return None
    if numeric < 0.0 or numeric > 1.0:
        return None
    return numeric


def _status_ok(payload: dict[str, Any]) -> bool:
    raw_status = payload.get("status")
    if raw_status is None:
        return True
    if not isinstance(raw_status, str):
        return False
    return raw_status.lower() == "success"


def read_genai_fraction(payload: Any) -> Optional[float]:
    """Pull a 0-1 genai score from any of Sightengine's response shapes."""

    if not isinstance(payload, dict):
        return None
    if payload.get("error") or not _status_ok(payload):
        return None

    for section in (payload.get("type"), payload.get("genai"), payload):
        if not isinstance(section, dict):
            continue
        for field_name in ("ai_generated", "score"):
            candidate = _unit_interval(_unwrap_candidate(section.get(field_name)))
            if candidate is not None:
                return candidate
    return None


def _wait_from_header(raw: Optional[str]) -> float:
    if raw is None:
        return 0.0
    try:
        seconds = float(str(raw).strip())
    except ValueError:
        return 0.0
    if seconds <= 0:
        return 0.0
    return min(seconds, _WAIT_CAP)


class SightengineClient:
    """Async facade for the one-shot genai endpoint."""

    def __init__(
        self,
        settings: SightengineSettings,
        *,
        timeout_seconds: float = 30.0,
        proxy: str = "",
        use_env_proxy: bool = True,
        ssl_verify: bool = True,
        ca_bundle: str = "",
        transport: Optional[Callable[..., HttpReply]] = None,
    ) -> None:
        self.settings = settings
        self.timeout_seconds = timeout_seconds
        self.proxy = proxy
        self.use_env_proxy = use_env_proxy
        self.ssl_verify = ssl_verify
        self.ca_bundle = ca_bundle
        self._transport = transport or send_multipart

    @staticmethod
    def _decode_body(body: bytes) -> SightengineScore:
        try:
            document = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return SightengineScore(notice=NOT_JSON, error="bad_json")
        if not isinstance(document, dict) or document.get("error"):
            return SightengineScore(notice=UNEXPECTED_BODY, error="bad_response")
        if not _status_ok(document):
            return SightengineScore(notice=UNEXPECTED_BODY, error="bad_response")
        number = read_genai_fraction(document)
        if number is None:
            return SightengineScore(notice=NO_SCORE_FIELD, error="no_score")
        return SightengineScore(score=number)

    @staticmethod
    def _from_http(reply: HttpReply) -> SightengineScore:
        code = int(reply.status)
        if code == 200:
            return SightengineClient._decode_body(reply.body)
        if code in (401, 403):
            return SightengineScore(notice=DENIED, error=f"http_{code}")
        headers = {str(k).lower(): str(v) for k, v in reply.headers.items()}
        if code == 429:
            wait = _wait_from_header(headers.get("retry-after")) or _DEFAULT_WAIT
            return SightengineScore(
                error="http_429",
                notice=f"Sightengine 返回 429 限流；请大约 {int(round(wait))} 秒后再试。",
                cooldown_seconds=wait,
            )
        if code >= 500:
            return SightengineScore(
                error=f"http_{code}",
                notice=f"Sightengine 服务器暂时出错（HTTP {code}）；请稍后重试。",
                cooldown_seconds=20.0,
            )
        return SightengineScore(
            error=f"http_{code}",
            notice=f"Sightengine 返回了无法处理的 HTTP 状态：{code}。",
        )

    @staticmethod
    def _transport_problem(reason: str) -> SightengineScore:
        mapping = {
            "timeout": ("transport_timeout", TIMED_OUT),
            "ssl": ("transport_ssl", TLS_REJECTED),
            "response_too_large": ("transport_response_too_large", REPLY_TOO_LARGE),
            "network": ("transport_network", UNREACHABLE),
        }
        error, notice = mapping.get(reason, ("transport_unknown", UNREACHABLE))
        return SightengineScore(notice=notice, error=error)

    async def check_image(self, data: bytes) -> SightengineScore:
        if not self.settings.enabled:
            return SightengineScore(notice=DISABLED, error="not_enabled")
        if not data:
            return SightengineScore(notice="图片没有内容。", error="empty_image")
        if len(data) > SIGHTENGINE_FILE_LIMIT_BYTES:
            return SightengineScore(notice=TOO_LARGE, error="image_too_large")
        mime = sniff_image_mime(data)
        if mime is None:
            return SightengineScore(notice=WRONG_IMAGE, error="invalid_image")

        user = str(self.settings.api_user or "").strip()
        secret = str(self.settings.api_secret or "").strip()
        if not user or not secret:
            return SightengineScore(notice=MISSING_KEYS, error="missing_credentials")

        worker = asyncio.to_thread
        try:
            reply = await worker(
                self._transport,
                SIGHTENGINE_ENDPOINT,
                fields=[
                    ("api_user", user),
                    ("api_secret", secret),
                    ("models", SIGHTENGINE_MODEL),
                ],
                file_field="media",
                filename=filename_for_mime(mime),
                data=data,
                content_type=mime,
                extra_headers={},
                timeout=float(self.timeout_seconds),
                proxy=str(self.proxy or ""),
                use_env_proxy=bool(self.use_env_proxy),
                ca_bundle=str(self.ca_bundle or ""),
                ssl_verify=bool(self.ssl_verify),
                max_response_bytes=_RESPONSE_LIMIT,
            )
        except TransportFailure as err:
            return self._transport_problem(err.reason)
        except Exception:
            return self._transport_problem("network")
        return self._from_http(reply)
