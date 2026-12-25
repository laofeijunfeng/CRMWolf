"""Owned persistence and CAS for assistant conversations (no CRM business writes)."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, and_, func, or_, update
from sqlalchemy.exc import IntegrityError

from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_turn import AssistantTurn, AssistantTurnEvent
from app.services.assistant.failure_contract import ATTEMPT_DEADLINE_SECONDS, ROOT_RETRYABLE_FAILURE_CODES
from app.services.assistant.turns import fingerprint
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


_ROOT_CLEANUP_SECONDS = 5


def _root_attempt(command: dict[str, object], now: datetime) -> tuple[dict[str, object], datetime]:
    deadline = now + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
    return (
        {**command, "root_deadline": deadline.isoformat(), "root_stages": []},
        deadline + timedelta(seconds=_ROOT_CLEANUP_SECONDS),
    )


_LOOP_TRACE_HISTORY_LIMIT = 3


def archive_loop_trace(command: dict[str, object]) -> dict[str, object]:
    """A same-entry retry starts a new trace; the finished one moves into the history, oldest first."""

    trace = command.get("loop_trace")
    if not isinstance(trace, list) or not trace:
        return command
    stored = command.get("loop_trace_history")
    history = [item for item in stored if isinstance(item, dict)] if isinstance(stored, list) else []
    outcome = command.get("loop_outcome")
    history.append({"outcome": outcome if isinstance(outcome, dict) else None, "steps": trace})
    return {
        **{key: value for key, value in command.items() if key not in {"loop_trace", "loop_outcome"}},
        "loop_trace_history": history[-_LOOP_TRACE_HISTORY_LIMIT:],
    }


class ConversationConflict(ValueError):
    """A request key, focus, or owned conversation lease has changed."""

    status_code: int = 409


class ConversationNotFound(ConversationConflict):
    """The named conversation does not exist for this owner (never theirs, deleted, or unknown)."""

    status_code = 404


def latest_conversation(db: Session, *, team_id: int, user_id: int) -> AssistantConversation | None:
    """The owner's most recently active live conversation, if any."""

    return (
        db.query(AssistantConversation)
        .filter_by(team_id=team_id, user_id=user_id, deleted_time=None)
        .order_by(_activity().desc(), AssistantConversation.id.desc())
        .first()
    )


def owned_conversation(
    db: Session, *, team_id: int, user_id: int, public_id: str
) -> AssistantConversation | None:
    """One live conversation of this owner; another owner's or a deleted id resolves to nothing."""

    return (
        db.query(AssistantConversation)
        .filter_by(team_id=team_id, user_id=user_id, public_id=public_id, deleted_time=None)
        .one_or_none()
    )


def create_conversation(db: Session, *, team_id: int, user_id: int) -> AssistantConversation:
    conversation = AssistantConversation(team_id=team_id, user_id=user_id, last_active_time=business_now())
    db.add(conversation)
    db.flush()
    # Tasks that never got a conversation (rows older than CRM-294) follow their owner into the first one.
    db.execute(
        update(AssistantTask)
        .where(
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTask.conversation_id.is_(None),
        )
        .values(conversation_id=conversation.id)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(conversation)
    return conversation


def open_conversation(db: Session, *, team_id: int, user_id: int) -> tuple[AssistantConversation, bool]:
    """Open the owner's latest conversation, creating the first one when there is none."""

    previous = latest_conversation(db, team_id=team_id, user_id=user_id)
    if previous is not None:
        return previous, False
    return create_conversation(db, team_id=team_id, user_id=user_id), True


def owned_task(db: Session, conversation: AssistantConversation, public_id: str | None) -> AssistantTask | None:
    if public_id is None:
        return None
    return (
        db.query(AssistantTask)
        .filter_by(public_id=public_id, team_id=conversation.team_id, user_id=conversation.user_id)
        .filter(AssistantTask.conversation_id == conversation.id)
        .one_or_none()
    )


def task_conversation(db: Session, task: AssistantTask) -> AssistantConversation | None:
    """The live conversation a task's history belongs to: its own, else the owner's latest (rows predating CRM-294)."""

    if task.conversation_id is not None:
        own = db.get(AssistantConversation, task.conversation_id)
        return own if own is not None and own.deleted_time is None else None
    return latest_conversation(db, team_id=task.team_id, user_id=task.user_id)


def deferred_entity_tasks(db: Session, conversation: AssistantConversation) -> list[AssistantTask]:
    """The owner's parked direct-create drafts (「待补充」), newest first."""

    return (
        db.query(AssistantTask)
        .filter(
            AssistantTask.team_id == conversation.team_id,
            AssistantTask.user_id == conversation.user_id,
            AssistantTask.conversation_id == conversation.id,
            AssistantTask.task_kind != "customer_activity",
            AssistantTask.waiting_type == "ENTITY_DEFERRED",
        )
        .order_by(AssistantTask.last_modified_time.desc(), AssistantTask.id.desc())
        .limit(50)
        .all()
    )


def focus_task(db: Session, conversation: AssistantConversation, task: AssistantTask, *, expected_version: int) -> None:
    """Point an idle conversation at one owned task; a concurrent tab or turn loses the CAS."""

    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.version == expected_version,
            AssistantConversation.busy_entry_id.is_(None),
            AssistantConversation.pending_choice_id.is_(None),
        )
        .values(version=AssistantConversation.version + 1, focused_task_public_id=task.public_id)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    db.commit()
    db.refresh(conversation)


def candidates(db: Session, conversation: AssistantConversation) -> list[AssistantTask]:
    items = (
        db.query(AssistantTask)
        .filter(
            AssistantTask.team_id == conversation.team_id,
            AssistantTask.user_id == conversation.user_id,
            AssistantTask.conversation_id == conversation.id,
            or_(AssistantTask.status == "ACTIVE", AssistantTask.public_id == conversation.focused_task_public_id),
        )
        .order_by(AssistantTask.id.desc())
        .limit(20)
        .all()
    )
    focus = owned_task(db, conversation, conversation.focused_task_public_id)
    if focus is not None and all(item.id != focus.id for item in items):
        items = [focus, *items[:19]]
    return items


def referenced_candidates(
    db: Session, conversation: AssistantConversation, *, customer_reference: str
) -> list[AssistantTask]:
    """Retrieve labels from the structured Root reference, never infer intent here."""
    reference = customer_reference.strip()
    if not reference:
        return []
    items = (
        db.query(AssistantTask)
        .filter(
            AssistantTask.team_id == conversation.team_id,
            AssistantTask.user_id == conversation.user_id,
            AssistantTask.conversation_id == conversation.id,
            AssistantTask.status == "ACTIVE",
            AssistantTask.draft_json["customer"]["value"].as_string().contains(reference, autoescape=True),
        )
        .order_by(AssistantTask.id.desc())
        .limit(21)
        .all()
    )
    # Do not bind against an arbitrary truncated subset of indistinguishable drafts.
    return items if len(items) <= 20 else []


def owned_entry(db: Session, conversation: AssistantConversation, public_id: str) -> AssistantConversationEntry | None:
    return (
        db.query(AssistantConversationEntry)
        .filter_by(
            conversation_id=conversation.id,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            public_id=public_id,
        )
        .one_or_none()
    )


def request_entry(db: Session, conversation: AssistantConversation, key: str) -> AssistantConversationEntry | None:
    return (
        db.query(AssistantConversationEntry)
        .filter_by(
            conversation_id=conversation.id,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            client_request_id=key,
        )
        .one_or_none()
    )


def task_by_create_key(
    db: Session, conversation: AssistantConversation, key: str
) -> AssistantTask | None:
    """The task a write nomination already opened under this create key, if any (lease-recovered retry)."""

    from app.models.assistant_turn import AssistantRequest

    request = (
        db.query(AssistantRequest)
        .filter_by(
            team_id=conversation.team_id, user_id=conversation.user_id, client_request_id=key,
        )
        .one_or_none()
    )
    if request is None:
        return None
    return (
        db.query(AssistantTask)
        .filter_by(
            id=request.task_id, team_id=conversation.team_id, user_id=conversation.user_id,
        )
        .one_or_none()
    )


def page(
    db: Session, conversation: AssistantConversation, *, before: int | None = None, limit: int = 30
) -> tuple[list[AssistantConversationEntry], int | None]:
    query = db.query(AssistantConversationEntry).filter_by(
        conversation_id=conversation.id, team_id=conversation.team_id, user_id=conversation.user_id
    )
    if before is not None:
        query = query.filter(AssistantConversationEntry.id < before)
    rows = query.order_by(AssistantConversationEntry.id.desc()).limit(limit + 1).all()
    return list(reversed(rows[:limit])), rows[limit - 1].id if len(rows) > limit else None


def latest_replied_entry(
    db: Session, conversation: AssistantConversation
) -> AssistantConversationEntry | None:
    """The newest entry with an assistant reply; a BI clarify card is only answerable while it is this one."""

    return (
        db.query(AssistantConversationEntry)
        .filter(
            AssistantConversationEntry.conversation_id == conversation.id,
            AssistantConversationEntry.team_id == conversation.team_id,
            AssistantConversationEntry.user_id == conversation.user_id,
            AssistantConversationEntry.state == "READY",
            AssistantConversationEntry.reply_text.isnot(None),
        )
        .order_by(AssistantConversationEntry.id.desc())
        .first()
    )


def claim(
    db: Session,
    conversation: AssistantConversation,
    *,
    key: str,
    payload: dict[str, object],
    text: str,
    expected_version: int,
    choice_id: str | None = None,
    supersede_wait_choice: bool = False,
) -> tuple[AssistantConversationEntry, bool, int]:
    digest = fingerprint(payload)
    previous = request_entry(db, conversation, key)
    if previous is not None:
        # A send stored before CRM-294 has no `records` key: its digest covered the legacy payload only.
        legacy_payload = "records" not in previous.command_json and "records" in payload
        matched = digest == previous.input_fingerprint or (
            legacy_payload
            and fingerprint({key_: value for key_, value in payload.items() if key_ != "records"})
            == previous.input_fingerprint
        )
        if not matched:
            raise ConversationConflict("这次发送的内容与原请求不一致，请刷新后重试。")
        if previous.state not in {"ROUTING", "ROUTED"}:
            return previous, False, conversation.version
        now = business_now()
        if conversation.busy_entry_id != previous.public_id or (
            conversation.lease_expires_at is not None and conversation.lease_expires_at > now
        ):
            raise ConversationConflict("这句话仍在处理中，请同步会话状态。")
        lease_expiry = now + timedelta(seconds=120)
        deadline = (previous.command_json or {}).get("root_deadline")
        if isinstance(deadline, str):
            lease_expiry = max(
                lease_expiry,
                datetime.fromisoformat(deadline) + timedelta(seconds=_ROOT_CLEANUP_SECONDS),
            )
        changed = db.execute(
            update(AssistantConversation)
            .where(
                AssistantConversation.id == conversation.id,
                AssistantConversation.team_id == conversation.team_id,
                AssistantConversation.user_id == conversation.user_id,
                AssistantConversation.busy_entry_id == previous.public_id,
                AssistantConversation.deleted_time.is_(None),
                AssistantConversation.lease_expires_at <= now,
            )
            .values(version=AssistantConversation.version + 1, lease_expires_at=lease_expiry)
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise ConversationConflict("会话状态已变化，请刷新后重试。")
        db.commit()
        db.refresh(conversation)
        return previous, True, conversation.version
    clear_wait_choice = False
    if conversation.pending_choice_id != choice_id:
        pending = (
            owned_entry(db, conversation, conversation.pending_choice_id)
            if conversation.pending_choice_id is not None
            else None
        )
        # A boundary card (either kind) is a one-time question: the next sentence supersedes it
        # and is judged afresh; the card stays in history as read-only (ADR 0011 §1).
        if supersede_wait_choice and choice_id is None and pending is not None:
            clear_wait_choice = True
        else:
            raise ConversationConflict("请先回答当前这句的两个选择。")
    identifier = generate_public_id("acm")
    now = business_now()
    lease_expiry = now + timedelta(seconds=120)
    command = payload
    if payload.get("operation") == "text":
        command, lease_expiry = _root_attempt(payload, now)
    values: dict[str, object] = {
        "version": AssistantConversation.version + 1,
        "busy_entry_id": identifier,
        "lease_expires_at": lease_expiry,
        "last_active_time": now,
    }
    if clear_wait_choice:
        values["pending_choice_id"] = None
    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.version == expected_version,
            AssistantConversation.busy_entry_id.is_(None),
            AssistantConversation.deleted_time.is_(None),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话已在其他窗口更新，请刷新后再发送。")
    entry = AssistantConversationEntry(
        public_id=identifier,
        conversation_id=conversation.id,
        team_id=conversation.team_id,
        user_id=conversation.user_id,
        client_request_id=key,
        input_fingerprint=digest,
        user_text=text,
        command_json=command,
    )
    db.add(entry)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConversationConflict("会话已在其他窗口更新，请刷新后再发送。") from exc
    db.refresh(conversation)
    db.refresh(entry)
    derive_title(db, conversation, text)
    return entry, True, conversation.version


def save(
    db: Session,
    conversation: AssistantConversation,
    entry: AssistantConversationEntry,
    *,
    lease_version: int,
    finish: bool = False,
    pending_choice: str | None = None,
    focus: str | None = None,
) -> None:
    now = business_now()
    values: dict[str, object] = {}
    if finish:
        values.update(busy_entry_id=None, lease_expires_at=None, pending_choice_id=pending_choice)
    if focus is not None:
        values["focused_task_public_id"] = focus
    if not values:
        values["lease_expires_at"] = (
            AssistantConversation.lease_expires_at
            if entry.command_json.get("operation") == "text"
            else now + timedelta(seconds=120)
        )
    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.busy_entry_id == entry.public_id,
            AssistantConversation.version == lease_version,
            AssistantConversation.deleted_time.is_(None),
            AssistantConversation.lease_expires_at > now,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话处理权已变化，请同步最新状态。")
    db.commit()
    if conversation in db:
        db.refresh(conversation)


def claim_root_retry(
    db: Session,
    conversation: AssistantConversation,
    entry: AssistantConversationEntry,
    *,
    expected_version: int,
) -> int:
    """Reopen one owned Root failure without creating another entry."""
    now = business_now()
    command = entry.command_json if isinstance(entry.command_json, dict) else {}
    eligible = (
        entry.conversation_id == conversation.id
        and entry.team_id == conversation.team_id
        and entry.user_id == conversation.user_id
        and entry.state == "READY"
        and bool(entry.error_retryable)
        and entry.error_code in {code.value for code in ROOT_RETRYABLE_FAILURE_CODES}
        and command.get("operation") == "text"
        and entry.task_public_id is None
        and entry.turn_public_id is None
        and entry.task_snapshot_json is None
        and conversation.pending_choice_id is None
        and conversation.busy_entry_id is None
        and (conversation.lease_expires_at is None or conversation.lease_expires_at <= now)
    )
    if not eligible:
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    command = archive_loop_trace(command)
    command, lease_expiry = _root_attempt(command, now)
    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.version == expected_version,
            AssistantConversation.busy_entry_id.is_(None),
            AssistantConversation.pending_choice_id.is_(None),
            or_(
                AssistantConversation.lease_expires_at.is_(None),
                AssistantConversation.lease_expires_at <= now,
            ),
        )
        .values(
            version=AssistantConversation.version + 1,
            busy_entry_id=entry.public_id,
            lease_expires_at=lease_expiry,
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    reopened = db.execute(
        update(AssistantConversationEntry)
        .where(
            AssistantConversationEntry.id == entry.id,
            AssistantConversationEntry.team_id == conversation.team_id,
            AssistantConversationEntry.user_id == conversation.user_id,
            AssistantConversationEntry.state == "READY",
            AssistantConversationEntry.error_retryable.is_(True),
            AssistantConversationEntry.error_code.in_([code.value for code in ROOT_RETRYABLE_FAILURE_CODES]),
            AssistantConversationEntry.task_public_id.is_(None),
            AssistantConversationEntry.turn_public_id.is_(None),
            AssistantConversationEntry.task_snapshot_json.is_(None),
        )
        .values(state="ROUTING", reply_text=None, error_code=None, error_retryable=None, command_json=command)
        .execution_options(synchronize_session=False)
    )
    if reopened.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    db.commit()
    db.refresh(conversation)
    db.refresh(entry)
    return conversation.version


def claim_clarification_retry(
    db: Session,
    conversation: AssistantConversation,
    entry: AssistantConversationEntry,
    *,
    expected_version: int,
) -> int:
    """Re-run one owned, retryable BI clarification result: same entry, no model call, no new card."""

    now = business_now()
    command = entry.command_json if isinstance(entry.command_json, dict) else {}
    eligible = (
        entry.conversation_id == conversation.id
        and entry.team_id == conversation.team_id
        and entry.user_id == conversation.user_id
        and entry.state == "READY"
        and command.get("operation") == "bi_clarification"
        and command.get("clarification_retryable") is True
        and conversation.pending_choice_id is None
        and conversation.busy_entry_id is None
        and (conversation.lease_expires_at is None or conversation.lease_expires_at <= now)
    )
    if not eligible:
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.version == expected_version,
            AssistantConversation.busy_entry_id.is_(None),
            AssistantConversation.pending_choice_id.is_(None),
            or_(
                AssistantConversation.lease_expires_at.is_(None),
                AssistantConversation.lease_expires_at <= now,
            ),
        )
        .values(
            version=AssistantConversation.version + 1,
            busy_entry_id=entry.public_id,
            lease_expires_at=now + timedelta(seconds=120),
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话状态已变化，请刷新后重试。")
    db.commit()
    db.refresh(conversation)
    return conversation.version


def owned_turn(
    db: Session, conversation: AssistantConversation, task: AssistantTask, public_id: str
) -> AssistantTurn | None:
    return (
        db.query(AssistantTurn)
        .filter_by(public_id=public_id, task_id=task.id, team_id=conversation.team_id, user_id=conversation.user_id)
        .one_or_none()
    )


def turn_events(db: Session, turn: AssistantTurn) -> list[AssistantTurnEvent]:
    return db.query(AssistantTurnEvent).filter_by(turn_id=turn.id).order_by(AssistantTurnEvent.seq).all()


def legacy_actions(db: Session, conversation: AssistantConversation, task: AssistantTask) -> list[AssistantAction]:
    return (
        db.query(AssistantAction)
        .filter_by(task_id=task.id, team_id=conversation.team_id)
        .order_by(AssistantAction.id)
        .all()
    )


def bootstrap_active(db: Session, conversation: AssistantConversation) -> None:
    """Keep the former resumable task without scanning all old completed history."""
    task = (
        db.query(AssistantTask)
        .filter_by(
            team_id=conversation.team_id, user_id=conversation.user_id, status="ACTIVE",
            conversation_id=conversation.id,
        )
        .order_by(AssistantTask.id.desc())
        .first()
    )
    if task is None:
        return
    from app.services.assistant.presentation import task_view

    view = task_view(task, db)
    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.version == 0,
            AssistantConversation.busy_entry_id.is_(None),
            AssistantConversation.pending_choice_id.is_(None),
            AssistantConversation.focused_task_public_id.is_(None),
        )
        .values(focused_task_public_id=task.public_id)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        db.refresh(conversation)
        return
    entry = AssistantConversationEntry(
        conversation_id=conversation.id,
        team_id=conversation.team_id,
        user_id=conversation.user_id,
        client_request_id=f"legacy-{task.public_id}",
        input_fingerprint=fingerprint({"legacy": task.public_id}),
        user_text=task.goal,
        command_json={"operation": "legacy"},
        state="READY",
        task_public_id=task.public_id,
        reply_text=view.waiting.prompt if view.waiting else None,
        task_snapshot_json=view.model_dump(mode="json"),
    )
    db.add(entry)
    db.commit()
    db.refresh(conversation)


def _activity() -> ColumnElement[datetime]:
    """Activity moment used for ordering; conversations created before CRM-294 fall back to creation time."""

    return func.coalesce(AssistantConversation.last_active_time, AssistantConversation.created_time)


def _escape_like(needle: str) -> str:
    return needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _encode_cursor(conversation: AssistantConversation) -> str:
    activity = conversation.last_active_time or conversation.created_time
    return f"{activity.isoformat()}|{conversation.id}"


def _decode_cursor(cursor: str) -> tuple[datetime, int]:
    activity, _, raw_id = cursor.partition("|")
    try:
        return datetime.fromisoformat(activity), int(raw_id)
    except ValueError as exc:
        raise ConversationConflict("历史会话游标无效，请刷新后重试。") from exc


def derive_title(db: Session, conversation: AssistantConversation, text: str) -> None:
    """The first thing the owner says names the conversation until they rename it."""

    cleaned = " ".join(text.split())
    if not cleaned:
        return
    db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.title.is_(None),
            AssistantConversation.title_edited.is_(False),
        )
        .values(title=cleaned[:20])
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(conversation)


def list_conversations(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    q: str = "",
    cursor: str | None = None,
    limit: int = 20,
) -> tuple[list[AssistantConversation], str | None]:
    """The owner's live conversations, most recently active first.

    `q` matches the title or anything the owner said in the conversation; the cursor is the
    (activity, id) key of the last row already shown.
    """

    query = db.query(AssistantConversation).filter_by(team_id=team_id, user_id=user_id, deleted_time=None)
    needle = q.strip()
    if needle:
        pattern = f"%{_escape_like(needle)}%"
        said_in = db.query(AssistantConversationEntry.conversation_id).filter(
            AssistantConversationEntry.team_id == team_id,
            AssistantConversationEntry.user_id == user_id,
            AssistantConversationEntry.user_text.like(pattern, escape="\\"),
        )
        query = query.filter(
            or_(
                AssistantConversation.title.like(pattern, escape="\\"),
                AssistantConversation.id.in_(said_in),
            )
        )
    if cursor:
        activity, cursor_id = _decode_cursor(cursor)
        query = query.filter(
            or_(_activity() < activity, and_(_activity() == activity, AssistantConversation.id < cursor_id))
        )
    rows = query.order_by(_activity().desc(), AssistantConversation.id.desc()).limit(limit + 1).all()
    page = rows[:limit]
    next_cursor = _encode_cursor(page[-1]) if len(rows) > limit and page else None
    return page, next_cursor


def rename_conversation(
    db: Session, conversation: AssistantConversation, *, title: str, expected_version: int
) -> None:
    """Set an owner-chosen title. The conversation version is not bumped: a title is not turn state."""

    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.deleted_time.is_(None),
            AssistantConversation.version == expected_version,
        )
        .values(title=title, title_edited=True)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise ConversationConflict("会话已在其他窗口更新，请刷新后再试。")
    db.commit()
    db.refresh(conversation)


def soft_delete_conversation(db: Session, conversation: AssistantConversation) -> None:
    """Hide the conversation from its owner; the caller cancels its pending tasks in the same transaction."""

    changed = db.execute(
        update(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.team_id == conversation.team_id,
            AssistantConversation.user_id == conversation.user_id,
            AssistantConversation.deleted_time.is_(None),
            # Fenced like every other write here: a send that claimed the conversation meanwhile wins.
            AssistantConversation.busy_entry_id.is_(None),
        )
        .values(deleted_time=business_now())
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        raise ConversationConflict("这段对话还有正在处理的内容，处理完再删除。")


def active_tasks(db: Session, conversation: AssistantConversation) -> list[AssistantTask]:
    """Every active task of this conversation, newest first; deleting the conversation voids exactly these."""

    return (
        db.query(AssistantTask)
        .filter(
            AssistantTask.conversation_id == conversation.id,
            AssistantTask.team_id == conversation.team_id,
            AssistantTask.user_id == conversation.user_id,
            AssistantTask.status == "ACTIVE",
        )
        .order_by(AssistantTask.id.desc())
        .all()
    )


def first_user_text(db: Session, conversation: AssistantConversation) -> str:
    """The first thing the owner said here, as the preview line of the history list."""

    row = (
        db.query(AssistantConversationEntry.user_text)
        .filter(
            AssistantConversationEntry.conversation_id == conversation.id,
            AssistantConversationEntry.team_id == conversation.team_id,
            AssistantConversationEntry.user_id == conversation.user_id,
            AssistantConversationEntry.user_text != "",
        )
        .order_by(AssistantConversationEntry.id.asc())
        .first()
    )
    return " ".join(row[0].split()) if row is not None else ""


def has_entries(db: Session, conversation: AssistantConversation) -> bool:
    return (
        db.query(AssistantConversationEntry.id)
        .filter(
            AssistantConversationEntry.conversation_id == conversation.id,
            AssistantConversationEntry.team_id == conversation.team_id,
            AssistantConversationEntry.user_id == conversation.user_id,
        )
        .first()
        is not None
    )


def team_entries_for_trace_export(
    db: Session,
    *,
    team_id: int,
    since: datetime,
    until: datetime,
    limit: int,
    cursor_time: datetime | None = None,
    cursor_id: int | None = None,
) -> list[tuple[int, str, datetime, dict[str, object]]]:
    """Read-only column projection for admin trace export; never selects ``user_text`` or ``task_snapshot_json``."""

    query = (
        db.query(
            AssistantConversationEntry.id,
            AssistantConversationEntry.public_id,
            AssistantConversationEntry.created_time,
            AssistantConversationEntry.command_json,
        )
        .join(
            AssistantConversation,
            AssistantConversation.id == AssistantConversationEntry.conversation_id,
        )
        .filter(
            AssistantConversationEntry.team_id == team_id,
            AssistantConversation.team_id == team_id,
            AssistantConversation.deleted_time.is_(None),
            AssistantConversationEntry.created_time >= since,
            AssistantConversationEntry.created_time < until,
        )
    )
    if cursor_time is not None and cursor_id is not None:
        query = query.filter(
            or_(
                AssistantConversationEntry.created_time > cursor_time,
                and_(
                    AssistantConversationEntry.created_time == cursor_time,
                    AssistantConversationEntry.id > cursor_id,
                ),
            )
        )
    rows = (
        query.order_by(AssistantConversationEntry.created_time.asc(), AssistantConversationEntry.id.asc())
        .limit(limit)
        .all()
    )
    return [
        (int(row[0]), str(row[1]), row[2], row[3] if isinstance(row[3], dict) else {})
        for row in rows
    ]
