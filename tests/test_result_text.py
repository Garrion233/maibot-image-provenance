# -*- coding: utf-8 -*-
"""Wording tests: caveats, detail blocks, fixed score bands."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance.models import OpenAIResult, SightengineScore, SignalFinding  # noqa: E402
from provenance.result_text import (  # noqa: E402
    compose_result_text,
    format_evidence_details,
    format_openai_verdict,
    format_sightengine_score,
    score_band,
    score_number,
)


class ResultTextTests(unittest.TestCase):
    def test_not_detected_has_explicit_caveat(self):
        result = OpenAIResult(signals=[SignalFinding("c2pa", "not_detected"), SignalFinding("synthid", "not_detected")])
        text = format_openai_verdict(result)
        self.assertIn("本次没有检出 OpenAI 支持的来源信号", text)
        self.assertIn("未检出不能证明不是 AI 生成", text)
        self.assertIn("其他模型", text)

    def test_detected_lists_signal_and_model(self):
        result = OpenAIResult(signals=[
            SignalFinding("c2pa", "detected", validation_state="trusted", issuer="OpenAI OpCo, LLC", model="gpt-image", generated_at="2026-07-27T18:34:12Z"),
            SignalFinding("synthid", "detected", model="gpt-image"),
        ])
        text = format_openai_verdict(result)
        self.assertIn("C2PA 内容凭证", text)
        self.assertIn("SynthID 水印", text)
        self.assertIn("gpt-image", text)
        self.assertNotIn("逐条明细", text)
        details = format_evidence_details(result)
        self.assertIn("信号：C2PA 内容凭证", details)
        self.assertIn("结论：已找到", details)
        self.assertIn("内容凭证状态：trusted", details)
        self.assertIn("发布方：OpenAI OpCo, LLC", details)
        self.assertIn("时间标记：2026-07-27T18:34:12Z", details)
        with_details = format_openai_verdict(result, show_details=True)
        self.assertIn("逐条明细：", with_details)

    def test_notice_and_error_priority(self):
        notice_result = OpenAIResult(notice="OpenAI 接口限流，请稍后再试。", error="HTTP 429")
        self.assertEqual(format_openai_verdict(notice_result), "OpenAI 接口限流，请稍后再试。")
        error_result = OpenAIResult(error="格式异常")
        self.assertEqual(format_openai_verdict(error_result), "OpenAI 检查未能完成：格式异常")

    def test_sightengine_thresholds_and_labels(self):
        self.assertEqual(score_band(0.8), "偏向 AI 生成")
        self.assertEqual(score_band(0.799), "不能确定")
        self.assertEqual(score_band(0.4), "不能确定")
        self.assertEqual(score_band(0.399), "偏向非 AI 生成")
        self.assertEqual(score_number(0.916), "0.92")
        text = format_sightengine_score(SightengineScore(score=0.91))
        self.assertIn("Sightengine 参考分：0.91（偏向 AI 生成）", text)
        self.assertIn("不是来源证明", text)
        self.assertIn("仅供参考", text)

    def test_report_combination(self):
        openai = OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")])
        sight = SightengineScore(score=0.42)
        text = compose_result_text(openai, sight)
        self.assertIn("未检出不能证明不是 AI 生成", text)
        self.assertIn("Sightengine 参考分：0.42（不能确定）", text)
        self.assertNotIn("不是来源证明", compose_result_text(openai, None))

    def test_sightengine_notice_and_error(self):
        self.assertEqual(format_sightengine_score(None), "")
        self.assertEqual(format_sightengine_score(SightengineScore(notice="限流")), "限流")
        text = format_sightengine_score(SightengineScore(error="坏响应"))
        self.assertIn("Sightengine 评分不可用", text)


if __name__ == "__main__":
    unittest.main()
