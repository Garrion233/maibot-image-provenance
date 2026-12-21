# -*- coding: utf-8 -*-
"""Anti-regression fingerprints for the independent rewrite.

These are distinctive strings from the AstrBot reference implementation that
must not reappear in our shipped source or user-facing copy.  The reference is
not needed at test time, so these checks also run on a clean clone.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


REFERENCE_FINGERPRINTS = [
    "图片由 OpenAI 的 AI 生成。",
    "未检测到任何 OpenAI 来源水印。",
    "没有识别到图片。请把图片和「/AI吗」发在同一条消息里",
    "Sightengine 未返回模型评分。",
    "Sightengine 模型评分无效。",
    "已开启 Sightengine 补充检测，但未填写 API user 或 API secret",
    "Sightengine API user 或 API secret 校验失败",
    "插件未配置 OpenAI API Key，请在 AstrBot WebUI 的插件配置里填写。",
    "图片读取失败，无法进行检测，请重新发送图片后再试。",
    "def sightengine_verdict(score: float) -> str:",
    "def sightengine_score(score: float) -> str:",
    "def extract_sightengine_score(",
    "def _compose_sightengine_message(",
    "detected_signals: list[str] = []",
    "raw_results = payload.get(\"results\")",
    "retry_after: float = 0.0",
    "视觉模型判断：",
    "模型评分：",
    "很像 AI 生成。",
    "看不出来。",
    "不像 AI 生成。",
]


def shipped_text_files() -> list[Path]:
    files = [ROOT / "plugin.py", ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "_manifest.json"]
    files.extend(sorted((ROOT / "provenance").glob("*.py")))
    return files


class IndependenceFingerprintTests(unittest.TestCase):
    def test_reference_fingerprints_are_absent(self):
        corpus = {path: path.read_text(encoding="utf-8") for path in shipped_text_files()}
        hits = []
        for needle in REFERENCE_FINGERPRINTS:
            for path, text in corpus.items():
                if needle in text:
                    hits.append(f"{path.relative_to(ROOT)}: {needle!r}")
        self.assertEqual(hits, [], "reference fingerprints leaked into shipped copy")

    def test_rewritten_score_helpers_are_not_reference_names(self):
        result_text = (ROOT / "provenance" / "result_text.py").read_text(encoding="utf-8")
        self.assertIn("def score_band(", result_text)
        self.assertIn("def score_number(", result_text)
        self.assertNotIn("def sightengine_verdict", result_text)
        self.assertNotIn("def sightengine_score", result_text)

    def test_models_no_longer_share_reference_result_field_block(self):
        models = (ROOT / "provenance" / "models.py").read_text(encoding="utf-8")
        self.assertIn("cooldown_seconds", models)
        self.assertNotIn("retry_after", models)
        self.assertNotIn("self.error is None and self.notice is None", models)


if __name__ == "__main__":
    unittest.main()
