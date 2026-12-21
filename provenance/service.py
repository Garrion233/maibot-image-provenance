"""Shared orchestration: OpenAI first, optional Sightengine as a supplement."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .models import OpenAIResult, SightengineScore
from .result_text import compose_result_text

MAX_COOLDOWN_SECONDS = 1800.0


@dataclass(slots=True)
class DetectionReport:
    """A completed check, including the reply text for the user."""

    usable: bool
    detected: bool
    text: str
    openai: Optional[OpenAIResult] = None
    sightengine: Optional[SightengineScore] = None



class ProvenanceService:
    """Serialize provider calls and keep a small in-memory cooldown.

    Sightengine is reached only when OpenAI produced a usable result that
    contains no detected signal.  An OpenAI failure is never downgraded to
    "not detected" and never triggers the reviewer.
    """

    def __init__(
        self,
        openai_client: Any,
        sightengine_client: Any = None,
        *,
        sightengine_enabled: bool = False,
        show_details: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.openai = openai_client
        self.sightengine = sightengine_client
        self.sightengine_enabled = bool(sightengine_enabled)
        self.show_details = bool(show_details)
        self._clock = clock
        self._locks = {
            "openai": asyncio.Lock(),
            "sightengine": asyncio.Lock(),
        }
        self._resume_at = {"openai": 0.0, "sightengine": 0.0}

    def _now(self) -> float:
        return float(self._clock())

    def _cooling_reply(self, provider: str) -> Any:
        remaining = max(1, int(self._resume_at[provider] - self._now()))
        if provider == "openai":
            return OpenAIResult(
                error="cooldown",
                notice=f"OpenAI 仍在冷却，请约 {remaining} 秒后再试。",
            )
        return SightengineScore(
            error="cooldown",
            notice=f"Sightengine 仍在冷却，请约 {remaining} 秒后再试。",
        )

    def _remember_cooldown(self, provider: str, seconds: float) -> None:
        if seconds > 0:
            wait = float(seconds)
            if wait > MAX_COOLDOWN_SECONDS:
                wait = MAX_COOLDOWN_SECONDS
            self._resume_at[provider] = self._now() + wait

    async def _ask_openai(self, data: bytes) -> OpenAIResult:
        async with self._locks["openai"]:
            if self._resume_at["openai"] > self._now():
                return self._cooling_reply("openai")
            answer = await self.openai.check_image(data)
            self._remember_cooldown("openai", answer.cooldown_seconds)
            return answer

    async def _ask_sightengine(self, data: bytes) -> SightengineScore:
        if self.sightengine is None:
            return SightengineScore(
                error="missing_client",
                notice="Sightengine 补充评分尚未配置客户端。",
            )
        async with self._locks["sightengine"]:
            if self._resume_at["sightengine"] > self._now():
                return self._cooling_reply("sightengine")
            answer = await self.sightengine.check_image(data)
            self._remember_cooldown("sightengine", answer.cooldown_seconds)
            return answer

    async def check_image(self, data: bytes) -> DetectionReport:
        """Run the provider sequence and return ready-to-send wording."""

        openai_answer = await self._ask_openai(data)
        if not openai_answer.usable or openai_answer.detected:
            text = compose_result_text(openai_answer, show_details=self.show_details)
            return DetectionReport(
                usable=openai_answer.usable,
                detected=openai_answer.detected if openai_answer.usable else False,
                text=text,
                openai=openai_answer,
            )

        supplement: Optional[SightengineScore] = None
        if self.sightengine_enabled:
            supplement = await self._ask_sightengine(data)

        text = compose_result_text(
            openai_answer,
            supplement,
            show_details=self.show_details,
        )
        return DetectionReport(
            usable=openai_answer.usable,
            detected=openai_answer.detected,
            text=text,
            openai=openai_answer,
            sightengine=supplement,
        )
