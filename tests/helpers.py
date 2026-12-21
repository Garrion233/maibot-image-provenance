"""Shared fake contexts/builders for unit tests (no network)."""

from __future__ import annotations

import base64
import logging
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from provenance.image_utils import filename_for_mime, sniff_image_mime

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF_BYTES = b"GIF89a" + b"\x00" * 32
WEBP_BYTES = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 20


class FakeLogger:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def _record(self, level: str, message: Any, *args: Any) -> None:
        self.messages.append((level, str(message) % args if args else str(message)))

    def info(self, message: Any, *args: Any, **kwargs: Any) -> None:
        del kwargs
        self._record("info", message, *args)

    def debug(self, message: Any, *args: Any, **kwargs: Any) -> None:
        del kwargs
        self._record("debug", message, *args)

    def warning(self, message: Any, *args: Any, **kwargs: Any) -> None:
        del kwargs
        self._record("warning", message, *args)

    def error(self, message: Any, *args: Any, **kwargs: Any) -> None:
        del kwargs
        self._record("error", message, *args)

    def exception(self, message: Any, *args: Any, **kwargs: Any) -> None:
        del kwargs
        self._record("exception", message, *args)


class FakeSend:
    def __init__(self, result: Any = True) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    async def text(self, text: str, stream_id: str):
        self.calls.append((text, stream_id))
        return self.result


class FakeMaisakaContext:
    def __init__(self, results: Optional[list[Any]] = None) -> None:
        self.results = list(results or [])
        self.calls: list[tuple[str, str, int]] = []

    async def resolve_image(self, stream_id: str, source_id: str, index: int = 0):
        self.calls.append((stream_id, source_id, index))
        if self.results:
            value = self.results.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        return {"success": False, "error": "没有找到消息"}


class FakeMaisaka:
    def __init__(self, results: Optional[list[Any]] = None) -> None:
        self.context = FakeMaisakaContext(results)


class FakeMessageCapability:
    def __init__(self, messages: Optional[dict[str, Any]] = None, errors: Optional[dict[str, Exception]] = None) -> None:
        self.messages = dict(messages or {})
        self.errors = dict(errors or {})
        self.calls: list[dict[str, Any]] = []

    async def get_by_id(self, message_id: str, *, chat_id: str = "", stream_id: str = "", include_binary_data: bool = False):
        self.calls.append(
            {
                "message_id": message_id,
                "chat_id": chat_id,
                "stream_id": stream_id,
                "include_binary_data": include_binary_data,
            }
        )
        if message_id in self.errors:
            raise self.errors[message_id]
        return self.messages.get(message_id)


class FakeContext:
    def __init__(
        self,
        *,
        maisaka_results: Optional[list[Any]] = None,
        messages: Optional[dict[str, Any]] = None,
        images_by_hash: Optional[dict[str, Any]] = None,
        send_result: Any = True,
    ) -> None:
        self.paths = SimpleNamespace(data_dir=None)
        self.logger = FakeLogger()
        self.send = FakeSend(send_result)
        self.maisaka = FakeMaisaka(maisaka_results)
        self.message = FakeMessageCapability(messages)
        self.images_by_hash = dict(images_by_hash or {})
        self.capability_calls: list[tuple[str, dict[str, Any]]] = []

    async def call_capability(self, capability: str, timeout_ms: Optional[int] = None, **kwargs: Any):
        del timeout_ms
        self.capability_calls.append((capability, dict(kwargs)))
        if capability == "image.get_by_hash":
            value = self.images_by_hash.get(kwargs.get("hash"))
            if isinstance(value, Exception):
                raise value
            if value is None:
                return {"success": True, "image": None}
            return {"success": True, "image": value}
        return {"success": False, "error": "unexpected capability"}


def image_message(message_id: str = "m1", hashes: list[str] | None = None, *, reply_to: str = "", session_id: str = "s1", text: str = "") -> dict[str, Any]:
    raw: list[dict[str, Any]] = []
    if text:
        raw.append({"type": "text", "data": text})
    for index, image_hash in enumerate(hashes or []):
        raw.append({"type": "image", "data": "[图片]", "hash": image_hash})
    if reply_to:
        raw.append({"type": "reply", "data": {"target_message_id": reply_to}})
    return {"message_id": message_id, "session_id": session_id, "raw_message": raw, "processed_plain_text": text}


def image_capability_entry(data: bytes, image_hash: str = "") -> dict[str, Any]:
    mime = sniff_image_mime(data) or "application/octet-stream"
    return {"base64": base64.b64encode(data).decode("ascii"), "hash": image_hash, "relative_path": "data/images/x"}


def make_plugin_context_result(data: bytes, image_hash: str = "") -> dict[str, Any]:
    return {
        "success": True,
        "image": {
            "binary_data_base64": base64.b64encode(data).decode("ascii"),
            "binary_hash": image_hash,
        },
    }
