"""Durable assistant turn acceptance, lease claim, execution and event replay."""
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal, cast

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.services.assistant.activity_channel import CANONICAL_KINDS, crosses_activity_family
from app.services.assistant.contracts import FORM_WAITING_TYPES
from app.services.assistant.coordinator import AssistantInput
from app.services.assistant.events import (
    ProgressReporter,
    Segment,
    TurnStage,
    is_stage_name,
    stage_payload,
    text_delta_payload,
)
from app.services.assistant.failure_contract import (
    ACTIVITY_COMMIT_UNKNOWN_MESSAGE,
    ATTEMPT_DEADLINE_SECONDS,
    AssistantFailureCode,
    AssistantStageFailure,
    bind_absolute_attempt_deadline,
    bind_attempt_deadline,
    failure_origin_of,
    reset_attempt_deadline,
    root_failure_presentation,
    stage_user_message,
)
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.task_operations import activity_commit_is_unknown
from app.services.assistant.task_state import InvalidTaskTransitionError, TaskStateConflictError, load_waiting
from app.services.assistant_follow_up_projection_job_service import (
    AssistantFollowUpProjectionJobRequest,
    assistant_follow_up_projection_job_service,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from app.services.assistant.contracts import TaskKind

logger = logging.getLogger(__name__)
LEASE_SECONDS = 300
# Turns run on their own threads and event loops, so a turn blocked on the model, a row lock or the
# connection pool stalls only itself, never requests or other users' turns.
_runner: ThreadPoolExecutor | None = None
_runner_lock = threading.Lock()
_workers: dict[int, tuple[int, asyncio.Task[None]]] = {}
_workers_lock = threading.Lock()
_execution_lease: ContextVar[tuple[int, str, int] | None] = ContextVar("assistant_execution_lease", default=None)


class AssistantRequestConflict(ValueError):
    pass


class AssistantStateConflict(ValueError):
    pass


class AssistantUnknownCommitResultError(RuntimeError):
    """TRD §8 UNKNOWN_COMMIT_RESULT: CRM command outcome cannot be proven."""

    error_code = "UNKNOWN_COMMIT_RESULT"


class AssistantActivityCommitUnknownError(AssistantUnknownCommitResultError):
    """The activity submission cannot be proved, so it must not be written again."""

    def __init__(self) -> None:
        super().__init__(ACTIVITY_COMMIT_UNKNOWN_MESSAGE)


class AssistantConfigurationError(RuntimeError):
    """TRD §8 CONFIGURATION_ERROR: a required runtime seam is absent."""

    error_code = "CONFIGURATION_ERROR"


def classify_turn_error(exc: Exception) -> str:
    """Map one exception to the TRD §8 closed error-code taxonomy."""

    if isinstance(exc, AssistantLLMError):
        if exc.code in {AssistantFailureCode.REQUEST_PROTOCOL_ERROR, AssistantFailureCode.AUTHENTICATION_ERROR}:
            return exc.code.value
        return "AI_UNAVAILABLE"
    if isinstance(exc, (AssistantStateConflict, TaskStateConflictError, InvalidTaskTransitionError)):
        return "STATE_CONFLICT"
    if isinstance(exc, AssistantUnknownCommitResultError):
        return "UNKNOWN_COMMIT_RESULT"
    if isinstance(exc, AssistantConfigurationError):
        return "CONFIGURATION_ERROR"
    return "RETRYABLE_DEPENDENCY_FAILURE"


def fingerprint(value: dict[str, object]) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _request(db: Session, *, team_id: int, user_id: int, key: str) -> AssistantRequest | None:
    return db.query(AssistantRequest).filter_by(team_id=team_id, user_id=user_id, client_request_id=key).one_or_none()


def _create_fingerprint(goal: str, task_kind: str) -> str:
    # Activity creates keep their pre-task-kind digest so existing request keys still replay.
    if task_kind == "customer_activity":
        return fingerprint({"operation": "create", "goal": goal})
    return fingerprint({"operation": "create", "goal": goal, "task_kind": task_kind})


def replayed_create(db: Session, *, team_id: int, user_id: int, key: str, goal: str) -> AssistantTask | None:
    """A create key already accepted replays its task without consulting the model again."""

    previous = _request(db, team_id=team_id, user_id=user_id, key=key)
    if previous is None:
        return None
    task = db.get(AssistantTask, previous.task_id)
    if task is None or previous.turn_id is not None or previous.input_fingerprint != _create_fingerprint(
        goal.strip(), task.task_kind
    ):
        raise AssistantRequestConflict("请求标识已被其他内容占用")
    return task


def accept_create(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    key: str,
    goal: str,
    task_kind: TaskKind = "customer_activity",
    conversation_id: int | None = None,
) -> AssistantTask:
    from app.services.assistant.contracts import TaskDraft

    goal = goal.strip()
    digest = _create_fingerprint(goal, task_kind)
    previous = _request(db, team_id=team_id, user_id=user_id, key=key)
    if previous:
        if previous.input_fingerprint != digest or previous.turn_id is not None:
            raise AssistantRequestConflict("请求标识已被其他内容占用")
        return db.get(AssistantTask, previous.task_id)
    task = AssistantTask(
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        status=AssistantTaskStatus.ACTIVE,
        task_kind=task_kind,
        goal=goal,
        draft_json=TaskDraft().model_dump(mode="json"),
        authority_json={},
        committed_json=[],
    )
    db.add(task)
    db.flush()
    db.add(
        AssistantRequest(
            team_id=team_id,
            user_id=user_id,
            client_request_id=key,
            input_fingerprint=digest,
            task_id=task.id,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = _request(db, team_id=team_id, user_id=user_id, key=key)
        if previous is None or previous.input_fingerprint != digest or previous.turn_id is not None:
            raise AssistantRequestConflict("请求标识已被其他内容占用") from None
        return db.get(AssistantTask, previous.task_id)
    db.refresh(task)
    return task


def accept_submit(
    db: Session,
    *,
    task: AssistantTask,
    key: str,
    input_data: dict[str, object],
    action_id: str | None,
    expected_version: int | None,
    prepared_metadata: dict[str, object] | None = None,
) -> tuple[AssistantTurn, bool]:
    normalized = {
        "operation": "submit",
        "task_id": task.public_id,
        **input_data,
        "action_id": action_id,
        "expected_version": expected_version,
        **(
            {"correction": prepared_metadata["correction"]}
            if prepared_metadata and "correction" in prepared_metadata else {}
        ),
        **(
            {"corrections": prepared_metadata["corrections"]}
            if prepared_metadata and "corrections" in prepared_metadata else {}
        ),
    }
    digest = fingerprint(normalized)
    previous = _request(db, team_id=task.team_id, user_id=task.user_id, key=key)
    if previous is not None:
        if previous.input_fingerprint != digest or previous.turn_id is None or previous.task_id != task.id:
            raise AssistantRequestConflict("请求标识已被其他内容占用")
        return db.get(AssistantTurn, previous.turn_id), False
    if activity_commit_is_unknown(task):
        raise AssistantStateConflict(ACTIVITY_COMMIT_UNKNOWN_MESSAGE)
    if task.status != AssistantTaskStatus.ACTIVE:
        raise AssistantStateConflict("任务已结束，无法继续提交")
    waiting = load_waiting(task)
    kind = input_data["kind"]
    choice = input_data.get("choice")
    text = input_data.get("text")
    choices = input_data.get("choices")
    values = input_data.get("values")
    correction = prepared_metadata.get("correction") if prepared_metadata else None
    corrections = prepared_metadata.get("corrections") if prepared_metadata else None
    if corrections is not None:
        if not (
            isinstance(corrections, list) and corrections
            and kind == "text" and choice is None and isinstance(text, str)
            and waiting is not None and waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT"}
            and waiting.field == "activity_write"
        ):
            raise AssistantStateConflict("当前没有可以修改的活动草稿")
        for item in corrections:
            quote = item.get("quote") if isinstance(item, dict) else None
            if not isinstance(quote, str) or not quote.strip() or quote not in text:
                raise AssistantStateConflict("修正内容不匹配原文")
            field = item.get("field") if isinstance(item, dict) else None
            if not isinstance(field, str) or not field.strip():
                raise AssistantStateConflict("修正内容不匹配原文")
        correction = corrections[0]
    if correction is not None and corrections is None and (
        kind != "text" or choice is not None or not isinstance(text, str)
        or waiting is None or waiting.type not in {"CONFIRMATION", "CONFIRMATION_EDIT"}
        or waiting.field != "activity_write"
    ):
        raise AssistantStateConflict("当前没有可以修改的活动草稿")
    if (values is not None and kind != "submit_form") or (
        input_data.get("form_revision") is not None and kind not in {"submit_form", "revise_confirmation_metadata"}
    ):
        raise AssistantStateConflict("表单值仅用于当前表单")
    if input_data.get("suppress_week") not in (None, False, True) or (
        input_data.get("suppress_week") and choices is None
    ):
        raise AssistantStateConflict("暂不提示仅用于批量提交")
    if (choices is not None or input_data.get("suppress_week")) and (
        waiting is None or waiting.type != "FOLLOW_UP_DISPOSITION" or kind != "submit_field"
    ):
        raise AssistantStateConflict("当前没有待处理的历史跟进任务")
    if input_data.get("reason") is not None and (
        waiting is None or waiting.field != "activity_write" or kind != "confirm" or choice != "reject"
    ):
        raise AssistantStateConflict("拒绝原因只适用于活动确认")
    if waiting is not None and kind != "cancel":
        if not waiting.action_id or action_id != waiting.action_id or expected_version != waiting.expected_version:
            raise AssistantStateConflict("等待动作已过期，请读取最新任务")
        allowed = {
            "ACTIVITY_KIND": "submit_field",
            "OBJECT_SELECTION": "submit_field",
            "FIELD": "submit_field",
            "CONFIRMATION": "confirm",
            "FOLLOW_UP_DISPOSITION": "submit_field",
            "PROPOSAL_FORM": "submit_form",
            "CONFIRMATION_EDIT": "submit_form",
            "ENTITY_FORM": "submit_form",
            "ENTITY_DEFERRED": "submit_field",
            "PROFILE_PROPOSALS": "submit_field",
        }
        revising = waiting.type == "CONFIRMATION" and kind in {"revise_activity_kind", "revise_confirmation_metadata"}
        editing = waiting.type == "CONFIRMATION" and waiting.field == "activity_write" and kind == "request_edit"
        # Typed text on an entity form supplements it (D18) or parks it; it never writes.
        entity_text = (
            waiting.type in {"ENTITY_FORM", "ENTITY_DEFERRED"}
            and kind == "text"
            and choice is None
            and isinstance(text, str)
            and bool(text.strip())
        )
        temporal_supplement = False
        if (
            correction is None
            and waiting.type == "CONFIRMATION"
            and waiting.field == "activity_write"
            and kind == "text"
        ):
            from app.services.assistant.task_state import load_draft
            from app.services.assistant.temporal_evidence import (
                is_temporal_supplement_candidate,
                temporal_supplement_target,
            )

            temporal_supplement = (
                choice is None
                and isinstance(text, str)
                and is_temporal_supplement_candidate(text)
                and temporal_supplement_target(load_draft(task)) is not None
            )
        if (
            kind != allowed[waiting.type]
            and not revising
            and not editing
            and not temporal_supplement
            and not entity_text
            and correction is None
        ):
            raise AssistantStateConflict("当前输入不符合等待动作")
        if waiting.type == "ACTIVITY_KIND":
            offered_ids: set[str] = set()
            for candidate in waiting.candidates:
                candidate_id = candidate.get("id")
                if isinstance(candidate_id, str):
                    offered_ids.add(candidate_id)
            offered_ids = offered_ids or set(CANONICAL_KINDS)
            if not isinstance(choice, str) or choice not in offered_ids or text is not None:
                raise AssistantStateConflict("请从卡片给出的活动类型中选择。")
        elif waiting.type == "OBJECT_SELECTION":
            from app.services.assistant.capability_registry import ENTITIES

            # An entity task's customer question also takes a typed customer name (CRM-195).
            typed_customer = (
                task.task_kind in ENTITIES
                and waiting.field == "customer"
                and choice is None
                and isinstance(text, str)
                and bool(text.strip())
            )
            if not typed_customer and (
                not isinstance(choice, str)
                or choice not in {candidate.get("id") for candidate in waiting.candidates}
                or text is not None
            ):
                raise AssistantStateConflict("请选择当前签发的客户")
        elif waiting.type == "FOLLOW_UP_DISPOSITION":
            from app.services.assistant.open_follow_up_disposition import disposition_choice_ids

            disposition_ids = disposition_choice_ids(task)
            legacy_refresh = choices is None and text is None and any(
                candidate.get("id") in {f"{item}:complete", f"{item}:hold", f"{item}:skip"}
                for candidate in waiting.candidates for item in disposition_ids
            ) and (choice is None or choice in {candidate.get("id") for candidate in waiting.candidates})
            invalid_batch = not isinstance(choices, list) or any(
                not isinstance(item, str) or item not in disposition_ids for item in choices
            ) or len(choices) != len(set(choices)) or choice is not None or text is not None
            if not disposition_ids or (not legacy_refresh and invalid_batch):
                raise AssistantStateConflict("请选择当前签发的历史任务处理")
        elif entity_text:
            pass
        elif correction is not None and waiting.type == "CONFIRMATION_EDIT":
            # Checked above: the correction re-issues the edit form and never submits it.
            pass
        elif waiting.type in FORM_WAITING_TYPES:
            # Entity forms may also be parked ("defer") instead of cancelled.
            choices_allowed = {"cancel", "defer"} if waiting.type == "ENTITY_FORM" else {"cancel"}
            if (input_data.get("form_revision") != waiting.form_revision or text is not None
                or (choice is None and not isinstance(values, dict))
                or (choice is not None and (choice not in choices_allowed or values is not None))):
                raise AssistantStateConflict("表单已变化，请读取最新任务")
        elif waiting.type in {"ENTITY_DEFERRED", "PROFILE_PROPOSALS"}:
            issued = {candidate.get("id") for candidate in waiting.candidates}
            if not isinstance(choice, str) or choice not in issued or text is not None:
                raise AssistantStateConflict("请选择当前签发的操作")
        elif editing:
            if text is not None or choice is not None:
                raise AssistantStateConflict("修改动作不接受其他回复")
        elif waiting.type == "FIELD" and waiting.field == "temporal_choice":
            offered: set[str] = set()
            for candidate in waiting.candidates:
                candidate_id = candidate.get("id")
                if isinstance(candidate_id, str) and candidate_id:
                    offered.add(candidate_id)
            has_text = isinstance(text, str) and bool(text.strip())
            choice_is_current = isinstance(choice, str) and choice in offered
            if choice is not None:
                if text is not None or not choice_is_current:
                    raise AssistantStateConflict("请选择当前签发的时间")
            elif not has_text:
                raise AssistantStateConflict("请选择当前签发的时间")
        elif waiting.type == "FIELD":
            if choice == "EXPLICITLY_NONE":
                if waiting.field != "next_action" or not isinstance(text, str) or not text.strip():
                    raise AssistantStateConflict("请说明这条没有下一步行动的原因")
            elif choice is not None or not isinstance(text, str) or not text.strip():
                raise AssistantStateConflict("请回复当前字段内容")
        elif revising:
            payload = waiting.confirmation_payload
            preview = payload.preview if payload is not None and payload.kind == "activity_write" else None
            offered = set(preview.channel_options) if preview is not None else set()
            if not isinstance(choice, str) or choice not in offered or text is not None:
                raise AssistantStateConflict("请选择当前签发的活动类型")
            if kind == "revise_confirmation_metadata":
                if waiting.form_revision is None or input_data.get("form_revision") != waiting.form_revision:
                    raise AssistantStateConflict("确认卡已变化，请读取最新任务")
                if preview is not None and crosses_activity_family(preview.activity_kind, choice):
                    raise AssistantStateConflict("会议和跟进之间不能在这里换类型；要换请取消后重新说一次")
        elif (
            correction is None
            and not temporal_supplement
            and (choice not in {"confirm", "reject"} or text is not None)
        ):
            raise AssistantStateConflict("请选择确认或拒绝当前动作")
    elif waiting is None and kind == "reopen_confirmation":
        # The only card that may be signed again: a write the permission check refused before anything
        # was written. Any other closed wait stays closed (CONTEXT.md invariant 12).
        from app.services.assistant.confirmation import reopenable_activity_refusal

        if not reopenable_activity_refusal(task):
            raise AssistantStateConflict("这张卡片不能重新确认；需要时请重新整理。")
    elif waiting is None and (
        action_id is not None
        or expected_version is not None
        or kind in {
            "confirm", "submit_field", "revise_activity_kind", "revise_confirmation_metadata", "submit_form",
            "request_edit",
        }
    ):
        raise AssistantStateConflict("没有待回复的动作")
    if kind == "cancel" and (choice is not None or text is not None):
        raise AssistantStateConflict("取消动作不接受其他回复")
    if task.active_turn_id is not None:
        raise AssistantStateConflict("前一轮尚在处理，请稍后补读")
    from app.services.assistant.proposals import has_unresolved_proposal_claim

    if has_unresolved_proposal_claim(db, task):
        raise AssistantStateConflict(
            "商机提交结果待核对，暂不能提交新操作。" if task.task_kind == "customer_activity"
            else "上次保存结果待核对，暂不能提交新操作。"
        )
    if kind == "cancel" and has_frozen_disposition_settlement(task):
        raise AssistantStateConflict("历史任务结果待核对，暂不能取消。")
    request = AssistantRequest(
        team_id=task.team_id,
        user_id=task.user_id,
        client_request_id=key,
        input_fingerprint=digest,
        task_id=task.id,
    )
    db.add(request)
    turn: AssistantTurn | None = None
    try:
        db.flush()
        turn = AssistantTurn(
            team_id=task.team_id,
            user_id=task.user_id,
            task_id=task.id,
            request_id=request.id,
            input_json={**normalized, **({"prepared_metadata": prepared_metadata} if prepared_metadata else {})},
            status="PENDING",
        )
        db.add(turn)
        db.flush()
        locked = db.execute(
            update(AssistantTask)
            .where(
                AssistantTask.id == task.id,
                AssistantTask.team_id == task.team_id,
                AssistantTask.status == AssistantTaskStatus.ACTIVE,
                AssistantTask.version == task.version,
                AssistantTask.active_turn_id.is_(None),
                AssistantTask.waiting_json["action_id"].as_string() == (task.waiting_json or {}).get("action_id"),
            )
            .values(active_turn_id=turn.id)
            .execution_options(synchronize_session=False)
        )
        if locked.rowcount != 1:
            db.rollback()
            raise AssistantStateConflict("任务状态已变化，请读取最新任务")
        request.turn_id = turn.id
        add_event(db, turn, "accepted", {"turn_id": turn.public_id})
        root_stages = prepared_metadata.get("root_stages") if prepared_metadata else None
        if isinstance(root_stages, list):
            for event in root_stages:
                add_event(db, turn, "stage", event)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        previous = _request(db, team_id=task.team_id, user_id=task.user_id, key=key)
        if previous is None:
            # The constraint that failed was not the request key; surface it.
            raise exc
        if previous.input_fingerprint != digest or previous.turn_id is None or previous.task_id != task.id:
            raise AssistantRequestConflict("请求标识已被其他内容占用") from None
        return db.get(AssistantTurn, previous.turn_id), False
    return turn, True


def add_event(db: Session, turn: AssistantTurn, event: str, data: dict[str, object]) -> None:
    seq = turn.next_seq
    db.add(AssistantTurnEvent(turn_id=turn.id, seq=seq, event=event, data_json={**data, "seq": seq}))
    turn.next_seq = seq + 1


def claim(db: Session, *, turn_id: int, owner: str) -> int | None:
    now = business_now()
    changed = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn_id,
            or_(
                AssistantTurn.status == "PENDING",
                (AssistantTurn.status == "RUNNING") & (AssistantTurn.lease_expires_at < now),
            ),
        )
        .values(
            status="RUNNING",
            lease_owner=owner,
            lease_version=AssistantTurn.lease_version + 1,
            lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            attempts=AssistantTurn.attempts + 1,
            last_modified_time=now,
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    turn = db.get(AssistantTurn, turn_id)
    return turn.lease_version if turn is not None else None


def _latest_stage_event(db: Session, turn: AssistantTurn) -> AssistantTurnEvent | None:
    return (
        db.query(AssistantTurnEvent)
        .filter_by(turn_id=turn.id, event="stage")
        .order_by(AssistantTurnEvent.seq.desc())
        .first()
    )


def _open_stage(event: AssistantTurnEvent | None) -> str | None:
    """Stage still open when the turn stopped; a completed stage did not fail."""
    data = event.data_json if event is not None else None
    if not isinstance(data, dict) or data.get("phase") != "start":
        return None
    stage = data.get("stage")
    return stage if isinstance(stage, str) and is_stage_name(stage) else None


def _error_payload(
    db: Session,
    turn: AssistantTurn,
    task: AssistantTask | None,
    *,
    code: str,
    stage: str | None,
    retryable: bool,
    message: str,
    failure_origin: str | None,
    started_at: datetime | None,
    finished_at: datetime,
) -> dict[str, object]:
    request = db.get(AssistantRequest, turn.request_id) if turn.request_id is not None else None
    elapsed = None
    if started_at is not None:
        elapsed = max(int((finished_at - started_at).total_seconds() * 1000), 0)
    return {
        "code": code,
        "stage": stage,
        "retryable": retryable,
        "failure_origin": failure_origin,
        "message": message,
        "task_id": task.public_id if task is not None else None,
        "task_public_id": task.public_id if task is not None else None,
        "turn_id": turn.public_id,
        "attempt": turn.attempts,
        "client_request_id": request.client_request_id if request is not None else None,
        "started_at": started_at.isoformat() if started_at is not None else None,
        "finished_at": finished_at.isoformat(),
        "elapsed_ms": elapsed,
        "activity_written": task_has_customer_activity(task) if task is not None else False,
    }


def has_frozen_disposition_settlement(task: AssistantTask) -> bool:
    batch = (task.authority_json or {}).get("open_follow_up_batch")
    return isinstance(batch, dict) and batch.get("status") == "ACTIVE" and batch.get("settlement") is not None


def _is_disposition_settlement(task: AssistantTask, turn: AssistantTurn) -> bool:
    if (
        task.active_turn_id != turn.id or task.id != turn.task_id or task.team_id != turn.team_id
        or task.user_id != turn.user_id or task.status != AssistantTaskStatus.ACTIVE
        or task.waiting_type != "FOLLOW_UP_DISPOSITION" or task.waiting_field != "follow_up_disposition"
    ):
        return False
    data = turn.input_json
    choices = data.get("choices")
    if data.get("kind") != "submit_field" or not isinstance(choices, list) or not all(
        isinstance(choice, str) for choice in choices
    ):
        return False
    batch = (task.authority_json or {}).get("open_follow_up_batch")
    if not isinstance(batch, dict) or batch.get("status") != "ACTIVE":
        return False
    binding = batch.get("settlement")
    if binding is None:
        return True  # The accepted turn owns the action even if its first claim rolled back.
    return isinstance(binding, dict) and (
        binding.get("turn_id") == turn.id and binding.get("choices") == sorted(choices)
        and binding.get("suppress_week") is data.get("suppress_week", False)
    )


def close_overdue_turn(db: Session, task: AssistantTask, turn: AssistantTurn) -> bool:
    """Fail a dead attempt that missed the deadline. A live worker keeps its lease."""

    if turn.status != "RUNNING" or live_worker(turn.id, turn.lease_version):
        return False
    if _is_disposition_settlement(task, turn):
        # An expired lease can be reclaimed; the accepted choices cannot be reissued by the client.
        return False
    from app.services.assistant.proposals import has_unresolved_proposal_claim

    if has_unresolved_proposal_claim(db, task):
        # Recovery may read the receipt, but a timeout must not free a claimed command for replay.
        return False
    event = (
        db.query(AssistantTurnEvent)
        .filter_by(turn_id=turn.id, event="attempt")
        .order_by(AssistantTurnEvent.seq.desc())
        .first()
    )
    data = event.data_json if event is not None else None
    raw = data.get("started_at") if isinstance(data, dict) else None
    if not isinstance(raw, str):
        return False
    started = datetime.fromisoformat(raw)
    recent_stages = (
        db.query(AssistantTurnEvent)
        .filter_by(turn_id=turn.id, event="stage")
        .order_by(AssistantTurnEvent.seq.desc())
        .limit(8)
        .all()
    )
    stage_event = recent_stages[0] if recent_stages else None
    # Segmented organizing gives each segment, and the scoring after the last one, a full
    # window from the segment's latest report (segmented_structure._extend_attempt_deadline).
    segment_event = next((event for event in recent_stages if "segment" in event.data_json), None)
    if segment_event is not None:
        started = max(started.replace(tzinfo=None), segment_event.created_time.replace(tzinfo=None))
    now = business_now()
    if started.tzinfo is None and now.tzinfo is not None:
        started = started.replace(tzinfo=now.tzinfo)
    if now < started + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS):
        return False
    stage = _open_stage(stage_event)
    if task_has_customer_activity(task):
        message = "活动已记录，后续处理超时，请查看任务状态。"
    else:
        message = stage_user_message(
            code=AssistantFailureCode.UPSTREAM_TIMEOUT,
            stage=stage or "",
            activity_kind=task.activity_kind,
        )
    version = turn.lease_version
    fence = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn.id,
            AssistantTurn.status == "RUNNING",
            AssistantTurn.lease_version == version,
        )
        .values(
            status="FAILED",
            lease_owner=None,
            lease_expires_at=None,
            last_error_code=AssistantFailureCode.UPSTREAM_TIMEOUT.value,
            last_modified_time=now,
        )
        .execution_options(synchronize_session=False)
    )
    if fence.rowcount != 1:
        db.rollback()
        return False
    db.execute(
        update(AssistantTask)
        .where(AssistantTask.id == task.id, AssistantTask.active_turn_id == turn.id)
        .values(active_turn_id=None)
        .execution_options(synchronize_session=False)
    )
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    apply_task_update(
        db,
        task,
        TaskUpdate(
            error_code=AssistantFailureCode.UPSTREAM_TIMEOUT.value,
            action_actor="SYSTEM",
            action_name="attempt_deadline",
            action_result={"stage": stage, "retryable": True},
        ),
    )
    db.refresh(turn)
    add_event(
        db,
        turn,
        "error",
        _error_payload(
            db,
            turn,
            task,
            code=AssistantFailureCode.UPSTREAM_TIMEOUT.value,
            stage=stage,
            retryable=True,
            message=message,
            failure_origin=None,
            started_at=started,
            finished_at=now,
        ),
    )
    db.commit()
    return True


def task_has_customer_activity(task: AssistantTask) -> bool:
    """A committed activity receipt means this task already wrote CRM state."""

    return any(
        isinstance(item, dict) and item.get("kind") == "customer_activity" for item in (task.committed_json or [])
    )


def live_worker(turn_id: int, lease_version: int) -> bool:
    with _workers_lock:
        worker = _workers.get(turn_id)
    return worker is not None and worker[0] == lease_version and not worker[1].done()


def latest_error_retryable(db: Session, turn: AssistantTurn) -> bool:
    event = (
        db.query(AssistantTurnEvent)
        .filter_by(turn_id=turn.id, event="error")
        .order_by(AssistantTurnEvent.seq.desc())
        .first()
    )
    data = event.data_json if event is not None else None
    return isinstance(data, dict) and data.get("retryable") is True


def latest_error_code(db: Session, turn: AssistantTurn) -> str | None:
    event = (
        db.query(AssistantTurnEvent)
        .filter_by(turn_id=turn.id, event="error")
        .order_by(AssistantTurnEvent.seq.desc())
        .first()
    )
    data = event.data_json if event is not None else None
    code = data.get("code") if isinstance(data, dict) else None
    return code if isinstance(code, str) else None


def reprocess_allowed(db: Session, task: AssistantTask, turn: AssistantTurn) -> bool:
    """Server decision for the separate reprocess action. Sync never uses it."""

    if task.status != AssistantTaskStatus.ACTIVE or task_has_customer_activity(task):
        return False
    if task.active_turn_id not in (None, turn.id):
        return False
    # Recovery belongs to this accepted input, not a later user correction.
    if (
        db.query(AssistantTurn.id).filter(AssistantTurn.task_id == task.id, AssistantTurn.id > turn.id).first()
        is not None
    ):
        return False
    if turn.status == "FAILED":
        if (
            task.last_error_code == "UNKNOWN_COMMIT_RESULT"
            or turn.last_error_code == "UNKNOWN_COMMIT_RESULT"
            or latest_error_code(db, turn) == "UNKNOWN_COMMIT_RESULT"
        ):
            return False
        return latest_error_retryable(db, turn)
    expired = turn.status == "RUNNING" and turn.lease_expires_at is not None and turn.lease_expires_at < business_now()
    return expired and not live_worker(turn.id, turn.lease_version)


def _log_retry(db: Session, task: AssistantTask, turn: AssistantTurn, result: str) -> None:
    request = db.get(AssistantRequest, turn.request_id)
    client_request_id = request.client_request_id if request is not None else ""
    from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry

    conversation_id = (
        db.query(AssistantConversation.public_id)
        .join(AssistantConversationEntry, AssistantConversationEntry.conversation_id == AssistantConversation.id)
        .filter(
            AssistantConversationEntry.turn_public_id == turn.public_id,
            AssistantConversationEntry.team_id == turn.team_id,
            AssistantConversationEntry.user_id == turn.user_id,
        )
        .limit(1)
        .scalar()
    )
    logger.info(
        "assistant_turn_retry result=%s client_request_id=%s conversation=%s task=%s turn=%s "
        "lease_version=%s attempts=%s last_seq=%s event_name=retry",
        result,
        client_request_id,
        conversation_id or "",
        task.public_id,
        turn.public_id,
        turn.lease_version,
        turn.attempts,
        max(turn.next_seq - 1, 0),
    )


def retry_owned_turn(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    task_public_id: str,
    turn_public_id: str,
    expected_lease_version: int,
) -> tuple[AssistantTask, AssistantTurn, bool] | None:
    """Restart only an eligible failed or expired turn. A live lease is read-only."""

    owned = (
        db.query(AssistantTask, AssistantTurn)
        .join(AssistantTurn, AssistantTurn.task_id == AssistantTask.id)
        .filter(
            AssistantTask.public_id == task_public_id,
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTurn.public_id == turn_public_id,
            AssistantTurn.team_id == team_id,
            AssistantTurn.user_id == user_id,
        )
        .one_or_none()
    )
    if owned is None:
        return None
    task, turn = owned
    if turn.lease_version != expected_lease_version or not reprocess_allowed(db, task, turn):
        _log_retry(db, task, turn, "denied")
        return task, turn, False
    now = business_now()
    input_data = turn.input_json
    metadata = input_data.get("prepared_metadata") or {}
    if isinstance(metadata.get("root_deadline"), str):
        deadline = now + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
        input_data = {**input_data, "prepared_metadata": {**metadata, "root_deadline": deadline.isoformat()}}
    status_filter = (
        AssistantTurn.status == "FAILED"
        if turn.status == "FAILED"
        else (AssistantTurn.status == "RUNNING") & (AssistantTurn.lease_expires_at < now)
    )
    changed = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn.id,
            AssistantTurn.team_id == team_id,
            AssistantTurn.user_id == user_id,
            status_filter,
            AssistantTurn.lease_version == expected_lease_version,
        )
        .values(
            status="PENDING",
            lease_owner=None,
            lease_expires_at=None,
            lease_version=AssistantTurn.lease_version + 1,
            input_json=input_data,
            last_modified_time=now,
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        db.refresh(turn)
        db.refresh(task)
        _log_retry(db, task, turn, "denied_conflict")
        return task, turn, False
    claimed = db.execute(
        update(AssistantTask)
        .where(
            AssistantTask.id == task.id,
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTask.status == AssistantTaskStatus.ACTIVE,
            AssistantTask.version == task.version,
            or_(AssistantTask.active_turn_id.is_(None), AssistantTask.active_turn_id == turn.id),
        )
        .values(active_turn_id=turn.id)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        db.rollback()
        db.refresh(turn)
        db.refresh(task)
        _log_retry(db, task, turn, "denied_task_owner")
        return task, turn, False
    db.commit()
    db.refresh(turn)
    db.refresh(task)
    _log_retry(db, task, turn, "restarted")
    return task, turn, True


def renew_lease(factory: sessionmaker, *, turn_id: int, owner: str, version: int) -> bool:
    """Extend only a live lease still owned by this worker."""

    with factory() as db:
        now = business_now()
        changed = db.execute(
            update(AssistantTurn)
            .where(
                AssistantTurn.id == turn_id,
                AssistantTurn.status == "RUNNING",
                AssistantTurn.lease_owner == owner,
                AssistantTurn.lease_version == version,
                AssistantTurn.lease_expires_at > now,
            )
            .values(lease_expires_at=now + timedelta(seconds=LEASE_SECONDS), last_modified_time=now)
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            return False
        db.commit()
        return True


def assert_owned_execution_lease(db: Session, task: AssistantTask) -> None:
    """Fence a non-transactional CRM command before committing its durable claim."""

    turn_id = task.active_turn_id
    if turn_id is None:
        return
    lease = _execution_lease.get()
    if lease is None or lease[0] != turn_id:
        raise AssistantStateConflict("当前轮次未持有 CRM 命令执行权")
    _, owner, version = lease
    now = business_now()
    changed = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn_id,
            AssistantTurn.task_id == task.id,
            AssistantTurn.team_id == task.team_id,
            AssistantTurn.user_id == task.user_id,
            AssistantTurn.status == "RUNNING",
            AssistantTurn.lease_owner == owner,
            AssistantTurn.lease_version == version,
            AssistantTurn.lease_expires_at > now,
        )
        .values(lease_expires_at=now + timedelta(seconds=LEASE_SECONDS), last_modified_time=now)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        raise AssistantStateConflict("当前轮次执行权已失效")


async def _keep_lease(
    factory: sessionmaker, *, turn_id: int, owner: str, version: int, worker: asyncio.Task[None]
) -> None:
    while True:
        await asyncio.sleep(max(0.1, LEASE_SECONDS / 3))
        try:
            if not renew_lease(factory, turn_id=turn_id, owner=owner, version=version):
                logger.warning("assistant turn lost its execution lease: id=%s", turn_id)
                worker.cancel()
                return
        except Exception:
            logger.exception("assistant turn lease renewal failed: id=%s", turn_id)


class DurableProgressReporter(ProgressReporter):
    """Commit progress independently of the model and task transaction."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        turn_id: int,
        owner: str,
        version: int,
        turn_public_id: str | None = None,
    ) -> None:
        self.factory = factory
        self.turn_id = turn_id
        self.owner = owner
        self.version = version
        self.turn_public_id = turn_public_id

    def _record_event(
        self,
        event: str,
        payload: dict[str, object] | None = None,
        *,
        delta: str | None = None,
        message_id: str | None = None,
    ) -> None:
        try:
            with self.factory() as db:
                now = business_now()
                changed = db.execute(
                    update(AssistantTurn)
                    .where(
                        AssistantTurn.id == self.turn_id,
                        AssistantTurn.status == "RUNNING",
                        AssistantTurn.lease_owner == self.owner,
                        AssistantTurn.lease_version == self.version,
                        AssistantTurn.lease_expires_at > now,
                    )
                    .values(next_seq=AssistantTurn.next_seq + 1)
                    .execution_options(synchronize_session=False)
                )
                if changed.rowcount != 1:
                    db.rollback()
                    return
                next_seq, public_id = db.execute(
                    select(AssistantTurn.next_seq, AssistantTurn.public_id).where(AssistantTurn.id == self.turn_id)
                ).one()
                seq = next_seq - 1
                if event == "text_delta":
                    data_json = text_delta_payload(
                        turn_id=self.turn_public_id or str(public_id),
                        seq=seq,
                        delta=delta or "",
                        message_id=message_id,
                    )
                else:
                    data_json = {**(payload or {}), "seq": seq}
                db.add(
                    AssistantTurnEvent(turn_id=self.turn_id, seq=seq, event=event, data_json=data_json)
                )
                db.commit()
        except Exception:
            logger.exception("assistant %s persistence failed: turn=%s", event, self.turn_id)

    def _record(self, payload: dict[str, object]) -> None:
        self._record_event("stage", payload)

    def stage_start(self, stage: TurnStage | None, *, segment: Segment | None = None) -> None:
        if stage is not None:
            self._record(stage_payload(stage, "start", segment=segment))

    def stage_done(
        self, stage: TurnStage | None, *, ms: int, score: int | None = None, segment: Segment | None = None
    ) -> None:
        if stage is not None:
            self._record(stage_payload(stage, "done", ms=ms, score=score, segment=segment))

    def stage_failed(self, stage: TurnStage | None, *, segment: Segment | None = None) -> None:
        if stage is not None:
            self._record(stage_payload(stage, "failed", segment=segment))

    def emit_text_delta(self, delta: str, *, message_id: str | None = None) -> None:
        if delta:
            self._record_event("text_delta", delta=delta, message_id=message_id)


_TERMINAL_TURN_STATUSES = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "COMPLETED"})
StopTurnReason = Literal["STOPPED", "ALREADY_TERMINAL", "WRITE_IN_PROGRESS"]


def _has_write_stage_event(db: Session, turn: AssistantTurn) -> bool:
    stage_events = db.query(AssistantTurnEvent).filter_by(turn_id=turn.id, event="stage").all()
    return any(
        isinstance(ev.data_json, dict) and ev.data_json.get("stage") == "write"
        for ev in stage_events
    )


def stop_turn(
    db: Session,
    *,
    task: AssistantTask,
    turn_public_id: str,
) -> tuple[bool, StopTurnReason]:
    """Cancel an in-flight assistant turn unless it is already terminal or in the write phase."""
    from app.services.assistant.presentation import task_view
    from app.services.assistant.proposals import has_unresolved_proposal_claim

    turn = (
        db.query(AssistantTurn)
        .filter_by(
            public_id=turn_public_id,
            task_id=task.id,
            team_id=task.team_id,
            user_id=task.user_id,
        )
        .one_or_none()
    )
    if turn is None:
        raise LookupError("轮次不存在")

    if turn.status in _TERMINAL_TURN_STATUSES:
        return False, "ALREADY_TERMINAL"

    if (
        _open_stage(_latest_stage_event(db, turn)) == "write"
        or has_unresolved_proposal_claim(db, task)
        or _has_write_stage_event(db, turn)
    ):
        return False, "WRITE_IN_PROGRESS"

    now = business_now()
    changed = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn.id,
            AssistantTurn.status.in_(("PENDING", "RUNNING")),
        )
        .values(
            status="CANCELLED",
            lease_owner=None,
            lease_expires_at=None,
            last_modified_time=now,
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        db.refresh(turn)
        if turn.status in _TERMINAL_TURN_STATUSES:
            return False, "ALREADY_TERMINAL"
        return False, "WRITE_IN_PROGRESS"

    db.execute(
        update(AssistantTask)
        .where(
            AssistantTask.id == task.id,
            AssistantTask.active_turn_id == turn.id,
        )
        .values(active_turn_id=None)
        .execution_options(synchronize_session=False)
    )
    db.refresh(turn)
    db.refresh(task)
    add_event(
        db,
        turn,
        "done",
        {
            "turn_id": turn.public_id,
            "status": "CANCELLED",
            "stopped": True,
            "task": task_view(task, db).model_dump(mode="json"),
        },
    )
    db.commit()

    with _workers_lock:
        registered = _workers.get(turn.id)
    if registered is not None:
        _, worker = registered
        if not worker.done():
            with suppress(RuntimeError):
                worker.get_loop().call_soon_threadsafe(worker.cancel)

    return True, "STOPPED"


def events_after(db: Session, *, turn_id: int, seq: int) -> list[AssistantTurnEvent]:
    return (
        db.query(AssistantTurnEvent)
        .filter(AssistantTurnEvent.turn_id == turn_id, AssistantTurnEvent.seq > seq)
        .order_by(AssistantTurnEvent.seq)
        .all()
    )


def create_continue_proposals_followup_turn(db: Session, task: AssistantTask) -> AssistantTurn:
    """Create a durable internal `continue_proposals` turn and claim `task.active_turn_id`."""
    if (
        task.status != AssistantTaskStatus.ACTIVE
        or load_waiting(task) is not None
        or not any(item.get("kind") == "customer_activity" for item in task.committed_json or [])
    ):
        raise AssistantStateConflict("活动后续轮次只能在已提交活动后创建")
    internal_input = {"kind": "continue_proposals", "text": None, "choice": None}
    request = AssistantRequest(
        team_id=task.team_id,
        user_id=task.user_id,
        client_request_id=f"internal-followup-{uuid.uuid4().hex}",
        input_fingerprint=fingerprint(
            {"operation": "internal_followup", "task_id": task.public_id, **internal_input}
        ),
        task_id=task.id,
    )
    db.add(request)
    db.flush()
    followup = AssistantTurn(
        team_id=task.team_id,
        user_id=task.user_id,
        task_id=task.id,
        request_id=request.id,
        input_json=internal_input,
        status="PENDING",
    )
    db.add(followup)
    db.flush()
    request.turn_id = followup.id
    add_event(db, followup, "accepted", {"turn_id": followup.public_id})
    claimed = db.execute(
        update(AssistantTask)
        .where(
            AssistantTask.id == task.id,
            AssistantTask.active_turn_id.is_(None),
            AssistantTask.status == AssistantTaskStatus.ACTIVE,
        )
        .values(active_turn_id=followup.id)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        raise AssistantStateConflict("活动后续轮次无法领取任务")
    return followup


_TEXT_DELTA_CHUNK_SIZE = 24


def _emit_reply_text_deltas(reporter: ProgressReporter, message: str | None) -> None:
    """Emit reply copy as incremental text_delta SSE events before terminal waiting."""
    if not message:
        return
    for index in range(0, len(message), _TEXT_DELTA_CHUNK_SIZE):
        reporter.emit_text_delta(message[index : index + _TEXT_DELTA_CHUNK_SIZE])


async def execute_turn(turn_id: int, *, factory: sessionmaker | None = None) -> None:
    from app.api.assistant import _coordinator
    from app.services.assistant.presentation import task_view

    followup_turn_id: int | None = None
    projection_request: AssistantFollowUpProjectionJobRequest | None = None

    factory = factory or SessionLocal
    owner = uuid.uuid4().hex
    db = factory()
    heartbeat: asyncio.Task[None] | None = None
    lease_token = None
    deadline_token = None
    attempt_started: datetime | None = None
    try:
        version = claim(db, turn_id=turn_id, owner=owner)
        if version is None:
            return
        turn = db.get(AssistantTurn, turn_id)
        if turn is None:
            return
        worker = asyncio.current_task()
        if worker is not None:
            with _workers_lock:
                _workers[turn_id] = (version, worker)
        lease_token = _execution_lease.set((turn_id, owner, version))
        attempt_started = business_now()
        metadata = turn.input_json.get("prepared_metadata") or {}
        if not isinstance(metadata, dict):
            raise TypeError("invalid prepared turn metadata")
        inherited_deadline = metadata.get("root_deadline")
        deadline = datetime.fromisoformat(inherited_deadline) if isinstance(inherited_deadline, str) else None
        if deadline is not None and turn.attempts > 1 and deadline <= attempt_started:
            # A lease-recovered attempt is a fresh execution: an already-expired hand-off
            # deadline would fail it before it could call the model once.
            deadline = None
        if deadline is not None:
            attempt_started = deadline - timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
        add_event(
            db,
            turn,
            "attempt",
            {"started_at": attempt_started.isoformat(), "attempt": turn.attempts},
        )
        db.commit()
        db.refresh(turn)
        deadline_token = (
            bind_absolute_attempt_deadline(deadline)
            if deadline is not None else bind_attempt_deadline(attempt_started)
        )
        activity_write_staged = False
        try:
            task = db.get(AssistantTask, turn.task_id)
            if task is None or task.team_id != turn.team_id or task.user_id != turn.user_id:
                raise AssistantStateConflict("任务已失效")
            if (
                db.query(AssistantTurn.id).filter(AssistantTurn.task_id == task.id, AssistantTurn.id > turn.id).first()
                is not None
            ):
                raise AssistantStateConflict("该轮输入已被后续补充替代，请读取最新任务")
            heartbeat = asyncio.create_task(
                _keep_lease(factory, turn_id=turn_id, owner=owner, version=version, worker=asyncio.current_task())
            )
            data = turn.input_json
            prior_proposal_keys = {receipt.get("proposal_key") for receipt in task.committed_json or []}
            prior_receipts = len(task.committed_json or [])
            input_data = {key: value for key, value in data.items() if key in AssistantInput.model_fields}
            metadata = cast(
                "dict[str, object]",
                data.get("prepared_metadata") if isinstance(data.get("prepared_metadata"), dict) else metadata,
            )
            raw_corrections = metadata.get("corrections")
            if isinstance(raw_corrections, list) and raw_corrections:
                from app.schemas.assistant_conversation import ActivityCorrection

                correction_text = input_data.get("text")
                values: dict[str, object] = {}
                quotes: list[str] = []
                for item in raw_corrections[:6]:
                    correction = ActivityCorrection.model_validate(item)
                    if not isinstance(correction_text, str) or correction.quote not in correction_text:
                        raise AssistantStateConflict("修正内容不匹配原文")
                    values[correction.field] = correction.model_dump(mode="json")["new_value"]
                    quotes.append(correction.quote)
                if not values:
                    raise AssistantStateConflict("修正内容不匹配原文")
                input_data = {
                    "kind": "correct_activity", "values": values,
                    "correction_quote": quotes[0], "correction_quotes": quotes,
                }
            elif isinstance(data.get("correction"), dict):
                from app.schemas.assistant_conversation import ActivityCorrection

                correction = ActivityCorrection.model_validate(data["correction"])
                correction_text = input_data.get("text")
                if not isinstance(correction_text, str) or correction.quote not in correction_text:
                    raise AssistantStateConflict("修正内容不匹配原文")
                value = correction.model_dump(mode="json")["new_value"]
                input_data = {
                    "kind": "correct_activity", "values": {correction.field: value},
                    "correction_quote": correction.quote, "correction_quotes": [correction.quote],
                }
            reporter = DurableProgressReporter(
                factory,
                turn_id=turn_id,
                owner=owner,
                version=version,
                turn_public_id=turn.public_id,
            )
            outcome = await _coordinator.handle_task(
                db,
                task,
                AssistantInput.model_validate(input_data),
                reporter=reporter,
            )
            _emit_reply_text_deltas(reporter, outcome.reply.message)
            now = business_now()
            fence = db.execute(
                update(AssistantTurn)
                .where(
                    AssistantTurn.id == turn_id,
                    AssistantTurn.status == "RUNNING",
                    AssistantTurn.lease_owner == owner,
                    AssistantTurn.lease_version == version,
                    AssistantTurn.lease_expires_at > now,
                )
                .values(status="SUCCEEDED", lease_owner=None, lease_expires_at=None, last_modified_time=now)
                .execution_options(synchronize_session=False)
            )
            if fence.rowcount != 1:
                db.rollback()
                return
            released = db.execute(
                update(AssistantTask)
                .where(
                    AssistantTask.id == turn.task_id,
                    AssistantTask.active_turn_id == turn_id,
                )
                .values(active_turn_id=None)
                .execution_options(synchronize_session=False)
            )
            if released.rowcount != 1:
                raise AssistantStateConflict("任务轮次归属已变化")
            followup = None
            if getattr(outcome, "start_followup", False):
                followup = create_continue_proposals_followup_turn(db, outcome.task)
            db.refresh(turn)
            db.refresh(outcome.task)
            data = {"task": task_view(outcome.task, db).model_dump(mode="json"), "message": outcome.reply.message}
            from app.services.assistant.contracts import ENTITY_KINDS, AcceptedProposalReceipt, EntityCreateReceipt

            # Activity tasks commit proposal receipts; entity tasks commit entity receipts. Both kinds
            # share "opportunity_create", so the task kind decides how a receipt is read.
            is_activity = outcome.task.task_kind == "customer_activity"
            for receipt in [] if is_activity else (outcome.task.committed_json or [])[prior_receipts:]:
                if receipt.get("kind") in ENTITY_KINDS:
                    data["entity_receipt"] = EntityCreateReceipt.model_validate(receipt).model_dump(mode="json")
                    break
            for receipt in outcome.task.committed_json or [] if is_activity else []:
                if receipt.get("kind") in {
                    "follow_up_task_create",
                    "opportunity_stage",
                    "opportunity_lose",
                    "opportunity_create",
                } and (
                    receipt.get("proposal_key") not in prior_proposal_keys
                ):
                    data["proposal_receipt"] = AcceptedProposalReceipt.model_validate(receipt).model_dump(mode="json")
                    break
            card = getattr(outcome.reply, "card", None)
            if card:
                data["card"] = card
            reply_category = getattr(outcome.reply, "reply_category", None)
            if reply_category:
                data["reply_category"] = reply_category
            if followup is not None:
                data["next_turn_id"] = followup.public_id
            add_event(db, turn, "waiting", data)
            if turn.input_json.get("kind") == "confirm" and turn.input_json.get("choice") == "confirm":
                receipt_id = (outcome.task.authority_json or {}).get("confirmation_receipt")
                if isinstance(receipt_id, str):
                    receipt_row = db.query(AssistantAction).filter_by(
                        team_id=turn.team_id, task_id=turn.task_id, event_key=f"receipt:{receipt_id}"
                    ).one_or_none()
                    fields = receipt_row.result_json if receipt_row is not None else {}
                    job_id = fields.get("follow_up_projection_job_public_id")
                    if fields.get("follow_up_projection_status") == "QUEUED" and isinstance(job_id, str):
                        projection_request = AssistantFollowUpProjectionJobRequest(
                            job_public_id=job_id, team_id=turn.team_id
                        )
            activity_write_staged = (
                turn.input_json.get("kind") == "confirm"
                and turn.input_json.get("choice") == "confirm"
                and outcome.task.task_kind == "customer_activity"
                and any(
                    item.get("kind") == "customer_activity"
                    for item in (outcome.task.committed_json or [])[prior_receipts:]
                )
            )
            db.commit()
            if projection_request is not None:
                assistant_follow_up_projection_job_service.kick(projection_request)
            logger.info(
                "assistant_turn_terminal result=succeeded task=%s turn=%s lease_version=%s attempts=%s "
                "last_seq=%s event_name=waiting",
                outcome.task.public_id,
                turn.public_id,
                version,
                turn.attempts,
                max(turn.next_seq - 1, 0),
            )
            if followup is not None:
                followup_turn_id = followup.id
            return
        except AssistantStageFailure as exc:
            now = business_now()
            fence = db.execute(
                update(AssistantTurn)
                .where(
                    AssistantTurn.id == turn_id,
                    AssistantTurn.status == "RUNNING",
                    AssistantTurn.lease_owner == owner,
                    AssistantTurn.lease_version == version,
                    AssistantTurn.lease_expires_at > now,
                )
                .values(
                    status="FAILED",
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error_code=exc.code.value,
                    last_modified_time=now,
                )
                .execution_options(synchronize_session=False)
            )
            if fence.rowcount != 1:
                db.rollback()
                return
            released = db.execute(
                update(AssistantTask)
                .where(
                    AssistantTask.id == turn.task_id,
                    AssistantTask.active_turn_id == turn_id,
                )
                .values(active_turn_id=None)
                .execution_options(synchronize_session=False)
            )
            if released.rowcount != 1:
                db.rollback()
                return
            db.refresh(turn)
            failed_task = db.get(AssistantTask, turn.task_id)
            add_event(
                db,
                turn,
                "error",
                _error_payload(
                    db,
                    turn,
                    failed_task,
                    code=exc.code.value,
                    stage=exc.stage,
                    retryable=exc.retryable,
                    message=exc.user_message,
                    failure_origin=exc.failure_origin,
                    started_at=attempt_started,
                    finished_at=now,
                ),
            )
            db.commit()
            logger.info(
                "assistant_turn_terminal result=failed task=%s turn=%s lease_version=%s attempts=%s "
                "last_seq=%s event_name=error code=%s stage=%s",
                exc.task_public_id,
                turn.public_id,
                version,
                turn.attempts,
                max(turn.next_seq - 1, 0),
                exc.code.value,
                exc.stage,
            )
            return
        except AssistantActivityCommitUnknownError:
            db.rollback()
            _close_unknown_activity(db, turn_id=turn_id, owner=owner, version=version, started_at=attempt_started)
            return
        except asyncio.CancelledError:
            db.rollback()
            return
        except Exception as exc:
            db.rollback()
            logger.exception("assistant durable turn failed: id=%s", turn_id)
            turn = db.get(AssistantTurn, turn_id)
            if turn is None or turn.lease_owner != owner or turn.lease_version != version:
                return
            current_task = db.get(AssistantTask, turn.task_id)
            if (
                isinstance(exc, SQLAlchemyError)
                and current_task is not None
                and _is_disposition_settlement(current_task, turn)
            ):
                # Leave the durable turn and its lease intact; recovery can only resume this binding.
                return
            if (
                isinstance(exc, SQLAlchemyError)
                and activity_write_staged
                and current_task is not None
            ):
                _close_unknown_activity(
                    db,
                    turn_id=turn_id,
                    owner=owner,
                    version=version,
                    started_at=attempt_started,
                )
                return
            from app.services.assistant.proposals import has_unresolved_proposal_claim

            code = (
                "UNKNOWN_COMMIT_RESULT"
                if current_task is not None and has_unresolved_proposal_claim(db, current_task)
                else classify_turn_error(exc)
            )
            now = business_now()
            fence = db.execute(
                update(AssistantTurn)
                .where(
                    AssistantTurn.id == turn_id,
                    AssistantTurn.status == "RUNNING",
                    AssistantTurn.lease_owner == owner,
                    AssistantTurn.lease_version == version,
                    AssistantTurn.lease_expires_at > now,
                )
                .values(
                    status="FAILED",
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error_code=code,
                    last_modified_time=now,
                )
                .execution_options(synchronize_session=False)
            )
            if fence.rowcount == 1:
                db.execute(
                    update(AssistantTask)
                    .where(
                        AssistantTask.id == turn.task_id,
                        AssistantTask.active_turn_id == turn_id,
                    )
                    .values(active_turn_id=None)
                    .execution_options(synchronize_session=False)
                )
                retryable = code == "RETRYABLE_DEPENDENCY_FAILURE"
                message = (
                    root_failure_presentation(AssistantFailureCode(code)).message
                    if code in {
                        AssistantFailureCode.REQUEST_PROTOCOL_ERROR.value,
                        AssistantFailureCode.AUTHENTICATION_ERROR.value,
                    }
                    else (
                        "处理未完成，请查看最新任务状态后重试"
                        if retryable
                        else "处理未完成，结果待核对，请查看最新任务状态。"
                    )
                )
                failed_task = db.get(AssistantTask, turn.task_id)
                add_event(
                    db,
                    turn,
                    "error",
                    _error_payload(
                        db,
                        turn,
                        failed_task,
                        code=code,
                        stage=_open_stage(_latest_stage_event(db, turn)),
                        retryable=retryable,
                        message=message,
                        failure_origin=failure_origin_of(exc),
                        started_at=attempt_started,
                        finished_at=now,
                    ),
                )
                db.commit()
                logger.info(
                    "assistant_turn_terminal result=failed task=%s turn=%s lease_version=%s attempts=%s "
                    "last_seq=%s event_name=error code=%s",
                    failed_task.public_id if failed_task is not None else "",
                    turn.public_id,
                    version,
                    turn.attempts,
                    max(turn.next_seq - 1, 0),
                    code,
                )
            else:
                db.rollback()
    finally:
        if deadline_token is not None:
            reset_attempt_deadline(deadline_token)
        if lease_token is not None:
            _execution_lease.reset(lease_token)
        with _workers_lock:
            registered = _workers.get(turn_id)
            if registered is not None and registered[1] is asyncio.current_task():
                del _workers[turn_id]
        if heartbeat is not None:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
        db.close()
        if followup_turn_id is not None:
            schedule_turn(followup_turn_id, factory=factory)


def _close_unknown_activity(
    db: Session,
    *,
    turn_id: int,
    owner: str,
    version: int,
    started_at: datetime | None,
) -> None:
    turn = db.get(AssistantTurn, turn_id)
    if turn is None or turn.lease_owner != owner or turn.lease_version != version or turn.status != "RUNNING":
        return
    task = db.get(AssistantTask, turn.task_id)
    if task is None or task.team_id != turn.team_id:
        return
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    frozen = (task.authority_json or {}).get("frozen_activity_command")
    submission_id = frozen.get("submission_id") if isinstance(frozen, dict) else None
    action_result: dict[str, object] = {
        "stage": "write",
        "retryable": False,
        "code": "UNKNOWN_COMMIT_RESULT",
        "status": "UNKNOWN",
    }
    if isinstance(submission_id, str) and submission_id:
        action_result["submission_id"] = submission_id
    apply_task_update(
        db,
        task,
        TaskUpdate(
            clear_waiting=True,
            error_code="UNKNOWN_COMMIT_RESULT",
            action_actor="SYSTEM",
            action_name="activity_commit_unknown",
            action_result=action_result,
        ),
    )
    now = business_now()
    fence = db.execute(
        update(AssistantTurn)
        .where(
            AssistantTurn.id == turn_id,
            AssistantTurn.status == "RUNNING",
            AssistantTurn.lease_owner == owner,
            AssistantTurn.lease_version == version,
        )
        .values(
            status="FAILED",
            lease_owner=None,
            lease_expires_at=None,
            last_error_code="UNKNOWN_COMMIT_RESULT",
            last_modified_time=now,
        )
        .execution_options(synchronize_session=False)
    )
    if fence.rowcount != 1:
        db.rollback()
        return
    db.execute(
        update(AssistantTask)
        .where(AssistantTask.id == task.id, AssistantTask.active_turn_id == turn_id)
        .values(active_turn_id=None)
        .execution_options(synchronize_session=False)
    )
    db.refresh(turn)
    add_event(
        db,
        turn,
        "error",
        _error_payload(
            db,
            turn,
            task,
            code="UNKNOWN_COMMIT_RESULT",
            stage="write",
            retryable=False,
            message=ACTIVITY_COMMIT_UNKNOWN_MESSAGE,
            failure_origin=None,
            started_at=started_at,
            finished_at=now,
        ),
    )
    db.commit()


def _run_turn(turn_id: int, factory: sessionmaker[Session] | None) -> None:
    try:
        asyncio.run(execute_turn(turn_id, factory=factory))
    except Exception:
        logger.exception("Assistant turn %s runner failed", turn_id)


def schedule_turn(turn_id: int, *, factory: sessionmaker | None = None) -> None:
    global _runner
    with _runner_lock:
        if _runner is None:
            _runner = ThreadPoolExecutor(
                max_workers=max(1, get_settings().ASSISTANT_TURN_WORKERS), thread_name_prefix="assistant-turn"
            )
        runner = _runner
    try:
        runner.submit(_run_turn, turn_id, factory)
    except RuntimeError:
        # Shutting down: the turn stays PENDING and recovery claims it after restart.
        logger.info("Assistant turn %s left for recovery during shutdown", turn_id)


def stop_turn_runner() -> None:
    """Stop taking turns; queued ones stay PENDING for recovery, running ones finish on their own."""

    with _runner_lock:
        runner = _runner
    if runner is not None:
        runner.shutdown(wait=False, cancel_futures=True)


async def recover_turns(*, limit: int = 30) -> int:
    db = SessionLocal()
    try:
        now = business_now()
        ids = [
            row[0]
            for row in db.query(AssistantTurn.id)
            .filter(
                or_(
                    AssistantTurn.status == "PENDING",
                    (AssistantTurn.status == "RUNNING") & (AssistantTurn.lease_expires_at < now),
                )
            )
            .order_by(AssistantTurn.id)
            .limit(limit)
            .all()
        ]
        for turn_id in ids:
            turn = db.get(AssistantTurn, turn_id)
            task = db.get(AssistantTask, turn.task_id) if turn is not None else None
            if turn is not None and task is not None and close_overdue_turn(db, task, turn):
                continue
            schedule_turn(turn_id)
        return len(ids)
    finally:
        db.close()
