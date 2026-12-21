# -*- coding: utf-8 -*-
"""Client tests with fake transports; no real network calls."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance.http_client import HttpReply, TransportFailure  # noqa: E402
from provenance.openai_client import OpenAIClient  # noqa: E402
from provenance.settings import OpenAISettings, SightengineSettings  # noqa: E402
from provenance.sightengine_client import SightengineClient, read_genai_fraction  # noqa: E402
from tests.helpers import PNG_BYTES, GIF_BYTES  # noqa: E402


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected transport call")
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def json_response(payload, status=200, headers=None):
    return HttpReply(status=status, headers=dict(headers or {}), body=json.dumps(payload).encode("utf-8"))


def openai_result_payload(*items):
    return {"object": "content_provenance_check", "created_at": 1778000000, "results": list(items)}


class OpenAIClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_shape_and_detected_signals(self):
        transport = FakeTransport([
            json_response(openai_result_payload(
                {"type": "c2pa", "outcome": "detected", "validation_state": "trusted", "issuer": "OpenAI OpCo, LLC", "model": "gpt-image", "generated_at": "2026-07-27T18:34:12Z"},
                {"type": "synthid", "outcome": "not_detected", "model": None, "generated_at": None},
            ))
        ])
        settings = OpenAISettings(
            api_key="sk-test",
            api_base="https://api.openai.com/v1/",
            timeout_seconds=12.0,
            proxy="http://127.0.0.1:7890",
            use_env_proxy=False,
            ssl_verify=False,
            ca_bundle="ca.pem",
        )
        client = OpenAIClient(settings, transport=transport)
        result = await client.check_image(PNG_BYTES)
        self.assertTrue(result.usable)
        self.assertTrue(result.detected)
        self.assertEqual([s.kind for s in result.signals], ["c2pa", "synthid"])
        self.assertEqual(result.signals[0].validation_state, "trusted")
        self.assertEqual(result.signals[0].issuer, "OpenAI OpCo, LLC")
        url, kwargs = transport.calls[0]
        self.assertEqual(url, "https://api.openai.com/v1/content_provenance_checks")
        self.assertEqual(kwargs["file_field"], "file")
        self.assertEqual(kwargs["filename"], "image.png")
        self.assertEqual(kwargs["content_type"], "image/png")
        self.assertEqual(kwargs["fields"], [])
        self.assertEqual(kwargs["extra_headers"], {"Authorization": "Bearer sk-test"})
        self.assertEqual(kwargs["timeout"], 12.0)
        self.assertEqual(kwargs["proxy"], "http://127.0.0.1:7890")
        self.assertFalse(kwargs["use_env_proxy"])
        self.assertFalse(kwargs["ssl_verify"])
        self.assertEqual(kwargs["ca_bundle"], "ca.pem")
        self.assertEqual(kwargs["max_response_bytes"], 1024 * 1024)
        self.assertEqual(kwargs["data"], PNG_BYTES)

    async def test_not_detected_is_a_successful_result(self):
        transport = FakeTransport([
            json_response(openai_result_payload(
                {"type": "c2pa", "outcome": "not_detected", "validation_state": "not_present"},
                {"type": "synthid", "outcome": "not_detected"},
            ))
        ])
        result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(GIF_BYTES)
        self.assertTrue(result.usable)
        self.assertFalse(result.detected)
        self.assertEqual(len(result.signals), 2)

    async def test_missing_api_key_does_not_call_transport(self):
        transport = FakeTransport([])
        result = await OpenAIClient(OpenAISettings(), transport=transport).check_image(PNG_BYTES)
        self.assertFalse(result.usable)
        self.assertIn("API Key", result.notice)
        self.assertEqual(transport.calls, [])

    async def test_http_error_mapping(self):
        cases = [
            (400, "http_400", "拒绝处理"),
            (401, "http_401", "API Key 无效"),
            (403, "http_403", "拒绝了这个 Key"),
            (404, "http_404", "Content Provenance API"),
            (500, "http_500", "服务器暂时出错"),
            (418, "http_418", "无法处理的 HTTP 状态"),
        ]
        for status, error, notice in cases:
            with self.subTest(status=status):
                transport = FakeTransport([HttpReply(status=status, headers={}, body=b"")])
                result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
                self.assertFalse(result.usable)
                self.assertEqual(result.error, error)
                self.assertIn(notice, result.notice or "")

    async def test_429_retry_after_header(self):
        transport = FakeTransport([HttpReply(status=429, headers={"Retry-After": "120"}, body=b"")])
        result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
        self.assertEqual(result.cooldown_seconds, 120.0)
        self.assertIn("2 分钟", result.notice or "")
        self.assertFalse(result.usable)

    async def test_transport_timeout_and_response_too_large(self):
        for kind, notice in (("timeout", "超时"), ("response_too_large", "大小上限"), ("ssl", "证书"), ("network", "连接 OpenAI 失败")):
            with self.subTest(reason=kind):
                transport = FakeTransport([TransportFailure("x", reason=kind)])
                result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
                self.assertFalse(result.usable)
                self.assertIn(notice, result.notice or "")

    async def test_bad_response_payloads(self):
        payloads = [
            b"not json",
            json.dumps({"results": []}).encode(),
            json.dumps({"results": [{"type": "c2pa", "outcome": "maybe"}]}).encode(),
            json.dumps({"results": ["nope"]}).encode(),
        ]
        for body in payloads:
            with self.subTest(body=body[:40]):
                transport = FakeTransport([HttpReply(status=200, headers={}, body=body)])
                result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
                self.assertFalse(result.usable)
                self.assertTrue(result.notice)

    async def test_unknown_signal_is_ignored_but_known_signal_kept(self):
        transport = FakeTransport([
            json_response(openai_result_payload(
                {"type": "future_kind", "outcome": "detected"},
                {"type": "synthid", "outcome": "detected", "model": "m"},
            ))
        ])
        result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
        self.assertTrue(result.usable)
        self.assertTrue(result.detected)
        self.assertEqual([s.kind for s in result.signals], ["synthid"])

    async def test_unsupported_image_and_size_limit(self):
        transport = FakeTransport([])
        client = OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport)
        result = await client.check_image(b"not an image")
        self.assertFalse(result.usable)
        self.assertEqual(transport.calls, [])
        with patch("provenance.openai_client.OPENAI_FILE_LIMIT_BYTES", 8):
            result = await client.check_image(PNG_BYTES)
        self.assertFalse(result.usable)
        self.assertIn("单文件限制", result.notice or "")
        self.assertEqual(transport.calls, [])

    async def test_environment_api_key_is_not_used(self):
        transport = FakeTransport([])
        with patch.dict(os.environ, {"OPENAI_API_KEY": "env-key"}, clear=False):
            result = await OpenAIClient(OpenAISettings(), transport=transport).check_image(PNG_BYTES)
        self.assertFalse(result.usable)
        self.assertIn("API Key", result.notice or "")
        self.assertEqual(transport.calls, [])

    async def test_top_level_outcome_is_ignored(self):
        payload = openai_result_payload(
            {"type": "c2pa", "outcome": "not_detected"},
        )
        payload["outcome"] = "detected"
        transport = FakeTransport([json_response(payload)])
        result = await OpenAIClient(OpenAISettings(api_key="sk-test"), transport=transport).check_image(PNG_BYTES)
        self.assertTrue(result.usable)
        self.assertFalse(result.detected)


class SightengineClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_shape_and_score(self):
        transport = FakeTransport([
            json_response({"status": "success", "type": {"ai_generated": 0.91}})
        ])
        client = SightengineClient(
            SightengineSettings(enabled=True, api_user="user", api_secret="secret"),
            timeout_seconds=18.0,
            transport=transport,
        )
        result = await client.check_image(PNG_BYTES)
        self.assertTrue(result.usable)
        self.assertAlmostEqual(result.score, 0.91)
        url, kwargs = transport.calls[0]
        self.assertEqual(url, "https://api.sightengine.com/1.0/check.json")
        self.assertEqual(kwargs["file_field"], "media")
        self.assertEqual(kwargs["fields"], [("api_user", "user"), ("api_secret", "secret"), ("models", "genai")])
        self.assertEqual(kwargs["content_type"], "image/png")
        self.assertEqual(kwargs["timeout"], 18.0)

    async def test_disabled_missing_credentials_and_response_forms(self):
        transport = FakeTransport([])
        disabled = SightengineClient(SightengineSettings(enabled=False), transport=transport)
        result = await disabled.check_image(PNG_BYTES)
        self.assertFalse(result.usable)
        self.assertEqual(transport.calls, [])
        missing = SightengineClient(SightengineSettings(enabled=True), transport=transport)
        result = await missing.check_image(PNG_BYTES)
        self.assertIn("api_user", result.notice or "")
        self.assertEqual(transport.calls, [])
        for payload, expected in (
            ({"status": "success", "type": {"ai_generated": 0.4}}, 0.4),
            ({"status": "success", "genai": {"score": 0.8}}, 0.8),
            ({"status": "success", "ai_generated": 0.1}, 0.1),
        ):
            self.assertAlmostEqual(read_genai_fraction(payload), expected)
        self.assertIsNone(read_genai_fraction({"status": "success", "type": {"ai_generated": 1.4}}))
        self.assertIsNone(read_genai_fraction({"status": "failure"}))
        self.assertIsNone(read_genai_fraction([]))

    async def test_sightengine_errors(self):
        for status, notice in ((401, "不接受"), (403, "不接受"), (500, "服务器"), (429, "限流")):
            with self.subTest(status=status):
                transport = FakeTransport([HttpReply(status=status, headers={"Retry-After": "15"}, body=b"")])
                client = SightengineClient(SightengineSettings(enabled=True, api_user="u", api_secret="s"), transport=transport)
                result = await client.check_image(PNG_BYTES)
                self.assertFalse(result.usable)
                self.assertIn(notice, result.notice or "")
        transport = FakeTransport([json_response({"status": "success", "type": {}})])
        result = await SightengineClient(SightengineSettings(enabled=True, api_user="u", api_secret="s"), transport=transport).check_image(PNG_BYTES)
        self.assertFalse(result.usable)
        self.assertIn("没有可用的 ai_generated 分数", result.notice or "")


if __name__ == "__main__":
    unittest.main()
