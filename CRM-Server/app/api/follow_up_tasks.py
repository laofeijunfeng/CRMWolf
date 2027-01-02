from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.core.database import SessionLocal, get_db
from app.core.deps import get_current_active_user, get_current_user_team, require_permission
from app.core.list_export import (
    FOLLOW_UP_TASKS_LIST_EXPORT_CATALOG,
    create_list_export_file,
    iter_batches,
    list_export_file_response,
    run_list_export_or_400,
)
from app.core.list_query import ListQueryContext, optional_request_list_query, run_or_400
from app.core.list_summary import execute_list_summary
from app.core.list_summary.catalogs import FOLLOW_UP_TASKS_SUMMARY_SPECS
from app.crud.permission import permission_crud
from app.crud.sales_commitment import (
    follow_up_task_confirmation_case_crud,
    follow_up_task_crud,
    follow_up_task_projection_run_crud,
    sales_commitment_crud,
)
from app.models.command_execution import CommandExecutionStatus
from app.models.sales_commitment import (
    FollowUpTaskConfirmationStatus,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskProjectionStatus,
    FollowUpTaskSourceType,
)
from app.schemas.command import CommandEffect, CommandNextAction, CommandResource
from app.schemas.list_export import FollowUpTaskListExportRequest
from app.schemas.list_summary import FollowUpTaskListSummaryRequest, ListSummaryResponse
from app.schemas.sales_commitment import (
    CollaborationTodoCreateRequest,
    CollaborationTodoUpdateRequest,
    FollowUpTaskConfirmationCaseItemResponse,
    FollowUpTaskConfirmationCaseListResponse,
    FollowUpTaskConfirmationPendingCountResponse,
    FollowUpTaskConfirmationResolveRequest,
    FollowUpTaskConfirmationResolveResponse,
    FollowUpTaskCustomerArrangementResponse,
    FollowUpTaskDetailResponse,
    FollowUpTaskListResponse,
    FollowUpTaskProjectionRunResponse,
    TodoAssigneeCandidatesResponse,
    TodoCompleteRequest,
    TodoCompleteResponse,
    TodoUrgentSummaryResponse,
)
from app.services.collaboration_todo_service import can_user_operate_task, collaboration_todo_service
from app.services.command_execution_service import (
    CommandAlreadyInProgress,
    CommandIdempotencyConflict,
    CommandOperationConflict,
    command_execution_service,
    request_fingerprint,
)
from app.services.entity_access_service import entity_access_service
from app.services.follow_up_task_confirmation_channel_service import (
    follow_up_task_confirmation_channel_service,
)
from app.services.follow_up_task_projection_service import follow_up_task_projection_service
from app.services.follow_up_task_query_service import (
    FOLLOW_UP_TASK_QUERY_STATUSES,
    follow_up_task_query_service,
)
from app.services.follow_up_task_reconciliation_evaluation_service import (
    FollowUpTaskReconciliationDecision,
    FollowUpTaskReconciliationTaskDecision,
)
from app.services.follow_up_task_transition_execution_service import (
    FollowUpTaskTransitionExecutionStatus,
    follow_up_task_transition_execution_service,
)
from app.services.follow_up_task_transition_observability_service import (
    follow_up_task_transition_observability_service,
)
from app.services.follow_up_task_transition_plan_service import (
    FollowUpTaskTransitionAction,
    FollowUpTaskTransitionActionType,
    FollowUpTaskTransitionPlan,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from sqlalchemy.orm import Session

    from app.models.sales_commitment import FollowUpTask, FollowUpTaskProjectionRun

router = APIRouter(prefix="/v1/follow-up-tasks", tags=["客户跟进任务"])
projection_router = APIRouter(prefix="/v1/follow-up-task-projection-runs", tags=["客户跟进任务投影"])
observability_router = APIRouter(prefix="/v1/follow-up-task-transition-observability", tags=["客户跟进任务观测"])

FOLLOW_UP_TASK_EXPORT_TAB_STEMS = {
    "all": "全部待办",
    "open": "待处理",
    "needs_confirm": "需确认",
    "assigned_by_me": "我派出的",
    "completed": "已完成",
    "cancelled": "已关闭",
}


def _follow_up_tracking_content(item: dict[str, Any]) -> str:
    title = str(item.get("title") or "").strip()
    if title:
        return title
    description = item.get("description")
    if isinstance(description, str) and description.strip():
        return description
    return "-"


def _follow_up_status_label(item: dict[str, Any]) -> str:
    status_value = item.get("status")
    if status_value == "COMPLETED":
        return "已完成"
    if status_value == "CANCELLED":
        return "已关闭"
    return "待处理"


def _follow_up_linked_entity_export_label(item: dict[str, Any]) -> str:
    linked = item.get("linked_entity")
    if not isinstance(linked, dict):
        customer = item.get("customer") if isinstance(item.get("customer"), dict) else None
        return str(customer.get("name") or "-") if customer else "-"
    entity_type = linked.get("entity_type")
    type_label = str(linked.get("entity_type_label") or "")
    display_label = str(linked.get("display_label") or "")
    customer_name = str(linked.get("customer_name") or "")
    if linked.get("can_view"):
        if entity_type == FollowUpTaskLinkedEntityType.CUSTOMER:
            return display_label or customer_name or "-"
        return f"{type_label} {display_label}".strip() or "-"
    if customer_name:
        return f"{type_label} · {customer_name}".strip(" ·")
    return type_label or "-"


def _follow_up_export_row(item: dict[str, Any]) -> dict[str, object]:
    customer = item.get("customer") if isinstance(item.get("customer"), dict) else None
    owner_info = item.get("owner_info") if isinstance(item.get("owner_info"), dict) else None
    creator_info = item.get("creator_info") if isinstance(item.get("creator_info"), dict) else None
    due_at = item.get("due_at")
    tracking_time = datetime.fromisoformat(due_at) if isinstance(due_at, str) and due_at else None
    task_kind_label = "协作待办" if item.get("task_kind") == FollowUpTaskKind.COLLABORATION else "客户跟进"
    return {
        "public_id": item.get("public_id"),
        "task_kind_label": task_kind_label,
        "business_type_label": item.get("business_type_label") or "客户跟进",
        "source_label": item.get("source_label"),
        "customer_name": customer.get("name") if customer else None,
        "product_name": customer.get("product_name") if customer else None,
        "linked_entity_label": _follow_up_linked_entity_export_label(item),
        "tracking_content": _follow_up_tracking_content(item),
        "owner_name": owner_info.get("name") if owner_info else None,
        "creator_name": creator_info.get("name") if creator_info else None,
        "status_label": _follow_up_status_label(item),
        "tracking_time": tracking_time,
    }
def _iter_follow_up_export_rows(
    stream: Iterable[FollowUpTask],
    team_id: int,
    user_id: int,
    projection_session_factory: Callable[[], Session] = SessionLocal,
) -> Iterator[dict[str, object]]:
    for batch in iter_batches(stream, 500):
        projection_db = projection_session_factory()
        try:
            for item in follow_up_task_query_service.build_task_payloads(
                projection_db,
                batch,
                team_id,
                user_id,
            ):
                yield _follow_up_export_row(item)
        finally:
            projection_db.close()



class FollowUpTaskTransitionRequest(BaseModel):
    action: str = Field(..., description="complete/cancel/postpone")
    proposed_due_at: str | None = Field(None, description="延期后的 ISO 时间")
    reason: str | None = Field(None, max_length=500, description="操作原因")


@router.get("", response_model=FollowUpTaskListResponse, summary="查询待办中心任务列表")
def list_follow_up_tasks(
    status_filter: str = Query("open", alias="status"),
    tab: str | None = Query(None, description="待办中心页签(优先于 status)"),
    due_window: str | None = Query(None),
    customer_id: str | None = Query(None, description="客户 public_id"),
    owner_scope: str = Query("mine", description="mine 只查当前 owner, customer 查客户范围"),
    task_kind: str = Query("all", description="兼容参数: all / follow_up / collaboration"),
    business_type: str | None = Query(None, description="中性业务类型筛选"),
    linked_entity_type: str | None = Query(None, description="关联单据类型"),
    linked_entity_id: str | None = Query(None, description="关联单据 ID"),
    journey_chain_id: str | None = Query(None, description="业务旅程交易链聚合 ID"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    search: str | None = Query(None, description="统一搜索, 可搜索客户或待办内容"),
    query_text: str | None = Query(None, description="按待办语义检索的自然语言描述"),
    retrieval_mode: str | None = Query(None, description="structured 或 semantic_filter"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskListResponse:
    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    effective_status = tab or status_filter
    try:
        payload = run_or_400(lambda: follow_up_task_query_service.list_tasks(
            db,
            team_id=team_id,
            user_id=current_user.id,
            status=effective_status,
            due_window=due_window,
            customer_public_id=customer_id,
            owner_scope=owner_scope,
            task_kind=task_kind,
            business_type=business_type,
            linked_entity_type=linked_entity_type,
            linked_entity_id=linked_entity_id,
            journey_chain_id=journey_chain_id,
            skip=skip,
            limit=limit,
            filters=parsed_filters,
            sorts=parsed_sorts,
            search=search,
            query_text=query_text,
            retrieval_mode=retrieval_mode,
        ))
        return FollowUpTaskListResponse.model_validate(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/urgent-summary",
    response_model=TodoUrgentSummaryResponse,
    summary="查询当前用户待办急项去重统计",
)
def get_todo_urgent_summary(
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> TodoUrgentSummaryResponse:
    payload = follow_up_task_query_service.get_urgent_summary(
        db,
        team_id=team_id,
        user_id=current_user.id,
    )
    return TodoUrgentSummaryResponse.model_validate(payload)


@router.get(
    "/assignee-candidates",
    response_model=TodoAssigneeCandidatesResponse,
    summary="查询关联单据协作待办可执行人候选分组",
)
def list_todo_assignee_candidates(
    entity_type: str = Query(..., description="关联单据类型"),
    entity_id: str = Query(..., description="关联单据 ID"),
    business_type: str | None = Query(None, description="业务类型(用于智能角色置顶)"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> TodoAssigneeCandidatesResponse:
    try:
        payload = entity_access_service.list_assignee_candidates(
            db,
            team_id=team_id,
            entity_type=entity_type,
            entity_identifier=entity_id,
            current_user_id=current_user.id,
            business_type=business_type,
        )
        return TodoAssigneeCandidatesResponse.model_validate(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "",
    response_model=FollowUpTaskDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建跨单据协作待办",
)
def create_collaboration_todo(
    payload: CollaborationTodoCreateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskDetailResponse:
    try:
        task = collaboration_todo_service.create(
            db,
            team_id=team_id,
            creator_user_id=current_user.id,
            payload=payload,
        )
        detail = follow_up_task_query_service.get_task_detail(
            db,
            team_id=team_id,
            user_id=current_user.id,
            task_public_id=task.public_id,
        )
        return FollowUpTaskDetailResponse.model_validate(detail)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/export",
    dependencies=[Depends(require_permission("follow_up_task:export"))],
    summary="导出待办中心列表",
    description="按当前筛选条件导出全部匹配待办任务为 Excel\uff0c严格按实时权限脱敏",
)
def export_follow_up_tasks(
    request: FollowUpTaskListExportRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    try:
        statuses = follow_up_task_query_service._normalize_status(request.tab)
        normalized_task_kind = follow_up_task_query_service._normalize_task_kind(request.task_kind)
        normalized_business_type = follow_up_task_query_service._normalize_business_type(request.business_type)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    query = run_or_400(lambda: follow_up_task_crud.build_for_owner_query(
        db,
        team_id=team_id,
        owner_id=str(current_user.id),
        statuses=statuses,
        due_window=request.due_window,
        task_kind=normalized_task_kind,
        business_type=normalized_business_type,
        needs_confirm=(request.tab == "needs_confirm"),
        assigned_by_me=(request.tab == "assigned_by_me"),
        include_assigned_by_me_in_terminal=(request.tab in {"completed", "cancelled"}),
        filters=request.filters,
        sorts=request.sorts,
        search=request.search,
    ))
    stream = query.enable_eagerloads(False).execution_options(stream_results=True).yield_per(500)
    rows = _iter_follow_up_export_rows(
        stream,
        team_id,
        current_user.id,
        projection_session_factory=SessionLocal,
    )
    generated = run_list_export_or_400(lambda: create_list_export_file(
        catalog=FOLLOW_UP_TASKS_LIST_EXPORT_CATALOG,
        selected_keys=request.fields,
        rows=rows,
        file_stem=f"待办中心列表-{FOLLOW_UP_TASK_EXPORT_TAB_STEMS.get(request.tab, '待处理')}",
    ))
    return list_export_file_response(generated)


@router.post(
    "/summary",
    response_model=ListSummaryResponse,
    summary="汇总待办中心列表统计指标",
    description="按当前筛选条件统计全部匹配待办任务的列汇总指标",
)
def summarize_follow_up_tasks(
    payload: FollowUpTaskListSummaryRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ListSummaryResponse:
    statuses = FOLLOW_UP_TASK_QUERY_STATUSES.get(payload.tab)
    owner_id = str(current_user.id)
    try:
        normalized_task_kind = follow_up_task_query_service._normalize_task_kind(payload.task_kind)
        normalized_business_type = follow_up_task_query_service._normalize_business_type(payload.business_type)
        customer = follow_up_task_query_service._resolve_visible_customer(
            db,
            team_id=team_id,
            user_id=current_user.id,
            public_id=payload.customer_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    query = run_or_400(lambda: follow_up_task_crud.build_for_owner_query(
        db,
        team_id=team_id,
        owner_id=owner_id,
        statuses=statuses,
        due_window=payload.due_window,
        customer_id=customer.id if customer is not None else None,
        task_kind=normalized_task_kind,
        business_type=normalized_business_type,
        needs_confirm=(payload.tab == "needs_confirm"),
        assigned_by_me=(payload.tab == "assigned_by_me"),
        include_assigned_by_me_in_terminal=(payload.tab in {"completed", "cancelled"}),
        filters=payload.filters,
        sorts=[],
        search=payload.search,
    ))
    return execute_list_summary(
        db,
        query,
        context=ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id),
        specs=FOLLOW_UP_TASKS_SUMMARY_SPECS,
    )
@router.get(
    "/confirmation-cases",
    response_model=FollowUpTaskConfirmationCaseListResponse,
    summary="查询我的待确认跟进任务",
)
def list_follow_up_task_confirmation_cases(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskConfirmationCaseListResponse:
    payload = follow_up_task_confirmation_channel_service.list_pending_cases(
        db,
        team_id=team_id,
        user_id=current_user.id,
        skip=skip,
        limit=limit,
    )
    return FollowUpTaskConfirmationCaseListResponse.model_validate(payload)


@router.get(
    "/confirmation-cases/pending-count",
    response_model=FollowUpTaskConfirmationPendingCountResponse,
    summary="查询我的待确认跟进任务数量",
)
def get_follow_up_task_confirmation_pending_count(
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskConfirmationPendingCountResponse:
    payload = follow_up_task_confirmation_channel_service.list_pending_cases(
        db,
        team_id=team_id,
        user_id=current_user.id,
        limit=1,
    )
    return FollowUpTaskConfirmationPendingCountResponse(count=int(payload["total"]))


@router.get(
    "/confirmation-cases/{case_id}",
    response_model=FollowUpTaskConfirmationCaseItemResponse,
    summary="查询我的待确认跟进任务详情",
)
def get_follow_up_task_confirmation_case(
    case_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskConfirmationCaseItemResponse:
    payload = follow_up_task_confirmation_channel_service.get_pending_case(
        db,
        team_id=team_id,
        user_id=current_user.id,
        case_public_id=case_id,
    )
    if payload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="待确认事项不存在")
    return FollowUpTaskConfirmationCaseItemResponse.model_validate(payload)


@router.post(
    "/confirmation-cases/{case_id}/resolve",
    response_model=FollowUpTaskConfirmationResolveResponse,
    summary="处理待确认跟进任务",
)
def resolve_follow_up_task_confirmation_case(
    case_id: str,
    request: FollowUpTaskConfirmationResolveRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskConfirmationResolveResponse:
    case = follow_up_task_confirmation_case_crud.get_by_public_id(db, case_id, team_id=team_id)
    if (
        case is None
        or case.owner_id != str(current_user.id)
        or case.status != FollowUpTaskConfirmationStatus.PENDING
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="待确认事项不存在")
    payload = follow_up_task_confirmation_channel_service.resolve_reply(
        db,
        team_id=team_id,
        user_id=current_user.id,
        case_public_id=case_id,
        reply_text=request.reply_text,
    )
    return FollowUpTaskConfirmationResolveResponse.model_validate(payload)


@router.get(
    "/customer-arrangements/{customer_id}",
    response_model=FollowUpTaskCustomerArrangementResponse,
    summary="查询客户当前跟进安排",
)
def get_customer_follow_up_arrangement(
    customer_id: str,
    limit: int = Query(20, ge=1, le=100),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskCustomerArrangementResponse:
    try:
        payload = follow_up_task_query_service.list_tasks(
            db,
            team_id=team_id,
            user_id=current_user.id,
            status="open",
            customer_public_id=customer_id,
            owner_scope="customer",
            task_kind="all",
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    payload["display_policy"] = {
        "surface": "customer_detail_current_follow_up_arrangement",
        "mode": "readonly",
        "task_state_source": "mysql",
        "id_policy": (
            "对外只返回 task/customer public_id\uff1b"
            "来源活动当前沿用既有客户活动内部ID路由\uff0c不作为任务展示字段。"
        ),
    }
    return FollowUpTaskCustomerArrangementResponse.model_validate(payload)


@router.get("/{task_id}", response_model=FollowUpTaskDetailResponse, summary="查询客户跟进任务详情")
def get_follow_up_task_detail(
    task_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskDetailResponse:
    try:
        payload = follow_up_task_query_service.get_task_detail(
            db,
            team_id=team_id,
            user_id=current_user.id,
            task_public_id=task_id,
        )
        return FollowUpTaskDetailResponse.model_validate(payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/{task_id}", response_model=FollowUpTaskDetailResponse, summary="编辑或改派协作待办")
def update_collaboration_todo(
    task_id: str,
    payload: CollaborationTodoUpdateRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskDetailResponse:
    try:
        collaboration_todo_service.update(
            db,
            team_id=team_id,
            actor_user_id=current_user.id,
            task_public_id=task_id,
            payload=payload,
        )
        detail = follow_up_task_query_service.get_task_detail(
            db,
            team_id=team_id,
            user_id=current_user.id,
            task_public_id=task_id,
        )
        return FollowUpTaskDetailResponse.model_validate(detail)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/{task_id}/complete",
    response_model=TodoCompleteResponse,
    summary="双路径完成待办(完成并记跟进 / 仅标记完成)",
)
def complete_follow_up_task_dual_path(
    task_id: str,
    payload: TodoCompleteRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> TodoCompleteResponse:
    try:
        task, activity_id, next_todo_public_id, granted_ids = collaboration_todo_service.complete_dual_path(
            db,
            team_id=team_id,
            actor_user=current_user,
            task_public_id=task_id,
            payload=payload,
        )
        detail = follow_up_task_query_service.get_task_detail(
            db,
            team_id=team_id,
            user_id=current_user.id,
            task_public_id=task.public_id,
        )
        return TodoCompleteResponse(
            task=FollowUpTaskDetailResponse.model_validate(detail),
            activity_id=activity_id,
            next_todo_public_id=next_todo_public_id,
            granted_collaborator_user_ids=granted_ids,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
@router.post("/{task_id}/transition", summary="手动更新客户跟进任务状态")
def transition_follow_up_task(
    task_id: str,
    payload: FollowUpTaskTransitionRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> dict[str, Any]:
    action_map = {
        "complete": FollowUpTaskTransitionActionType.COMPLETE,
        "cancel": FollowUpTaskTransitionActionType.CANCEL,
        "postpone": FollowUpTaskTransitionActionType.POSTPONE,
    }
    normalized_action = action_map.get(payload.action.lower())
    if normalized_action is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="action 只支持 complete/cancel/postpone")
    if normalized_action == FollowUpTaskTransitionActionType.POSTPONE and not payload.proposed_due_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="延期操作必须提供 proposed_due_at")

    if not isinstance(operation_id, str):
        operation_id = None
    elif not operation_id.strip() or len(operation_id.strip()) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    else:
        operation_id = operation_id.strip()
    if not isinstance(idempotency_key, str):
        idempotency_key = None
    elif not idempotency_key.strip() or len(idempotency_key.strip()) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")
    else:
        idempotency_key = idempotency_key.strip()
    if not isinstance(correlation_id, str):
        correlation_id = None

    task = follow_up_task_crud.get_by_public_id(db, task_id, team_id=team_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")
    if not can_user_operate_task(
        db,
        team_id=team_id,
        user_id=current_user.id,
        task=task,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权操作该待办")

    fingerprint = request_fingerprint({
        "task_public_id": task_id,
        "action": normalized_action,
        "proposed_due_at": payload.proposed_due_at,
        "reason": payload.reason or "manual_ui_transition",
    })
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            command_type="FOLLOW_UP_TASK_TRANSITION",
            resource_type="FOLLOW_UP_TASK",
            resource_public_id=task_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
        )
    except CommandIdempotencyConflict as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except CommandAlreadyInProgress as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"operation_id": str(exc), "message": "操作正在处理中\uff0c请查询操作结果"},
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if replay:
        db.rollback()
        replay_payload = command_execution_service.to_response_payload(execution)
        stored_data = replay_payload.get("data")
        if isinstance(stored_data, dict):
            return {**stored_data, "operation_id": execution.operation_id, "status": execution.status}
        return replay_payload

    plan = FollowUpTaskTransitionPlan(
        decision=FollowUpTaskReconciliationDecision(
            candidate_public_ids=(task_id,),
            task_decisions=(
                FollowUpTaskReconciliationTaskDecision(
                    decision=normalized_action,
                    confidence=1.0,
                    task_public_id=task_id,
                    proposed_due_at=payload.proposed_due_at,
                ),
            ),
        ),
        actions=(
            FollowUpTaskTransitionAction(
                action=normalized_action,
                task_public_id=task_id,
                confidence=1.0,
                executable=True,
                requires_confirmation=False,
                proposed_due_at=payload.proposed_due_at,
                reason=payload.reason or "manual_ui_transition",
            ),
        ),
        plan_source="manual_ui",
    )
    try:
        result = follow_up_task_transition_execution_service.execute_action(
            db,
            team_id=team_id,
            action=plan.actions[0],
            plan=plan,
            actor_id=str(current_user.id),
            expected_owner_id=str(current_user.id),
            skip_owner_check=True,
            commit=False,
        )
        if result.status != FollowUpTaskTransitionExecutionStatus.EXECUTED:
            command_execution_service.fail(
                db,
                execution,
                error_code=result.skip_reason or "TASK_TRANSITION_FAILED",
                error_message="任务状态未发生变化\uff0c请刷新后确认当前状态",
                retryable=False,
            )
            db.commit()
            response_status = (
                status.HTTP_400_BAD_REQUEST
                if result.skip_reason == "TASK_OWNER_MISMATCH"
                else status.HTTP_409_CONFLICT
            )
            raise HTTPException(status_code=response_status, detail=result.skip_reason or "任务状态更新失败")

        task_payload = follow_up_task_query_service.get_task_detail(
            db,
            team_id=team_id,
            user_id=current_user.id,
            task_public_id=task_id,
        )
        data = {"executed": True, "result": result.to_dict(), "task": task_payload}
        command_execution_service.succeed(
            db,
            execution,
            data=data,
            resource=CommandResource(type="FOLLOW_UP_TASK", public_id=task_id),
            effects=[CommandEffect(type="FOLLOW_UP_TASK", public_id=task_id, status="SYNCED")],
            next_actions=[CommandNextAction(id="view-task", label="查看追踪详情", kind="view-detail")],
            correlation_id=correlation_id,
        )
        db.commit()
        return {
            **data,
            "operation_id": execution.operation_id,
            "status": CommandExecutionStatus.SUCCEEDED,
        }
    except HTTPException:
        raise
    except Exception as exc:
        # The domain executor may have committed before an outer failure.  Do
        # not tell the user it is safe to repeat the write; persist UNKNOWN so
        # the client can query the original operation id instead.
        db.rollback()
        try:
            from app.models.command_execution import CommandExecution

            unknown = CommandExecution(
                operation_id=execution.operation_id,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="FOLLOW_UP_TASK_TRANSITION",
                resource_type="FOLLOW_UP_TASK",
                resource_public_id=task_id,
                idempotency_key=idempotency_key.strip() if idempotency_key else None,
                request_fingerprint=fingerprint,
                status=CommandExecutionStatus.UNKNOWN,
                error_code="OUTCOME_UNKNOWN",
                error_message="请求结果暂时无法确认\uff0c请查询操作结果",
                retryable=False,
                correlation_id=correlation_id,
                completed_time=business_now(),
            )
            db.add(unknown)
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"operation_id": execution.operation_id, "message": "请求结果暂时无法确认\uff0c请查询操作结果"},
        ) from exc


@projection_router.get(
    "/by-activity/{activity_id}",
    response_model=list[FollowUpTaskProjectionRunResponse],
    summary="按客户活动查询任务投影运行",
)
def list_projection_runs_by_activity(
    activity_id: int,
    limit: int = Query(50, ge=1, le=100),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[FollowUpTaskProjectionRunResponse]:
    _ensure_projection_debug_permission(db, team_id=team_id, user_id=current_user.id)
    rows, _ = follow_up_task_projection_run_crud.list_by_source(
        db,
        team_id=team_id,
        source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
        source_activity_id=activity_id,
        limit=limit,
    )
    return [_projection_run_response(db, run, team_id=team_id) for run in rows]


@projection_router.get(
    "/failed",
    response_model=list[FollowUpTaskProjectionRunResponse],
    summary="查询失败的任务投影运行",
)
def list_failed_projection_runs(
    limit: int = Query(50, ge=1, le=100),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[FollowUpTaskProjectionRunResponse]:
    _ensure_projection_debug_permission(db, team_id=team_id, user_id=current_user.id)
    rows, _ = follow_up_task_projection_run_crud.list_failed(
        db,
        team_id=team_id,
        source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
        limit=limit,
    )
    return [_projection_run_response(db, run, team_id=team_id) for run in rows]


@projection_router.post(
    "/{run_id}/retry",
    response_model=FollowUpTaskProjectionRunResponse,
    summary="重试失败的任务投影运行",
)
def retry_projection_run(
    run_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FollowUpTaskProjectionRunResponse:
    _ensure_projection_debug_permission(db, team_id=team_id, user_id=current_user.id)
    run = follow_up_task_projection_run_crud.get_by_public_id(db, run_id, team_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="投影运行不存在")
    if run.status != FollowUpTaskProjectionStatus.FAILED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="只能重试 FAILED 状态的投影运行")
    try:
        result = follow_up_task_projection_service.retry_projection_run(
            db,
            projection_run_id=run.id,
            actor_id=str(current_user.id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    retry_run = follow_up_task_projection_run_crud.get_by_id(db, result.projection_run_id, team_id)
    if retry_run is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="重试投影运行记录不存在")
    return _projection_run_response(db, retry_run, team_id=team_id)


@observability_router.get("/summary", summary="查询任务状态迁移观测汇总")
def get_transition_observability_summary(
    start_at: datetime | None = Query(None, description="统计开始时间\uff0c默认最近 7 天"),
    end_at: datetime | None = Query(None, description="统计结束时间\uff0c默认当前业务时间"),
    owner_scope: str = Query("team", description="team 查团队汇总\uff0cmine 只查当前用户 owner"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _ensure_projection_debug_permission(db, team_id=team_id, user_id=current_user.id)
    resolved_end_at = end_at or business_now()
    resolved_start_at = start_at or (resolved_end_at - timedelta(days=7))
    if resolved_start_at >= resolved_end_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="start_at 必须早于 end_at")
    if owner_scope not in {"team", "mine"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="owner_scope 只支持 team 或 mine")

    summary = follow_up_task_transition_observability_service.summarize(
        db,
        team_id=team_id,
        start_at=resolved_start_at,
        end_at=resolved_end_at,
        owner_id=str(current_user.id) if owner_scope == "mine" else None,
    )
    payload = summary.to_dict()
    payload["filters"] = {"owner_scope": owner_scope}
    return payload


def _ensure_projection_debug_permission(db: Session, *, team_id: int, user_id: int) -> None:
    permission_codes = {permission.code for permission in permission_crud.get_user_permissions(db, user_id, team_id)}
    if permission_codes.intersection(
        {
            "follow_up_task:view:all",
            "follow_up_task:operate:all",
        }
    ):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="缺少任务投影排查权限")


def _projection_run_response(
    db: Session, run: FollowUpTaskProjectionRun, *, team_id: int,
) -> FollowUpTaskProjectionRunResponse:
    return FollowUpTaskProjectionRunResponse.from_model(
        run,
        created_task_public_ids=follow_up_task_crud.list_public_ids_by_ids(
            db,
            team_id=team_id,
            task_ids=run.created_task_ids_json or [],
        ),
        updated_task_public_ids=follow_up_task_crud.list_public_ids_by_ids(
            db,
            team_id=team_id,
            task_ids=run.updated_task_ids_json or [],
        ),
        cancelled_task_public_ids=follow_up_task_crud.list_public_ids_by_ids(
            db,
            team_id=team_id,
            task_ids=run.cancelled_task_ids_json or [],
        ),
        created_commitment_public_ids=sales_commitment_crud.list_public_ids_by_ids(
            db,
            team_id=team_id,
            commitment_ids=run.created_commitment_ids_json or [],
        ),
        updated_commitment_public_ids=sales_commitment_crud.list_public_ids_by_ids(
            db,
            team_id=team_id,
            commitment_ids=run.updated_commitment_ids_json or [],
        ),
    )
