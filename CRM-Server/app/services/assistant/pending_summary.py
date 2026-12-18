"""What still waits for the owner across all of their conversations (CRM-294).

One classification feeds the sidebar badge, the top-bar counter, the summary above the composer and the
history list, so those places can never disagree. Nothing here writes or decides anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sqlalchemy import or_

from app.models.assistant import AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversation
from app.schemas.assistant_conversation import ConversationPendingCounts, PendingSummary, PendingSummaryItem
from app.services.assistant.task_operations import activity_commit_is_unknown
from app.services.assistant.task_state import InvalidTaskTransitionError, load_draft

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

    from app.schemas.assistant import AssistantTaskView

PendingKind = Literal["confirm", "supplement", "reconcile"]

# 待确认: a draft waits for a decision (confirm, choose, dispose). 待补充: a form waits for content the rep supplies.
CONFIRM_WAITING_TYPES: frozenset[str] = frozenset(
    {"CONFIRMATION", "CONFIRMATION_EDIT", "PROPOSAL_FORM", "FOLLOW_UP_DISPOSITION", "PROFILE_PROPOSALS"}
)
SUPPLEMENT_WAITING_TYPES: frozenset[str] = frozenset(
    {"FIELD", "OBJECT_SELECTION", "ACTIVITY_KIND", "ENTITY_FORM", "ENTITY_DEFERRED"}
)
_ORDER: dict[str, int] = {"reconcile": 0, "confirm": 1, "supplement": 2}
_MAX_ROWS = 500


@dataclass(frozen=True)
class PendingTask:
    kind: PendingKind
    label: str
    conversation_id: int
    conversation_public_id: str
    task_public_id: str


def pending_kind(db: Session, task: AssistantTask) -> PendingKind | None:
    """Why this active task still needs its owner; None while it is merely processing."""
    from app.services.assistant.proposals import has_unresolved_proposal_claim

    if task.status != AssistantTaskStatus.ACTIVE:
        return None
    if activity_commit_is_unknown(task) or has_unresolved_proposal_claim(db, task):
        return "reconcile"
    waiting_type = task.waiting_type or ""
    if waiting_type in CONFIRM_WAITING_TYPES:
        return "confirm"
    if waiting_type in SUPPLEMENT_WAITING_TYPES:
        return "supplement"
    return None


def task_noun(task: AssistantTask | AssistantTaskView) -> str:
    """The word the owner knows this task by: 跟进, 会议纪要, or the draft's own label."""
    from app.services.assistant.capability_registry import entity_capability
    from app.services.assistant.history import KIND_LABELS

    if task.task_kind == "customer_activity":
        return "会议纪要" if task.activity_kind in KIND_LABELS and "MEETING" in (task.activity_kind or "") else "跟进"
    return entity_capability(task.task_kind).draft_label


def _customer_name(task: AssistantTask) -> str:
    try:
        draft = load_draft(task)
    except InvalidTaskTransitionError:
        return ""
    if task.task_kind == "customer_activity":
        value = draft.customer.value
        return value.strip() if isinstance(value, str) else ""
    entity = draft.entity
    return (entity.customer_name or "").strip() if entity is not None else ""


def task_label(task: AssistantTask) -> str:
    customer = _customer_name(task)[:40]
    return f"{task_noun(task)} · {customer}" if customer else task_noun(task)


def collect(db: Session, *, team_id: int, user_id: int) -> list[PendingTask]:
    """Every active task of the owner that still needs them, most urgent kind first, newest first."""
    rows = (
        db.query(AssistantTask, AssistantConversation.public_id)
        .join(AssistantConversation, AssistantConversation.id == AssistantTask.conversation_id)
        .filter(
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTask.status == AssistantTaskStatus.ACTIVE,
            or_(
                AssistantTask.waiting_type.isnot(None),
                AssistantTask.last_error_code == "UNKNOWN_COMMIT_RESULT",
            ),
            AssistantConversation.deleted_time.is_(None),
        )
        .order_by(AssistantTask.last_modified_time.desc(), AssistantTask.id.desc())
        .limit(_MAX_ROWS)
        .all()
    )
    items: list[PendingTask] = []
    for task, conversation_public_id in rows:
        kind = pending_kind(db, task)
        if kind is None or task.conversation_id is None:
            continue
        items.append(
            PendingTask(
                kind=kind,
                label=task_label(task),
                conversation_id=task.conversation_id,
                conversation_public_id=conversation_public_id,
                task_public_id=task.public_id,
            )
        )
    # Sorted by kind only: the recency order inside each kind is preserved.
    return sorted(items, key=lambda item: _ORDER[item.kind])


def counts_by_conversation(items: Sequence[PendingTask]) -> dict[int, ConversationPendingCounts]:
    counts: dict[int, dict[str, int]] = {}
    for item in items:
        bucket = counts.setdefault(item.conversation_id, {"confirm": 0, "supplement": 0, "reconcile": 0})
        bucket[item.kind] += 1
    return {conversation_id: ConversationPendingCounts(**bucket) for conversation_id, bucket in counts.items()}


def summarize(items: Sequence[PendingTask]) -> PendingSummary:
    return PendingSummary(
        total=len(items),
        confirm=sum(1 for item in items if item.kind == "confirm"),
        supplement=sum(1 for item in items if item.kind == "supplement"),
        reconcile=sum(1 for item in items if item.kind == "reconcile"),
        items=[
            PendingSummaryItem(
                kind=item.kind,
                label=item.label,
                conversation_public_id=item.conversation_public_id,
                task_public_id=item.task_public_id,
            )
            for item in items
        ],
    )


def build(db: Session, *, team_id: int, user_id: int) -> PendingSummary:
    return summarize(collect(db, team_id=team_id, user_id=user_id))
