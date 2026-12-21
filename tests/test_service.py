# -*- coding: utf-8 -*-
"""ProvenanceService orchestration, cooldown and concurrency tests (mock clients)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance.models import OpenAIResult, SignalFinding, SightengineScore  # noqa: E402
from provenance.service import ProvenanceService  # noqa: E402


class FakeOpenAI:
    def __init__(self, results=None, delay=0.0):
        self.results = list(results or [])
        self.calls = []
        self.delay = delay
        self.active = 0
        self.max_active = 0

    async def check_image(self, data):
        self.calls.append(data)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.results:
                return self.results.pop(0)
            return OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")])
        finally:
            self.active -= 1


class FakeSightengine:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.calls = []

    async def check_image(self, data):
        self.calls.append(data)
        if self.results:
            return self.results.pop(0)
        return SightengineScore(score=0.9)


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_detected_skips_sightengine(self):
        openai = FakeOpenAI([OpenAIResult(signals=[SignalFinding("c2pa", "detected", model="gpt-image")])])
        sight = FakeSightengine([SightengineScore(score=0.9)])
        service = ProvenanceService(openai, sight, sightengine_enabled=True)
        report = await service.check_image(b"img")
        self.assertTrue(report.usable)
        self.assertTrue(report.detected)
        self.assertEqual(sight.calls, [])
        self.assertIn("C2PA 内容凭证", report.text)

    async def test_not_detected_enabled_sightengine_calls_once(self):
        openai = FakeOpenAI([OpenAIResult(signals=[SignalFinding("synthid", "not_detected")])])
        sight = FakeSightengine([SightengineScore(score=0.2)])
        service = ProvenanceService(openai, sight, sightengine_enabled=True)
        report = await service.check_image(b"img")
        self.assertTrue(report.usable)
        self.assertFalse(report.detected)
        self.assertEqual(len(sight.calls), 1)
        self.assertIsNotNone(report.sightengine)
        self.assertIn("未检出不能证明不是 AI 生成", report.text)
        self.assertIn("偏向非 AI 生成", report.text)

    async def test_sightengine_disabled_or_openai_failure_never_calls_sightengine(self):
        sight = FakeSightengine([SightengineScore(score=0.9)])
        service = ProvenanceService(
            FakeOpenAI([OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")])]),
            sight,
            sightengine_enabled=False,
        )
        report = await service.check_image(b"img")
        self.assertEqual(sight.calls, [])
        self.assertNotIn("Sightengine 参考分", report.text)

        failure = OpenAIResult(notice="OpenAI 访问权限不足", error="HTTP 404")
        sight2 = FakeSightengine([SightengineScore(score=0.9)])
        service2 = ProvenanceService(FakeOpenAI([failure]), sight2, sightengine_enabled=True)
        report2 = await service2.check_image(b"img")
        self.assertFalse(report2.usable)
        self.assertEqual(sight2.calls, [])
        self.assertIn("访问权限不足", report2.text)
        self.assertNotIn("未检测到", report2.text)

    async def test_openai_retry_after_sets_cooldown(self):
        clock = {"now": 1000.0}
        openai = FakeOpenAI([
            OpenAIResult(notice="OpenAI 接口限流，请约 60 秒后再试。", error="HTTP 429", cooldown_seconds=60.0),
            OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")]),
        ])
        service = ProvenanceService(openai, None, sightengine_enabled=False, clock=lambda: clock["now"])
        first = await service.check_image(b"img")
        self.assertIn("限流", first.text)
        second = await service.check_image(b"img")
        self.assertIn("冷却", second.text)
        self.assertEqual(len(openai.calls), 1)
        clock["now"] += 61
        third = await service.check_image(b"img")
        self.assertTrue(third.usable)
        self.assertEqual(len(openai.calls), 2)

    async def test_sightengine_retry_after_sets_cooldown_only_after_openai_not_detected(self):
        clock = {"now": 100.0}
        openai = FakeOpenAI([
            OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")]),
            OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")]),
            OpenAIResult(signals=[SignalFinding("c2pa", "not_detected")]),
        ])
        sight = FakeSightengine([
            SightengineScore(notice="限流", error="HTTP 429", cooldown_seconds=30.0),
            SightengineScore(score=0.9),
        ])
        service = ProvenanceService(openai, sight, sightengine_enabled=True, clock=lambda: clock["now"])
        first = await service.check_image(b"img")
        self.assertIn("限流", first.text)
        second = await service.check_image(b"img")
        self.assertIn("冷却", second.text)
        self.assertEqual(len(sight.calls), 1)
        clock["now"] += 31
        third = await service.check_image(b"img")
        self.assertIn("Sightengine 参考分", third.text)
        self.assertEqual(len(sight.calls), 2)

    async def test_openai_requests_are_serialized(self):
        openai = FakeOpenAI(delay=0.02)
        sight = FakeSightengine()
        service = ProvenanceService(openai, sight, sightengine_enabled=False)
        await asyncio.gather(service.check_image(b"1"), service.check_image(b"2"))
        self.assertEqual(openai.max_active, 1)
        self.assertEqual(len(openai.calls), 2)


if __name__ == "__main__":
    unittest.main()
