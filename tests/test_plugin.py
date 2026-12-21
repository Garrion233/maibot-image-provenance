# -*- coding: utf-8 -*-
"""Plugin-level tests: config, manifest, tool/command registration, handlers."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import plugin  # noqa: E402
from tests.helpers import (  # noqa: E402
    PNG_BYTES,
    GIF_BYTES,
    FakeContext,
    image_message,
    image_capability_entry,
    make_plugin_context_result,
)


class FakeService:
    def __init__(self, text: str = "检测完成") -> None:
        self.text = text
        self.calls: list[bytes] = []

    async def check_image(self, data: bytes):
        self.calls.append(data)
        return SimpleNamespace(usable=True, detected=False, text=self.text)


def config_dict(enabled: bool = True, **openai: object) -> dict:
    data = plugin.ImageProvenanceConfig.model_validate(
        {"plugin": {"enabled": enabled}}
    ).model_dump()
    data["openai"].update(openai)
    return data


class PluginConfigTests(unittest.TestCase):
    def test_default_config_values(self):
        cfg = plugin.ImageProvenanceConfig()
        self.assertFalse(cfg.plugin.enabled)
        self.assertEqual(cfg.openai.api_key, "")
        self.assertEqual(cfg.openai.api_base, "https://api.openai.com/v1")
        self.assertEqual(cfg.openai.timeout_seconds, 30)
        self.assertEqual(cfg.openai.proxy, "")
        self.assertTrue(cfg.openai.use_env_proxy)
        self.assertTrue(cfg.openai.ssl_verify)
        self.assertEqual(cfg.openai.ca_bundle, "")
        self.assertEqual(cfg.openai.max_images_per_message, 1)
        self.assertFalse(cfg.openai.show_details)
        self.assertFalse(cfg.sightengine.enabled)
        self.assertEqual(cfg.sightengine.api_user, "")
        self.assertEqual(cfg.sightengine.api_secret, "")

    def test_config_validates_api_base_and_proxy(self):
        valid = plugin.ImageProvenanceConfig.model_validate(
            {"openai": {"api_base": "https://api.openai.com/v1/"}}
        )
        self.assertEqual(valid.openai.api_base, "https://api.openai.com/v1")
        for api_base in ("ftp://example.com/v1", "https://", "https://x/v1?q=1", "https://x/v1#f"):
            with self.assertRaises(Exception):
                plugin.ImageProvenanceConfig.model_validate({"openai": {"api_base": api_base}})
        for proxy in ("socks5://127.0.0.1:1080", "127.0.0.1:7890", "http://"):
            with self.assertRaises(Exception):
                plugin.ImageProvenanceConfig.model_validate({"openai": {"proxy": proxy}})
        cfg = plugin.ImageProvenanceConfig.model_validate(
            {"openai": {"proxy": "http://127.0.0.1:7890"}}
        )
        self.assertEqual(cfg.openai.proxy, "http://127.0.0.1:7890")

    def test_config_limits(self):
        for bad in ({"timeout_seconds": 4}, {"timeout_seconds": 301}, {"max_images_per_message": 0}, {"max_images_per_message": 6}):
            with self.assertRaises(Exception):
                plugin.ImageProvenanceConfig.model_validate({"openai": bad})

    def test_schema_has_sections_and_password_widgets(self):
        schema = plugin.ImageProvenancePlugin().get_webui_config_schema(
            plugin_id="github.garrion233.image-provenance"
        )
        sections = schema["sections"]
        self.assertEqual(set(sections), {"plugin", "openai", "sightengine"})
        fields = sections["openai"]["fields"]
        self.assertEqual(fields["api_key"]["ui_type"], "password")
        self.assertEqual(fields["api_base"]["default"], "https://api.openai.com/v1")
        self.assertEqual(fields["timeout_seconds"]["min"], 5.0)
        self.assertEqual(fields["timeout_seconds"]["max"], 300.0)
        self.assertEqual(fields["max_images_per_message"]["min"], 1.0)
        self.assertEqual(fields["max_images_per_message"]["max"], 5.0)
        self.assertEqual(sections["sightengine"]["fields"]["api_secret"]["ui_type"], "password")
        self.assertFalse(sections["sightengine"]["fields"]["enabled"]["default"])
        self.assertFalse(sections["plugin"]["fields"]["enabled"]["default"])

    def test_manifest_fields(self):
        manifest = json.loads((ROOT / "_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 2)
        self.assertEqual(manifest["id"], "github.garrion233.image-provenance")
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertEqual(manifest["host_application"], {"min_version": "1.5.0", "max_version": "1.5.99"})
        self.assertEqual(manifest["sdk"]["min_version"], "2.24.0")
        self.assertIn("message.get_by_id", manifest["capabilities"])
        self.assertIn("maisaka.context.resolve_image", manifest["capabilities"])
        self.assertIn("image.get_by_hash", manifest["capabilities"])
        self.assertEqual(manifest["license"], "MIT")
        self.assertEqual(manifest["urls"]["repository"], "https://github.com/Garrion233/maibot-image-provenance")

    def test_tool_and_command_registration(self):
        components = plugin.ImageProvenancePlugin().get_components()
        by_name = {(c["type"], c["name"]): c for c in components}
        self.assertIn(("TOOL", "image_provenance_check"), by_name)
        self.assertIn(("COMMAND", "ai_image_provenance"), by_name)
        tool = by_name[("TOOL", "image_provenance_check")]
        self.assertEqual(tool["metadata"]["visibility"], "visible")
        self.assertEqual(tool["metadata"]["timeout_ms"], plugin.TOOL_TIMEOUT_MS)
        params = {p["name"]: p for p in tool["metadata"]["parameters"]}
        self.assertEqual(set(params), {"msg_id", "image_index"})
        self.assertTrue(params["msg_id"]["required"])
        self.assertFalse(params["image_index"]["required"])
        self.assertEqual(params["image_index"]["default"], 0)
        self.assertIn("未检出不能证明不是 AI 生成", tool["metadata"]["description"])
        command = by_name[("COMMAND", "ai_image_provenance")]
        self.assertEqual(command["metadata"]["permission"], "public")
        self.assertEqual(command["metadata"]["command_pattern"], plugin.COMMAND_PATTERN)
        self.assertEqual(command["metadata"]["timeout_ms"], plugin.TOOL_TIMEOUT_MS)
        self.assertTrue(re.match(plugin.COMMAND_PATTERN, "/AI吗"))
        self.assertTrue(re.match(plugin.COMMAND_PATTERN, "/ai吗"))
        self.assertIsNone(re.match(plugin.COMMAND_PATTERN, "/别的"))


class PluginHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ctx = FakeContext()
        self.plugin = plugin.ImageProvenancePlugin()
        self.plugin._set_context(self.ctx)
        self.plugin.set_plugin_config(config_dict(enabled=True))
        self.service = FakeService("检测结果")
        self.plugin._service = self.service

    async def test_tool_uses_context_image(self):
        self.ctx.maisaka.context.results = [make_plugin_context_result(PNG_BYTES, "h1")]
        result = await self.plugin.image_provenance_check(msg_id="m1", image_index=0, stream_id="s1")
        self.assertTrue(result["success"])
        self.assertEqual(result["content"], "检测结果")
        self.assertEqual(self.service.calls, [PNG_BYTES])
        self.assertEqual(self.ctx.maisaka.context.calls, [("s1", "m1", 0)])

    async def test_tool_falls_back_to_hash_after_context_miss(self):
        self.ctx.maisaka.context.results = [{"success": False, "error": "没有找到消息"}]
        self.ctx.message.messages = {"m1": image_message("m1", ["hash-gif"])}
        self.ctx.images_by_hash = {"hash-gif": image_capability_entry(GIF_BYTES, "hash-gif")}
        result = await self.plugin.image_provenance_check(msg_id="m1", stream_id="s1")
        self.assertTrue(result["success"])
        self.assertEqual(self.service.calls, [GIF_BYTES])
        self.assertEqual(self.ctx.message.calls[0]["message_id"], "m1")
        self.assertEqual(self.ctx.message.calls[0]["stream_id"], "s1")
        self.assertFalse(self.ctx.message.calls[0]["include_binary_data"])
        self.assertEqual(self.ctx.capability_calls[0][0], "image.get_by_hash")

    async def test_on_load_builds_service_without_network(self):
        p = plugin.ImageProvenancePlugin()
        p._set_context(self.ctx)
        p.set_plugin_config(config_dict(enabled=True, api_key="sk-test"))
        await p.on_load()
        self.assertIsInstance(p._service, plugin.ProvenanceService)
        self.assertFalse(p._service.sightengine_enabled)
        await p.on_unload()
        self.assertIsNone(p._service)

    async def test_tool_missing_arguments_and_index_out_of_range(self):
        result = await self.plugin.image_provenance_check(msg_id="", stream_id="s1")
        self.assertFalse(result["success"])
        self.assertIn("msg_id", result["content"])
        self.ctx.maisaka.context.results = [{"success": False, "error": "没有找到消息"}]
        self.ctx.message.messages = {"m1": image_message("m1", ["h1"])}
        result = await self.plugin.image_provenance_check(msg_id="m1", image_index=3, stream_id="s1")
        self.assertFalse(result["success"])
        self.assertIn("超出范围", result["content"])
        self.assertEqual(self.service.calls, [])

    async def test_tool_disabled_returns_failure(self):
        self.plugin.set_plugin_config(config_dict(enabled=False))
        result = await self.plugin.image_provenance_check(msg_id="m1", stream_id="s1")
        self.assertFalse(result["success"])
        self.assertIn("未启用", result["content"])

    async def test_command_checks_current_message_image(self):
        message = image_message("m1", ["h1"], text="/AI吗")
        self.ctx.images_by_hash = {"h1": image_capability_entry(PNG_BYTES, "h1")}
        result = await self.plugin.handle_ai_image_command(message=message, stream_id="s1")
        self.assertTrue(result[0])
        self.assertTrue(result[2])
        self.assertEqual(self.ctx.send.calls, [("检测结果", "s1")])
        self.assertEqual(self.service.calls, [PNG_BYTES])

    async def test_command_checks_quoted_message_image(self):
        message = image_message("m1", [], text="/AI吗", reply_to="qm1")
        self.ctx.message.messages = {"qm1": image_message("qm1", ["hq"])}
        self.ctx.images_by_hash = {"hq": image_capability_entry(GIF_BYTES, "hq")}
        result = await self.plugin.handle_ai_image_command(message=message, stream_id="s1")
        self.assertTrue(result[0])
        self.assertIn("image.get_by_hash", self.ctx.capability_calls[0][0])
        self.assertEqual(self.service.calls, [GIF_BYTES])
        self.assertEqual(self.ctx.send.calls[0][1], "s1")

    async def test_command_without_image_sends_guidance(self):
        message = image_message("m1", [], text="/AI吗")
        result = await self.plugin.handle_ai_image_command(message=message, stream_id="s1")
        self.assertTrue(result[2])
        self.assertTrue(self.ctx.send.calls)
        self.assertIn("没有找到可检查的图片", self.ctx.send.calls[0][0])
        self.assertEqual(self.service.calls, [])

    async def test_command_send_failure_returns_failure(self):
        self.ctx.send.result = False
        self.ctx.images_by_hash = {"h1": image_capability_entry(PNG_BYTES)}
        message = image_message("m1", ["h1"], text="/AI吗")
        result = await self.plugin.handle_ai_image_command(message=message, stream_id="s1")
        self.assertFalse(result[0])
        self.assertTrue(result[2])

    async def test_command_multiple_images_with_limit(self):
        self.plugin.set_plugin_config(config_dict(enabled=True, max_images_per_message=2))
        self.ctx.images_by_hash = {
            "h1": image_capability_entry(PNG_BYTES, "h1"),
            "h2": image_capability_entry(GIF_BYTES, "h2"),
            "h3": image_capability_entry(PNG_BYTES, "h3"),
        }
        message = image_message("m1", ["h1", "h2", "h3"], text="/AI吗")
        await self.plugin.handle_ai_image_command(message=message, stream_id="s1")
        self.assertEqual(len(self.service.calls), 2)
        self.assertIn("图片 1/2", self.ctx.send.calls[0][0])
        self.assertIn("图片 2/2", self.ctx.send.calls[0][0])


if __name__ == "__main__":
    unittest.main()
