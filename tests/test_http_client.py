# -*- coding: utf-8 -*-
"""Low-level multipart tests; uses a fake urllib opener (no network)."""

from __future__ import annotations

import io
import ssl
import sys
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance import http_client  # noqa: E402
from tests.helpers import PNG_BYTES  # noqa: E402


class FakeResponse:
    def __init__(self, status=200, body=b"{}", headers=None):
        self.status = status
        self.body = body
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, amount=-1):
        return self.body if amount < 0 else self.body[:amount]


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def open(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


class HttpMultipartTests(unittest.TestCase):
    def test_posts_multipart_with_auth_and_returns_response(self):
        opener = FakeOpener(FakeResponse(status=200, body=b'{"ok": true}'))
        with patch("provenance.http_client.urllib.request.build_opener", return_value=opener):
            response = http_client.send_multipart(
                "https://example.test/v1/content_provenance_checks",
                fields=[("models", "genai")],
                file_field="file",
                filename="image.png",
                data=PNG_BYTES,
                content_type="image/png",
                extra_headers={"Authorization": "Bearer sk-test"},
                timeout=12.0,
                use_env_proxy=False,
                ssl_verify=False,
            )
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b'{"ok": true}')
        request, timeout = opener.calls[0]
        self.assertEqual(timeout, 12.0)
        self.assertEqual(request.full_url, "https://example.test/v1/content_provenance_checks")
        self.assertEqual(request.get_method(), "POST")
        content_type = request.get_header("Content-type")
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        self.assertIn("form-data; name=\"models\"", request.data.decode("utf-8", "ignore"))
        self.assertIn("form-data; name=\"file\"; filename=\"image.png\"", request.data.decode("utf-8", "ignore"))
        self.assertIn("Content-Type: image/png", request.data.decode("utf-8", "ignore"))
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-test")

    def test_http_error_is_returned_as_response(self):
        headers = Message()
        headers["Retry-After"] = "7"
        error = urllib.error.HTTPError("https://example.test", 429, "Too Many", headers, io.BytesIO(b"limited"))
        opener = FakeOpener(error=error)
        with patch("provenance.http_client.urllib.request.build_opener", return_value=opener):
            response = http_client.send_multipart(
                "https://example.test", data=PNG_BYTES, timeout=1.0, use_env_proxy=False, ssl_verify=False
            )
        self.assertEqual(response.status, 429)
        self.assertEqual(response.headers.get("Retry-after", response.headers.get("Retry-After")), "7")
        self.assertEqual(response.body, b"limited")

    def test_response_too_large_and_timeout(self):
        opener = FakeOpener(FakeResponse(body=b"x" * 20))
        with patch("provenance.http_client.urllib.request.build_opener", return_value=opener):
            with self.assertRaises(http_client.TransportFailure) as cm:
                http_client.send_multipart(
                    "https://example.test", data=PNG_BYTES, timeout=1.0, max_response_bytes=10,
                    use_env_proxy=False, ssl_verify=False,
                )
        self.assertEqual(cm.exception.reason, "response_too_large")
        opener = FakeOpener(error=TimeoutError("slow"))
        with patch("provenance.http_client.urllib.request.build_opener", return_value=opener):
            with self.assertRaises(http_client.TransportFailure) as cm:
                http_client.send_multipart(
                    "https://example.test", data=PNG_BYTES, timeout=1.0,
                    use_env_proxy=False, ssl_verify=False,
                )
        self.assertEqual(cm.exception.reason, "timeout")


if __name__ == "__main__":
    unittest.main()
