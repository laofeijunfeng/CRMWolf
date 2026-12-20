"""Display values for the fields a draft edit changed (CRM-296 Q2).

The confirmation card marks changed fields with a strikethrough old value. The previous value is the one
the card showed before the edit, formatted by the same rules the card uses. Nothing here enters the frozen
command, its fingerprint, or the task draft: the marks are derived from the edit action's own audit row,
which already carries what changed. A card that predates this feature simply has no marks.
"""

# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.assistant.activity_channel import kind_label
from app.services.assistant.activity_edit import editable_activity_fields

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.services.assistant.contracts import TaskDraft

# The editable draft field each card fact shows; only these can carry a previous value.
EDIT_FACT_KEYS: dict[str, str] = {
    "communication_time": "communication_time",
    "channel_kind": "activity_kind",
    "participants": "participants",
    "summary": "summary",
    "next_action": "next_action",
    "next_follow_time": "next_follow_time",
}
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _time_display(raw: object) -> str | None:
    """The card's date format for an ISO value; a bare phrase stays as the user said it."""

    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    try:
        from datetime import datetime

        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    label = f"{at.year}年{at.month}月{at.day}日（{_WEEKDAYS[at.weekday()]}）"
    if at.hour or at.minute:
        return f"{label}{at:%H:%M}"
    return label


def _participants_display(raw: object) -> str | None:
    if not isinstance(raw, dict):
        return None
    parts: list[str] = []
    for group, label in (("internal", "我方"), ("customer", "客户")):
        names = raw.get(group)
        if isinstance(names, list) and names:
            parts.append(f"{label}：{'、'.join(str(name) for name in names)}")
    return "；".join(parts) or None


def display_value(field: str, raw: object) -> str | None:
    """One draft field as the card words it; None when there is nothing to show or compare."""

    if field in {"communication_time", "next_follow_time"}:
        return _time_display(raw)
    if field == "channel_kind":
        return kind_label(raw) if isinstance(raw, str) and raw else None
    if field == "participants":
        return _participants_display(raw)
    if field in {"summary", "next_action"}:
        return raw.strip() or None if isinstance(raw, str) else None
    return None


def previous_values(draft: TaskDraft, fields: list[str]) -> dict[str, str]:
    """The values the card was showing for these fields, keyed by card fact key."""

    current = editable_activity_fields(draft)
    marks: dict[str, str] = {}
    for field in fields:
        key = EDIT_FACT_KEYS.get(field)
        if key is None:
            continue
        shown = display_value(field, current.get(field))
        if shown:
            marks[key] = shown
    return marks


def changed_marks(before: TaskDraft, after: TaskDraft) -> dict[str, str]:
    """What the card showed for every field the edit moved; empty when nothing moved."""

    return previous_values(before, edit_fields(before, after))


def marks_for_waiting(db: Session, task: AssistantTask, action_id: str | None) -> dict[str, str] | None:
    """Marks for the card signed with ``action_id``: the edit (or reopen) audit that produced it, if any."""

    if not action_id:
        return None
    from app.models.assistant import AssistantAction

    rows = (
        db.query(AssistantAction)
        .filter(
            AssistantAction.team_id == task.team_id,
            AssistantAction.task_id == task.id,
            AssistantAction.action.in_(("edit_activity_draft", "correct_activity_draft", "reopen_confirmation")),
        )
        .order_by(AssistantAction.id.desc())
        .limit(20)
        .all()
    )
    for row in rows:
        result = row.result_json or {}
        confirmation = result.get("confirmation")
        if not isinstance(confirmation, dict) or confirmation.get("action_id") != action_id:
            continue
        previous = (row.input_json or {}).get("previous")
        if not isinstance(previous, dict):
            return None
        # Bounded like the card fact that shows it; an unbounded value would be rejected by the Web contract.
        return {
            key: str(value)[:10000]
            for key, value in previous.items()
            if key in EDIT_FACT_KEYS.values() and value
        }
    return None


def edit_fields(before: TaskDraft, after: TaskDraft) -> list[str]:
    """The card fields an edit actually moved, in card order.

    Both drafts go through the same projection ``apply_activity_edits`` compares with, so a value the
    edit only re-worded (an accepted phrase where the draft held an ISO date) is not a change.
    """

    was = editable_activity_fields(before)
    now = editable_activity_fields(after)
    return [field for field in EDIT_FACT_KEYS if was.get(field) != now.get(field)]


__all__ = [
    "EDIT_FACT_KEYS",
    "changed_marks",
    "display_value",
    "edit_fields",
    "marks_for_waiting",
    "previous_values",
]
