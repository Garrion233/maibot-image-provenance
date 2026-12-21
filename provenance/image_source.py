"""从 MaiBot 指令消息字典或工具 msg_id 解析图片字节。

- 工具：优先 ctx.maisaka.context.resolve_image（当前上下文），失败再走消息 hash；
- 指令：当前消息 raw_message 的 image hash，其次 reply 目标的 message hash；
- 不依赖 message.get_by_id(include_binary_data=True) 的字节回填。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Optional

from .image_utils import filename_for_mime, sniff_image_mime

NO_IMAGE_COMMAND_MESSAGE = (
    "没有找到可检查的图片。请在发送「/AI吗」的同一条消息里附上图片，"
    "或先引用一条带图片的消息，再单独发送「/AI吗」。"
)


class ImageSourceError(Exception):
    """向用户展示的图片读取失败原因。"""


@dataclass(slots=True)
class ResolvedImage:
    data: bytes
    mime: str
    filename: str
    image_hash: str = ""
    image_index: int = 0


def _raw_components(message: Any) -> list[dict[str, Any]]:
    if not isinstance(message, dict):
        return []
    raw = message.get("raw_message")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def image_hashes(message: Any) -> list[str]:
    """按顺序返回消息 raw_message 中的图片 hash。"""

    hashes: list[str] = []
    for component in _raw_components(message):
        if component.get("type") != "image":
            continue
        value = component.get("hash")
        if isinstance(value, str) and value.strip():
            hashes.append(value.strip())
    return hashes


def reply_target_ids(message: Any) -> list[str]:
    """按顺序返回消息 raw_message 中 reply 组件的目标 message_id。"""

    targets: list[str] = []
    for component in _raw_components(message):
        if component.get("type") != "reply":
            continue
        data = component.get("data")
        target = ""
        if isinstance(data, dict):
            target = str(data.get("target_message_id") or "").strip()
        elif isinstance(data, str):
            target = data.strip()
        if target and target not in targets:
            targets.append(target)
    return targets


def _decode_b64_image(text: Any, *, hint: str = "") -> bytes:
    if not isinstance(text, str) or not text.strip():
        raise ImageSourceError("图片数据为空，无法检测。")
    compact = "".join(text.split())
    try:
        return base64.b64decode(compact, validate=True)
    except Exception as exc:
        raise ImageSourceError("图片数据不是合法的 base64，无法检测。") from exc


def _make_image(data: bytes, *, image_hash: str = "", image_index: int = 0) -> ResolvedImage:
    if not data:
        raise ImageSourceError("图片内容为空，无法检测。")
    mime = sniff_image_mime(data)
    if mime is None:
        raise ImageSourceError("图片格式不受支持；只支持 PNG、JPEG、WebP、GIF。")
    return ResolvedImage(
        data=data,
        mime=mime,
        filename=filename_for_mime(mime),
        image_hash=image_hash,
        image_index=image_index,
    )


async def _lookup_message(ctx: Any, message_id: str, stream_id: str) -> Optional[dict[str, Any]]:
    try:
        result = await ctx.message.get_by_id(message_id=message_id, stream_id=stream_id)
    except Exception as exc:
        raise ImageSourceError("读取消息或引用内容时出错，请重试。") from exc
    if result is None:
        return None
    if isinstance(result, dict):
        if isinstance(result.get("raw_message"), list) and "message_id" in result:
            return result
        if result.get("success") is False:
            raise ImageSourceError(str(result.get("error") or "找不到目标消息。"))
        inner = result.get("message")
        if isinstance(inner, dict):
            return inner
    return None


async def _fetch_image_by_hash(ctx: Any, image_hash: str, image_index: int) -> ResolvedImage:
    try:
        result = await ctx.call_capability("image.get_by_hash", hash=image_hash)
    except Exception as exc:
        raise ImageSourceError("读取图片数据时出错，请重试。") from exc
    if not isinstance(result, dict) or not result.get("success"):
        message = result.get("error") if isinstance(result, dict) else ""
        raise ImageSourceError(str(message or "读取图片数据时出错，请重试。"))
    image = result.get("image")
    if not isinstance(image, dict):
        raise ImageSourceError("图片库中没有找到这张图片的数据。")
    raw_b64 = image.get("base64")
    data = _decode_b64_image(raw_b64)
    return _make_image(data, image_hash=image_hash, image_index=image_index)


def _check_index(image_index: Any) -> int:
    if isinstance(image_index, bool) or not isinstance(image_index, int) or image_index < 0:
        raise ImageSourceError("image_index 必须是非负整数。")
    return image_index


def _validate_stream_id(stream_id: str) -> str:
    value = str(stream_id or "").strip()
    if not value:
        raise ImageSourceError("缺少当前聊天流，无法定位图片。")
    return value


async def resolve_tool_image(
    ctx: Any,
    stream_id: str,
    msg_id: str,
    image_index: int = 0,
) -> ResolvedImage:
    """工具路径：先读 Maisaka 上下文，失败后按消息 hash 回退。"""

    stream = _validate_stream_id(stream_id)
    source_id = str(msg_id or "").strip()
    if not source_id:
        raise ImageSourceError("需要提供 msg_id：请使用消息头里的 msg_id 或 quote 值。")
    index = _check_index(image_index)
    first_error: Optional[str] = None

    try:
        context_result = await ctx.maisaka.context.resolve_image(stream, source_id, index)
    except Exception as exc:
        first_error = str(exc) or "上下文图片读取失败"
        context_result = None
    if isinstance(context_result, dict) and context_result.get("success"):
        image_info = context_result.get("image")
        if isinstance(image_info, dict) and image_info.get("binary_data_base64"):
            data = _decode_b64_image(image_info.get("binary_data_base64"))
            return _make_image(
                data,
                image_hash=str(image_info.get("binary_hash") or ""),
                image_index=index,
            )
    elif isinstance(context_result, dict) and context_result.get("error"):
        first_error = str(context_result.get("error"))

    message = await _lookup_message(ctx, source_id, stream)
    if message is None:
        if first_error:
            raise ImageSourceError(first_error)
        raise ImageSourceError("没有找到这条消息，可能它已不在当前上下文中。")
    hashes = image_hashes(message)
    if not hashes:
        raise ImageSourceError("这条消息里没有可检查的图片（只支持图片消息）。")
    if index >= len(hashes):
        raise ImageSourceError(
            f"图片序号超出范围：index={index}，这条消息共有 {len(hashes)} 张图片。"
        )
    return await _fetch_image_by_hash(ctx, hashes[index], index)


async def resolve_command_images(
    ctx: Any,
    message: Any,
    stream_id: str,
    max_images: int = 1,
) -> list[ResolvedImage]:
    """指令路径：优先当前消息的图片，其次被引用的图片消息。"""

    stream = _validate_stream_id(stream_id)
    limit = max(1, int(max_images))
    hashes = image_hashes(message)
    if hashes:
        selected = hashes[:limit]
        return [
            await _fetch_image_by_hash(ctx, image_hash, index)
            for index, image_hash in enumerate(selected)
        ]

    for target_id in reply_target_ids(message):
        target = await _lookup_message(ctx, target_id, stream)
        if target is None:
            continue
        hashes = image_hashes(target)
        if not hashes:
            continue
        selected = hashes[:limit]
        return [
            await _fetch_image_by_hash(ctx, image_hash, index)
            for index, image_hash in enumerate(selected)
        ]
    raise ImageSourceError(NO_IMAGE_COMMAND_MESSAGE)
