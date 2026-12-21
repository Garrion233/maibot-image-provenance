"""Tiny standard-library multipart transport used by both providers.

The functions here are synchronous.  Async callers run them in a worker
thread so that image uploads never block MaiBot's event loop.
"""

from __future__ import annotations

import socket
import ssl
import urllib.error
import urllib.request
import secrets
from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence, Tuple


@dataclass(slots=True)
class HttpReply:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""


class TransportFailure(Exception):
    """A connection-level problem; `reason` groups the user-facing cause."""

    def __init__(self, detail: str, *, reason: str = "network") -> None:
        super().__init__(detail)
        self.reason = reason


def _tls_context(verify: bool, bundle: str) -> ssl.SSLContext:
    if not verify:
        return ssl._create_unverified_context()
    context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
    if bundle:
        context.load_verify_locations(cafile=bundle)
    return context


def _escaped_filename(name: str) -> str:
    cleaned = "".join(ch for ch in name if ch not in '"\r\n')
    return cleaned or "image.bin"


def _encode_form(
    *,
    fields: Sequence[Tuple[str, str]],
    file_field: str,
    filename: str,
    payload: bytes,
    content_type: str,
    boundary: str,
) -> bytes:
    buffer = bytearray()

    def add(text: str) -> None:
        buffer.extend(text.encode("utf-8"))

    for key, value in fields:
        add(f"--{boundary}\r\n")
        add(f'Content-Disposition: form-data; name="{key}"\r\n\r\n')
        add(str(value))
        add("\r\n")

    add(f"--{boundary}\r\n")
    add(
        f'Content-Disposition: form-data; name="{file_field}"; '
        f'filename="{_escaped_filename(filename)}"\r\n'
    )
    add(f"Content-Type: {content_type}\r\n\r\n")
    buffer.extend(payload)
    add(f"\r\n--{boundary}--\r\n")
    return bytes(buffer)


def _bounded_read(stream, limit: int) -> bytes:
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise TransportFailure("reply body exceeds limit", reason="response_too_large")
    return data


def send_multipart(
    url: str,
    *,
    fields: Sequence[Tuple[str, str]] = (),
    file_field: str = "file",
    filename: str = "image.png",
    data: bytes,
    content_type: str = "application/octet-stream",
    extra_headers: Optional[Mapping[str, str]] = None,
    timeout: float = 30.0,
    proxy: str = "",
    use_env_proxy: bool = True,
    ssl_verify: bool = True,
    ca_bundle: str = "",
    max_response_bytes: int = 1024 * 1024,
) -> HttpReply:
    """Upload a multipart form once; HTTP statuses are returned as replies."""

    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if max_response_bytes <= 0:
        raise ValueError("max_response_bytes must be positive")

    boundary = "MaiBotProvenanceBoundary" + secrets.token_hex(16)
    body = _encode_form(
        fields=fields,
        file_field=file_field,
        filename=filename,
        payload=data,
        content_type=content_type,
        boundary=boundary,
    )
    media_header = "multipart/form-data; boundary=" + boundary
    headers = {"Content-Type": media_header}
    if extra_headers is not None:
        for header, value in extra_headers.items():
            headers[str(header)] = str(value)

    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    handlers = []
    if proxy:
        proxy_map = {"http": proxy, "https": proxy}
        handlers.append(urllib.request.ProxyHandler(proxy_map))
    elif not use_env_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    else:
        handlers.append(urllib.request.ProxyHandler())
    handlers.append(urllib.request.HTTPSHandler(context=_tls_context(ssl_verify, ca_bundle)))
    opener = urllib.request.build_opener(*handlers)

    try:
        with opener.open(request, timeout=timeout) as reply:
            payload = _bounded_read(reply, max_response_bytes)
            return HttpReply(
                status=int(reply.status),
                headers={str(k): str(v) for k, v in reply.headers.items()},
                body=payload,
            )
    except urllib.error.HTTPError as err:
        try:
            payload = _bounded_read(err, max_response_bytes)
        except TransportFailure:
            raise
        except Exception:
            payload = b""
        finally:
            try:
                err.close()
            except Exception:
                pass
        return HttpReply(
            status=int(err.code),
            headers={str(k): str(v) for k, v in (err.headers or {}).items()},
            body=payload,
        )
    except TransportFailure:
        raise
    except ssl.SSLError as err:
        raise TransportFailure("TLS verification failed", reason="ssl") from err
    except (socket.timeout, TimeoutError) as err:
        raise TransportFailure("request timed out", reason="timeout") from err
    except urllib.error.URLError as err:
        cause = getattr(err, "reason", err)
        if isinstance(cause, ssl.SSLError):
            raise TransportFailure("TLS verification failed", reason="ssl") from err
        if isinstance(cause, (socket.timeout, TimeoutError)):
            raise TransportFailure("request timed out", reason="timeout") from err
        raise TransportFailure("could not reach the service", reason="network") from err
    except OSError as err:
        raise TransportFailure("could not reach the service", reason="network") from err
