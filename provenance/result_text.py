"""User-facing wording for provenance findings.

The wording is intentionally maintained as one small, independent layer so
API handling and reply composition can be tested without any host runtime.
"""

from __future__ import annotations

from typing import Optional

from .models import OpenAIResult, SightengineScore

_GRADE_BOUNDS: tuple[tuple[float, str], ...] = (
    (0.8, "偏向 AI 生成"),
    (0.4, "不能确定"),
    (float("-inf"), "偏向非 AI 生成"),
)


NO_SIGNAL_TEXT = (
    "本次没有检出 OpenAI 支持的来源信号（C2PA 内容凭证 / SynthID 水印）。"
    "未检出不能证明不是 AI 生成：图片可能由其他模型生成，也可能经过压缩、截图、"
    "转码、元数据移除，或原本就没有这些信号。"
)
SIGHTENGINE_NOTE = (
    "这是 Sightengine genai 的视觉模型评分，仅供参考；"
    "不是来源证明，也不能替代 OpenAI 来源信号。"
)


def score_band(score: float) -> str:
    """Map a 0-1 model score onto one of three fixed wording bands."""

    for lower, label in _GRADE_BOUNDS:
        if score >= lower:
            return label
    return _GRADE_BOUNDS[-1][1]


def score_number(score: float) -> str:
    """Render a score with two decimals, clamped to the valid range."""

    if score < 0:
        return "0.00"
    if score > 1:
        return "1.00"
    return f"{score:.2f}"


def _signal_name(kind: str) -> str:
    if kind == "c2pa":
        return "C2PA 内容凭证"
    if kind == "synthid":
        return "SynthID 水印"
    return kind


def _outcome_name(outcome: str) -> str:
    if outcome == "detected":
        return "已找到"
    if outcome == "not_detected":
        return "未找到"
    return outcome


def format_evidence_details(result: OpenAIResult) -> str:
    """Render one block for every signal entry in the API result."""

    rendered: list[str] = []
    for finding in result.signals:
        rows = [
            f"信号：{_signal_name(finding.kind)}",
            f"结论：{_outcome_name(finding.outcome)}",
        ]
        optional_rows = [
            ("发布方", finding.issuer),
            ("内容凭证状态", finding.validation_state),
            ("标注模型", finding.model),
            ("时间标记", finding.generated_at),
        ]
        for caption, value in optional_rows:
            if value:
                rows.append(f"{caption}：{value}")
        rendered.append(" · ".join(rows))
    return "\n".join(rendered)


def format_openai_verdict(result: OpenAIResult, show_details: bool = False) -> str:
    """Compose the OpenAI-derived part of a reply."""

    notice_text = result.notice
    if notice_text:
        return notice_text
    if not result.usable:
        return "OpenAI 检查未能完成：" + (result.error or "没有获得可用结果。")

    if result.detected:
        hit_names: list[str] = []
        hit_models: list[str] = []
        for finding in result.signals:
            if finding.outcome != "detected":
                continue
            name = _signal_name(finding.kind)
            if name not in hit_names:
                hit_names.append(name)
            if finding.model and finding.model not in hit_models:
                hit_models.append(finding.model)
        reply = "OpenAI 支持的来源信号已被检出：" + "、".join(hit_names) + "。"
        if hit_models:
            reply += "（模型标注：" + "、".join(hit_models) + "）"
    else:
        reply = NO_SIGNAL_TEXT

    if show_details:
        detail_text = format_evidence_details(result)
        if detail_text:
            reply += "\n\n逐条明细：\n" + detail_text
    return reply


def format_sightengine_score(result: Optional[SightengineScore]) -> str:
    """Compose the optional Sightengine score paragraph."""

    if result is None:
        return ""
    notice_text = result.notice
    if notice_text:
        return notice_text
    if not result.usable or result.score is None:
        return "Sightengine 评分不可用：" + (result.error or "没有有效分数。")
    return (
        f"Sightengine 参考分：{score_number(result.score)}"
        f"（{score_band(result.score)}）\n{SIGHTENGINE_NOTE}"
    )


def compose_result_text(
    openai_result: OpenAIResult,
    sightengine_score: Optional[SightengineScore] = None,
    *,
    show_details: bool = False,
) -> str:
    """Assemble the reply from the OpenAI outcome and optional supplement."""

    chunks = [format_openai_verdict(openai_result, show_details=show_details)]
    if sightengine_score is not None:
        extra = format_sightengine_score(sightengine_score)
        if extra:
            chunks.append(extra)
    return "\n\n".join(chunks)
