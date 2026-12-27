"""Server boundary for model-labelled input noise.

The reading model labels speaker timestamps and mentioned-only channels. This module never recognises noise
itself: it keeps a label only when its quote is located verbatim in the source segment. Verified labels are
shown on the card as ignored; source text and offsets are never changed, and nothing downstream reads them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.assistant.contracts import VerifiedNoiseSpan
from app.services.assistant.temporal_evidence import TemporalContractError, locate_quote

if TYPE_CHECKING:
    from app.services.assistant.contracts import TaskDraft
    from app.services.assistant.llm_contracts import KindDecision


def verify_noise(segment_id: str, text: str, decision: KindDecision) -> list[VerifiedNoiseSpan]:
    """Keep only labels that are located verbatim in the segment."""

    verified: list[VerifiedNoiseSpan] = []
    seen: set[tuple[str, int, int]] = set()
    used_by_text: dict[str, set[int]] = {}
    for label in decision.noise_spans:
        try:
            start, end = locate_quote(
                text,
                label.quote_start,
                label.quote_end,
                label.raw_text,
                None,
                TemporalContractError,
                "noise",
                used=used_by_text.setdefault(label.raw_text, set()),
            )
        except TemporalContractError:
            continue
        if (label.kind, start, end) in seen:
            continue
        seen.add((label.kind, start, end))
        verified.append(
            VerifiedNoiseSpan(segment_id=segment_id, kind=label.kind, start=start, end=end, raw_text=label.raw_text)
        )
    return verified


def record_noise(draft: TaskDraft, user_text: str, decision: KindDecision) -> None:
    """Store the verified labels of this input's segment. Without a matching source segment no label is kept."""

    text = user_text.strip()
    record = next((item for item in reversed(draft.source_records) if item.text == text), None)
    if record is None:
        return
    spans = verify_noise(record.segment_id, text, decision)
    draft.input_noise = [item for item in draft.input_noise if item.segment_id != record.segment_id] + spans


def ignored_noise_summary(draft: TaskDraft) -> str | None:
    """Card copy for every verified label; empty categories are hidden."""

    timestamps = sum(1 for item in draft.input_noise if item.kind == "SPEAKER_TIMESTAMP")
    channels = sum(1 for item in draft.input_noise if item.kind == "CHANNEL_MENTION")
    parts = [
        f"{count} 处{label}"
        for count, label in ((timestamps, "发言时间"), (channels, "渠道提及"))
        if count
    ]
    return f"已忽略 {'、'.join(parts)}" if parts else None
