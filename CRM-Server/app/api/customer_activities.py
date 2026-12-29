import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    check_customer_activity_permission,
    check_customer_view_permission,
    get_current_active_user,
    get_current_user_team,
    require_permission,
)
from app.crud.customer_activity import CustomerActivityJourneyNotFoundError, customer_activity_crud
from app.crud.sales_commitment import follow_up_task_crud
from app.models.customer_activity import CustomerActivity
from app.models.sales_commitment import FollowUpTaskProjectionTrigger
from app.schemas.customer_activity import (
    CustomerActivityAgentFinalizedCreate,
    CustomerActivityCreate,
    CustomerActivityCreateAndCompleteTrackingRequest,
    CustomerActivityCreateAndCompleteTrackingResponse,
    CustomerActivityDeleteImpactResponse,
    CustomerActivityResponse,
    MessageResponse,
    kind_infos,
)
from app.services.customer_activity_presenter import present_customer_activity
from app.services.customer_activity_write_service import (
    CustomerActivityFinalization,
    CustomerActivitySourceDeletedError,
    CustomerActivitySubmissionConflictError,
    CustomerActivitySubmissionSourceError,
    CustomerActivityWriteResult,
    customer_activity_write_service,
)
from app.services.follow_up_task_reconciliation_evaluation_service import (
    FollowUpTaskReconciliationDecision,
    FollowUpTaskReconciliationTaskDecision,
)
from app.services.follow_up_task_transition_execution_service import (
    FollowUpTaskTransitionExecutionStatus,
    follow_up_task_transition_execution_service,
)
from app.services.follow_up_task_transition_plan_service import (
    FollowUpTaskTransitionAction,
    FollowUpTaskTransitionActionType,
    FollowUpTaskTransitionPlan,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/customer-activities", tags=["客户活动"])


def _load_user_info(db: Session, user_id: str | None) -> dict[str, str | None] | None:
    if not user_id:
        return None
    try:
        numeric_user_id = int(user_id)
    except (TypeError, ValueError):
        return None
    user_data = db.execute(text("""
        SELECT id, name, avatar_url
        FROM users
        WHERE id = :user_id
    """), {"user_id": numeric_user_id}).first()
    if not user_data:
        return None
    return {
        "id": str(user_data[0]),
        "name": user_data[1],
        "avatar_url": user_data[2],
    }


def _build_activity_response(
    db: Session,
    activity: CustomerActivity,
    *,
    post_commit: dict[str, Any] | None = None,
    write_result: CustomerActivityWriteResult | None = None,
) -> CustomerActivityResponse:
    creator_info = _load_user_info(db, activity.creator_id)
    owner_info = _load_user_info(db, activity.owner_id)

    customer_info = None
    if activity.customer_id:
        customer_data = db.execute(text("""
            SELECT public_id, account_name
            FROM crm_customers
            WHERE id = :customer_id
        """), {"customer_id": activity.customer_id}).first()
        if customer_data:
            customer_info = {
                "id": customer_data[0],
                "public_id": customer_data[0],
                "account_name": customer_data[1],
            }

    original_lead_public_id = None
    if activity.original_lead_id:
        lead_data = db.execute(text("""
            SELECT public_id
            FROM crm_leads
            WHERE id = :lead_id
        """), {"lead_id": activity.original_lead_id}).first()
        original_lead_public_id = lead_data[0] if lead_data else None

    return present_customer_activity(
        activity,
        creator_info=creator_info,
        owner_info=owner_info,
        customer_info=customer_info,
        original_lead_public_id=original_lead_public_id,
        post_commit=post_commit,
        durable_work=_durable_work_response(write_result),
        created_todo_public_id=write_result.created_todo_public_id if write_result is not None else None,
        granted_collaborator_user_ids=(
            list(write_result.granted_collaborator_user_ids) if write_result is not None else None
        ),
    )

def _durable_work_response(write_result: CustomerActivityWriteResult | None) -> dict[str, Any] | None:
    if write_result is None:
        return None
    durable_work = {
        "activity_revision": write_result.activity_revision,
        "ai_job_public_id": write_result.ai_job.job_public_id if write_result.ai_job is not None else None,
        "post_commit_job_public_id": (
            write_result.post_commit_job.job_public_id if write_result.post_commit_job is not None else None
        ),
    }
    return durable_work



@router.get("/kinds", summary="客户活动分类元数据")
def get_activity_kinds():
    return [item.model_dump() for item in kind_infos()]


@router.post(
    "/{customer_id}",
    response_model=CustomerActivityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建客户活动",
)
async def create_activity(
    customer_id: str,
    activity: CustomerActivityCreate,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    customer = check_customer_activity_permission(customer_id, team_id, current_user, db)
    try:
        write_result = customer_activity_write_service.create_pending_from_form(
            db,
            obj_in=activity,
            customer_id=customer.id,
            creator_id=str(current_user.id),
            owner_id=str(current_user.id),
            team_id=team_id,
            operator_name=current_user.name,
        )
    except CustomerActivitySubmissionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except CustomerActivityJourneyNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    customer_activity_write_service.kick(write_result)
    return _build_activity_response(db, write_result.activity, write_result=write_result)


@router.post(
    "/{customer_id}/agent-finalized",
    response_model=CustomerActivityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建 Agent 已完成评估的客户活动",
)
def create_agent_finalized_activity(
    customer_id: str,
    activity: CustomerActivityAgentFinalizedCreate,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    customer = check_customer_activity_permission(customer_id, team_id, current_user, db)
    finalization = CustomerActivityFinalization(
        title=(activity.title or activity.source_content)[:255],
        content_json=activity.content_json or {"content": activity.title or activity.source_content},
        summary=activity.summary or activity.source_content[:200],
        next_action=activity.next_action,
        next_action_source=activity.next_action_source or ("AGENT" if activity.next_action else None),
        next_follow_time=activity.next_follow_time,
        next_follow_time_source=activity.next_follow_time_source or ("AGENT" if activity.next_follow_time else None),
        effectiveness_score=activity.effectiveness_score,
        effectiveness_is_valid=activity.effectiveness_is_valid,
        effectiveness_reason=activity.effectiveness_reason,
        effectiveness_detail_json=(
            json.dumps(activity.effectiveness_detail_json, ensure_ascii=False)
            if activity.effectiveness_detail_json
            else None
        ),
    )
    try:
        write_result = customer_activity_write_service.create_final_from_agent(
            db,
            obj_in=activity,
            finalization=finalization,
            customer_id=customer.id,
            creator_id=str(current_user.id),
            owner_id=str(current_user.id),
            team_id=team_id,
            operator_name=current_user.name,
            post_commit_trigger_type=FollowUpTaskProjectionTrigger.ACTIVITY_CREATED_DETERMINISTIC,
            actor_id=str(current_user.id),
        )
    except CustomerActivityJourneyNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    customer_activity_write_service.kick(write_result)
    return _build_activity_response(db, write_result.activity, write_result=write_result)


@router.post(
    "/{customer_id}/submit-and-complete-tracking",
    response_model=CustomerActivityCreateAndCompleteTrackingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="提交客户活动并完成追踪",
)
async def create_activity_and_complete_tracking(
    customer_id: str,
    payload: CustomerActivityCreateAndCompleteTrackingRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    customer = check_customer_activity_permission(customer_id, team_id, current_user, db)
    task = follow_up_task_crud.get_by_public_id(db, payload.task_public_id, team_id=team_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="追踪任务不存在")
    if task.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="追踪任务不属于当前客户")

    complete_action = FollowUpTaskTransitionAction(
        action=FollowUpTaskTransitionActionType.COMPLETE,
        task_public_id=payload.task_public_id,
        confidence=1.0,
        executable=True,
        requires_confirmation=False,
        reason="manual_ui_activity_submitted_and_task_completed",
    )
    complete_plan = FollowUpTaskTransitionPlan(
        decision=FollowUpTaskReconciliationDecision(
            candidate_public_ids=(payload.task_public_id,),
            task_decisions=(
                FollowUpTaskReconciliationTaskDecision(
                    decision=FollowUpTaskTransitionActionType.COMPLETE,
                    confidence=1.0,
                    task_public_id=payload.task_public_id,
                ),
            ),
        ),
        actions=(complete_action,),
        plan_source="manual_ui_activity_submission",
    )

    transition_result_holder: dict[str, object] = {}

    def complete_tracking_before_commit(_: CustomerActivityWriteResult) -> None:
        transition_result = follow_up_task_transition_execution_service.execute_action(
            db,
            team_id=team_id,
            action=complete_action,
            plan=complete_plan,
            actor_id=str(current_user.id),
            expected_owner_id=str(current_user.id),
            commit=False,
        )
        if transition_result.status != FollowUpTaskTransitionExecutionStatus.EXECUTED:
            raise ValueError(transition_result.skip_reason or "追踪任务状态更新失败")
        transition_result_holder["result"] = transition_result

    try:
        write_result = customer_activity_write_service.create_pending_from_form(
            db,
            obj_in=payload.activity,
            customer_id=customer.id,
            creator_id=str(current_user.id),
            owner_id=str(current_user.id),
            team_id=team_id,
            operator_name=current_user.name,
            before_commit=complete_tracking_before_commit,
        )
    except CustomerActivityJourneyNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    customer_activity_write_service.kick(write_result)
    return CustomerActivityCreateAndCompleteTrackingResponse(
        activity=_build_activity_response(db, write_result.activity, write_result=write_result),
        completed_task_public_id=payload.task_public_id,
    )



@router.get("/{customer_id}", response_model=list[CustomerActivityResponse], summary="查询客户活动列表")
def get_activities(
    customer_id: str,
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="每页记录数"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    customer = check_customer_view_permission(customer_id, team_id, current_user, db)
    activities, _ = customer_activity_crud.get_by_customer_id(
        db=db,
        customer_id=customer.id,
        team_id=team_id,
        skip=skip,
        limit=limit,
    )
    return [_build_activity_response(db, item) for item in activities]



@router.get(
    "/{activity_id}/delete-impact",
    response_model=CustomerActivityDeleteImpactResponse,
    summary="查询删除客户活动的影响数量(内部评论与衍生待办)",
)
def get_activity_delete_impact(
    activity_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> CustomerActivityDeleteImpactResponse:
    activity = customer_activity_crud.get_by_id(db, activity_id, team_id)
    if not activity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户活动不存在")
    check_customer_view_permission(activity.customer_id, team_id, current_user, db)
    comment_count, derived_todo_count = customer_activity_crud.get_delete_impact(
        db, activity_id=activity_id, team_id=team_id
    )
    return CustomerActivityDeleteImpactResponse(
        activity_id=activity_id,
        comment_count=comment_count,
        derived_todo_count=derived_todo_count,
    )

@router.delete(
    "/{activity_id}",
    response_model=MessageResponse,
    dependencies=[Depends(require_permission("customer:activity:delete"))],
    summary="删除客户活动",
)
def delete_activity(
    activity_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    activity = customer_activity_crud.get_by_id(db, activity_id, team_id)
    if not activity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户活动不存在")
    if activity.creator_id != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权删除此客户活动")
    check_customer_activity_permission(activity.customer_id, team_id, current_user, db)
    result = customer_activity_write_service.delete(
        db,
        activity=activity,
        actor_id=str(current_user.id),
    )
    customer_activity_write_service.kick_delete(result)
    return MessageResponse(message="删除成功")


@router.post(
    "/{activity_id}/retry-ai",
    response_model=CustomerActivityResponse,
    summary="重新触发客户活动 AI 整理",
)
def retry_activity_ai(
    activity_id: int,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    activity = customer_activity_crud.get_by_id(db, activity_id, team_id)
    if not activity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户活动不存在")
    check_customer_activity_permission(activity.customer_id, team_id, current_user, db)
    try:
        result = customer_activity_write_service.retry_ai_processing(
            db,
            activity_id=activity_id,
            team_id=team_id,
        )
    except CustomerActivitySourceDeletedError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (CustomerActivitySubmissionSourceError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    customer_activity_write_service.kick(result)
    return _build_activity_response(db, result.activity, write_result=result)
