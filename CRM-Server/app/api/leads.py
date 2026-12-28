import json
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from datetime import timedelta
from typing import cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Query as OrmQuery
from sqlalchemy.orm import Session

from app.api.customers import convert_from_lead as customers_convert_from_lead
from app.core.database import SessionLocal, get_db
from app.core.deps import (
    check_lead_access,
    check_lead_delete_permission,
    check_lead_owner,
    get_current_active_user,
    get_current_user_team,
    require_permission,
)
from app.core.exceptions import ConflictException
from app.core.list_export import (
    LEADS_LIST_EXPORT_CATALOG,
    create_list_export_file,
    iter_batches,
    list_export_file_response,
    run_list_export_or_400,
)
from app.core.list_query import (
    ListQueryContext,
    enforce_owner_view_scope,
    optional_request_list_query,
    run_or_400,
    uses_unified_list_query,
)
from app.core.list_summary import execute_list_summary
from app.core.list_summary.catalogs import LEADS_SUMMARY_SPECS
from app.crud.customer import customer_crud
from app.crud.lead import lead_crud, lead_follow_up_crud
from app.crud.product_intent import ProductNotFoundError, product_intent_payload, product_intent_payloads_by_owner
from app.crud.team import team_crud
from app.crud.user import user_crud
from app.models.lead import Lead, LeadFollowUp, LeadProduct, LeadStatus
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.user import User
from app.schemas.command import CommandExecutionResponse, CommandResource
from app.schemas.common import PaginatedResponse
from app.schemas.customer import ConvertLeadToCustomer, ConvertResponse
from app.schemas.lead import (
    LeadAssignRequest,
    LeadBatchAssignRequest,
    LeadBatchClaimRequest,
    LeadBatchImportRequest,
    LeadBatchImportResponse,
    LeadBatchReturnRequest,
    LeadConversionResponse,
    LeadConvertRequest,
    LeadCreate,
    LeadDetailResponse,
    LeadFollowUpCreate,
    LeadFollowUpResponse,
    LeadListResponse,
    LeadMarkInvalidRequest,
    LeadResponse,
    LeadTrendResponse,
    LeadUpdate,
    OwnerInfo,
)
from app.schemas.lead_parse import LeadParseRequest
from app.schemas.list_export import LeadListExportRequest
from app.schemas.list_summary import LeadListSummaryRequest, ListSummaryResponse
from app.services.acquisition_source_service import (
    AcquisitionSourceError,
    build_source_info,
    get_by_id,
    map_sources_by_ids,
    resolve_public_ids_to_ids,
)
from app.services.ai_parser.factory import EntityAIParserFactory
from app.services.batch_transfer_service import (
    execute_lead_batch_assign,
    execute_lead_batch_claim,
    execute_lead_batch_return,
)
from app.services.command_execution_service import (
    CommandAlreadyInProgress,
    CommandIdempotencyConflict,
    CommandOperationConflict,
    command_execution_service,
    request_fingerprint,
)
from app.services.outbound_notification_job_service import outbound_notification_job_service
from app.services.owner_transfer_notification import queue_lead_assignment_notifications
from app.utils.time import business_now

router = APIRouter(prefix="/v1/leads", tags=["线索管理"])


LEAD_STATUS_LABELS = {
    LeadStatus.NEW: "新建",
    LeadStatus.FOLLOWING: "跟进中",
    LeadStatus.CONVERTED: "已转化",
    LeadStatus.INVALID: "无效",
}


def _build_lead_follow_up_response(
    follow_up: LeadFollowUp, lead_public_id: str, creator_info: OwnerInfo | None = None,
) -> LeadFollowUpResponse:
    return LeadFollowUpResponse(
        id=follow_up.id,
        lead_id=lead_public_id,
        content=follow_up.content,
        method=follow_up.method,
        next_follow_time=follow_up.next_follow_time,
        next_action=follow_up.next_action,
        creator_id=follow_up.creator_id,
        created_time=follow_up.created_time,
        creator_info=creator_info,
    )


def _lead_name_conflict_error(db: Session, lead_name: str, team_id: int) -> str | None:
    if lead_crud.get_by_name(db, lead_name, team_id):
        return "线索名称已存在"
    if customer_crud.get_by_name(db, lead_name, team_id):
        return "该名称已存在客户\uff0c请直接在客户下跟进"
    return None


def _ensure_lead_name_available(db: Session, lead_name: str, team_id: int) -> None:
    error = _lead_name_conflict_error(db, lead_name, team_id)
    if error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error,
        )


def parse_filter_conditions(filters: str | None) -> list[object] | None:
    if not filters:
        return None

    try:
        parsed_filters = json.loads(filters)
        if isinstance(parsed_filters, dict):
            parsed_filters = parsed_filters.get("filters", [])
        if not isinstance(parsed_filters, list):
            raise ValueError("filters must be a list")
        return parsed_filters
    except (json.JSONDecodeError, ValueError):
        raise HTTPException(
            status_code=400,
            detail="筛选条件格式不正确"
        )


def _raise_source_error(exc: AcquisitionSourceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _lead_source_fields(db: Session, lead: Lead, source_map: dict | None = None) -> dict:
    source_row = None
    if lead.source_id:
        if source_map is not None:
            source_row = source_map.get(int(lead.source_id))
        else:
            source_row = get_by_id(db, lead.source_id, lead.team_id)
    current_name = source_row.name if source_row else (lead.source or "")
    return {
        "source": current_name,
        "source_info": build_source_info(source_row),
    }


def _build_lead_response(db: Session, lead: Lead) -> LeadResponse:
    payload = {
        "id": lead.public_id,
        "public_id": lead.public_id,
        "lead_name": lead.lead_name,
        "city": lead.city,
        "contact_name": lead.contact_name,
        "contact_phone": lead.contact_phone,
        "company_scale": lead.company_scale,
        "owner_id": lead.owner_id,
        "status": lead.status,
        "invalid_reason": lead.invalid_reason,
        "pool_id": lead.pool_id,
        "creator_id": lead.creator_id,
        "created_time": lead.created_time,
        "last_modified_time": lead.last_modified_time,
        "version": lead.version,
        **_lead_source_fields(db, lead),
        **product_intent_payload(lead.product_links),
    }
    return LeadResponse(**payload)


def _build_user_info_map(db: Session, user_ids: set[str]) -> dict[str, dict]:
    numeric_user_ids = [int(user_id) for user_id in user_ids if user_id and user_id.isdigit()]
    if not numeric_user_ids:
        return {}

    users = db.query(User).filter(User.id.in_(numeric_user_ids)).all()
    return {
        str(user.id): {
            "id": str(user.id),
            "name": user.name,
            "avatar_url": user.avatar_url,
        }
        for user in users
    }


def _build_lead_list_responses(db: Session, leads: list) -> list[LeadListResponse]:
    owner_ids = {lead.owner_id for lead in leads if lead.owner_id}
    users_info = _build_user_info_map(db, owner_ids)
    source_map = map_sources_by_ids(
        db,
        leads[0].team_id,
        [lead.source_id for lead in leads],
    ) if leads else {}
    product_payloads = product_intent_payloads_by_owner(
        db,
        link_model=LeadProduct,
        owner_fk="lead_id",
        owner_ids=[lead.id for lead in leads],
    )
    empty_product_payload = product_intent_payload([])

    result = []
    for lead in leads:
        lead_dict = {
            "id": lead.public_id,
            "public_id": lead.public_id,
            "lead_name": lead.lead_name,
            **_lead_source_fields(db, lead, source_map),
            "city": lead.city,
            "contact_name": lead.contact_name,
            "contact_phone": lead.contact_phone,
            "company_scale": lead.company_scale,
            "owner_id": lead.owner_id,
            "status": lead.status,
            "invalid_reason": lead.invalid_reason,
            "pool_id": lead.pool_id,
            "creator_id": lead.creator_id,
            "created_time": lead.created_time,
            "last_modified_time": lead.last_modified_time,
            "version": lead.version,
            "owner_info": users_info.get(lead.owner_id) if lead.owner_id else None,
            **product_payloads.get(lead.id, empty_product_payload),
        }
        result.append(LeadListResponse(**lead_dict))

    return result


def _lead_export_row(item: LeadListResponse) -> dict[str, object]:
    return {
        "public_id": item.public_id,
        "lead_name": item.lead_name,
        "owner": item.owner_info.name if item.owner_info else None,
        "contact_name": item.contact_name,
        "contact_phone": item.contact_phone,
        "source": item.source_info.name if item.source_info else item.source,
        "product_name": item.product_name,
        "city": item.city,
        "company_scale": item.company_scale,
        "status": LEAD_STATUS_LABELS[item.status],
        "created_time": item.created_time,
    }


def _iter_lead_export_rows(
    stream: Iterable[Lead], projection_session_factory: Callable[[], Session] = SessionLocal,
) -> Iterator[dict[str, object]]:
    for batch in iter_batches(stream, 500):
        projection_db = projection_session_factory()
        try:
            for item in _build_lead_list_responses(projection_db, batch):
                yield _lead_export_row(item)
        finally:
            projection_db.close()


@router.post(
    "/export",
    dependencies=[Depends(require_permission("lead:export"))],
    summary="导出线索列表",
    description="按当前筛选条件导出全部匹配线索为 Excel",
)
def export_leads(
    request: LeadListExportRequest,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    from app.crud.permission import permission_crud

    permission_codes = {
        p.code
        for p in permission_crud.get_user_permissions(db, current_user.id, team_id)
    }
    has_view_all = "lead:view:all" in permission_codes
    owner_id = enforce_owner_view_scope(
        request.filters,
        current_user_id=str(current_user.id),
        has_view_all=has_view_all,
        permission_detail="只能查看自己负责的线索\uff0c或需要 lead:view:all 权限查看他人数据",
    )

    def _resolve_lead_export_query() -> OrmQuery[Lead]:
        if request.tab == "public":
            return lead_crud.build_public_list_query(
                db,
                team_id=team_id,
                search=request.search,
                filters=request.filters,
                sorts=request.sorts,
            )
        return lead_crud.build_list_query(
            db,
            team_id=team_id,
            owner_id=owner_id,
            search=request.search,
            filters=request.filters,
            sorts=request.sorts,
        )

    query = run_or_400(_resolve_lead_export_query)

    stream = query.enable_eagerloads(False).execution_options(stream_results=True).yield_per(500)
    rows = _iter_lead_export_rows(stream, projection_session_factory=SessionLocal)
    generated = run_list_export_or_400(lambda: create_list_export_file(
        catalog=LEADS_LIST_EXPORT_CATALOG,
        selected_keys=request.fields,
        rows=rows,
        file_stem=f"线索列表-{'公海线索' if request.tab == 'public' else '全部线索'}",
    ))
    return list_export_file_response(generated)


@router.post(
    "/summary",
    response_model=ListSummaryResponse,
    summary="汇总线索列表统计指标",
    description="按当前筛选条件统计全部匹配线索的列汇总指标",
)
def summarize_leads(
    payload: LeadListSummaryRequest,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ListSummaryResponse:
    from app.crud.permission import permission_crud

    permission_codes = {
        p.code
        for p in permission_crud.get_user_permissions(db, current_user.id, team_id)
    }
    if payload.tab == "public":
        if not (permission_codes & {"lead:view:own", "lead:view:all", "lead:claim"}):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有权限查看公海线索汇总",
            )
    elif not (permission_codes & {"lead:view:own", "lead:view:all"}):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="没有权限查看线索列表汇总",
        )
    has_view_all = "lead:view:all" in permission_codes
    owner_id = enforce_owner_view_scope(
        payload.filters,
        current_user_id=str(current_user.id),
        has_view_all=has_view_all,
        permission_detail="只能查看自己负责的线索，或需要 lead:view:all 权限查看他人数据",
    )

    def _resolve_lead_summary_query() -> OrmQuery[Lead]:
        if payload.tab == "public":
            return lead_crud.build_public_list_query(
                db,
                team_id=team_id,
                search=payload.search,
                filters=payload.filters,
                sorts=[],
            )
        return lead_crud.build_list_query(
            db,
            team_id=team_id,
            owner_id=owner_id,
            search=payload.search,
            filters=payload.filters,
            sorts=[],
        )

    query = run_or_400(_resolve_lead_summary_query)
    return execute_list_summary(
        db,
        query,
        context=ListQueryContext(db=db, team_id=team_id, current_user_id=owner_id),
        specs=LEADS_SUMMARY_SPECS,
    )


@router.post(
    "/parse",
    summary="AI 解析线索信息",
    description="AI 解析线索信息\uff08SSE 流式响应\uff09\uff0c解析结果回填表单\uff0c不创建线索",
)
async def parse_lead_info(
    request: LeadParseRequest,
    current_user: User = Depends(get_current_active_user),
    team_id: int = Depends(get_current_user_team),
):
    """
    AI 解析线索信息\uff08SSE 流式响应\uff09

    SSE 事件类型\uff1a
    - status: 状态更新
    - content: AI 思考过程片段
    - parsed: 解析结果\uff08lead_info 含 source_public_id / product_public_id\uff09
    - error: 错误
    """
    parser = EntityAIParserFactory.get_parser("lead")
    if not parser:
        raise HTTPException(status_code=500, detail="Parser not found")

    async def generate_sse() -> AsyncIterator[str]:
        db = SessionLocal()
        try:
            async for event in parser.parse_stream(db, request.content, team_id):
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'event': 'error', 'message': f'AI 解析失败：{e!s}'}, ensure_ascii=False)}\n\n"
        finally:
            db.close()

    return StreamingResponse(
        generate_sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/",
    response_model=LeadResponse | CommandExecutionResponse,
    dependencies=[Depends(require_permission("lead:create"))],
    status_code=status.HTTP_201_CREATED,
    summary="创建线索",
    description="创建新的线索",
)
def create_lead(
    lead: LeadCreate,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> LeadResponse | CommandExecutionResponse:
    """Create a lead; a request that names an operation records its outcome for a later query (CRM-306).

    With command headers the lead and the command record commit together, so a retry that lost its
    response reads the first result instead of creating a second lead. Without them the response keeps
    its historical shape for existing scripts.
    """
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

    execution = None
    if operation_id is not None or idempotency_key is not None:
        try:
            execution, replay = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="LEAD_CREATE",
                resource_type="LEAD",
                operation_id=operation_id,
                idempotency_key=idempotency_key,
                fingerprint=request_fingerprint({"lead": lead.model_dump(mode="json")}),
                correlation_id=correlation_id,
            )
        except CommandIdempotencyConflict as exc:
            db.rollback()
            # The key already landed another request: name that operation so the caller reads its result back.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"operation_id": exc.operation_id, "message": str(exc)},
            ) from exc
        except CommandAlreadyInProgress as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail={"operation_id": str(exc), "message": "线索创建正在处理中\uff0c请查询操作结果"},
            ) from exc
        except CommandOperationConflict as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if replay:
            # The first attempt's outcome, whatever it was; never a second lead.
            db.rollback()
            return CommandExecutionResponse.model_validate(command_execution_service.to_response_payload(execution))
    # A replay answers from the record; only a request that will write is checked for a taken name.
    try:
        _ensure_lead_name_available(db, lead.lead_name, team_id)
    except HTTPException:
        db.rollback()  # the pending command row begin() flushed leaves with the refusal
        raise

    response = None
    try:
        created = lead_crud.create(db, lead, str(current_user.id), team_id, commit=execution is None)
        if execution is not None:
            # The result a retry reads back is written in the same transaction as the lead.
            response = _build_lead_response(db, created)
            command_execution_service.succeed(
                db,
                execution,
                data=response.model_dump(mode="json"),
                resource=CommandResource(type="LEAD", public_id=str(created.public_id)),
                correlation_id=correlation_id,
            )
            db.commit()
    except AcquisitionSourceError as exc:
        db.rollback()
        _raise_source_error(exc)
    except ProductNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if execution is not None:
        return CommandExecutionResponse.model_validate(command_execution_service.to_response_payload(execution))
    return _build_lead_response(db, created)


@router.post(
    "/batch-import",
    dependencies=[Depends(require_permission("lead:import"))],
    response_model=LeadBatchImportResponse,
    summary="批量导入线索",
    description="批量导入线索\uff08最多100条\uff09",
)
def batch_import_leads(
    request: LeadBatchImportRequest,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    success_count = 0
    failed_count = 0
    failed_items = []

    for lead_data in request.leads:
        try:
            conflict_error = _lead_name_conflict_error(db, lead_data.lead_name, team_id)
            if conflict_error:
                failed_count += 1
                failed_items.append({
                    "lead_name": lead_data.lead_name,
                    "contact_phone": lead_data.contact_phone,
                    "error": conflict_error,
                })
                continue

            lead_crud.create(db, lead_data, str(current_user.id), team_id, import_by_name=True)
            success_count += 1
        except Exception as e:
            failed_count += 1
            failed_items.append({
                "lead_name": lead_data.lead_name,
                "contact_phone": lead_data.contact_phone,
                "error": str(e)
            })

    return LeadBatchImportResponse(
        total=len(request.leads),
        success=success_count,
        failed=failed_count,
        failed_items=failed_items
    )


@router.get(
    "/",
    response_model=PaginatedResponse[LeadListResponse],
    summary="查询线索列表",
    description="查询线索列表\uff0c支持多条件筛选和动态排序\uff0c返回负责人信息",
)
def get_leads(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    status: LeadStatus | None = Query(None, description="线索状态"),
    source_public_id: str | None = Query(None, description="获客来源对外ID\uff0c多个值用逗号分隔"),
    city: str | None = Query(None, description="所在城市"),
    keyword: str | None = Query(None, description="关键词搜索"),
    search: str | None = Query(None, description="统一搜索\uff0c可搜索线索名称、联系人或手机号"),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    owner_id: str | None = Query(None, description="按负责人ID筛选\uff08支持 me/my 表示当前用户\uff09"),
    order_by: str | None = Query(None, description="排序字段"),
    order_dir: str | None = Query(None, description="排序方向\uff08asc/desc\uff09"),
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    from app.crud.permission import permission_crud

    # 获取用户权限码
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有 view:all 权限
    has_view_all = "lead:view:all" in permission_codes

    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    if uses_unified_list_query(filters=parsed_filters, sorts=parsed_sorts):
        owner_id = enforce_owner_view_scope(
            parsed_filters or [],
            current_user_id=str(current_user.id),
            has_view_all=has_view_all,
            permission_detail="只能查看自己负责的线索\uff0c或需要 lead:view:all 权限查看他人数据",
        )
    else:
        if (
            owner_id is not None
            and owner_id not in ["me", "my"]
            and owner_id != str(current_user.id)
            and not has_view_all
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能查看自己负责的线索\uff0c或需要 lead:view:all 权限查看他人数据"
            )
        if owner_id in ["me", "my"]:
            owner_id = str(current_user.id)
        if owner_id is None and not has_view_all:
            owner_id = str(current_user.id)

    source_ids = None
    if source_public_id is not None:
        source_ids = resolve_public_ids_to_ids(db, team_id, _split_csv(source_public_id))

    leads, total = run_or_400(lambda: lead_crud.get_multi(
        db, team_id=team_id, skip=skip, limit=limit,
        status=status, source_ids=source_ids, city=city,
        owner_id=owner_id, keyword=keyword, search=search,
        filters=parsed_filters, sorts=parsed_sorts,
        order_by=order_by, order_dir=order_dir
    ))

    page = skip // limit + 1
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return PaginatedResponse[LeadListResponse](
        items=_build_lead_list_responses(db, leads),
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages
    )


@router.get("/statistics", summary="线索统计", description="获取线索统计数据")
def get_lead_statistics(
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    from app.crud.permission import permission_crud

    # 获取用户权限码
    user_permissions = permission_crud.get_user_permissions(db, current_user.id, team_id)
    permission_codes = {p.code for p in user_permissions}

    # 检查是否有 view:all 权限
    has_view_all = "lead:view:all" in permission_codes

    owner_id = None
    if not has_view_all:
        owner_id = str(current_user.id)

    return lead_crud.get_statistics(db, team_id, owner_id)


@router.post(
    "/batch/assign",
    response_model=CommandExecutionResponse,
    dependencies=[Depends(require_permission("lead:assign"))],
    summary="批量分配线索",
    description="批量将线索分配给指定负责人（单次上限 50 条），按条隔离校验并返回逐条回执。",
)
def batch_assign_leads(
    request: LeadBatchAssignRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_lead_batch_assign(
        db,
        team_id=team_id,
        current_user=current_user,
        request=request,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.post(
    "/batch/return",
    response_model=CommandExecutionResponse,
    dependencies=[Depends(require_permission("lead:return"))],
    summary="批量退回公海线索",
    description="批量将线索退回公海池（单次上限 50 条），按条校验权限与状态并返回逐条回执。",
)
def batch_return_leads(
    request: LeadBatchReturnRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_lead_batch_return(
        db,
        team_id=team_id,
        current_user=current_user,
        request=request,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.post(
    "/batch/claim",
    response_model=CommandExecutionResponse,
    dependencies=[Depends(require_permission("lead:claim"))],
    summary="公海线索批量领取",
    description="批量从公海领取线索至本人名下（单次上限 50 条），按条防重并返回逐条回执。",
)
def batch_claim_leads(
    request: LeadBatchClaimRequest,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_lead_batch_claim(
        db,
        team_id=team_id,
        current_user=current_user,
        request=request,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.get(
    "/{lead_id}",
    response_model=LeadDetailResponse,
    summary="获取线索详情",
    description="获取线索详情及跟进记录\uff0c返回负责人和创建人信息",
)
def get_lead(
    lead_id: str,
    lead = Depends(check_lead_access),
    db: Session = Depends(get_db)
):
    from sqlalchemy import text

    follow_ups = lead_follow_up_crud.get_by_lead_id(db, lead.id)

    owner_info = None
    if lead.owner_id:
        owner_data = db.execute(text("""
            SELECT id, name, avatar_url
            FROM users
            WHERE id = :owner_id
        """), {"owner_id": int(lead.owner_id)}).first()

        if owner_data:
            owner_info = {
                "id": str(owner_data[0]),
                "name": owner_data[1],
                "avatar_url": owner_data[2]
            }

    creator_info = None
    if lead.creator_id:
        creator_data = db.execute(text("""
            SELECT id, name, avatar_url
            FROM users
            WHERE id = :creator_id
        """), {"creator_id": int(lead.creator_id)}).first()

        if creator_data:
            creator_info = {
                "id": str(creator_data[0]),
                "name": creator_data[1],
                "avatar_url": creator_data[2]
            }

    enriched_follow_ups = []
    for follow_up in follow_ups:
        follow_up_dict = {
            "id": follow_up.id,
            "lead_id": lead.public_id,
            "content": follow_up.content,
            "method": follow_up.method,
            "next_follow_time": follow_up.next_follow_time,
            "next_action": follow_up.next_action,
            "creator_id": follow_up.creator_id,
            "created_time": follow_up.created_time,
            "creator_info": None
        }

        if follow_up.creator_id:
            creator_data = db.execute(text("""
                SELECT id, name, avatar_url
                FROM users
                WHERE id = :creator_id
            """), {"creator_id": int(follow_up.creator_id)}).first()

            if creator_data:
                follow_up_dict["creator_info"] = {
                    "id": str(creator_data[0]),
                    "name": creator_data[1],
                    "avatar_url": creator_data[2]
                }

        enriched_follow_ups.append(LeadFollowUpResponse(**follow_up_dict))

    lead_payload = {
        **lead.__dict__,
        "id": lead.public_id,
        "public_id": lead.public_id,
        **_lead_source_fields(db, lead),
        **product_intent_payload(lead.product_links),
    }
    return LeadDetailResponse(
        **lead_payload,
        follow_ups=enriched_follow_ups,
        owner_info=owner_info,
        creator_info=creator_info
    )


@router.put("/{lead_id}", response_model=LeadResponse, summary="编辑线索", description="更新线索信息")
def update_lead(
    lead_id: str,
    lead_update: LeadUpdate,
    lead = Depends(check_lead_owner),
    db: Session = Depends(get_db)
):
    try:
        updated = lead_crud.update(db, lead, lead_update)
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AcquisitionSourceError as exc:
        _raise_source_error(exc)
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_lead_response(db, updated)


@router.delete("/{lead_id}", response_model=LeadResponse, summary="删除线索", description="删除线索")
def delete_lead(
    lead_id: str,
    lead = Depends(check_lead_delete_permission),
    db: Session = Depends(get_db)
):
    try:
        return lead_crud.delete(db, lead.id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post(
    "/{lead_id}/claim",
    response_model=LeadResponse,
    dependencies=[Depends(require_permission("lead:claim"))],
    summary="领取线索",
    description="从公海领取线索",
)
async def claim_lead(
    lead_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    lead = lead_crud.get_by_public_id(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在或不属于当前团队"
        )

    if lead.owner_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该线索已被领取"
        )

    try:
        claimed_lead = lead_crud.claim(db, lead.id, str(current_user.id), team_id)
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    outbound_notification_job_service.queue_committed(
        db,
        team_id=team_id,
        event_type=OutboundNotificationEventType.LEAD_CLAIMED,
        business_type="LEAD",
        business_id=int(claimed_lead.id),
        recipient_user_ids=[current_user.id],
        actor_id=str(current_user.id),
        payload_json={"lead_name": lead.lead_name},
    )
    return _build_lead_response(db, claimed_lead)


@router.post(
    "/{lead_id}/assign",
    response_model=LeadResponse,
    dependencies=[Depends(require_permission("lead:assign"))],
    summary="分配线索",
    description="将线索分配给指定负责人",
)
async def assign_lead(
    lead_id: str,
    request: LeadAssignRequest,
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    target_user_id = int(request.owner_id)
    target_user = user_crud.get_by_id(db, target_user_id)
    if not target_user or not team_crud.is_member(db, team_id, target_user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="目标负责人不存在或不属于当前团队"
        )

    lead = lead_crud.get_by_public_id(db, lead_id, team_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线索不存在或不属于当前团队"
        )

    previous_owner_id = cast("str | None", lead.owner_id)
    try:
        assigned_lead = lead_crud.assign(db, lead.id, request.owner_id, team_id=team_id)
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    queue_lead_assignment_notifications(
        db,
        team_id=team_id,
        lead=lead,
        previous_owner_id=previous_owner_id,
        new_owner_id=request.owner_id,
        operator_id=current_user.id,
        operator_name=getattr(current_user, "name", None),
    )
    return _build_lead_response(db, assigned_lead)


@router.post(
    "/{lead_id}/return",
    response_model=LeadResponse,
    dependencies=[Depends(require_permission("lead:return"))],
    summary="退回线索",
    description="将线索退回公海",
)
def return_lead(
    lead_id: str,
    team_id: int = Depends(get_current_user_team),
    lead = Depends(check_lead_owner),
    db: Session = Depends(get_db)
):
    if lead.owner_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该线索已在公海中"
        )

    try:
        returned_lead = lead_crud.return_to_pool(db, lead.id, team_id)
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_lead_response(db, returned_lead)


@router.post(
    "/{lead_id}/follow-ups",
    dependencies=[Depends(require_permission("lead:follow_up:create"))],
    response_model=LeadFollowUpResponse,
    status_code=status.HTTP_201_CREATED,
    summary="添加跟进记录",
    description="为线索添加跟进记录",
)
def add_follow_up(
    lead_id: str,
    follow_up: LeadFollowUpCreate,
    team_id: int = Depends(get_current_user_team),
    lead = Depends(check_lead_owner),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    created = lead_follow_up_crud.create(db, follow_up, lead.id, str(current_user.id), team_id)
    return _build_lead_follow_up_response(created, lead.public_id)


@router.get(
    "/{lead_id}/follow-ups",
    response_model=list[LeadFollowUpResponse],
    summary="获取跟进记录",
    description="获取线索的跟进记录列表",
)
def get_follow_ups(
    lead_id: str,
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    lead = Depends(check_lead_access),
    db: Session = Depends(get_db)
):
    follow_ups = lead_follow_up_crud.get_by_lead_id(db, lead.id, skip, limit)
    return [_build_lead_follow_up_response(follow_up, lead.public_id) for follow_up in follow_ups]


@router.delete("/{lead_id}/follow-ups/{follow_up_id}", summary="删除跟进记录", description="删除线索的跟进记录")
def delete_follow_up(
    lead_id: str,
    follow_up_id: int,
    lead = Depends(check_lead_access),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    follow_up = lead_follow_up_crud.get_by_id(db, follow_up_id)
    if not follow_up:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="跟进记录不存在"
        )

    if follow_up.lead_id != lead.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="跟进记录不属于该线索"
        )

    if follow_up.creator_id != str(current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权删除此记录"
        )

    lead_follow_up_crud.delete(db, follow_up_id)
    return {"message": "删除成功"}


@router.post(
    "/{lead_id}/convert",
    dependencies=[Depends(require_permission("lead:convert"))],
    response_model=ConvertResponse,
    response_model_exclude_none=True,
    # Preserve the legacy endpoint's 200 response semantics while routing
    # the write through the canonical 201 command implementation.
    summary="线索转化\uff08兼容入口\uff09",
    description="兼容旧客户端的线索转化入口\uff1b实际执行统一转发至客户转化事务。",
    deprecated=True,
)
async def convert_lead(
    lead_id: str,
    request: LeadConvertRequest,
    team_id: int = Depends(get_current_user_team),
    lead=Depends(check_lead_owner),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> ConvertResponse:
    # Keep one canonical conversion implementation. This prevents the old
    # endpoint from changing only the lead status without creating the customer.
    # The canonical handler owns the converted/idempotency checks so retries of
    # an already committed command can resolve to the original outcome.
    return await customers_convert_from_lead(
        ConvertLeadToCustomer(
            lead_id=lead.public_id,
            account_name=request.customer_name,
            address=request.customer_address,
            contact_name=request.customer_contact_name,
            contact_phone=request.customer_contact_phone,
            industry=request.customer_industry,
            product_public_id=request.product_public_id,
        ),
        team_id=team_id,
        current_user=current_user,
        db=db,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.post(
    "/{lead_id}/mark-invalid",
    response_model=LeadResponse,
    summary="标记无效",
    description="将线索标记为无效\uff0c必须记录无效原因",
)
def mark_lead_invalid(
    lead_id: str,
    request_data: LeadMarkInvalidRequest,
    team_id: int = Depends(get_current_user_team),
    lead = Depends(check_lead_owner),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    if lead.status == LeadStatus.INVALID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该线索已标记为无效"
        )

    return _build_lead_response(
        db,
        lead_crud.mark_invalid(db, lead.id, request_data.reason, str(current_user.id), current_user.name, team_id),
    )


@router.get(
    "/public/list",
    response_model=PaginatedResponse[LeadResponse],
    summary="公海线索",
    description="获取公海中的线索列表\uff08团队公海池\uff09",
)
def get_public_leads(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    search: str | None = Query(None, description="统一搜索\uff0c可搜索线索名称、联系人或手机号"),
    order_by: str | None = Query(None, description="排序字段"),
    order_dir: str | None = Query(None, description="排序方向\uff08asc/desc\uff09"),
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    leads, total = run_or_400(lambda: lead_crud.get_public_leads(
        db,
        team_id,
        skip,
        limit,
        filters=parsed_filters,
        sorts=parsed_sorts,
        search=search,
        order_by=order_by,
        order_dir=order_dir
    ))
    page = skip // limit + 1
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return PaginatedResponse[LeadResponse](
        items=_build_lead_list_responses(db, leads),
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages
    )


analytics_router = APIRouter(prefix="/v1/analytics/leads", tags=["线索分析"])


@analytics_router.get(
    "/trend",
    response_model=list[LeadTrendResponse],
    summary="新增线索趋势",
    description="按时间统计新增线索数量",
)
def get_lead_trend(
    days: int = Query(30, ge=1, le=365, description="统计天数"),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    from sqlalchemy import func

    from app.models.lead import Lead

    start_date = business_now() - timedelta(days=days)

    results = db.query(
        func.date(Lead.created_time).label('date'),
        func.count(Lead.id).label('count')
    ).filter(
        Lead.created_time >= start_date
    ).group_by(
        func.date(Lead.created_time)
    ).order_by(
        func.date(Lead.created_time)
    ).all()

    return [
        LeadTrendResponse(
            date=str(result.date),
            count=result.count
        )
        for result in results
    ]


@analytics_router.get(
    "/conversion",
    response_model=list[LeadConversionResponse],
    summary="线索转化分析",
    description="统计各来源线索的转化率",
)
def get_lead_conversion(
    team_id: int = Depends(get_current_user_team),
    current_user = Depends(get_current_active_user),
    db: Session = Depends(get_db)
):
    results = lead_crud.get_conversion_stats(db, team_id)

    source_map = map_sources_by_ids(db, team_id, [result.source_id for result in results])
    payload = []
    for result in results:
        source_row = source_map.get(int(result.source_id)) if result.source_id is not None else None
        current_name = source_row.name if source_row else "未知"
        payload.append(
            LeadConversionResponse(
                source=current_name,
                source_public_id=source_row.public_id if source_row else None,
                source_name=current_name,
                total=result.total,
                converted=result.converted or 0,
                conversion_rate=round((result.converted or 0) / result.total * 100, 2) if result.total > 0 else 0
            )
        )
    return payload
