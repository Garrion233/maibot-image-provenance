"""图片字节/格式的小型共用工具（无网络、无宿主依赖）。"""

from __future__ import annotations

from typing import Optional

OPENAI_FILE_LIMIT_BYTES = 50 * 1024 * 1024
SIGHTENGINE_FILE_LIMIT_BYTES = 12 * 1024 * 1024

_MIME_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def sniff_image_mime(data: bytes) -> Optional[str]:
    """按文件头识别图片类型，不信任文件名/Content-Type。"""

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def filename_for_mime(mime: str) -> str:
    """生成只用于 multipart 的服务端文件名。"""

    return "image" + _MIME_SUFFIX.get(mime, ".bin")


def format_bytes(byte_count: int) -> str:
    """把字节数显示为简短大小（用于错误说明）。"""

    if byte_count >= 1024 * 1024 and byte_count % (1024 * 1024) == 0:
        return f"{byte_count // (1024 * 1024)} MB"
    return str(byte_count)
