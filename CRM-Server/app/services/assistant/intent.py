"""Server-side verdict for an explicitly named task kind, shared by `/` actions and ``POST /tasks``.

The loop nominates and the server decides; nothing here reads a sentence. A verdict names the one task
kind the server may open, and an image intake that did not say record-or-profile waits on that one question.
"""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.services.assistant.contracts import TaskKind

NOT_WRITTEN_SUFFIX = "这次没有写入。"


def not_written(message: str) -> str:
    """Every write-side reply that wrote nothing ends with the same suffix; callers never hand-write it."""

    body = message.strip()
    if body.endswith(NOT_WRITTEN_SUFFIX):
        return body
    if body.endswith(("？", "?")):
        return f"{body}{NOT_WRITTEN_SUFFIX}"
    return f"{body.rstrip('。；;，, ')}；{NOT_WRITTEN_SUFFIX}"


@dataclass(frozen=True)
class IntentVerdict:
    route: Literal["activity", "entity", "intent_question"]
    task_kind: TaskKind = "customer_activity"


def verdict_for_explicit_action(action: TaskKind) -> IntentVerdict:
    """Authoritative server verdict when the user explicitly selects a `/` action."""

    if action == "customer_activity":
        return IntentVerdict(route="activity", task_kind="customer_activity")
    return IntentVerdict(route="entity", task_kind=action)


INTENT_FIELD = "intent"


def open_verdict_task(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    key: str,
    goal: str,
    verdict: IntentVerdict,
    conversation_id: int | None = None,
) -> AssistantTask:
    """Accept the task a verdict names; an unsure create waits on one entity-vs-activity question."""

    from app.services.assistant.capability_registry import entity_capability
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.task_state import TaskUpdate, apply_task_update
    from app.services.assistant.turns import accept_create

    task = accept_create(
        db, team_id=team_id, user_id=user_id, key=key, goal=goal, task_kind=verdict.task_kind,
        conversation_id=conversation_id,
    )
    if verdict.route != "intent_question" or task.version != 0:
        return task
    if verdict.task_kind == "customer_activity":
        prompt = "这张图需要记成一条客户跟进，还是这次先不记录？"
        candidates = [{"id": "activity", "label": "记一条跟进"}, {"id": "cancel", "label": "这次不记录"}]
    else:
        label = entity_capability(verdict.task_kind).task_label
        prompt = f"这句要存为{label}，还是记一条跟进？"
        candidates = [{"id": "entity", "label": f"存为{label}"}, {"id": "activity", "label": "记一条跟进"}]
    task = apply_task_update(
        db,
        task,
        TaskUpdate(
            waiting=TaskWaiting(
                type="OBJECT_SELECTION",
                field=INTENT_FIELD,
                question_id=f"q_{task.public_id}_intent",
                prompt=prompt,
                candidates=candidates,
            ),
            action_actor="SYSTEM",
            action_name="ask_entity_intent",
            action_input={"task_kind": verdict.task_kind},
        ),
    ).task
    db.commit()
    return task
