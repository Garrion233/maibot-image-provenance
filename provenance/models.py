"""Pure value objects used by the provenance checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(slots=True)
class SignalFinding:
    """One entry from the API's `results` list."""

    kind: str
    outcome: str
    validation_state: Optional[str] = None
    issuer: Optional[str] = None
    model: Optional[str] = None
    generated_at: Optional[str] = None


@dataclass(slots=True)
class OpenAIResult:
    """Outcome of one OpenAI content provenance request.

    `notice` is a user-facing sentence, while `error` is a short machine
    diagnosis.  A result is usable only when neither is present.
    """

    signals: list[SignalFinding] = field(default_factory=list)
    error: Optional[str] = None
    notice: Optional[str] = None
    cooldown_seconds: float = 0.0

    @property
    def usable(self) -> bool:
        return not self.error and not self.notice

    @property
    def detected(self) -> bool:
        return any(finding.outcome == "detected" for finding in self.signals)


@dataclass(slots=True)
class SightengineScore:
    """Optional genai likelihood score returned by Sightengine."""

    score: Optional[float] = None
    error: Optional[str] = None
    notice: Optional[str] = None
    cooldown_seconds: float = 0.0

    @property
    def usable(self) -> bool:
        return self.score is not None and not self.error and not self.notice
