"""What a record still lacks before it can be confirmed.

The gaps are read off typed data only: the stored time evidence, the score the gate returned and the next-step
slot. Nothing here calls a model or reads a sentence. The tuple is in the default order the environment falls
back to when the model is not asked or its answer is not usable.
"""
# ruff: noqa: RUF001

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.services.assistant.contracts import TaskWaiting

if TYPE_CHECKING:
    from app.services.assistant.contracts import TaskDraft
    from app.services.assistant.quality_gate import QualityGateOutcome

GapField = Literal["next_follow_time", "content", "next_action"]
GapKind = Literal["FACT", "QUALITY"]

TIME_GAP_MESSAGE = "仍需确认当前动作的时间信息。"
NEXT_ACTION_QUESTION = "下一步是谁在什么时间做什么？如暂无下一步，请明确说明。"
CONTENT_GAP_QUESTION = "请补充这次沟通的关键信息。"


@dataclass(frozen=True)
class Gap:
    """One thing the record still owes before a confirmation card may be signed."""

    field: GapField
    kind: GapKind
    reason: str
    question: str
    # The phrase in the source a fact gap is about (「过阵子」); a question about it must keep this phrase.
    anchor: str | None = None


def time_gap(draft: TaskDraft) -> Gap | None:
    """The one time question that blocks, exactly as the temporal evidence states it."""

    from app.services.assistant.temporal_evidence import temporal_waiting, waiting_anchor

    spec = temporal_waiting(draft)
    if spec is None:
        return None
    return Gap(
        "next_follow_time",
        "FACT",
        str(spec["reason"]),
        str(spec["prompt"]),
        waiting_anchor(draft, spec.get("mention_id")),
    )


def quality_gap(outcome: QualityGateOutcome) -> Gap | None:
    """Below the bar the record owes content; the score call already raised the question."""

    if outcome.passed:
        return None
    return Gap("content", "QUALITY", outcome.reason, outcome.question or CONTENT_GAP_QUESTION)


def next_action_gap(draft: TaskDraft) -> Gap | None:
    """A next step is owed unless written down, ruled out by the owner, or the record holds only a promise."""

    from app.services.assistant.temporal_evidence import commitment_only

    settled = draft.next_action.status == "EXPLICITLY_NONE" or (draft.next_action.value or "").strip()
    if settled or commitment_only(draft):
        return None
    return Gap("next_action", "FACT", "记录里没有下一步行动", NEXT_ACTION_QUESTION)


def draft_gaps(draft: TaskDraft, outcome: QualityGateOutcome) -> tuple[Gap, ...]:
    """Every gap the record still has, in the default order: time, content, next step."""

    return tuple(gap for gap in (time_gap(draft), quality_gap(outcome), next_action_gap(draft)) if gap is not None)


def gap_waiting(gap: Gap, question_id: str) -> TaskWaiting:
    """The field question that raises one gap, worded as the gap states it."""

    return TaskWaiting(
        type="FIELD",
        field=gap.field,
        question_id=question_id,
        prompt=gap.question,
        gate_stage="quality" if gap.kind == "QUALITY" else "next_action",
    )
