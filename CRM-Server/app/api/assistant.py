"""/v1/assistant routes: thin transport over the Agent 2.0 coordinator."""
# ruff: noqa: RUF001, B008

from __future__ import annotations

import asyncio
import logging
from datetime import date  # noqa: TC003 -- FastAPI Query runtime annotation.
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team, security
from app.crud import assistant_conversation as crud
from app.crud.assistant_conversation import ConversationConflict
from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_turn import AssistantTurn
from app.models.team import UserTeam
from app.schemas.assistant import (
    AssistantCapabilitiesView,
    AssistantTaskReconcileResponse,
    AssistantTaskView,
    AssistantTurnEventView,
    AssistantTurnView,
    CreateTaskRequest,
    PendingEntityDraftView,
    RetryTurnRequest,
    StopTurnResponse,
    SubmitInputRequest,
)
from app.schemas.assistant_conversation import (
    AssistantAttachmentUploadResponse,
    ConversationChoiceRequest,
    ConversationClarificationRequest,
    ConversationCommandRequest,
    ConversationEntryRetryRequest,
    ConversationFocusRequest,
    ConversationListResponse,
    ConversationPaginationRequest,
    ConversationReanswerRequest,
    ConversationRefinementRequest,
    ConversationRenameRequest,
    ConversationReply,
    ConversationRequestStatus,
    ConversationResumeRequest,
    ConversationStopRequest,
    ConversationStopResponse,
    ConversationSummary,
    ConversationTextRequest,
    ConversationView,
    PendingSummary,
)
from app.schemas.assistant_metric_request import (
    MetricRequestCreateRequest,
    MetricRequestDecisionRequest,
    MetricRequestView,
)
from app.schemas.assistant_settings import FeedbackRequest, FeedbackResponse
from app.schemas.assistant_trace import EntryTrace, TracesExportResponse
from app.schemas.assistant_uncovered import (
    UncoveredListResponse,
    UncoveredReason,
    UncoveredStatus,
    UncoveredTransitionRequest,
    UncoveredView,
    UncoveredWeekly,
)
from app.services.assistant.conversation import ConversationService
from app.services.assistant.coordinator import (
    AssistantCoordinator,
)
from app.services.assistant.loop.runner import QueryLoopRunner
from app.services.assistant.presentation import task_view
from app.services.assistant.turns import (
    AssistantRequestConflict,
    AssistantStateConflict,
    accept_create,
    accept_submit,
    events_after,
    replayed_create,
    reprocess_allowed,
    retry_owned_turn,
    schedule_turn,
    stop_turn,
)
from app.services.file_storage import (
    ASSISTANT_ATTACHMENT_ROOT,
    MAX_FILE_SIZE,
    FileStorageError,
    detect_image_mime,
    file_storage_service,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fastapi.security import HTTPAuthorizationCredentials
    from sqlalchemy.orm import Session

    from app.models.assistant_conversation import AssistantConversation
    from app.models.user import User
    from app.services.agent.bi.orchestrator import ProcessStepSnapshot

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/v1/assistant",
    tags=["CRM Sales Assistant"],
)

# Accepted conversation turns outlive their SSE stream (ADR 0011 §2); the loop keeps only weak references to
# tasks, so this set holds the strong one until the turn settles.
_STREAM_WORKERS: set[asyncio.Task[None]] = set()


def _build_coordinator() -> AssistantCoordinator:
    """Production CommitEngine assembly: structurer, gate, proposal planner, follow-up context, and writer."""

    from app.services.assistant.crm_proposal_commands import RealCRMProposalExecutor
    from app.services.assistant.follow_up_context import RealFollowUpContext
    from app.services.assistant.intake import RealKindStructurer
    from app.services.assistant.next_step import RealNextStepPlanner
    from app.services.assistant.quality_gate import QualityGate
    from app.services.assistant.real_writer import RealActivityWriter

    return AssistantCoordinator(
        structurer=RealKindStructurer(),
        writer=RealActivityWriter(),
        proposal_executor=RealCRMProposalExecutor(),
        quality_gate=QualityGate(),
        follow_up=RealFollowUpContext(),
        planner=RealNextStepPlanner(),
    )

_coordinator = _build_coordinator()


def _list_view(task: AssistantTask, db: Session) -> dict[str, object]:
    """Keep unreadable rows identifiable without exposing unvalidated stored JSON."""
    try:
        return task_view(task, db).model_dump(mode="json")
    except ValueError:
        # A null draft deliberately remains unreadable to the strict client row
        # parser, which counts/skips this row instead of losing the entire list.
        # Never return raw draft/waiting/authority JSON on this recovery path.
        return {
            "public_id": task.public_id,
            "status": task.status,
            "task_kind": task.task_kind,
            "goal": task.goal,
            "activity_kind": task.activity_kind,
            "draft": None,
            "waiting": None,
            "committed": [],
            "budget_steps": task.budget_steps,
            "budget_max_steps": task.budget_max_steps,
            "version": task.version,
            "last_modified_time": task.last_modified_time.isoformat() if task.last_modified_time else None,
            "processing_turn_id": None,
            "processing_turn_status": None,
            "reprocess_turn_id": None,
            "follow_up_disposition": None,
            "proposal_outcome": None,
            "reconciliation_required": True,
            "profile_proposals": None,
            "edits": None,
        }


def _owned_task(db: Session, *, team_id: int, user_id: int, public_id: str) -> AssistantTask:
    task = db.query(AssistantTask).filter_by(public_id=public_id).one_or_none()
    if task is None or task.team_id != team_id or task.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
    return task


def _conversation_for_task(db: Session, *, team_id: int, user_id: int, public_id: str | None) -> AssistantConversation:
    """The conversation a directly created task belongs to: the named one, else the owner's latest or first."""

    from app.crud import assistant_conversation as crud

    if public_id is not None:
        found = crud.owned_conversation(db, team_id=team_id, user_id=user_id, public_id=public_id)
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="这段对话不存在或已被删除")
        return found
    found = crud.latest_conversation(db, team_id=team_id, user_id=user_id)
    return found if found is not None else crud.create_conversation(db, team_id=team_id, user_id=user_id)


def _require_conversation(db: Session, *, team_id: int, user_id: int, public_id: str) -> AssistantConversation:
    conversation = crud.owned_conversation(db, team_id=team_id, user_id=user_id, public_id=public_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="这段对话不存在或已被删除")
    return conversation


@router.post("/tasks", response_model=AssistantTaskView, status_code=status.HTTP_201_CREATED)
async def create_task(
    request: CreateTaskRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTaskView:
    from app.crud.permission import permission_crud
    from app.services.assistant.capability_registry import entity_capability
    from app.services.customer_activity_access_policy import customer_activity_access_policy

    # The typed entry is gated the same way a nominated write is: the role's create right for an entity,
    # any customer follow-up right for an activity (ADR 0003 does not widen either).
    codes = frozenset(
        permission.code for permission in permission_crud.get_user_permissions(db, int(current_user.id), team_id)
    )
    if request.task_kind == "customer_activity":
        allowed = customer_activity_access_policy.can_record_any(
            db, team_id=team_id, user_id=int(current_user.id), permission_codes=codes
        )
    else:
        required = entity_capability(request.task_kind).create_permission
        allowed = required is None or required in codes
    if not allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="你没有新建这项记录的权限")
    try:
        task = replayed_create(
            db, team_id=team_id, user_id=current_user.id, key=request.client_request_id, goal=request.goal
        )
        if task is None:
            conversation = _conversation_for_task(
                db, team_id=team_id, user_id=current_user.id, public_id=request.conversation_id
            )
            task = accept_create(
                db,
                team_id=team_id,
                user_id=current_user.id,
                key=request.client_request_id,
                goal=request.goal,
                task_kind=request.task_kind,
                conversation_id=conversation.id,
            )
    except AssistantRequestConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return task_view(task, db)


@router.get("/tasks/{public_id}", response_model=AssistantTaskView)
def get_task(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTaskView:
    return task_view(_owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id), db)


@router.get("/tasks", response_model=list[dict[str, object]])
async def list_tasks(
    status_filter: str | None = None,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    """List this user's tasks, newest first, optionally by status."""

    query = db.query(AssistantTask).filter_by(team_id=team_id, user_id=current_user.id)
    if status_filter is not None:
        query = query.filter_by(status=status_filter)
    tasks = query.order_by(AssistantTask.id.desc()).limit(50).all()
    return [_list_view(task, db) for task in tasks]


@router.get("/pending-drafts", response_model=list[PendingEntityDraftView])
async def list_pending_drafts(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[PendingEntityDraftView]:
    """This user's unfinished direct-create drafts (「待补充」), most recently touched first."""

    from app.services.assistant.entity_tasks import pending_drafts

    return pending_drafts(db, team_id=team_id, user_id=current_user.id)


@router.get("/capabilities", response_model=AssistantCapabilitiesView)
async def get_capabilities(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantCapabilitiesView:
    """Role visibility only; object-level rights are still checked when the action is submitted."""

    from app.crud.permission import permission_crud
    from app.services.assistant.capability_registry import compile_capabilities

    compiled = compile_capabilities(
        permission.code for permission in permission_crud.get_user_permissions(db, int(current_user.id), team_id)
    )
    return AssistantCapabilitiesView.model_validate(
        {"team_id": team_id, "fingerprint": compiled.fingerprint, "actions": compiled.actions}
    )


@router.get("/tasks/latest/active", response_model=AssistantTaskView | None)
def latest_active_task(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTaskView | None:
    """The one in-flight task to resume in the UI, if any; parked drafts stay in 「待补充」."""

    task = (
        db.query(AssistantTask)
        .filter_by(team_id=team_id, user_id=current_user.id, status="ACTIVE")
        .filter(or_(AssistantTask.waiting_type.is_(None), AssistantTask.waiting_type != "ENTITY_DEFERRED"))
        .order_by(AssistantTask.id.desc())
        .first()
    )
    return task_view(task, db) if task is not None else None


class ChangeKindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=32)


@router.post("/tasks/{public_id}/change-kind", response_model=AssistantTaskView)
async def change_kind(
    public_id: str,
    request: ChangeKindRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTaskView:
    """Reset the activity kind and structured slots so the turn re-classifies.

    Only allowed before a committed activity and without a running turn.
    The next text submission re-runs classification with the new kind hint.
    """

    from app.services.assistant.task_operations import reset_activity_kind
    from app.services.assistant.task_state import InvalidTaskTransitionError, TaskStateConflictError

    if request.kind not in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="未知活动类型")
    task = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    try:
        updated = reset_activity_kind(db, task, request.kind)
        db.commit()
    except (TaskStateConflictError, InvalidTaskTransitionError) as exc:
        db.rollback()
        db.expire_all()
        latest = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STATE_CONFLICT",
                "message": str(exc),
                "task": task_view(latest, db).model_dump(mode="json"),
            },
        ) from exc
    return task_view(updated, db)


@router.post("/tasks/{public_id}/reconcile", response_model=AssistantTaskReconcileResponse)
def reconcile_task(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTaskReconcileResponse:
    """Deterministically reconcile an UNKNOWN_COMMIT_RESULT task via read-only readback."""
    from sqlalchemy.orm import sessionmaker

    from app.services.assistant.confirmation import RECONCILE_NOOP_MESSAGE, reconcile_unknown_activity
    from app.services.assistant.task_operations import activity_commit_is_unknown
    from app.services.assistant.task_state import TaskStateConflictError

    task = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    try:
        result = reconcile_unknown_activity(
            db,
            task,
            actor_type="USER",
            actor_id=int(current_user.id),
            reason="user_refresh",
        )
        if result.outcome in {"WRITTEN", "NOT_WRITTEN"}:
            db.commit()
            if result.followup_turn_id is not None:
                schedule_turn(
                    result.followup_turn_id,
                    factory=sessionmaker(bind=db.get_bind(), autoflush=False),
                )
    except TaskStateConflictError as exc:
        db.rollback()
        db.expire_all()
        latest = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
        if not activity_commit_is_unknown(latest):
            return AssistantTaskReconcileResponse(
                outcome="NOOP",
                task=task_view(latest, db),
                message=RECONCILE_NOOP_MESSAGE,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STATE_CONFLICT",
                "message": str(exc),
                "task": task_view(latest, db).model_dump(mode="json"),
            },
        ) from exc
    return AssistantTaskReconcileResponse(
        outcome=result.outcome,
        task=task_view(result.task, db),
        message=result.message,
        followup_turn_id=result.followup_turn_public_id,
    )


@router.get("/tasks/{public_id}/actions", response_model=list[dict[str, object]])
async def list_task_actions(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    """Append-only action log of one owned task, oldest first."""

    task = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    actions = db.query(AssistantAction).filter_by(task_id=task.id).order_by(AssistantAction.id.asc()).all()
    return [
        {
            "actor": action.actor,
            "action": action.action,
            "input": action.input_json,
            "result": action.result_json,
            "event_type": action.event_type,
            "event_key": action.event_key,
            "correlation_id": action.correlation_id,
            "created_time": action.created_time.isoformat(),
        }
        for action in actions
    ]


@router.get("/unknown-commands", response_model=list[dict[str, object]])
async def list_unknown_commands(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    """Owner-scoped unresolved claims; team operators also see CLAIMED within their team."""

    from app.crud.permission import permission_crud
    from app.services.assistant.proposals import list_unresolved_command_claims

    permission_codes = {
        permission.code for permission in permission_crud.get_user_permissions(db, int(current_user.id), team_id)
    }
    if "assistant:commands:reconcile:team" in permission_codes:
        return list_unresolved_command_claims(db, team_id=team_id, include_claimed=True)
    from fastapi import HTTPException, status

    membership = (
        db.query(UserTeam.id).filter(UserTeam.user_id == int(current_user.id), UserTeam.team_id == team_id).first()
    )
    if membership is not None:
        # Team members see their own unresolved commands only (TRD §7.1).
        return list_unresolved_command_claims(db, team_id=team_id, owner_user_id=int(current_user.id))
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="没有核对助手命令的权限")


class CommandAdjudicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["SUCCEEDED", "REJECTED"]
    reason: str = Field(min_length=1)


@router.post("/unknown-commands/{action_public_id}/adjudicate", response_model=dict[str, object])
async def adjudicate_unknown_command(
    action_public_id: str,
    payload: CommandAdjudicationRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Operator-only readback; no target-service write or retry is permitted."""

    from app.crud.permission import permission_crud
    from app.services.assistant.proposals import adjudicate_proposal_claim
    from app.services.assistant.task_state import TaskStateConflictError

    permission_codes = {
        permission.code for permission in permission_crud.get_user_permissions(db, int(current_user.id), team_id)
    }
    if "assistant:commands:reconcile:team" not in permission_codes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="没有裁决助手命令的权限")

    action = (
        db.query(AssistantAction)
        .filter(
            AssistantAction.public_id == action_public_id,
            AssistantAction.team_id == team_id,
            AssistantAction.action.in_(("proposal_command_claim", "activity_commit_unknown")),
        )
        .one_or_none()
    )
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="命令记录不存在")

    if action.action == "activity_commit_unknown":
        from sqlalchemy.orm import sessionmaker

        from app.services.assistant.confirmation import reconcile_unknown_activity

        if (action.result_json or {}).get("status") in {"RECONCILED", "RECONCILED_NOT_WRITTEN"}:
            raise HTTPException(status_code=409, detail="该命令已结算，不可裁决。")
        task = db.query(AssistantTask).filter_by(id=action.task_id, team_id=team_id).one_or_none()
        if task is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
        try:
            result = reconcile_unknown_activity(
                db,
                task,
                actor_type="OPERATOR",
                actor_id=int(current_user.id),
                reason=payload.reason,
                expected_decision=payload.decision,
            )
            db.commit()
            if result.followup_turn_id is not None:
                schedule_turn(
                    result.followup_turn_id,
                    factory=sessionmaker(bind=db.get_bind(), autoflush=False),
                )
        except (TaskStateConflictError, ValueError) as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc) or "无法核对当前命令，结果仍待核对。") from exc
        return {
            "action_public_id": action_public_id,
            "status": payload.decision,
            "outcome": result.outcome,
            "task_public_id": result.task.public_id,
            "followup_turn_id": result.followup_turn_public_id,
        }

    if payload.decision == "REJECTED":
        # No durable producer can prove that an unresolved claim never entered CRM.
        raise HTTPException(status_code=409, detail="没有确定未执行的证据，结果仍待核对。")
    try:
        await adjudicate_proposal_claim(db, action, operator_id=int(current_user.id), reason=payload.reason)
        db.commit()
    except (TaskStateConflictError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="无法核对当前命令，结果仍待核对。") from exc
    return {"action_public_id": action_public_id, "status": payload.decision}


@router.get("/tasks/{public_id}/turns/{turn_id}", response_model=AssistantTurnView)
def read_turn(
    public_id: str,
    turn_id: str,
    after_seq: int = 0,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTurnView:
    task = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    turn = (
        db.query(AssistantTurn)
        .filter_by(
            public_id=turn_id,
            task_id=task.id,
            team_id=team_id,
            user_id=current_user.id,
        )
        .one_or_none()
    )
    if turn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="轮次不存在")
    from app.services.assistant.turns import close_overdue_turn

    if close_overdue_turn(db, task, turn):
        db.refresh(turn)
        db.refresh(task)
    return AssistantTurnView.model_validate(
        {
            "turn_id": turn.public_id,
            "status": turn.status,
            "lease_version": turn.lease_version,
            "reprocess_allowed": reprocess_allowed(db, task, turn),
            "events": [
                AssistantTurnEventView(seq=event.seq, event=event.event, data=event.data_json)
                for event in events_after(db, turn_id=turn.id, seq=max(after_seq, 0))
            ],
            "task": task_view(task, db),
        }
    )


@router.post("/tasks/{public_id}/turns/{turn_id}/retry", response_model=AssistantTurnView)
def retry_turn(
    public_id: str,
    turn_id: str,
    request: RetryTurnRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> AssistantTurnView:
    result = retry_owned_turn(
        db,
        team_id=team_id,
        user_id=int(current_user.id),
        task_public_id=public_id,
        turn_public_id=turn_id,
        expected_lease_version=request.expected_lease_version,
    )
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="轮次不存在")
    task, turn, restarted = result
    if restarted:
        from sqlalchemy.orm import sessionmaker

        schedule_turn(turn.id, factory=sessionmaker(bind=db.get_bind(), autoflush=False))
    return AssistantTurnView.model_validate(
        {
            "turn_id": turn.public_id,
            "status": turn.status,
            "lease_version": turn.lease_version,
            "reprocess_allowed": reprocess_allowed(db, task, turn),
            "events": [
                AssistantTurnEventView(seq=event.seq, event=event.event, data=event.data_json)
                for event in events_after(db, turn_id=turn.id, seq=request.after_seq)
            ],
            "task": task_view(task, db),
        }
    )


@router.post("/tasks/{public_id}/turns/{turn_id}/stop", response_model=StopTurnResponse)
def stop_task_turn(
    public_id: str,
    turn_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> StopTurnResponse:
    """Cancel an in-flight turn without cancelling the parent task; refuses during write phase."""
    task = _owned_task(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    try:
        stopped, reason = stop_turn(db, task=task, turn_public_id=turn_id)
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="轮次不存在") from exc
    db.refresh(task)
    return StopTurnResponse(stopped=stopped, reason=reason, task=task_view(task, db))


@router.post("/tasks/{public_id}/submit")
def submit_input(
    public_id: str,
    request: SubmitInputRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Accept and commit a turn before emitting any SSE bytes."""
    from app.services.assistant.events import encode_sse

    user_id = current_user.id
    task = _owned_task(db, team_id=team_id, user_id=user_id, public_id=public_id)
    try:
        turn, created = accept_submit(
            db,
            task=task,
            key=request.client_request_id,
            input_data=request.turn_input(),
            action_id=request.action_id,
            expected_version=request.expected_version,
        )
    except (AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        db.expire_all()
        latest = _owned_task(db, team_id=team_id, user_id=user_id, public_id=public_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STATE_CONFLICT" if isinstance(exc, AssistantStateConflict) else "REQUEST_CONFLICT",
                "message": str(exc),
                "task": task_view(latest, db).model_dump(mode="json"),
            },
        ) from exc
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
    if created:
        schedule_turn(turn.id, factory=factory)

    def poll(seq: int) -> tuple[list[tuple[int, str, dict[str, object]]], bool] | None:
        from app.services.assistant.turns import close_overdue_turn

        with factory() as stream_db:
            current = stream_db.get(AssistantTurn, turn.id)
            if current is None or current.team_id != team_id or current.user_id != user_id:
                return None
            task_row = stream_db.get(AssistantTask, current.task_id)
            if (
                task_row is not None
                and task_row.team_id == team_id
                and close_overdue_turn(stream_db, task_row, current)
            ):
                stream_db.refresh(current)
            emitted = events_after(stream_db, turn_id=current.id, seq=seq)
            return [(event.seq, event.event, event.data_json) for event in emitted], current.status in {
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
            }

    async def stream() -> AsyncIterator[str]:
        seq = 0
        while True:
            polled = await run_in_threadpool(poll, seq)
            if polled is None:
                return
            frames, finished = polled
            for next_seq, name, payload in frames:
                seq = next_seq
                yield encode_sse(name, payload)
            if finished:
                return
            await asyncio.sleep(0.1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


# Conversation endpoints intentionally retain the existing task submit transport:
# the service has already accepted its deterministic durable turn before SSE replay.
_conversation_service = ConversationService(loop_runner=QueryLoopRunner())
_required_attachment_file = File(..., description="销售助手图片附件（PNG/JPEG/WEBP，≤10MB）")


@router.post("/attachments", response_model=AssistantAttachmentUploadResponse)
async def upload_attachment(
    file: UploadFile = _required_attachment_file,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
) -> AssistantAttachmentUploadResponse:
    """Store one image under this team + user; the returned ref is the only file_url the text endpoint accepts."""
    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=422, detail="单张图片大小不能超过 10MB。")
    mime_type = detect_image_mime(content)
    if mime_type is None:
        raise HTTPException(status_code=422, detail="仅支持 PNG、JPEG、WEBP 格式图片。")
    file_name = file.filename or ""
    try:
        file_url = file_storage_service.save_assistant_attachment(
            team_id=team_id, user_id=int(current_user.id), filename=file_name, content=content
        )
    except FileStorageError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return AssistantAttachmentUploadResponse(
        file_url=file_url, file_name=file_name, mime_type=mime_type, size_bytes=len(content)
    )


@router.get("/attachments/{stored_name}")
def get_attachment(
    stored_name: str = Path(min_length=1, max_length=128),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
) -> Response:
    """Serve one user-owned image attachment; fail closed across teams, users, and traversal paths."""
    if stored_name in {".", ".."} or "/" in stored_name or "\\" in stored_name:
        raise HTTPException(status_code=404, detail="附件不存在或无权访问")
    file_url = f"{ASSISTANT_ATTACHMENT_ROOT}/{team_id}/{int(current_user.id)}/{stored_name}"
    if not file_storage_service.file_exists(file_url):
        raise HTTPException(status_code=404, detail="附件不存在或无权访问")
    try:
        full_path = file_storage_service.get_full_path(file_url)
        with open(full_path, "rb") as fp:
            content = fp.read()
    except (FileStorageError, OSError) as exc:
        raise HTTPException(status_code=404, detail="附件不存在或无权访问") from exc
    mime_type = detect_image_mime(content)
    if mime_type is None:
        raise HTTPException(status_code=404, detail="附件不存在或无权访问")
    return Response(content=content, media_type=mime_type, headers={"Cache-Control": "private, max-age=3600"})


def _require_owned_attachments(request: ConversationTextRequest, *, team_id: int, user_id: int) -> None:
    """Fail closed: every attachment must be a file this user uploaded and that still exists."""
    prefix = f"{ASSISTANT_ATTACHMENT_ROOT}/{team_id}/{user_id}/"
    for attachment in request.attachments:
        stored_name = attachment.file_url.removeprefix(prefix)
        if (
            stored_name == attachment.file_url
            or stored_name in {"", ".", ".."}
            or "/" in stored_name
            or "\\" in stored_name
            or not file_storage_service.file_exists(attachment.file_url)
        ):
            raise HTTPException(status_code=422, detail="附件不存在或无权使用")


@router.post("/conversation/open", response_model=ConversationView)
def open_conversation(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationView:
    return _conversation_service.open(db, team_id=team_id, user_id=int(current_user.id))


@router.get("/conversation", response_model=ConversationView)
def get_conversation(
    conversation_id: str = Query(min_length=1, max_length=64),
    before: int | None = None,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationView:
    try:
        return _conversation_service.read(
            db, team_id=team_id, user_id=int(current_user.id), conversation_id=conversation_id, before=before
        )
    except ConversationConflict as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.get("/conversation/requests/{client_request_id}", response_model=ConversationRequestStatus)
def get_conversation_request(
    client_request_id: str = Path(min_length=8, max_length=128),
    conversation_id: str = Query(min_length=1, max_length=64),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationRequestStatus:
    """Read-only: whether a request whose response was lost landed. Never resends it."""
    try:
        return _conversation_service.request_status(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=conversation_id,
            client_request_id=client_request_id,
        )
    except ConversationConflict as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/messages", response_model=ConversationReply)
async def conversation_text(
    request: ConversationTextRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    _require_owned_attachments(request, team_id=team_id, user_id=int(current_user.id))
    try:
        return await _conversation_service.submit_text(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            request=request,
            authorization=f"Bearer {credentials.credentials}",
        )
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/choices", response_model=ConversationReply)
async def conversation_choice(
    request: ConversationChoiceRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationReply:
    try:
        return await _conversation_service.choose(db, team_id=team_id, user_id=int(current_user.id), request=request)
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/commands", response_model=ConversationReply)
async def conversation_command(
    request: ConversationCommandRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationReply:
    try:
        return await _conversation_service.command(db, team_id=team_id, user_id=int(current_user.id), request=request)
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/entries/{entry_id}/retry", response_model=ConversationReply)
async def retry_conversation_entry(
    entry_id: str,
    request: ConversationEntryRetryRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    try:
        return await _conversation_service.retry_entry(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=request.conversation_id,
            entry_id=entry_id,
            expected_version=request.expected_version,
            authorization=f"Bearer {credentials.credentials}",
        )
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/entries/{entry_id}/stop", response_model=ConversationStopResponse)
def stop_conversation_entry(
    entry_id: str,
    request: ConversationStopRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationStopResponse:
    try:
        return ConversationStopResponse(
            stopped=_conversation_service.stop_entry(
                db,
                team_id=team_id,
                user_id=int(current_user.id),
                conversation_id=request.conversation_id,
                entry_id=entry_id,
            )
        )
    except ConversationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/entries/{entry_id}/feedback", response_model=FeedbackResponse)
def rate_conversation_entry(
    entry_id: str,
    request: FeedbackRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FeedbackResponse:
    """Rate one of the owner's read-only answers; whether it is shared follows the owner's saved preference."""

    from app.services.assistant import feedback

    try:
        return feedback.record(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=request.conversation_id,
            entry_id=entry_id,
            rating=request.rating,
            share_consent=request.share_consent,
        )
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/conversation/entries/{entry_id}/trace", response_model=EntryTrace)
def get_conversation_entry_trace(
    entry_id: str,
    conversation_id: str = Query(min_length=1, max_length=64),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> EntryTrace:
    """Read-only trace of one of the owner's entries: every step, tool call and model call of that turn."""

    try:
        return _conversation_service.entry_trace(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=conversation_id,
            entry_id=entry_id,
        )
    except ConversationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/resume", response_model=ConversationReply)
async def resume_conversation(
    request: ConversationResumeRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    try:
        return await _conversation_service.resume(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=request.conversation_id,
            authorization=f"Bearer {credentials.credentials}",
        )
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/focus", response_model=ConversationReply)
def conversation_focus(
    request: ConversationFocusRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationReply:
    try:
        return _conversation_service.focus(db, team_id=team_id, user_id=int(current_user.id), request=request)
    except ConversationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/pagination", response_model=ConversationReply)
async def conversation_pagination(
    request: ConversationPaginationRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    try:
        return await _conversation_service.paginate(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            request=request,
            authorization=f"Bearer {credentials.credentials}",
        )
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/messages/stream")
async def conversation_text_stream(
    request: ConversationTextRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> StreamingResponse:
    """Submit a conversation message and stream ProcessBlock progress frames over SSE."""
    from app.services.agent.ui.schemas import ProcessBlock, ProcessItem
    from app.services.assistant.events import encode_sse

    _require_owned_attachments(request, team_id=team_id, user_id=int(current_user.id))
    # The response outlives the request-scoped session (FastAPI closes `db` before streaming starts), so the
    # background task owns its own session on the same engine; reusing `db` would detach the entry and its
    # completion would never be written.
    factory = sessionmaker(bind=db.get_bind(), autoflush=False)
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue()

    async def on_step(steps: list[ProcessStepSnapshot]) -> None:
        if not steps:
            return
        block = ProcessBlock(
            id="b_process_1",
            type="process",
            title="查了什么",
            summary=f"查了 {len(steps)} 步",
            items=[
                # A loop step carries the exact item that will be persisted; legacy stage steps are rebuilt.
                ProcessItem.model_validate(step.item)
                if step.item is not None
                else ProcessItem(
                    key=step.key,
                    title=step.title,
                    status=step.status,
                    description=step.description,
                )
                for step in steps[:20]
            ],
        )
        await queue.put(("process", block.model_dump(mode="json")))

    async def on_accepted(entry_id: str, version: int) -> None:
        await queue.put(("accepted", {"entry_id": entry_id, "version": version}))

    async def run_turn() -> None:
        turn_db = factory()
        try:
            reply = await _conversation_service.submit_text(
                turn_db,
                team_id=team_id,
                user_id=int(current_user.id),
                request=request,
                authorization=f"Bearer {credentials.credentials}",
                on_step=on_step,
                on_accepted=on_accepted,
            )
            await queue.put(("reply", reply.model_dump(mode="json")))
        except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
            turn_db.rollback()
            await queue.put(("error", {"code": "CONFLICT", "message": str(exc)}))
        except Exception:
            turn_db.rollback()
            logger.exception("conversation_text_stream failed")
            await queue.put(("error", {"code": "INTERNAL_ERROR", "message": "处理失败，请重试。"}))
        finally:
            turn_db.close()
            await queue.put(None)

    worker = asyncio.create_task(run_turn())
    _STREAM_WORKERS.add(worker)
    worker.add_done_callback(_STREAM_WORKERS.discard)

    async def stream() -> AsyncIterator[str]:
        # A disconnect (the tab closing, or 「停止生成」 aborting the stream right after asking the server to
        # stop) does not cancel the accepted turn: ADR 0011 §2 「断流不取消已受理工作」. The turn finishes on
        # the server — with the stop flag set it closes as 「已停止」 — and the client reads the result back on
        # refresh. Cancelling here left the entry in ROUTING with the conversation busy.
        while True:
            item = await queue.get()
            if item is None:
                return
            event_name, payload = item
            yield encode_sse(event_name, payload)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.post("/conversation/reanswer", response_model=ConversationReply)
async def conversation_reanswer(
    request: ConversationReanswerRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    try:
        return await _conversation_service.reanswer(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            request=request,
            authorization=f"Bearer {credentials.credentials}",
        )
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/refinement", response_model=ConversationReply)
async def conversation_refinement(
    request: ConversationRefinementRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    from app.services.agent.bi.orchestrator import BIActionValidationError

    try:
        return await _conversation_service.refine(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            request=request,
            authorization=f"Bearer {credentials.credentials}",
        )
    except BIActionValidationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversation/clarification", response_model=ConversationReply)
async def conversation_clarification(
    request: ConversationClarificationRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> ConversationReply:
    from app.services.agent.bi.orchestrator import BIActionValidationError

    try:
        return await _conversation_service.clarify(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            request=request,
            authorization=f"Bearer {credentials.credentials}",
        )
    except BIActionValidationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except (ConversationConflict, AssistantRequestConflict, AssistantStateConflict) as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


def _require_metric_admin(db: Session, *, team_id: int, user_id: int) -> None:
    from app.crud.permission import permission_crud

    codes = {permission.code for permission in permission_crud.get_user_permissions(db, user_id, team_id)}
    if not codes & {"ai:manage", "system:config"}:
        raise HTTPException(status_code=403, detail="缺少指标登记处理权限")


@router.post("/metric-requests", response_model=MetricRequestView)
def create_metric_request(
    request: MetricRequestCreateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MetricRequestView:
    from app.services.assistant.metric_requests import view

    try:
        row = _conversation_service.create_metric_request(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            conversation_id=request.conversation_id,
            entry_id=request.entry_id,
            action_id=request.action_id,
        )
    except ConversationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc
    return view(row)


@router.get("/metric-requests", response_model=list[MetricRequestView])
def list_metric_requests(
    status: str | None = None,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[MetricRequestView]:
    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.metric_requests import list_for_team

    return list_for_team(db, team_id=team_id, status=status)


@router.get("/metric-requests/mine", response_model=list[MetricRequestView])
def list_my_metric_requests(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[MetricRequestView]:
    """The signed-in member's own requests in this team: status and outcome, never another member's."""

    from app.services.assistant.metric_requests import list_own

    return list_own(db, team_id=team_id, user_id=int(current_user.id))


@router.get("/traces/export", response_model=TracesExportResponse)
def export_assistant_traces(
    since: date | None = Query(default=None),
    until: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=128),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> TracesExportResponse:
    """Admin-only structured export of stored loop traces for offline aggregation (no user text or result rows)."""

    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.trace import export_team_traces

    try:
        return export_team_traces(db, team_id=team_id, since=since, until=until, limit=limit, cursor=cursor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/uncovered-questions", response_model=UncoveredListResponse)
def list_uncovered_questions(
    status: UncoveredStatus | None = Query(default=None),
    reason: UncoveredReason | None = Query(default=None),
    object_tag: str | None = Query(default=None, alias="object", max_length=96),
    field_tag: str | None = Query(default=None, alias="field", max_length=96),
    q: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> UncoveredListResponse:
    """Admin list of uncovered questions in this team, filterable by status, reason, object, field and search q."""

    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.uncovered_questions import (
        UncoveredQuestionError,
    )
    from app.services.assistant.uncovered_questions import (
        list_uncovered_questions as list_questions,
    )

    try:
        return list_questions(
            db,
            team_id=team_id,
            status=status,
            reason=reason,
            object_tag=object_tag,
            field_tag=field_tag,
            q=q,
            limit=limit,
            offset=offset,
        )
    except UncoveredQuestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/uncovered-questions/weekly", response_model=UncoveredWeekly)
def weekly_uncovered_questions(
    weeks: int = Query(default=12, ge=1, le=52),
    status: UncoveredStatus | None = Query(default=None),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> UncoveredWeekly:
    """Uncovered questions of this team per ISO week: counts and the model's own words, never the user's sentence."""

    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.uncovered_questions import (
        UncoveredQuestionError,
    )
    from app.services.assistant.uncovered_questions import (
        weekly_uncovered_questions as weekly,
    )

    try:
        return weekly(db, team_id=team_id, weeks=weeks, status=status)
    except UncoveredQuestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/uncovered-questions/{question_id}", response_model=UncoveredView)
def get_uncovered_question(
    question_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> UncoveredView:
    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.uncovered_questions import (
        UncoveredQuestionError,
    )
    from app.services.assistant.uncovered_questions import (
        get_uncovered_question as get_question,
    )

    try:
        return get_question(db, team_id=team_id, question_id=question_id)
    except UncoveredQuestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/uncovered-questions/{question_id}/transition", response_model=UncoveredView)
def transition_uncovered_question(
    question_id: int,
    request: UncoveredTransitionRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> UncoveredView:
    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.uncovered_questions import (
        UncoveredQuestionError,
    )
    from app.services.assistant.uncovered_questions import (
        transition_uncovered_question as transition_question,
    )

    try:
        return transition_question(
            db,
            team_id=team_id,
            question_id=question_id,
            admin_user_id=int(current_user.id),
            status=request.status,
            resolution_kind=request.resolution_kind,
            resolution_ref=request.resolution_ref,
            resolution_case=request.resolution_case,
            note=request.note,
        )
    except UncoveredQuestionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

@router.post("/metric-requests/{public_id}/approve", response_model=MetricRequestView)
def approve_metric_request(
    public_id: str,
    request: MetricRequestDecisionRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MetricRequestView:
    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.metric_requests import decide

    try:
        return decide(
            db,
            team_id=team_id,
            public_id=public_id,
            admin_user_id=int(current_user.id),
            approved=True,
            note=request.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/metric-requests/{public_id}/reject", response_model=MetricRequestView)
def reject_metric_request(
    public_id: str,
    request: MetricRequestDecisionRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MetricRequestView:
    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.metric_requests import decide

    try:
        return decide(
            db,
            team_id=team_id,
            public_id=public_id,
            admin_user_id=int(current_user.id),
            approved=False,
            note=request.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/metric-requests/{public_id}/retire", response_model=MetricRequestView)
def retire_metric_request(
    public_id: str,
    request: MetricRequestDecisionRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MetricRequestView:
    """Switch an approved caliber off with a reason; the assistant goes back to asking for that threshold."""

    _require_metric_admin(db, team_id=team_id, user_id=int(current_user.id))
    from app.services.assistant.metric_requests import retire

    try:
        return retire(
            db,
            team_id=team_id,
            public_id=public_id,
            admin_user_id=int(current_user.id),
            note=request.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.post("/conversations", response_model=ConversationSummary, status_code=status.HTTP_201_CREATED)
def create_conversation(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationSummary:
    """Start a conversation and return its history-list row.

    The latest empty conversation is reused instead of piling up blanks. A request body, if sent, is ignored.
    """

    return _conversation_service.create_conversation_summary(db, team_id=team_id, user_id=int(current_user.id))


@router.get("/conversations", response_model=ConversationListResponse)
def list_conversations(
    q: str = Query(default="", max_length=100),
    cursor: str | None = Query(default=None, max_length=80),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    """The owner's conversations, newest activity first; `q` matches titles and anything the owner said."""

    return _conversation_service.list_conversations(
        db, team_id=team_id, user_id=int(current_user.id), q=q, cursor=cursor
    )


@router.patch("/conversations/{public_id}", response_model=ConversationSummary)
def rename_conversation(
    public_id: str,
    request: ConversationRenameRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ConversationSummary:
    _require_conversation(db, team_id=team_id, user_id=int(current_user.id), public_id=public_id)
    try:
        return _conversation_service.rename_conversation(
            db,
            team_id=team_id,
            user_id=int(current_user.id),
            public_id=public_id,
            title=request.title,
            expected_version=request.expected_version,
        )
    except ConversationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc


@router.delete("/conversations/{public_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> Response:
    """Irreversible for the owner: unsent drafts are voided, written facts stay. Repeated deletes are 204."""

    conversation = crud.owned_conversation(db, team_id=team_id, user_id=int(current_user.id), public_id=public_id)
    if conversation is not None:
        try:
            _conversation_service.delete_conversation(
                db, team_id=team_id, user_id=int(current_user.id), public_id=public_id
            )
        except ConversationConflict as exc:
            db.rollback()
            raise HTTPException(status_code=getattr(exc, "status_code", 409), detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/pending-summary", response_model=PendingSummary)
def pending_summary(
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> PendingSummary:
    """Everything that still waits for this owner across their conversations; one source for every badge."""

    from app.services.assistant.pending_summary import build

    return build(db, team_id=team_id, user_id=int(current_user.id))
