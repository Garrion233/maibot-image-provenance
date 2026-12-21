# -*- coding: utf-8 -*-
"""Repository metadata/license/static artifact checks."""

from __future__ import annotations

import json
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import plugin  # noqa: E402


class RepositoryTests(unittest.TestCase):
    def test_license_and_third_party_notices(self):
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", license_text)
        self.assertIn("Copyright (c) 2026 Garrion233", license_text)
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("Hitori2136/astrbot_plugin_ai_image_detector", notices)
        self.assertIn("https://github.com/Hitori2136/astrbot_plugin_ai_image_detector", notices)
        self.assertIn("Copyright (c) 2026 Hitori2136", notices)
        self.assertIn("MIT License", notices)
        self.assertIn("未复制", notices)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Hitori2136/astrbot_plugin_ai_image_detector", readme)
        self.assertIn("linyuchen/lucky-lillia-plugin-aiimgdetector", readme)
        self.assertIn("未检出不能证明不是 AI 生成", readme)

    def test_example_config_parses(self):
        config = tomllib.loads((ROOT / "config.example.toml").read_text(encoding="utf-8"))
        self.assertFalse(config["plugin"]["enabled"])
        self.assertEqual(config["openai"]["api_base"], "https://api.openai.com/v1")
        self.assertFalse(config["sightengine"]["enabled"])
        self.assertEqual(config["openai"]["timeout_seconds"], 30)
        plugin.ImageProvenanceConfig.model_validate(config)

    def test_generated_schema_is_present_and_has_expected_fields(self):
        schema = json.loads((ROOT / "config_schema.json").read_text(encoding="utf-8"))
        sections = schema["sections"]
        self.assertEqual(set(sections), {"plugin", "openai", "sightengine"})
        self.assertEqual(sections["openai"]["fields"]["api_key"]["ui_type"], "password")
        self.assertEqual(sections["sightengine"]["fields"]["api_secret"]["ui_type"], "password")
        live = plugin.ImageProvenancePlugin().get_webui_config_schema(plugin_id="github.garrion233.image-provenance")
        self.assertEqual(schema["sections"].keys(), live["sections"].keys())

    def test_security_warnings_and_portable_test_command(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("明文", readme)
        self.assertIn("中间人", readme)
        self.assertNotIn("D:\\napcat", readme)
        self.assertNotIn("E:\\Workspace", readme)
        schema = json.loads((ROOT / "config_schema.json").read_text(encoding="utf-8"))
        fields = schema["sections"]["openai"]["fields"]
        self.assertIn("明文", fields["api_base"]["hint"])
        self.assertIn("中间人", fields["ssl_verify"]["hint"])

    def test_no_reference_logo_in_repository(self):
        self.assertFalse(any(path.name.lower() == "logo.png" for path in ROOT.rglob("*")))
        self.assertFalse((ROOT / "webui.json").exists())

    def test_module_exposes_create_plugin_factory(self):
        self.assertTrue(callable(getattr(plugin, "create_plugin", None)))
        self.assertIsInstance(plugin.create_plugin(), plugin.ImageProvenancePlugin)


if __name__ == "__main__":
    unittest.main()
