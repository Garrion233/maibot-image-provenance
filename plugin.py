"""图片来源凭证插件：检查图片中的 OpenAI 来源信号（C2PA / SynthID）。

工具：image_provenance_check（Planner 可选调用）
指令：/AI吗（同条消息带图，或引用图片消息）
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from pydantic import field_validator

from maibot_sdk import Command, Field, MaiBotPlugin, PluginConfigBase, Tool
from maibot_sdk.types import ToolParameterInfo, ToolParamType

PLUGIN_DIR = Path(__file__).resolve().parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from provenance.image_source import (  # noqa: E402
    ImageSourceError,
    resolve_command_images,
    resolve_tool_image,
)
from provenance.openai_client import OpenAIClient  # noqa: E402
from provenance.service import ProvenanceService  # noqa: E402
from provenance.settings import (  # noqa: E402
    CMD_DEFAULT_MAX_IMAGES,
    CMD_MAX_IMAGES_CEILING,
    OPENAI_DEFAULT_BASE_URL,
    OPENAI_DEFAULT_TIMEOUT,
    OpenAISettings,
    SightengineSettings,
)
from provenance.sightengine_client import SightengineClient  # noqa: E402

TOOL_NAME = "image_provenance_check"
COMMAND_NAME = "ai_image_provenance"
COMMAND_PATTERN = r"(?i)^/AI吗(?:\s|$)"
TOOL_TIMEOUT_MS = 90000

TOOL_DESCRIPTION = (
    "检查指定消息中的图片是否带有 OpenAI 支持的来源信号"
    "（C2PA 内容凭证 / SynthID 水印）。"
    "仅在用户询问图片来源、是否带 AI 来源水印或要求核验时调用；普通聊天不要调用。"
    "只检查图片，不是通用 AI 检测器；未检出不能证明不是 AI 生成。"
    "msg_id 用消息头里的 msg_id 指当前图片消息，或用同一消息头的 quote 值指被引用的图片消息。"
)
COMMAND_DESCRIPTION = (
    "发送 /AI吗 + 图片，检查 OpenAI 支持的来源信号"
    "（C2PA 内容凭证 / SynthID 水印）。"
)

MESSAGE_DISABLED = "图片来源凭证插件未启用。"
MESSAGE_BAD_MESSAGE = "没有收到可检查的消息。"
MESSAGE_INTERNAL_ERROR = "检测过程中出现异常，请稍后再试。"


def _validate_api_base(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("api_base 不能为空")
    if len(text.split()) != 1:
        raise ValueError("api_base 不能包含空格")
    try:
        parsed = urlsplit(text)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("api_base 格式无效") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("api_base 必须是 http:// 或 https:// 开头的完整地址")
    if any((parsed.username, parsed.password, parsed.query, parsed.fragment)):
        raise ValueError("api_base 不能包含账号密码、查询参数或片段")
    return text.rstrip("/")


def _validate_proxy(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text.split()) != 1:
        raise ValueError("proxy 不能包含空格")
    try:
        parsed = urlsplit(text)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("proxy 格式无效") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("proxy 只支持 http:// 或 https:// 地址（不支持 socks）")
    return text


class PluginSection(PluginConfigBase):
    __ui_label__ = "插件开关"
    __ui_icon__ = "toggle-right"
    __ui_order__ = 0

    enabled: bool = Field(
        default=False,
        description="是否启用图片来源凭证检查。默认关闭，确认配置后再开启。",
        json_schema_extra={"label": "启用图片来源凭证"},
    )
    config_version: str = Field(
        default="0.1.0",
        description="配置版本，由插件使用。",
        json_schema_extra={"label": "配置版本"},
    )


class OpenAISection(PluginConfigBase):
    __ui_label__ = "OpenAI 内容溯源"
    __ui_icon__ = "scan-search"
    __ui_order__ = 1

    api_key: str = Field(
        default="",
        description="OpenAI API Key，仅用于 Content Provenance API。",
        json_schema_extra={
            "label": "OpenAI API Key",
            "x-widget": "password",
            "hint": "只从本配置读取，不会发送给模型或写入日志。需要该账号/组织有 Content Provenance API 访问权限。",
        },
    )
    api_base: str = Field(
        default=OPENAI_DEFAULT_BASE_URL,
        description="OpenAI API 基础地址（默认 https://api.openai.com/v1，可指向兼容网关）。注意：http:// 会让 API Key 以明文传输。",
        json_schema_extra={
            "label": "OpenAI API 地址",
            "hint": "填到 /v1 为止，插件会请求 {api_base}/content_provenance_checks。非 https:// 会把 API Key 明文发到该地址；除可信本机调试外请使用 HTTPS。",
        },
    )
    timeout_seconds: int = Field(
        default=int(OPENAI_DEFAULT_TIMEOUT),
        ge=5,
        le=300,
        description="单次外部 HTTP 请求的超时时间（秒），范围 5–300。",
        json_schema_extra={"label": "请求超时（秒）", "hint": "OpenAI 和 Sightengine 共用这个网络超时。"},
    )
    proxy: str = Field(
        default="",
        description="可选的 HTTP/HTTPS 代理地址，例如 http://127.0.0.1:7890；不支持 socks。",
        json_schema_extra={"label": "代理地址", "hint": "留空时由「沿用系统代理」决定是否读取环境代理；只支持 http/https 代理。"},
    )
    use_env_proxy: bool = Field(
        default=True,
        description="代理留空时是否沿用系统环境代理。",
        json_schema_extra={"label": "代理留空时沿用系统代理"},
    )
    ssl_verify: bool = Field(
        default=True,
        description="是否校验 HTTPS 证书。关闭后不验证服务器证书，可能遭受中间人攻击。",
        json_schema_extra={"label": "校验 HTTPS 证书", "hint": "默认开启。关闭后连接不验证服务器身份，可能被中间人攻击；仅限可信的本地/离线调试临时关闭。"},
    )
    ca_bundle: str = Field(
        default="",
        description="可选的自定义 CA 证书（PEM）位置。填相对路径时，会以插件所在目录为基准。",
        json_schema_extra={"label": "自定义 CA 证书路径"},
    )
    max_images_per_message: int = Field(
        default=CMD_DEFAULT_MAX_IMAGES,
        ge=1,
        le=CMD_MAX_IMAGES_CEILING,
        description="指令单次最多检查的图片数量（1–5）；默认只检查一张。",
        json_schema_extra={"label": "指令单次最多检查图片数"},
    )
    show_details: bool = Field(
        default=False,
        description="是否在回复中附上 OpenAI 的逐信号检测明细。",
        json_schema_extra={"label": "显示检测明细"},
    )

    @field_validator("api_base")
    @classmethod
    def _clean_api_base(cls, value: Any) -> str:
        return _validate_api_base(value)

    @field_validator("proxy")
    @classmethod
    def _clean_proxy(cls, value: Any) -> str:
        return _validate_proxy(value)


class SightengineSection(PluginConfigBase):
    __ui_label__ = "Sightengine 补充评分"
    __ui_icon__ = "gauge"
    __ui_order__ = 2

    enabled: bool = Field(
        default=False,
        description="是否在 OpenAI 成功返回且未检出任何来源信号后，调用 Sightengine genai 评分。默认关闭。",
        json_schema_extra={"label": "启用 Sightengine 补充检测（默认关）"},
    )
    api_user: str = Field(
        default="",
        description="Sightengine API user。",
        json_schema_extra={"label": "Sightengine API user"},
    )
    api_secret: str = Field(
        default="",
        description="Sightengine API secret。",
        json_schema_extra={
            "label": "Sightengine API secret",
            "x-widget": "password",
            "hint": "只从本配置读取。",
        },
    )


class ImageProvenanceConfig(PluginConfigBase):
    __ui_label__ = "图片来源凭证"
    __ui_icon__ = "scan-search"

    plugin: PluginSection = Field(default_factory=PluginSection)
    openai: OpenAISection = Field(default_factory=OpenAISection)
    sightengine: SightengineSection = Field(default_factory=SightengineSection)


class ImageProvenancePlugin(MaiBotPlugin):
    """MaiBot 图片来源凭证插件。"""

    config_model = ImageProvenanceConfig

    def __init__(self) -> None:
        super().__init__()
        self._service: Optional[ProvenanceService] = None

    async def on_load(self) -> None:
        self._service = self._build_service()

    async def on_unload(self) -> None:
        self._service = None

    async def on_config_update(
        self, scope: str, config_data: Dict[str, Any], version: str
    ) -> None:
        del config_data, version
        if scope == "self":
            self._service = self._build_service()
            self.ctx.logger.info("图片来源凭证配置已热更新")

    def _build_service(self) -> ProvenanceService:
        cfg = self.config
        ca_bundle = str(cfg.openai.ca_bundle or "").strip()
        if ca_bundle and not os.path.isabs(ca_bundle):
            ca_bundle = str((PLUGIN_DIR / ca_bundle).resolve())
        openai_client = OpenAIClient(
            OpenAISettings(
                api_key=cfg.openai.api_key,
                api_base=cfg.openai.api_base,
                timeout_seconds=float(cfg.openai.timeout_seconds),
                proxy=cfg.openai.proxy,
                use_env_proxy=cfg.openai.use_env_proxy,
                ssl_verify=cfg.openai.ssl_verify,
                ca_bundle=ca_bundle,
            )
        )
        sightengine_settings = SightengineSettings(
            enabled=cfg.sightengine.enabled,
            api_user=cfg.sightengine.api_user,
            api_secret=cfg.sightengine.api_secret,
        )
        sightengine_client = SightengineClient(
            sightengine_settings,
            timeout_seconds=float(cfg.openai.timeout_seconds),
            proxy=cfg.openai.proxy,
            use_env_proxy=cfg.openai.use_env_proxy,
            ssl_verify=cfg.openai.ssl_verify,
            ca_bundle=ca_bundle,
        )
        return ProvenanceService(
            openai_client,
            sightengine_client,
            sightengine_enabled=cfg.sightengine.enabled,
            show_details=cfg.openai.show_details,
        )

    def _get_service(self) -> ProvenanceService:
        if self._service is None:
            self._service = self._build_service()
        return self._service

    @staticmethod
    def _tool_failure(message: str) -> Dict[str, Any]:
        return {"success": False, "content": message, "error": message}

    @Tool(
        TOOL_NAME,
        description=TOOL_DESCRIPTION,
        parameters=[
            ToolParameterInfo(
                name="msg_id",
                param_type=ToolParamType.STRING,
                description=(
                    "要检查的图片所在消息的 msg_id。用消息头里的 msg_id 指当前消息；"
                    "用同一消息头 quote 的值指被引用的图片消息。"
                ),
                required=True,
            ),
            ToolParameterInfo(
                name="image_index",
                param_type=ToolParamType.INTEGER,
                description="该消息中的图片序号，从 0 开始；默认 0。",
                required=False,
                default=0,
            ),
        ],
        visibility="visible",
        timeout_ms=TOOL_TIMEOUT_MS,
    )
    async def image_provenance_check(
        self,
        msg_id: str = "",
        image_index: int = 0,
        stream_id: str = "",
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Planner 工具入口。只读外部检查，不发送聊天消息。"""

        if not self.config.plugin.enabled:
            return self._tool_failure(MESSAGE_DISABLED)
        source_id = str(msg_id or kwargs.get("message_id") or "").strip()
        stream = str(stream_id or kwargs.get("chat_id") or "").strip()
        index = 0 if image_index is None else image_index
        try:
            image = await resolve_tool_image(self.ctx, stream, source_id, index)
        except ImageSourceError as exc:
            return self._tool_failure(str(exc))
        except Exception:
            self.ctx.logger.exception("图片来源凭证工具读取图片失败")
            return self._tool_failure(MESSAGE_INTERNAL_ERROR)
        try:
            report = await self._get_service().check_image(image.data)
        except Exception:
            self.ctx.logger.exception("图片来源凭证工具检测失败")
            return self._tool_failure(MESSAGE_INTERNAL_ERROR)
        self.ctx.logger.info(
            "图片来源凭证工具检测完成: source=%s index=%s ok=%s detected=%s",
            source_id,
            index,
            report.usable,
            report.detected,
        )
        return {"success": True, "content": report.text}

    @Command(
        COMMAND_NAME,
        description=COMMAND_DESCRIPTION,
        pattern=COMMAND_PATTERN,
        permission="public",
        timeout_ms=TOOL_TIMEOUT_MS,
    )
    async def handle_ai_image_command(
        self,
        message: Optional[Dict[str, Any]] = None,
        stream_id: str = "",
        **kwargs: Any,
    ):
        """指令入口：/AI吗 + 同条图片或引用图片。"""

        del kwargs
        if not self.config.plugin.enabled:
            return False, MESSAGE_DISABLED, True
        if not isinstance(message, dict):
            return False, MESSAGE_BAD_MESSAGE, True
        stream = str(stream_id or message.get("session_id") or "").strip()
        try:
            images = await resolve_command_images(
                self.ctx,
                message,
                stream,
                self.config.openai.max_images_per_message,
            )
        except ImageSourceError as exc:
            await self._send_text(str(exc), stream)
            return True, str(exc), True
        except Exception:
            self.ctx.logger.exception("图片来源凭证指令读取图片失败")
            await self._send_text(MESSAGE_INTERNAL_ERROR, stream)
            return False, MESSAGE_INTERNAL_ERROR, True

        parts: List[str] = []
        service = self._get_service()
        for number, picture in enumerate(images, start=1):
            try:
                report = await service.check_image(picture.data)
            except Exception:
                self.ctx.logger.exception("图片来源凭证指令检测失败")
                report_text = MESSAGE_INTERNAL_ERROR
            else:
                report_text = report.text
            if len(images) > 1:
                parts.append(f"图片 {number}/{len(images)}\n{report_text}")
            else:
                parts.append(report_text)

        sent = await self._send_text("\n\n".join(parts), stream)
        if sent:
            return True, "图片来源凭证检测完成", True
        return False, "发送图片来源凭证检测结果失败", True

    async def _send_text(self, text: str, stream_id: str) -> bool:
        try:
            result = await self.ctx.send.text(text, stream_id)
        except Exception:
            self.ctx.logger.exception("图片来源凭证发送结果失败")
            return False
        if isinstance(result, dict):
            return bool(result.get("sent"))
        return bool(result)


def create_plugin() -> ImageProvenancePlugin:
    """创建图片来源凭证插件实例。"""
    return ImageProvenancePlugin()
