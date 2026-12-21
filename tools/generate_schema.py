# -*- coding: utf-8 -*-
"""Generate config_schema.json from the plugin config model using the installed SDK."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import plugin  # noqa: E402

schema = plugin.ImageProvenancePlugin().get_webui_config_schema(
    plugin_id="github.garrion233.image-provenance",
    plugin_name="图片来源凭证 | Image Provenance",
    plugin_version="0.1.0",
    plugin_description="检查图片中的 OpenAI 来源信号（C2PA 内容凭证、SynthID 水印）。",
    plugin_author="Garrion233",
)
(ROOT / "config_schema.json").write_text(
    json.dumps(schema, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("wrote config_schema.json sections:", list(schema.get("sections", {})))
