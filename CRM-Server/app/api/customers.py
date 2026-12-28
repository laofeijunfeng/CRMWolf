import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date
from typing import Any, TypedDict, TypeVar, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query as OrmQuery
from sqlalchemy.orm import Session

from app.api.invoices import _invoice_title_response, _populate_application_info
from app.constants.operation_log_events import EventTypes
from app.core.database import SessionLocal, get_db
from app.core.deps import (
    check_customer_delete_permission,
    check_customer_right,
    check_customer_view_permission,
    customer_contract_owner_scope,
    get_current_active_user,
    get_current_user_team,
    get_view_scope,
    has_customer_right,
    require_permission,
    require_view_scope_user_id,
)
from app.core.exceptions import ConflictException, DuplicateRecordError
from app.core.list_export import (
    CUSTOMERS_LIST_EXPORT_CATALOG,
    create_list_export_file,
    iter_batches,
    list_export_file_response,
    run_list_export_or_400,
)
from app.core.list_query import (
    FilterCondition,
    SortCondition,
    enforce_owner_view_scope,
    optional_request_list_query,
    uses_unified_list_query,
)
from app.core.list_query.catalogs.customers import CUSTOMER_METRIC_FIELD_PERMISSIONS
from app.core.list_query.http import run_or_400 as _untyped_run_or_400
from app.core.list_query.license_status import classify_license_status, license_expiry_text
from app.core.list_query.types import ListQueryContext
from app.core.list_summary import execute_list_summary
from app.core.list_summary.catalogs import CUSTOMERS_SUMMARY_SPECS
from app.crud.contract import contract_crud
from app.crud.customer import contact_crud, customer_crud
from app.crud.customer_member import customer_member_crud
from app.crud.invoice import invoice_application_crud, invoice_title_crud
from app.crud.lead import lead_crud
from app.crud.product_intent import (
    EMPTY_CATALOG_MESSAGE,
    INACTIVE_PRODUCT_MESSAGE,
    MISSING_PRODUCT_MESSAGE,
    ProductNotFoundError,
    product_intent_payload,
    product_intent_payloads_by_owner,
)
from app.crud.team import team_crud
from app.crud.user import user_crud
from app.models.acquisition_source import AcquisitionSource
from app.models.command_execution import CommandExecutionStatus
from app.models.contract import Contract
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct, CustomerStatus
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.user import User
from app.schemas.acquisition_source import AcquisitionSourceInfo
from app.schemas.command import CommandEffect, CommandExecutionResponse, CommandNextAction, CommandResource
from app.schemas.common import PaginatedResponse
from app.schemas.contract import ContractListResponse, ContractStatusEnum
from app.schemas.customer import (
    ContactCreate,
    ContactResponse,
    ContactUpdate,
    ConvertLeadToCustomer,
    ConvertResponse,
    CustomerAssignmentPreviewResponse,
    CustomerAssignmentResult,
    CustomerAssignRequest,
    CustomerAssignResponse,
    CustomerBatchAssignRequest,
    CustomerBatchClaimRequest,
    CustomerBatchReturnRequest,
    CustomerClaimRequest,
    CustomerCreate,
    CustomerDetailResponse,
    CustomerIdentityResolutionResponse,
    CustomerIndustryOption,
    CustomerLicensePermanentError,
    CustomerLicenseSnapshotUpdate,
    CustomerLifecycleStatusUpdate,
    CustomerListResponse,
    CustomerLoseRequest,
    CustomerMemberCandidate,
    CustomerMemberCreate,
    CustomerMemberResponse,
    CustomerMemberUpdate,
    CustomerMemberUserInfo,
    CustomerResponse,
    CustomerReturnRequest,
    CustomerReturnResponse,
    CustomerStatusUpdate,
    CustomerTransferScope,
    CustomerUpdate,
    MessageResponse,
    StatisticsResponse,
    TrendResponse,
)
from app.schemas.invoice import InvoiceApplicationResponse, InvoiceTitleResponse
from app.schemas.list_export import CustomerListExportRequest
from app.schemas.list_summary import CustomerListSummaryRequest, ListSummaryResponse
from app.schemas.payment import PaymentPlanResponse
from app.services.acquisition_source_service import (
    AcquisitionSourceError,
    build_source_info,
    get_by_id,
    map_sources_by_ids,
    resolve_public_ids_to_ids,
)
from app.services.batch_transfer_service import (
    execute_customer_batch_assign,
    execute_customer_batch_claim,
    execute_customer_batch_return,
)
from app.services.command_execution_service import (
    CommandAlreadyInProgress,
    CommandIdempotencyConflict,
    CommandOperationConflict,
    command_execution_service,
    request_fingerprint,
)
from app.services.customer_activity_kinds import ACTIVITY_KIND_META
from app.services.customer_analysis_rollup import (
    CustomerAnalysisRollup,
    load_customer_analysis_rollups,
)
from app.services.customer_analysis_rules import NO, YES, PaymentHealth
from app.services.customer_derived_status import (
    CUSTOMER_DERIVED_STATUS_LABELS,
    CustomerLike,
    derive_customer_statuses_for_list,
)
from app.services.customer_identity_resolution_application_service import (
    customer_identity_resolution_application_service,
)
from app.services.customer_license import CustomerLicenseCards, format_license_details, load_customer_license_cards
from app.services.customer_lifecycle_post_commit_coordinator import (
    customer_lifecycle_post_commit_coordinator,
)
from app.services.customer_name_conflicts import customer_name_conflict_error
from app.services.customer_status_transition_service import (
    CustomerStatusTransitionError,
    customer_status_transition_service,
)
from app.services.operation_log_service import operation_log_service
from app.services.outbound_notification_job_service import outbound_notification_job_service
from app.services.owner_transfer_notification import queue_customer_transfer_notifications
from app.utils.time import business_now

router = APIRouter(prefix="/v1/customers", tags=["客户管理"])
logger = logging.getLogger(__name__)

_team_dependency = Depends(get_current_user_team)
_user_dependency = Depends(get_current_active_user)
_db_dependency = Depends(get_db)
_customer_delete_dependency = Depends(check_customer_delete_permission)
_customer_assign_dependency = Depends(require_permission("customer:assign"))
_transfer_scope_query = Query(CustomerTransferScope.CUSTOMER_ONLY)
_created_time_start_query = Query(None, description="创建时间起始")
_created_time_end_query = Query(None, description="创建时间结束")

_T = TypeVar("_T")
run_or_400: Callable[[Callable[[], _T]], _T] = _untyped_run_or_400


class _AssignmentPreview(TypedDict):
    opportunity_count: int
    contract_count: int
    locked_contract_count: int
    locked_contracts: list[dict[str, str]]


class _AssignmentDetails(TypedDict):
    customer: Customer
    previous_owner_id: str | None
    new_owner_id: str
    transferred_opportunities: int
    transferred_contracts: int
    updated_objects: list[dict[str, str]]
    skipped_objects: list[dict[str, str]]


def _queue_customer_returned_notification(
    db: Session,
    *,
    team_id: int,
    customer: Customer,
    previous_owner: str | None,
    return_reason: str,
    actor_id: str,
) -> None:
    outbound_notification_job_service.queue_committed(
        db,
        team_id=team_id,
        event_type=OutboundNotificationEventType.CUSTOMER_RETURNED,
        business_type="CUSTOMER",
        business_id=int(customer.id),
        recipient_user_ids=[previous_owner],
        actor_id=actor_id,
        payload_json={
            "account_name": customer.account_name,
            "return_reason": return_reason,
            "previous_owner": previous_owner,
        },
    )


def _ensure_customer_name_available(
    db: Session,
    account_name: str,
    team_id: int,
    exclude_customer_id: int | None = None,
    allowed_source_lead_id: int | None = None,
) -> None:
    error = customer_name_conflict_error(
        db,
        account_name,
        team_id,
        exclude_customer_id=exclude_customer_id,
        allowed_source_lead_id=allowed_source_lead_id,
    )
    if error:
        logger.warning(
            "客户名称校验失败: team_id=%s account_name=%s reason=%s",
            team_id,
            account_name,
            error,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error,
        )


def _raise_source_error(exc: AcquisitionSourceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


_PRODUCT_INTENT_CLIENT_ERROR_MARKERS = (
    EMPTY_CATALOG_MESSAGE,
    INACTIVE_PRODUCT_MESSAGE,
    MISSING_PRODUCT_MESSAGE,
    "请选择产品",
    "还没有可用产品",
    "请选择启用中的产品",
    "缺少产品",
)


def _is_product_intent_client_error(message: str) -> bool:
    return any(marker in message for marker in _PRODUCT_INTENT_CLIENT_ERROR_MARKERS)


def _record_failed_convert_command(
    db: Session,
    *,
    team_id: int,
    actor_id: str,
    lead_id: str,
    operation_id: str,
    idempotency_key: str | None,
    fingerprint: str,
    correlation_id: str | None,
    error_code: str,
    error_message: str,
    retryable: bool = False,
) -> None:
    try:
        failed_execution, failed_replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=actor_id,
            command_type="LEAD_CONVERT_TO_CUSTOMER",
            resource_type="LEAD",
            resource_public_id=lead_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
        )
        if not failed_replay:
            command_execution_service.fail(
                db,
                failed_execution,
                error_code=error_code,
                error_message=error_message,
                retryable=retryable,
            )
            db.commit()
    except Exception:
        db.rollback()


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _normalize_optional_header_text(value: object) -> str | None:
    """Normalize FastAPI Header defaults for both HTTP and direct function calls."""
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _normalize_optional_header_int(value: object) -> int | None:
    """Normalize an optional integer header without leaking FastAPI markers."""
    return value if isinstance(value, int) else None


def _customer_source_fields(
    db: Session, customer: Customer, source_map: Mapping[int, AcquisitionSource] | None = None,
) -> dict[str, str | AcquisitionSourceInfo | None]:
    source_row = None
    if customer.source_id:
        if source_map is not None:
            source_row = source_map.get(int(customer.source_id))
        else:
            source_row = get_by_id(db, customer.source_id, customer.team_id)
    current_name = cast("str", source_row.name) if source_row else customer.source
    return {
        "source": current_name,
        "source_info": build_source_info(source_row),
    }


def _get_customer_or_404(db: Session, customer_public_id: str, team_id: int) -> Customer:
    customer = customer_crud.get_by_public_id(db, customer_public_id, team_id)
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户不存在"
        )
    return customer


def _get_viewable_customer(db: Session, customer_public_id: str, team_id: int, current_user: User) -> Customer:
    return cast("Customer", check_customer_view_permission(customer_public_id, team_id, current_user, db))


def _get_user_basic_info(db: Session, user_id: str | None) -> dict[str, str | None] | None:
    if not user_id:
        return None

    user_data = db.execute(text("""
        SELECT id, name, email, mobile, avatar_url
        FROM users
        WHERE id = CAST(:user_id AS SIGNED)
    """), {"user_id": user_id}).first()

    if not user_data:
        return None

    return {
        "id": str(user_data[0]),
        "name": user_data[1],
        "email": user_data[2],
        "mobile": user_data[3],
        "avatar_url": user_data[4],
    }


def _contract_response_base(contract: Contract) -> dict[str, Any]:
    if not getattr(contract, "customer", None):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="合同关联客户数据异常",
        )
    opportunity = getattr(contract, "opportunity", None)
    return {
        "id": contract.id,
        "contract_number": contract.contract_number,
        "contract_name": contract.contract_name,
        "customer_id": contract.customer.public_id,
        "opportunity_id": opportunity.public_id if opportunity else None,
        "trade_party_customer_id": contract.trade_party.public_id if contract.trade_party else None,
        "trade_party_name": (
            contract.trade_party.account_name if contract.trade_party else None
        ),
        "signing_contact_id": contract.signing_contact_id,
        "user_count": contract.user_count,
        "total_amount": contract.total_amount,
        "license_type": contract.license_type,
        "subscription_years": contract.subscription_years,
        "standard_unit_price": contract.standard_unit_price,
        "status": contract.status,
        "signing_date": contract.signing_date,
        "effective_date": contract.effective_date,
        "expiry_date": contract.expiry_date,
        "owner_id": contract.owner_id,
        "creator_id": contract.creator_id,
        "created_time": contract.created_time,
        "last_modified_time": contract.last_modified_time,
        "contract_file_path": contract.contract_file_path,
        "contract_file_name": contract.contract_file_name,
        "contract_file_size": contract.contract_file_size,
        "contract_file_mime_type": contract.contract_file_mime_type,
    }


def _contract_status_info(status_value: str | None) -> dict[str, str] | None:
    if not status_value:
        return None

    raw_status = status_value.value if hasattr(status_value, "value") else status_value
    try:
        status_enum = ContractStatusEnum(raw_status)
    except ValueError:
        return None

    return {
        "code": status_enum.value,
        "name": status_enum.description,
    }


def _contact_response(contact: Contact, customer_public_id: str) -> ContactResponse:
    return ContactResponse(
        id=contact.id,
        customer_id=customer_public_id,
        name=contact.name,
        gender=contact.gender,
        position=contact.position,
        is_decision_maker=bool(contact.is_decision_maker),
        mobile=contact.mobile,
        email=contact.email,
        wechat_id=contact.wechat_id,
        remark=contact.remark,
        reports_to=contact.reports_to,
        is_primary=bool(contact.is_primary),
        created_time=contact.created_time,
    )


def _derived_status_payload(db: Session, customer: Customer) -> dict[str, str | None]:
    derived = derive_customer_statuses_for_list(db, customer.team_id, [customer]).get(int(customer.id))
    if derived is None:
        return {}
    return {
        "derived_status": derived.status.value,
        "derived_status_label": CUSTOMER_DERIVED_STATUS_LABELS[derived.status],
        "derived_stage_hint": derived.stage_hint,
    }


def _build_customer_industry_info(db: Session, industry_code: str | None) -> dict[str, Any] | None:
    if not industry_code:
        return None
    from app.crud.industry import industry_crud

    industry = industry_crud.get_by_code_with_parent(db, industry_code)
    if not industry:
        return None
    if industry.level == 2 and industry.parent:
        full_name = f"{industry.parent.name}/{industry.name}"
        parent_code = industry.parent.code
    else:
        full_name = cast("str", industry.name)
        parent_code = None
    return {
        "code": industry.code,
        "name": full_name,
        "primary_code": parent_code,
        "primary_name": industry.parent.name if industry.parent else None,
        "secondary_name": industry.name if industry.level == 2 else None,
    }


def _customer_response(db: Session, customer: Customer) -> CustomerResponse:
    source_lead_public_id = None
    if customer.source_lead_id:
        source_lead = lead_crud.get_by_id(db, customer.source_lead_id, customer.team_id)
        source_lead_public_id = source_lead.public_id if source_lead else None

    return CustomerResponse(**{
        "id": customer.public_id,
        "public_id": customer.public_id,
        "account_name": customer.account_name,
        "industry": customer.industry,
        "industry_info": _build_customer_industry_info(db, customer.industry),
        "city": customer.city,
        "address": customer.address,
        "company_scale": customer.company_scale,
        **_customer_source_fields(db, customer),
        "status": customer.status,
        "owner_id": customer.owner_id,
        "source_lead_id": source_lead_public_id,
        "default_procurement_method_id": customer.default_procurement_method_id,
        "loss_reason": customer.loss_reason,
        "return_reason": customer.return_reason,
        "returned_time": customer.returned_time,
        "creator_id": customer.creator_id,
        "created_time": customer.created_time,
        "last_modified_time": customer.last_modified_time,
        "version": customer.version,
        "license_expiry_date": customer.license_expiry_date,
        "license_is_permanent": bool(customer.license_is_permanent),
        "license_authorized_users": customer.license_authorized_users,
        "license_type": customer.license_type,
        **product_intent_payload(customer.product_links),
        **_derived_status_payload(db, customer),
    })


@router.get("/industries", response_model=list[CustomerIndustryOption], summary="获取客户所属行业选项", description="""
获取客户所属行业的下拉选项列表\uff08用于客户创建、编辑等场景\uff09。

**业务规则\uff1a**
- 返回预定义的行业枚举列表
- 轻量级接口\uff0c无需查询数据库
- 通过枚举实现数据统一管理
""")
def get_customer_industries(
    current_user: User = _user_dependency
) -> list[CustomerIndustryOption]:
    del current_user
    from app.models.customer import CustomerIndustry
    
    industries = []
    for industry in CustomerIndustry:
        industries.append(CustomerIndustryOption(
            value=industry.name,
            label=industry.value
        ))
    return industries


@router.post(
    "/convert-from-lead",
    dependencies=[Depends(require_permission("lead:convert"))],
    response_model=ConvertResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
    summary="线索转化",
    description="根据线索ID原子转化客户和主联系人\uff1bAI/Agent 不属于本命令边界。",
)
async def convert_from_lead(
    data: ConvertLeadToCustomer,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> ConvertResponse:
    """Atomically convert a lead into a customer and expose a durable outcome.

    The legacy response shape is retained when callers do not send command
    headers. New clients should always send both operation and idempotency
    identifiers so a timeout can be resolved without replaying the conversion.
    """
    if operation_id is not None:
        operation_id = operation_id.strip()
        if not operation_id or len(operation_id) > 64:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 128:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")
    if correlation_id is not None:
        correlation_id = correlation_id.strip() or None

    modern_command = operation_id is not None or idempotency_key is not None
    if not modern_command:
        source_lead = lead_crud.get_by_public_id(db, data.lead_id, team_id)
        if not source_lead:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="线索不存在")

        # Migration compatibility for old clients and scripts: retain the
        # historical payload while using the same atomic domain conversion.
        try:
            _ensure_customer_name_available(
                db,
                data.account_name or cast("str", source_lead.lead_name),
                team_id,
                allowed_source_lead_id=cast("int", source_lead.id),
            )
            customer, contact = customer_crud.convert_from_lead(
                db=db,
                lead_id=cast("int", source_lead.id),
                account_name=data.account_name,
                address=data.address,
                default_procurement_method_id=data.default_procurement_method_id,
                contact_name=data.contact_name,
                contact_phone=data.contact_phone,
                industry=data.industry,
                product_public_id=data.product_public_id,
                creator_id=str(current_user.id),
                operator_name=current_user.name,
                team_id=team_id,
                commit=True,
            )
        except ProductNotFoundError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="客户或联系人数据已被其他操作占用",
            ) from exc
        try:
            lifecycle_work = customer_lifecycle_post_commit_coordinator.enqueue_after_commit(
                customer=customer,
                actor_id=str(current_user.id),
                trigger_type="customer_converted_from_lead",
                source_lead_id=cast("int", source_lead.id),
            )
            lifecycle_warnings = customer_lifecycle_post_commit_coordinator.kick(lifecycle_work)
            if lifecycle_warnings:
                logger.warning("线索转客户后台任务已有恢复凭据: %s", "; ".join(lifecycle_warnings))
        except Exception:
            logger.exception("线索转客户后的后台任务唤醒失败")
        outbound_notification_job_service.queue_committed(
            db,
            team_id=team_id,
            event_type=OutboundNotificationEventType.ACCOUNT_CREATED,
            business_type="CUSTOMER",
            business_id=int(customer.id),
            recipient_user_ids=[customer.owner_id],
            actor_id=str(current_user.id),
            payload_json={
                "account_name": customer.account_name,
                "contact_name": contact.name,
            },
        )
        return ConvertResponse.model_validate({
            "customer_id": customer.public_id,
            "contact_id": contact.id,
            "message": "转化成功\uff0c客户智能档案正在整理",
        })

    fingerprint = request_fingerprint({
        "lead_id": data.lead_id,
        "account_name": data.account_name,
        "address": data.address,
        "default_procurement_method_id": data.default_procurement_method_id,
        "contact_name": data.contact_name,
        "contact_phone": data.contact_phone,
        "industry": data.industry,
        "product_public_id": data.product_public_id,
    })
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            command_type="LEAD_CONVERT_TO_CUSTOMER",
            resource_type="LEAD",
            resource_public_id=data.lead_id,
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
            detail={"operation_id": str(exc), "message": "转化正在处理中\uff0c请查询操作结果"},
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if replay:
        db.rollback()
        payload = command_execution_service.to_response_payload(execution)
        stored_data = payload.get("data")
        if isinstance(stored_data, dict):
            return ConvertResponse.model_validate(dict(
                **payload,
                customer_id=stored_data.get("customer_id"),
                contact_id=stored_data.get("contact_id"),
                message=stored_data.get("message"),
            ))
        return ConvertResponse.model_validate(payload)

    # Resolve the source only after the durable command record exists. This
    # makes a terminal idempotent replay independent of the current lead row
    # and gives a failed first attempt an operation id that can be audited.
    source_lead = lead_crud.get_by_public_id(db, data.lead_id, team_id)
    if not source_lead:
        try:
            command_execution_service.fail(
                db,
                execution,
                error_code="LEAD_NOT_FOUND",
                error_message="线索不存在",
                retryable=False,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "LEAD_NOT_FOUND",
                "message": "线索不存在",
                "operation_id": execution.operation_id,
            },
        )

    try:
        _ensure_customer_name_available(
            db,
            data.account_name or cast("str", source_lead.lead_name),
            team_id,
            allowed_source_lead_id=cast("int", source_lead.id),
        )
        customer, contact = customer_crud.convert_from_lead(
            db=db,
            lead_id=cast("int", source_lead.id),
            account_name=data.account_name,
            address=data.address,
            default_procurement_method_id=data.default_procurement_method_id,
            contact_name=data.contact_name,
            contact_phone=data.contact_phone,
            industry=data.industry,
            product_public_id=data.product_public_id,
            creator_id=str(current_user.id),
            operator_name=current_user.name,
            team_id=team_id,
            commit=False,
        )
        db.flush()
        lifecycle_work = customer_lifecycle_post_commit_coordinator.prepare_in_transaction(
            db,
            customer=customer,
            actor_id=str(current_user.id),
            trigger_type="customer_converted_from_lead",
            source_lead_id=cast("int", source_lead.id),
        )

        result_data = {
            "lead_id": source_lead.public_id,
            "converted_lead_id": source_lead.public_id,
            "customer_id": customer.public_id,
            "customer_public_id": customer.public_id,
            "contact_id": contact.id,
            "contact_public_id": None,
            "message": "转化成功\uff0c客户智能档案正在整理",
            "created_customer": True,
            "created_contact": True,
            "inherited_fields": [
                "lead_name", "city", "company_scale", "source", "owner_id",
                "contact_name", "contact_phone", "follow_ups", "operation_logs",
            ],
            "source_relation": {
                "lead_public_id": source_lead.public_id,
                "customer_public_id": customer.public_id,
                "relation": "CONVERTED_FROM_LEAD",
            },
            "warnings": [],
        }
        command_execution_service.succeed(
            db,
            execution,
            data=result_data,
            resource=CommandResource(type="CUSTOMER", public_id=customer.public_id, version=customer.version),
            effects=[
                CommandEffect(type="LEAD", public_id=cast("str", source_lead.public_id), status="SYNCED"),
                CommandEffect(type="CUSTOMER", public_id=customer.public_id, status="SYNCED"),
                CommandEffect(type="CONTACT", public_id=None, status="SYNCED", detail="主联系人使用兼容内部ID"),
            ],
            next_actions=[
                CommandNextAction(id="view-customer", label="查看客户", kind="view-detail"),
            ],
            correlation_id=correlation_id,
        )
        db.commit()
        db.refresh(customer)
        db.refresh(contact)
    except ProductNotFoundError as exc:
        db.rollback()
        _record_failed_convert_command(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            lead_id=data.lead_id,
            operation_id=cast("str", execution.operation_id),
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
            error_code="PRODUCT_NOT_FOUND",
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PRODUCT_NOT_FOUND",
                "message": str(exc),
                "operation_id": execution.operation_id,
            },
        ) from exc
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        intent_client_error = _is_product_intent_client_error(message)
        error_code = "PRODUCT_INTENT_REJECTED" if intent_client_error else "LEAD_CONVERSION_REJECTED"
        http_status = status.HTTP_400_BAD_REQUEST if intent_client_error else status.HTTP_409_CONFLICT
        _record_failed_convert_command(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            lead_id=data.lead_id,
            operation_id=cast("str", execution.operation_id),
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
            error_code=error_code,
            error_message=message,
        )
        if modern_command:
            raise HTTPException(
                status_code=http_status,
                detail={
                    "code": error_code,
                    "message": message,
                    "operation_id": execution.operation_id,
                },
            ) from exc
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message) from exc
    except IntegrityError as exc:
        db.rollback()
        try:
            failed_execution, failed_replay = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="LEAD_CONVERT_TO_CUSTOMER",
                resource_type="LEAD",
                resource_public_id=data.lead_id,
                operation_id=cast("str", execution.operation_id),
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            if not failed_replay:
                command_execution_service.fail(
                    db,
                    failed_execution,
                    error_code="LEAD_CONVERSION_CONFLICT",
                    error_message="客户或联系人数据已被其他操作占用",
                    retryable=True,
                )
                db.commit()
        except Exception:
            db.rollback()
        if modern_command:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LEAD_CONVERSION_CONFLICT",
                    "message": "客户或联系人数据已被其他操作占用",
                    "operation_id": execution.operation_id,
                },
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="客户或联系人数据已被其他操作占用",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("线索转客户提交失败", extra={"operation_id": execution.operation_id})
        if modern_command:
            # The transaction may have failed before commit, but a commit
            # failure can also leave the client unable to know whether the
            # business fact was persisted. Keep a durable UNKNOWN outcome when
            # the database is available so the client can query instead of
            # replaying the conversion.
            try:
                unknown_execution, unknown_replay = command_execution_service.begin(
                    db,
                    team_id=team_id,
                    actor_id=str(current_user.id),
                    command_type="LEAD_CONVERT_TO_CUSTOMER",
                    resource_type="LEAD",
                    resource_public_id=data.lead_id,
                    operation_id=cast("str", execution.operation_id),
                    idempotency_key=idempotency_key,
                    fingerprint=fingerprint,
                    correlation_id=correlation_id,
                )
                if not unknown_replay:
                    command_execution_service.fail(
                        db,
                        unknown_execution,
                        status=CommandExecutionStatus.UNKNOWN,
                        error_code="LEAD_CONVERSION_UNKNOWN",
                        error_message="转化结果暂未确认\uff0c请查询操作结果",
                        retryable=False,
                    )
                    db.commit()
            except Exception:
                db.rollback()
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail={
                    "code": "LEAD_CONVERSION_UNKNOWN",
                    "message": "转化结果暂未确认\uff0c请查询操作结果",
                    "operation_id": execution.operation_id,
                },
            ) from exc
        raise

    # Notifications and worker kicks are post-commit side effects. A failure
    # here must not turn a committed customer conversion into a false failure.
    warnings: list[str] = []
    try:
        lifecycle_warnings = customer_lifecycle_post_commit_coordinator.kick(lifecycle_work)
        if lifecycle_warnings:
            logger.warning(
                "线索转客户后台任务已有恢复凭据: operation_id=%s warnings=%s",
                execution.operation_id,
                "; ".join(lifecycle_warnings),
            )
            warnings.append("客户智能档案将在后台补偿整理")
    except Exception:
        logger.exception("线索转客户后的后台任务唤醒失败", extra={"operation_id": execution.operation_id})
        warnings.append("客户智能档案将在后台补偿整理")
    queued = outbound_notification_job_service.queue_committed(
        db,
        team_id=team_id,
        event_type=OutboundNotificationEventType.ACCOUNT_CREATED,
        business_type="CUSTOMER",
        business_id=int(customer.id),
        recipient_user_ids=[customer.owner_id],
        actor_id=str(current_user.id),
        payload_json={
            "account_name": customer.account_name,
            "contact_name": contact.name,
        },
    )
    if queued is None:
        warnings.append("飞书通知排队失败\uff0c可在操作记录中查看转化结果")

    warning_data: dict[str, object] | None = None
    if warnings:
        # Keep the business fact successful; only enrich the stored display data.
        # A failure while persisting this optional metadata must not turn an
        # already committed conversion into a false 5xx result.
        stored_result = execution.result_json.get("data") if isinstance(execution.result_json, dict) else None
        if isinstance(stored_result, dict):
            warning_data = {**stored_result, "warnings": warnings}
            execution.result_json["data"] = warning_data
            try:
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("线索转客户结果提示保存失败", extra={"operation_id": execution.operation_id})

    payload = command_execution_service.to_response_payload(execution)
    if warning_data is not None:
        payload["data"] = warning_data
    stored_data = payload.get("data")
    if isinstance(stored_data, dict):
        payload.update(
            customer_id=stored_data.get("customer_id"),
            contact_id=stored_data.get("contact_id"),
            message=stored_data.get("message"),
        )
    return ConvertResponse.model_validate(payload)


@router.get(
    "/{customer_id}/assignment-preview",
    response_model=CustomerAssignmentPreviewResponse,
    summary="预览客户移交影响范围",
    description="只读计算客户移交将影响的商机、合同及不可同步的锁定合同\uff0c不修改任何业务事实。",
)
def preview_customer_assignment(
    customer_id: str,
    transfer_scope: CustomerTransferScope = _transfer_scope_query,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> CustomerAssignmentPreviewResponse:
    customer = _get_viewable_customer(db, customer_id, team_id, current_user)
    legacy_scope, _ = CustomerAssignRequest.model_validate(
        {"owner_id": "preview", "transfer_scope": transfer_scope}
    ).normalized_transfer_scope()
    preview = cast("_AssignmentPreview", customer_crud.get_assignment_preview(db, customer, team_id, legacy_scope))
    return CustomerAssignmentPreviewResponse.model_validate({
        "customer_id": customer.public_id,
        "customer_version": customer.version,
        "transfer_scope": transfer_scope,
        "opportunity_count": int(preview["opportunity_count"]),
        "contract_count": int(preview["contract_count"]),
        "locked_contract_count": int(preview["locked_contract_count"]),
        "locked_contracts": preview["locked_contracts"],
    })


@router.get(
    "/{customer_id}/contracts",
    response_model=list[ContractListResponse],
    summary="获取客户合同列表",
    description="""
获取指定客户的所有合同\uff0c支持按状态筛选和分页查询。

**功能说明\uff1a**
- 查询客户的所有合同
- 支持按合同状态筛选
- 支持分页查询
- 返回合同详细信息

**业务场景\uff1a**
- 查看客户的合同历史
- 了解客户的合同状态
- 客户详情页展示合同列表

**路径参数\uff1a**
- customer_id: 客户对外ID

**查询参数\uff1a**
- status: 合同状态筛选\uff08可选\uff09
- skip: 分页跳过记录数\uff08默认0\uff09
- limit: 每页记录数\uff08默认20\uff0c最大100\uff09

**返回字段\uff1a**
- 合同基本信息\uff1aID、名称、编号、金额等
- 客户信息\uff1a客户名称
- 商机信息\uff1a商机名称
- 负责人信息\uff1a负责人姓名
""")
def get_customer_contracts(
    customer_id: str,
    status: str | None = Query(None, description="合同状态筛选"),
    skip: int = Query(0, ge=0, description="分页跳过记录数"),
    limit: int = Query(20, ge=1, le=100, description="每页记录数"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[ContractListResponse]:
    from app.models.contract import ContractStatus

    customer = _get_viewable_customer(db, customer_id, team_id, current_user)
    internal_customer_id = customer.id

    owner_id = customer_contract_owner_scope(db, team_id, customer.id, current_user)

    contracts, _ = contract_crud.get_multi(
        db=db,
        team_id=team_id,
        skip=skip,
        limit=limit,
        customer_id=internal_customer_id,
        status=ContractStatus[status] if status else None,
        owner_id=owner_id,
    )

    from app.core.deps import user_can_view_customer

    result = []
    trade_party_hidden: dict[int, bool] = {}
    for contract in contracts:
        opportunity_info = None
        if contract.opportunity_id:
            opportunity_data = db.execute(text("""
                SELECT public_id, opportunity_name
                FROM crm_opportunities
                WHERE id = :opportunity_id
            """), {"opportunity_id": contract.opportunity_id}).first()

            if opportunity_data:
                opportunity_info = {
                    "id": opportunity_data[0],
                    "opportunity_name": opportunity_data[1],
                }

        contract_dict = _contract_response_base(contract)
        hidden = False
        if contract.trade_party_customer_id is not None:
            trade_party_id = int(contract.trade_party_customer_id)
            if trade_party_id not in trade_party_hidden:
                trade_party_hidden[trade_party_id] = not user_can_view_customer(
                    db, team_id, trade_party_id, current_user.id
                )
            hidden = trade_party_hidden[trade_party_id]
        if hidden:
            contract_dict["trade_party_customer_id"] = None
            contract_dict["trade_party_name"] = None
        contract_dict.update({
            "customer_info": {
                "id": customer.public_id,
                "public_id": customer.public_id,
                "account_name": customer.account_name,
            },
            "opportunity_info": opportunity_info,
            "owner_info": _get_user_basic_info(db, contract.owner_id),
            "creator_info": _get_user_basic_info(db, contract.creator_id),
            "status_info": _contract_status_info(contract.status),
            "trade_party_hidden": hidden,
        })

        result.append(ContractListResponse(**contract_dict))

    return result


@router.get(
    "/{customer_id}/payment-plans",
    response_model=list[PaymentPlanResponse],
    summary="获取客户回款计划列表",
    description="""
获取指定客户的所有回款计划\uff0c支持按状态筛选和分页查询。

**功能说明\uff1a**
- 查询客户的所有回款计划
- 支持按回款状态筛选
- 支持分页查询
- 返回回款计划详细信息

**业务场景\uff1a**
- 查看客户的回款计划
- 了解客户的回款进度
- 客户详情页展示回款计划

**路径参数\uff1a**
- customer_id: 客户对外ID

**查询参数\uff1a**
- status: 回款状态筛选\uff08可选\uff09\uff1aPENDING待回款、OVERDUE已逾期、PARTIAL部分回款、COMPLETED已登记
- skip: 分页跳过记录数\uff08默认0\uff09
- limit: 每页记录数\uff08默认20\uff0c最大100\uff09

**返回字段\uff1a**
- 回款计划基本信息\uff1aID、阶段名称、计划金额、计划日期等
- 已回款金额\uff1apaid_amount
- 待回款金额\uff1aremaining_amount
- 回款记录列表\uff1apayment_records
- 合同信息\uff1acontract_name
- 客户信息\uff1acustomer_name、opportunity_name
""")
def get_customer_payment_plans(
    customer_id: str,
    status: str | None = Query(None, description="回款状态筛选"),
    skip: int = Query(0, ge=0, description="分页跳过记录数"),
    limit: int = Query(20, ge=1, le=100, description="每页记录数"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[dict[str, Any]]:
    from app.models.payment import PaymentPlanStatus

    customer = _get_viewable_customer(db, customer_id, team_id, current_user)
    internal_customer_id = customer.id
    payment_owner_id = require_view_scope_user_id(db, current_user, team_id, "payment")
    invoice_scope = get_view_scope(db, current_user.id, team_id, "invoice")
    
    status_map = {
        PaymentPlanStatus.PENDING: "待回款",
        PaymentPlanStatus.OVERDUE: "已逾期",
        PaymentPlanStatus.PARTIAL: "部分回款",
        PaymentPlanStatus.COMPLETED: "已登记",
        PaymentPlanStatus.INVALIDATED: "已作废",
    }
    
    plan_params: dict[str, Any] = {"customer_id": internal_customer_id, "team_id": team_id}
    plan_filters = ""
    if status:
        plan_filters += " AND p.status = :status"
        plan_params["status"] = status
    if payment_owner_id is not None:
        plan_filters += " AND c.owner_id = :owner_id"
        plan_params["owner_id"] = payment_owner_id

    plans_query = text("""
        SELECT
            p.*,
            c.contract_name AS contract_name,
            c.contract_number AS contract_number,
            c.customer_id AS customer_id,
            c.opportunity_id AS opportunity_id,
            o.opportunity_name AS opportunity_name,
            c.owner_id AS owner_id,
            c.creator_id AS creator_id,
            c.trade_party_customer_id AS trade_party_customer_id
        FROM crm_contract_payment_plans p
        JOIN crm_contracts c ON p.contract_id = c.id
        LEFT JOIN crm_opportunities o ON c.opportunity_id = o.id
        WHERE c.customer_id = :customer_id
          AND p.team_id = :team_id
          AND c.team_id = :team_id
          AND c.deleted_at IS NULL""" + plan_filters + """
        ORDER BY p.due_date ASC, p.id DESC
    """)

    plans_result = db.execute(plans_query, plan_params).fetchall()
    from app.services.trade_party import customer_names_by_id, trade_party_is_visible

    trade_party_ids = {
        int(row._mapping["trade_party_customer_id"])
        for row in plans_result
        if isinstance(row._mapping.get("trade_party_customer_id"), int)
    }
    trade_party_names = customer_names_by_id(db, team_id, trade_party_ids)
    # 查看人看不到作为交易主体的客户时, 不回填它的名称.
    trade_party_names = {
        customer_id: name
        for customer_id, name in trade_party_names.items()
        if trade_party_is_visible(db, team_id, customer_id, current_user.id)
    }
    
    plans = []
    for row in plans_result:
        plan_dict = dict(row._mapping)
        
        paid_amount = 0.0
        payment_records = []
        
        records_query = text("""
            SELECT * FROM crm_payment_records
            WHERE payment_plan_id = :plan_id AND team_id = :team_id
            ORDER BY payment_date DESC
        """)
        records_result = db.execute(
            records_query, {"plan_id": plan_dict['id'], "team_id": team_id}
        ).fetchall()
        
        for record_row in records_result:
            record_dict = dict(record_row._mapping)
            payment_records.append(record_dict)
            if record_dict.get('approval_phase') == 'approved':
                paid_amount += float(record_dict['actual_amount'])
        
        plan_dict['paid_amount'] = paid_amount
        plan_dict['remaining_amount'] = float(plan_dict['planned_amount']) - paid_amount
        plan_dict['payment_records'] = payment_records
        plan_dict['contract_name'] = plan_dict.get('contract_name')
        plan_dict['customer_id'] = customer.public_id
        plan_dict['customer_name'] = customer.account_name
        plan_dict['opportunity_name'] = plan_dict.get('opportunity_name')
        trade_party_id = plan_dict.get('trade_party_customer_id')
        plan_dict['trade_party_name'] = (
            trade_party_names.get(trade_party_id) if isinstance(trade_party_id, int) else None
        )
        plan_dict['status_name'] = status_map.get(plan_dict['status'], plan_dict['status'])
        
        if invoice_scope is None:
            plan_dict['is_invoiced'] = None
            plan_dict['invoice_count'] = None
            plan_dict['invoiced_amount'] = None
        else:
            invoice_params: dict[str, Any] = {"plan_id": plan_dict['id'], "team_id": team_id}
            invoice_owner_clause = ""
            if invoice_scope == "own":
                invoice_owner_clause = " AND applicant_id = :applicant_id"
                invoice_params["applicant_id"] = str(current_user.id)
            invoice_result = db.execute(text(
                "SELECT COUNT(*) as count, COALESCE(SUM(invoice_amount), 0) as total_amount"
                " FROM crm_invoice_applications"
                " WHERE payment_plan_id = :plan_id AND team_id = :team_id AND status != 'DRAFT'"
                + invoice_owner_clause
            ), invoice_params).first()
            plan_dict['is_invoiced'] = invoice_result.count > 0
            plan_dict['invoice_count'] = invoice_result.count
            plan_dict['invoiced_amount'] = (
                float(invoice_result.total_amount) if invoice_result.total_amount else 0.0
            )
        
        plans.append(plan_dict)
    
    if skip:
        plans = plans[skip:]
    if limit:
        plans = plans[:limit]
    
    return plans


@router.get(
    "/{customer_id}/invoices",
    response_model=list[InvoiceApplicationResponse],
    summary="获取客户发票列表",
    description="""
获取指定客户的所有发票申请\uff0c支持按状态筛选和分页查询。

**功能说明\uff1a**
- 查询客户的所有发票申请
- 支持按发票状态筛选
- 支持分页查询
- 返回发票申请详细信息

**业务场景\uff1a**
- 查看客户的发票申请
- 了解客户的发票进度
- 客户详情页展示发票列表

**路径参数\uff1a**
- customer_id: 客户对外ID

**查询参数\uff1a**
- status: 发票状态筛选\uff08可选\uff09
- skip: 分页跳过记录数\uff08默认0\uff09
- limit: 每页记录数\uff08默认20\uff0c最大100\uff09

**返回字段\uff1a**
- 发票申请基本信息\uff1aID、申请编号、发票类型、金额等
- 关联合同信息\uff1acontract_name、contract_number
- 回款计划信息\uff1astage_name、planned_amount
- 申请人信息\uff1aapplicant_name
- 审批状态\uff1astatus、approval_status
""")
def get_customer_invoices(
    customer_id: str,
    status: str | None = Query(None, description="发票状态筛选"),
    skip: int = Query(0, ge=0, description="分页跳过记录数"),
    limit: int = Query(20, ge=1, le=100, description="每页记录数"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[InvoiceApplicationResponse]:
    customer = _get_viewable_customer(db, customer_id, team_id, current_user)

    invoices, _ = invoice_application_crud.list_applications(
        db=db,
        team_id=team_id,
        customer_id=customer.id,
        status=status,
        skip=skip,
        limit=limit,
        current_user_id=require_view_scope_user_id(db, current_user, team_id, "invoice"),
    )
    
    populated_invoices = []
    for invoice in invoices:
        if hasattr(invoice, 'contract') and invoice.contract:
            invoice.contract_name = invoice.contract.contract_name
            invoice.contract_number = invoice.contract.contract_number
        if hasattr(invoice, 'payment_plan') and invoice.payment_plan:
            invoice.stage_name = invoice.payment_plan.stage_name
            invoice.planned_amount = float(invoice.payment_plan.planned_amount)
        if hasattr(invoice, 'applicant') and invoice.applicant:
            invoice.applicant_name = invoice.applicant.name
        populated_invoices.append(_populate_application_info(db, invoice, team_id))
    
    return populated_invoices


@router.get(
    "/{customer_id}/invoice-titles",
    response_model=list[InvoiceTitleResponse],
    summary="获取客户发票抬头列表",
    description="""
获取指定客户的所有发票抬头。

**功能说明\uff1a**
- 查询客户的所有发票抬头
- 默认抬头排在前面
- 返回抬头详细信息

**业务场景\uff1a**
- 查看客户的发票抬头
- 创建发票时选择抬头
- 客户详情页展示抬头列表

**路径参数\uff1a**
- customer_id: 客户对外ID

**返回字段\uff1a**
- 抬头基本信息\uff1aID、抬头名称、纳税人识别号
- 抬头类型\uff1aCOMPANY(单位)、PERSONAL(个人)
- 账户信息\uff1a开户行、开户账号
- 联系信息\uff1a地址、电话
- 默认标识\uff1ais_default
""")
def get_customer_invoice_titles(
    customer_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[InvoiceTitleResponse]:
    customer = _get_viewable_customer(db, customer_id, team_id, current_user)
    require_view_scope_user_id(db, current_user, team_id, "invoice")

    invoice_titles = invoice_title_crud.get_by_customer_id(db, customer.id, team_id)
    return [_invoice_title_response(db, invoice_title, team_id) for invoice_title in invoice_titles]


@router.post(
    "/", response_model=CustomerResponse | CommandExecutionResponse, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("customer:create"))],
    summary="创建客户", description="手动创建客户\uff0cAI自动生成档案",
)
async def create_customer(
    customer: CustomerCreate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> CustomerResponse | CommandExecutionResponse:
    """Create a customer; a request that names an operation records its outcome for a later query (CRM-306).

    With command headers the customer, its primary contact and the command record commit together, so a
    retry that lost its response reads the first result instead of creating a second customer. Without
    them the response keeps its historical shape for existing scripts.
    """
    operation_id = _normalize_optional_header_text(operation_id)
    idempotency_key = _normalize_optional_header_text(idempotency_key)
    correlation_id = _normalize_optional_header_text(correlation_id)
    if operation_id is not None and len(operation_id) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    if idempotency_key is not None and len(idempotency_key) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")
    execution = None
    if operation_id is not None or idempotency_key is not None:
        try:
            execution, replay = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="CUSTOMER_CREATE",
                resource_type="CUSTOMER",
                operation_id=operation_id,
                idempotency_key=idempotency_key,
                fingerprint=request_fingerprint({"customer": customer.model_dump(mode="json")}),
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
                detail={"operation_id": str(exc), "message": "客户创建正在处理中\uff0c请查询操作结果"},
            ) from exc
        except CommandOperationConflict as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if replay:
            # The first attempt's outcome, whatever it was; never a second customer.
            db.rollback()
            return CommandExecutionResponse.model_validate(command_execution_service.to_response_payload(execution))
    # A replay answers from the record; only a request that will write is checked for a taken name.
    try:
        _ensure_customer_name_available(db, customer.account_name, team_id)
    except HTTPException:
        db.rollback()  # the pending command row begin() flushed leaves with the refusal
        raise


    response = None
    try:
        new_customer = customer_crud.create(
            db=db,
            obj_in=customer,
            creator_id=str(current_user.id),
            team_id=team_id,
            operator_name=current_user.name,
            commit=False,
        )
        if customer.primary_contact is not None:
            contact_crud.create(
                db=db,
                obj_in=customer.primary_contact,
                customer_id=new_customer.id,
                team_id=team_id,
                is_primary=True,
                commit=False,
            )
        lifecycle_work = customer_lifecycle_post_commit_coordinator.prepare_in_transaction(
            db,
            customer=new_customer,
            actor_id=str(current_user.id),
            trigger_type="customer_created",
        )
        if execution is None:
            db.commit()
            db.refresh(new_customer)
        else:
            # The result a retry reads back is written in the same transaction as the customer.
            response = _customer_response(db, new_customer)
            command_execution_service.succeed(
                db,
                execution,
                data=response.model_dump(mode="json"),
                resource=CommandResource(type="CUSTOMER", public_id=str(new_customer.public_id)),
                correlation_id=correlation_id,
            )
            db.commit()
    except DuplicateRecordError:
        db.rollback()
        raise
    except AcquisitionSourceError as exc:
        db.rollback()
        _raise_source_error(exc)
    except ProductNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="客户或联系人数据已被其他操作占用",
            ) from exc

    try:
        lifecycle_warnings = customer_lifecycle_post_commit_coordinator.kick(lifecycle_work)
        if lifecycle_warnings:
            logger.warning("客户创建后台任务已有恢复凭据: %s", "; ".join(lifecycle_warnings))
    except Exception:
        logger.exception("客户创建后的后台任务唤醒失败")

    if execution is not None:
        return CommandExecutionResponse.model_validate(command_execution_service.to_response_payload(execution))
    return _customer_response(db, new_customer)



_CUSTOMER_PAGE_SCOPE = "owned_or_collaborated"
_CUSTOMER_LIST_SCOPES = {None, "collaborated", "accessible", _CUSTOMER_PAGE_SCOPE}
_CUSTOMER_SCOPE_DETAIL = "scope 仅支持 collaborated/accessible/owned_or_collaborated"
_CUSTOMER_CHART_SCOPE_DETAIL = "scope 仅支持 collaborated/accessible/owned_or_collaborated/public"
_CUSTOMER_OWNER_PERMISSION_DETAIL = "只能查看自己负责的客户\uff0c或需要 customer:view:all 权限查看他人数据"


def _reject_unknown_customer_scope(scope: str | None, *, allow_public: bool = False) -> None:
    allowed = _CUSTOMER_LIST_SCOPES | ({"public"} if allow_public else set())
    if scope not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_CUSTOMER_CHART_SCOPE_DETAIL if allow_public else _CUSTOMER_SCOPE_DETAIL,
        )


def _customer_population_flags(scope: str | None, *, has_view_all: bool) -> tuple[str | None, bool, bool]:
    """Return crud scope, include_collaborated, and whether owner defaults to self.

    View-all callers of the customer-page scope keep today's team-wide population.
    Everyone else on that scope sees owned customers plus active collaborations
    on customers that still have an owner.
    """
    effective_scope = None if scope == _CUSTOMER_PAGE_SCOPE and has_view_all else scope
    include_collaborated = effective_scope == "accessible" and not has_view_all
    crud_scope = (
        effective_scope
        if effective_scope in {"collaborated", "accessible", _CUSTOMER_PAGE_SCOPE}
        else None
    )
    default_to_self = effective_scope not in {"collaborated", "accessible", _CUSTOMER_PAGE_SCOPE}
    return crud_scope, include_collaborated, default_to_self


def _resolve_listed_customer_owner_id(
    *,
    scope: str | None,
    has_view_all: bool,
    current_user_id: str,
    parsed_filters: list[FilterCondition] | None,
    parsed_sorts: list[SortCondition] | None,
    legacy_owner_id: str | None,
) -> tuple[str | None, str | None, bool]:
    crud_scope, include_collaborated, default_to_self = _customer_population_flags(
        scope, has_view_all=has_view_all,
    )
    if uses_unified_list_query(filters=parsed_filters, sorts=parsed_sorts):
        actual_owner_id = enforce_owner_view_scope(
            parsed_filters or [],
            current_user_id=current_user_id,
            has_view_all=has_view_all,
            permission_detail=_CUSTOMER_OWNER_PERMISSION_DETAIL,
            default_to_self=default_to_self,
        )
        return actual_owner_id, crud_scope, include_collaborated

    actual_owner_id = legacy_owner_id
    if legacy_owner_id in ["me", "my"]:
        actual_owner_id = current_user_id
    requested_owner_ids = (
        [item.strip() for item in actual_owner_id.split(",") if item.strip()]
        if actual_owner_id
        else []
    )
    if requested_owner_ids and any(item != current_user_id for item in requested_owner_ids) and not has_view_all:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_CUSTOMER_OWNER_PERMISSION_DETAIL,
        )
    if crud_scope in {"collaborated", "accessible", _CUSTOMER_PAGE_SCOPE}:
        actual_owner_id = None
    elif actual_owner_id is None and not has_view_all:
        actual_owner_id = current_user_id
    return actual_owner_id, crud_scope, include_collaborated


def _user_permission_codes(db: Session, user_id: int, team_id: int) -> set[str]:
    from app.crud.permission import permission_crud

    return {
        p.code
        for p in permission_crud.get_user_permissions(db, user_id, team_id)
    }


def _customer_metric_visibility(permission_codes: set[str] | None) -> tuple[bool, bool, bool]:
    include_opportunity = permission_codes is None or bool(
        permission_codes & {"opportunity:view:own", "opportunity:view:all"}
    )
    include_contract = permission_codes is None or bool(
        permission_codes & {"contract:view:own", "contract:view:all"}
    )
    include_payment = permission_codes is None or bool(
        permission_codes & {"payment:view:own", "payment:view:all"}
    )
    return include_opportunity, include_contract, include_payment


def _require_customer_metric_field_access(
    permission_codes: set[str],
    filters: Sequence[Any],
    sorts: Sequence[Any],
    fields: Sequence[str] = (),
) -> None:
    """按客户跨模块分析指标筛选、排序或导出前，校验对应模块的查看权限。"""
    referenced = [
        *(flt.field for flt in filters),
        *(sort.field for sort in sorts),
        *fields,
    ]
    for field_name in referenced:
        rule = CUSTOMER_METRIC_FIELD_PERMISSIONS.get(field_name)
        if rule is None:
            continue
        module_label, required_codes = rule
        if not (permission_codes & set(required_codes)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"无{module_label}查看权限，无法按该指标筛选、排序或导出",
            )


@router.get(
    "/", response_model=PaginatedResponse[CustomerListResponse],
    summary="查询客户列表",
    description="支持分页、按客户名称/行业/城市/状态/负责人等多条件筛选\uff0c支持动态排序\uff0c返回负责人和创建人信息",
)
def get_customers(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="每页记录数"),
    customer_status: str | None = Query(None, alias="status", description="客户状态\uff0c多个值用逗号分隔"),
    status_exclude: str | None = Query(None, description="排除的客户状态\uff0c多个值用逗号分隔"),
    industry: str = Query(None, description="所属行业"),
    industry_exclude: str | None = Query(None, description="排除的所属行业\uff0c多个值用逗号分隔"),
    city: str = Query(None, description="所在城市"),
    source_public_id: str | None = Query(None, description="获客来源对外ID\uff0c多个值用逗号分隔"),
    source_public_id_exclude: str | None = Query(None, description="排除的获客来源对外ID\uff0c多个值用逗号分隔"),
    company_scale: str = Query(None, description="公司规模"),
    company_scale_exclude: str | None = Query(None, description="排除的公司规模\uff0c多个值用逗号分隔"),
    owner_id: str = Query(None, description="负责人ID\uff08支持 'me' 表示当前用户\uff09"),
    owner_id_exclude: str | None = Query(None, description="排除的负责人ID\uff0c多个值用逗号分隔"),
    keyword: str = Query(None, description="关键词搜索"),
    search: str | None = Query(None, description="统一搜索\uff0c可搜索客户名称、简称或别名"),
    created_time_start: date | None = _created_time_start_query,
    created_time_end: date | None = _created_time_end_query,
    order_by: str = Query(
        None, description="排序字段\uff08created_time/last_modified_time/account_name/city/status/industry\uff09"
    ),
    order_dir: str = Query(None, description="排序方向\uff08asc/desc\uff09"),
    scope: str | None = Query(None, description="客户范围\uff1acollaborated/accessible/owned_or_collaborated"),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> PaginatedResponse[CustomerListResponse]:
    # 获取用户权限码
    permission_codes = _user_permission_codes(db, current_user.id, team_id)

    # 检查是否有 view:all 权限
    has_view_all = "customer:view:all" in permission_codes

    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    _require_customer_metric_field_access(
        permission_codes,
        parsed_filters or (),
        parsed_sorts or (),
    )
    _reject_unknown_customer_scope(scope)

    current_user_id = str(current_user.id)
    actual_owner_id, crud_scope, include_collaborated = _resolve_listed_customer_owner_id(
        scope=scope,
        has_view_all=has_view_all,
        current_user_id=current_user_id,
        parsed_filters=parsed_filters,
        parsed_sorts=parsed_sorts,
        legacy_owner_id=owner_id,
    )

    source_ids = None
    if source_public_id is not None:
        source_ids = resolve_public_ids_to_ids(db, team_id, _split_csv(source_public_id))
    source_ids_exclude = None
    if source_public_id_exclude is not None:
        source_ids_exclude = resolve_public_ids_to_ids(db, team_id, _split_csv(source_public_id_exclude))

    customers, total = run_or_400(lambda: customer_crud.get_multi(
        db=db,
        team_id=team_id,
        skip=skip,
        limit=limit,
        status=customer_status,
        status_exclude=status_exclude,
        industry=industry,
        industry_exclude=industry_exclude,
        city=city,
        source_ids=source_ids,
        source_ids_exclude=source_ids_exclude,
        company_scale=company_scale,
        company_scale_exclude=company_scale_exclude,
        owner_id=actual_owner_id,
        owner_id_exclude=owner_id_exclude,
        keyword=keyword,
        search=search,
        created_time_start=created_time_start,
        created_time_end=created_time_end,
        order_by=order_by,
        order_dir=order_dir,
        scope=crud_scope,
        current_user_id=current_user_id,
        include_collaborated=include_collaborated,
        filters=parsed_filters,
        sorts=parsed_sorts,
    ))

    result = _build_customer_list_responses(
        db,
        customers,
        team_id,
        permission_codes=permission_codes,
        current_user_id=current_user_id,
    )

    page = skip // limit + 1
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return PaginatedResponse[CustomerListResponse](
        items=result,
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages
    )


def _build_customer_list_responses(
    db: Session,
    customers: list[Customer],
    team_id: int,
    *,
    permission_codes: set[str] | None = None,
    current_user_id: str | None = None,
) -> list[CustomerListResponse]:
    """Batch-project customer ORM rows into list responses with display info."""
    result = []
    owner_ids = {c.owner_id for c in customers if c.owner_id}
    creator_ids = {c.creator_id for c in customers if c.creator_id}
    customer_ids = [c.id for c in customers]
    source_lead_ids = [c.source_lead_id for c in customers if c.source_lead_id]
    source_map = map_sources_by_ids(db, team_id, [c.source_id for c in customers])
    procurement_method_ids = {c.default_procurement_method_id for c in customers if c.default_procurement_method_id}

    users_info = {}
    if owner_ids or creator_ids:
        all_user_ids = owner_ids.union(creator_ids)
        if all_user_ids:
            placeholders = ','.join(':user_id_' + str(i) for i in range(len(all_user_ids)))
            users_query = text(f"""
                SELECT id, name, avatar_url
                FROM users
                WHERE id IN ({placeholders})
            """)

            params = {f'user_id_{i}': int(user_id) for i, user_id in enumerate(all_user_ids)}
            users_result = db.execute(users_query, params).fetchall()

            for row in users_result:
                users_info[str(row[0])] = {
                    'id': str(row[0]),
                    'name': row[1],
                    'avatar_url': row[2]
                }

    collaborator_user_ids: set[str] = set()
    collaborator_member_rows: Sequence[Row[Any]] = []
    if customer_ids:
        placeholders = ','.join(':customer_id_' + str(i) for i in range(len(customer_ids)))
        collaborators_query = text(f"""
            SELECT customer_id, user_id, access_level
            FROM crm_customer_members cm
            WHERE cm.team_id = :team_id
              AND cm.customer_id IN ({placeholders})
              AND cm.is_active = TRUE
            ORDER BY cm.created_time ASC, cm.id ASC
        """)
        params = {'team_id': team_id}
        params.update({f'customer_id_{i}': customer_id for i, customer_id in enumerate(customer_ids)})
        collaborator_member_rows = db.execute(collaborators_query, params).fetchall()

        collaborator_user_ids = {str(row[1]) for row in collaborator_member_rows if str(row[1]).isdigit()}

    collaborator_users_info = {}
    if collaborator_user_ids:
        placeholders = ','.join(':user_id_' + str(i) for i in range(len(collaborator_user_ids)))
        users_query = text(f"""
            SELECT id, name, avatar_url
            FROM users
            WHERE id IN ({placeholders})
        """)
        params = {f'user_id_{i}': int(user_id) for i, user_id in enumerate(collaborator_user_ids)}
        users_result = db.execute(users_query, params).fetchall()

        for row in users_result:
            collaborator_users_info[str(row[0])] = {
                'id': str(row[0]),
                'name': row[1],
                'avatar_url': row[2]
            }

    access_level_rank = {"VIEW": 1, "FOLLOW_UP": 2, "EDIT": 3}
    collaborators_by_customer: dict[int, list[dict[str, str | None]]] = {}
    current_user_access_by_customer: dict[int, str] = {}
    for customer_id, user_id, access_level in collaborator_member_rows:
        user_id_str = str(user_id)
        user_info = collaborator_users_info.get(user_id_str)
        if user_info:
            collaborators_by_customer.setdefault(customer_id, []).append(user_info)
        if current_user_id is not None and user_id_str == current_user_id and access_level:
            level_str = str(access_level)
            prev_level = current_user_access_by_customer.get(customer_id)
            if prev_level is None or access_level_rank.get(level_str, 0) > access_level_rank.get(prev_level, 0):
                current_user_access_by_customer[customer_id] = level_str
    source_lead_public_ids = {}
    if source_lead_ids:
        placeholders = ','.join(':lead_id_' + str(i) for i in range(len(source_lead_ids)))
        source_leads_query = text(f"""
            SELECT id, public_id
            FROM crm_leads
            WHERE id IN ({placeholders})
        """)
        params = {f'lead_id_{i}': lead_id for i, lead_id in enumerate(source_lead_ids)}
        source_leads_result = db.execute(source_leads_query, params).fetchall()
        source_lead_public_ids = {row[0]: row[1] for row in source_leads_result}

    procurement_methods_info = {}
    if procurement_method_ids:
        from app.models.procurement import ProcurementMethod
        methods = db.query(ProcurementMethod).filter(
            ProcurementMethod.id.in_(procurement_method_ids)
        ).all()
        for m in methods:
            procurement_methods_info[cast("int", m.id)] = {
                'id': m.id,
                'code': m.code,
                'name': m.name,
                'is_active': m.is_active
            }

    industries_info = {}
    industry_values = set()
    for customer in customers:
        if customer.industry:
            industry_values.add(customer.industry)

    # 批量查询所有行业信息(含父行业)
    if industry_values:
        from app.crud.industry import industry_crud

        industries_map = industry_crud.get_by_codes_with_parent(db, list(industry_values))
        for industry_code, industry in industries_map.items():
            # 构建完整路径:一级行业/二级行业
            if industry.level == 2 and industry.parent:
                full_name = f"{industry.parent.name}/{industry.name}"
                parent_code = industry.parent.code
            else:
                full_name = cast("str", industry.name)
                parent_code = None

            industries_info[industry_code] = {
                'code': industry.code,
                'name': full_name,
                'primary_code': parent_code,
                'primary_name': industry.parent.name if industry.parent else None,
                'secondary_name': industry.name if industry.level == 2 else None
            }
    product_payloads = product_intent_payloads_by_owner(
        db,
        link_model=CustomerProduct,
        owner_fk="customer_id",
        owner_ids=customer_ids,
    )
    empty_product_payload = product_intent_payload([])
    primary_contacts = {}
    if customer_ids:
        primary_rows = db.query(Contact).filter(
            Contact.team_id == team_id,
            Contact.customer_id.in_(customer_ids),
            Contact.is_primary == 1,
        ).all()
        primary_contacts = {contact.customer_id: contact for contact in primary_rows}

    derived_statuses = derive_customer_statuses_for_list(db, team_id, cast("list[CustomerLike]", customers))
    license_info = {
        int(c.id): (c.license_expiry_date, bool(c.license_is_permanent))
        for c in customers
    }
    analysis_rollups = load_customer_analysis_rollups(
        db, team_id, customer_ids, license_info=license_info
    )
    license_cards = load_customer_license_cards(db, team_id, customer_ids, today=business_now().date())
    empty_cards = CustomerLicenseCards(items=[], product_names=[])
    include_opportunity, include_contract, include_payment = _customer_metric_visibility(
        permission_codes
    )

    for customer in customers:
        derived = derived_statuses.get(int(customer.id))
        cards = license_cards.get(int(customer.id), empty_cards)
        customer_dict = {
            'id': customer.public_id,
            'public_id': customer.public_id,
            'account_name': customer.account_name,
            'industry': customer.industry,
            'industry_info': industries_info.get(customer.industry),
            'city': customer.city,
            'address': customer.address,
            'company_scale': customer.company_scale,
            **_customer_source_fields(db, customer, source_map),
            'status': customer.status,
            'owner_id': customer.owner_id,
            'source_lead_id': source_lead_public_ids.get(customer.source_lead_id),
            'default_procurement_method_id': customer.default_procurement_method_id,
            'return_reason': customer.return_reason,
            'returned_time': customer.returned_time,
            'creator_id': customer.creator_id,
            'created_time': customer.created_time,
            'last_modified_time': customer.last_modified_time,
            'version': customer.version,
            'license_expiry_date': customer.license_expiry_date,
            'license_is_permanent': bool(customer.license_is_permanent),
            'license_authorized_users': customer.license_authorized_users,
            'license_type': customer.license_type,
            'owner_info': users_info.get(customer.owner_id) if customer.owner_id else None,
            'collaborator_infos': collaborators_by_customer.get(customer.id, []),
            'creator_info': users_info.get(customer.creator_id) if customer.creator_id else None,
            'default_procurement_method_info': (
                procurement_methods_info.get(customer.default_procurement_method_id)
                if customer.default_procurement_method_id else None
            ),
            **product_payloads.get(customer.id, empty_product_payload),
            'licenses': cards.items,
            'product_names': cards.product_names,
            'primary_contact_name': primary_contacts[customer.id].name if customer.id in primary_contacts else None,
            'primary_contact_mobile': primary_contacts[customer.id].mobile if customer.id in primary_contacts else None,
            'derived_status': derived.status.value if derived else None,
            'derived_status_label': CUSTOMER_DERIVED_STATUS_LABELS[derived.status] if derived else None,
            'derived_stage_hint': derived.stage_hint if derived else None,
            'current_user_access_level': current_user_access_by_customer.get(customer.id),
            **(analysis_rollups.get(int(customer.id)) or CustomerAnalysisRollup()).to_response_dict(
                include_opportunity=include_opportunity,
                include_contract=include_contract,
                include_payment=include_payment,
            ),
        }
        result.append(CustomerListResponse(**customer_dict))

    return result


CUSTOMER_STATUS_LABELS = {
    CustomerStatus.FOLLOWING: "跟进中",
    CustomerStatus.WON: "已成交",
    CustomerStatus.LOST: "已流失",
    CustomerStatus.INACTIVE: "非激活",
}

LICENSE_STATUS_LABELS = {
    "none": "未授权",
    "expired": "已过期",
    "trial": "试用",
    "official": "正式",
}

PAYMENT_HEALTH_LABELS = {
    PaymentHealth.OVERDUE: "有逾期回款",
    PaymentHealth.PENDING: "有待回款",
    PaymentHealth.COMPLETED: "已全部结清",
    PaymentHealth.NONE: "无有效合同",
}

YES_NO_LABELS = {
    YES: "是",
    NO: "否",
}


def _touchpoint_kind_label(kind: str | None) -> str | None:
    if not kind:
        return None
    meta = ACTIVITY_KIND_META.get(kind)
    return meta["label"] if meta is not None else kind


def customer_license_status_label(item: CustomerListResponse) -> str:
    status = classify_license_status(
        item.license_expiry_date,
        item.license_type,
        business_now().date(),
        is_permanent=item.license_is_permanent,
    )
    return LICENSE_STATUS_LABELS[status]


def _customer_export_row(item: CustomerListResponse) -> dict[str, object]:
    return {
        "public_id": item.public_id,
        "account_name": item.account_name,
        "owner": item.owner_info.name if item.owner_info else None,
        "primary_contact_name": item.primary_contact_name,
        "primary_contact_mobile": item.primary_contact_mobile,
        "collaborators": "、".join(user.name for user in item.collaborator_infos or []),
        "city": item.city,
        "company_scale": item.company_scale,
        "status": CUSTOMER_STATUS_LABELS[CustomerStatus(item.status)],
        "license_status": customer_license_status_label(item),
        "license_authorized_users": item.license_authorized_users,
        "license_expiry_date": license_expiry_text(item.license_expiry_date, item.license_is_permanent),
        "license_details": format_license_details([license.model_dump() for license in item.licenses]),
        "default_procurement_method": (
            item.default_procurement_method_info.name
            if item.default_procurement_method_info else None
        ),
        "industry": item.industry_info.name if item.industry_info else None,
        "source": item.source_info.name if item.source_info else item.source,
        "product_name": "、".join(item.product_names) or item.product_name,
        "creator": item.creator_info.name if item.creator_info else None,
        "created_time": item.created_time,
        "last_touchpoint_at": item.last_touchpoint_at,
        "days_since_last_touchpoint": item.days_since_last_touchpoint,
        "last_touchpoint_kind": _touchpoint_kind_label(item.last_touchpoint_kind),
        "touchpoint_count_30d": item.touchpoint_count_30d,
        "last_touchpoint_summary": item.last_touchpoint_summary,
        "avg_activity_score_30d": item.avg_activity_score_30d,
        "has_overdue_followup": YES_NO_LABELS.get(item.has_overdue_followup or "", item.has_overdue_followup),
        "days_until_license_expiry": item.days_until_license_expiry,
        "deployment_count": item.deployment_count,
        "open_opportunity_count": item.open_opportunity_count,
        "open_opportunity_amount": item.open_opportunity_amount,
        "highest_opportunity_stage": item.highest_opportunity_stage,
        "won_opportunity_count": item.won_opportunity_count,
        "lost_opportunity_count": item.lost_opportunity_count,
        "total_contract_amount": item.total_contract_amount,
        "contract_count": item.contract_count,
        "last_contract_signed_date": item.last_contract_signed_date,
        "total_paid_amount": item.total_paid_amount,
        "pending_payment_amount": item.pending_payment_amount,
        "overdue_payment_amount": item.overdue_payment_amount,
        "payment_health_status": PAYMENT_HEALTH_LABELS.get(
            item.payment_health_status or "", item.payment_health_status
        ),
        "contact_count": item.contact_count,
        "has_decision_maker": YES_NO_LABELS.get(item.has_decision_maker or "", item.has_decision_maker),
    }


def _customer_export_file_stem(tab: str) -> str:
    return "客户列表-公海客户" if tab == "public" else "客户列表-全部客户"


def _resolve_customer_tab_query(
    *,
    tab: str,
    search: str | None,
    filters: list[FilterCondition],
    sorts: list[SortCondition],
    team_id: int,
    current_user: User,
    db: Session,
    permission_codes: set[str],
) -> OrmQuery[Customer]:
    has_view_all = "customer:view:all" in permission_codes

    if tab == "public":
        enforce_owner_view_scope(
            filters,
            current_user_id=str(current_user.id),
            has_view_all=has_view_all,
            permission_detail=_CUSTOMER_OWNER_PERMISSION_DETAIL,
            default_to_self=True,
        )
        return customer_crud.build_public_list_query(
            db,
            team_id=team_id,
            search=search,
            filters=filters,
            sorts=sorts,
        )

    query_scope = _CUSTOMER_PAGE_SCOPE if tab == "all" else tab
    crud_scope, include_collaborated, default_to_self = _customer_population_flags(
        query_scope, has_view_all=has_view_all,
    )
    owner_id = enforce_owner_view_scope(
        filters,
        current_user_id=str(current_user.id),
        has_view_all=has_view_all,
        permission_detail=_CUSTOMER_OWNER_PERMISSION_DETAIL,
        default_to_self=default_to_self,
    )
    return customer_crud.build_list_query(
        db,
        team_id=team_id,
        owner_id=owner_id,
        scope=crud_scope,
        current_user_id=str(current_user.id),
        include_collaborated=include_collaborated,
        search=search,
        filters=filters,
        sorts=sorts,
    )


def _resolve_customer_export_query(
    request: CustomerListExportRequest,
    team_id: int,
    current_user: User,
    db: Session,
    *,
    permission_codes: set[str] | None = None,
) -> OrmQuery[Customer]:
    effective_permissions = (
        _user_permission_codes(db, current_user.id, team_id)
        if permission_codes is None
        else permission_codes
    )
    _require_customer_metric_field_access(
        effective_permissions,
        request.filters,
        request.sorts,
        request.fields,
    )
    return _resolve_customer_tab_query(
        tab=request.tab,
        search=request.search,
        filters=request.filters,
        sorts=request.sorts,
        team_id=team_id,
        current_user=current_user,
        db=db,
        permission_codes=effective_permissions,
    )


def _iter_customer_export_rows(
    stream: Iterable[Customer],
    team_id: int,
    projection_session_factory: Callable[[], Session] = SessionLocal,
    *,
    permission_codes: set[str] | None = None,
) -> Iterator[dict[str, object]]:
    for batch in iter_batches(stream, 500):
        projection_db = projection_session_factory()
        try:
            for item in _build_customer_list_responses(
                projection_db, batch, team_id, permission_codes=permission_codes
            ):
                yield _customer_export_row(item)
        finally:
            projection_db.close()


@router.post(
    "/export",
    dependencies=[Depends(require_permission("customer:export"))],
    summary="导出客户列表",
    description="按当前筛选条件导出全部匹配客户为 Excel",
)
def export_customers(
    request: CustomerListExportRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> FileResponse:
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    query = run_or_400(
        lambda: _resolve_customer_export_query(
            request, team_id, current_user, db, permission_codes=permission_codes
        )
    )
    stream = query.enable_eagerloads(False).execution_options(stream_results=True).yield_per(500)
    rows = _iter_customer_export_rows(
        stream,
        team_id,
        projection_session_factory=SessionLocal,
        permission_codes=permission_codes,
    )
    generated = run_list_export_or_400(lambda: create_list_export_file(
        catalog=CUSTOMERS_LIST_EXPORT_CATALOG,
        selected_keys=request.fields,
        rows=rows,
        file_stem=_customer_export_file_stem(request.tab),
    ))
    return list_export_file_response(generated)


@router.post(
    "/summary",
    response_model=ListSummaryResponse,
    summary="汇总客户列表",
    description="按当前筛选条件汇总全部匹配客户的列底统计",
)
def summarize_customers(
    payload: CustomerListSummaryRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ListSummaryResponse:
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    if payload.tab == "public":
        if not (permission_codes & {"customer:view:own", "customer:view:all", "customer:claim"}):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有权限查看公海客户汇总",
            )
    elif not (permission_codes & {"customer:view:own", "customer:view:all"}):
        has_membership = (
            db.query(CustomerMember.id)
            .filter(
                CustomerMember.team_id == team_id,
                CustomerMember.user_id == str(current_user.id),
                CustomerMember.is_active.is_(True),
            )
            .first()
            is not None
        )
        if not has_membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有权限查看客户列表汇总",
            )
    _require_customer_metric_field_access(permission_codes, payload.filters, ())
    query = run_or_400(
        lambda: _resolve_customer_tab_query(
            tab=payload.tab,
            search=payload.search,
            filters=payload.filters,
            sorts=[],
            team_id=team_id,
            current_user=current_user,
            db=db,
            permission_codes=permission_codes,
        )
    )
    return execute_list_summary(
        db,
        query,
        context=ListQueryContext(
            db=db,
            team_id=team_id,
            current_user_id=str(current_user.id),
        ),
        specs=CUSTOMERS_SUMMARY_SPECS,
        permission_codes=permission_codes,
    )


@router.get(
    "/identity-resolution",
    response_model=CustomerIdentityResolutionResponse,
    summary="解析客户身份",
)
def resolve_customer_identity(
    query: str = Query(..., min_length=1, max_length=255),
    limit: int = Query(10, ge=1, le=50),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> dict[str, object]:
    from app.crud.permission import permission_crud

    permission_codes = {
        permission.code
        for permission in permission_crud.get_user_permissions(db, current_user.id, team_id)
    }
    resolution = customer_identity_resolution_application_service.resolve(
        db,
        team_id=team_id,
        user_id=current_user.id,
        permission_codes=permission_codes,
        query_text=query.strip(),
        limit=limit,
    )
    return {
        "decision": resolution.metadata.get("identity_decision", "no_match"),
        "items": resolution.items,
        "related_customers": resolution.related_customers,
        "metadata": resolution.metadata,
    }


def _build_customer_member_response(
    db: Session, member: CustomerMember, customer_public_id: str, can_manage: bool,
) -> CustomerMemberResponse:
    user_info = None
    if member.user_id:
        row = db.execute(text("""
            SELECT id, name, avatar_url
            FROM users
            WHERE id = :user_id
        """), {"user_id": int(member.user_id)}).first()
        if row:
            user_info = CustomerMemberUserInfo(
                id=str(row[0]),
                name=row[1],
                avatar_url=row[2],
            )

    return CustomerMemberResponse(
        id=member.id,
        customer_id=customer_public_id,
        user_id=member.user_id,
        member_role=member.member_role,
        access_level=member.access_level,
        remark=member.remark,
        created_by=member.created_by,
        created_time=member.created_time,
        updated_time=member.updated_time,
        user_info=user_info,
        can_manage=can_manage,
    )


@router.get("/{customer_id}/members", response_model=list[CustomerMemberResponse], summary="查询客户团队成员")
def get_customer_members(
    customer_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[CustomerMemberResponse]:
    customer = check_customer_view_permission(customer_id, team_id, current_user, db)
    from app.crud.permission import permission_crud

    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    can_manage = has_customer_right(db, customer, team_id, current_user.id, "member", permission_codes)
    members = customer_member_crud.get_by_customer(db, team_id, customer.id)
    return [_build_customer_member_response(db, member, customer.public_id, can_manage) for member in members]


@router.get(
    "/{customer_id}/member-candidates", response_model=list[CustomerMemberCandidate],
    summary="查询客户团队成员候选人",
)
def get_customer_member_candidates(
    customer_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[dict[str, object]]:
    customer = check_customer_right(customer_id, team_id, current_user, db, "member")
    return customer_member_crud.get_candidates(db, team_id, customer.id)


@router.post(
    "/{customer_id}/members", response_model=CustomerMemberResponse,
    status_code=status.HTTP_201_CREATED, summary="添加客户团队成员",
)
def add_customer_member(
    customer_id: str,
    member_in: CustomerMemberCreate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerMemberResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "member")
    if customer.owner_id == str(member_in.user_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="客户负责人无需添加为团队成员"
        )
    if not team_crud.is_member(db, team_id, int(member_in.user_id)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只能添加当前团队成员"
        )

    member = customer_member_crud.create_or_restore(
        db=db,
        team_id=team_id,
        customer_id=customer.id,
        obj_in=member_in,
        created_by=str(current_user.id),
    )
    return _build_customer_member_response(db, member, customer.public_id, True)


@router.put("/{customer_id}/members/{member_id}", response_model=CustomerMemberResponse, summary="更新客户团队成员")
def update_customer_member(
    customer_id: str,
    member_id: int,
    member_in: CustomerMemberUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerMemberResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "member")
    member = customer_member_crud.get_by_id(db, member_id, team_id)
    if not member or member.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户团队成员不存在"
        )
    updated = customer_member_crud.update(db, member, member_in)
    return _build_customer_member_response(db, updated, customer.public_id, True)


@router.delete("/{customer_id}/members/{member_id}", response_model=MessageResponse, summary="移除客户团队成员")
def remove_customer_member(
    customer_id: str,
    member_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> MessageResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "member")
    member = customer_member_crud.get_by_id(db, member_id, team_id)
    if not member or member.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="客户团队成员不存在"
        )
    customer_member_crud.deactivate(db, member)
    return MessageResponse(message="移除成功")


@router.patch("/{customer_id}/lifecycle-status", response_model=CustomerResponse, summary="更新客户快捷状态")
async def update_customer_lifecycle_status(
    customer_id: str,
    status_update: CustomerLifecycleStatusUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> CustomerResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    try:
        decision = customer_status_transition_service.plan(
            current_status=customer.status,
            target_status=status_update.status,
        )
    except CustomerStatusTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    previous_version = customer.version
    try:
        updated_customer = customer_crud.update_status_with_version(
            db,
            customer,
            status=decision.new_status,
            expected_version=status_update.expected_version,
        )
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    operation_log_service.log(
        db=db,
        event_type=EventTypes.CUSTOMER_STATUS_CHANGED,
        event_action="UPDATE",
        resource_type="CUSTOMER",
        resource_id=updated_customer.id,
        operator_id=str(current_user.id),
        operator_name=getattr(current_user, "name", None),
        team_id=team_id,
        content={
            "previous_status": decision.previous_status,
            "new_status": decision.new_status,
            "previous_version": previous_version,
            "new_version": updated_customer.version,
        },
    )
    if decision.notification_event is not None:
        outbound_notification_job_service.queue_committed(
            db,
            team_id=team_id,
            event_type=decision.notification_event,
            business_type="CUSTOMER",
            business_id=int(updated_customer.id),
            recipient_user_ids=[updated_customer.owner_id],
            actor_id=str(current_user.id),
            payload_json={"account_name": updated_customer.account_name},
        )

    return _customer_response(db, updated_customer)


@router.patch("/{customer_id}/license-snapshot", response_model=CustomerResponse, summary="更新客户授权快照")
async def update_customer_license_snapshot(
    customer_id: str,
    snapshot_update: CustomerLicenseSnapshotUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> CustomerResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    try:
        updated_customer, before, after = customer_crud.update_license_snapshot(
            db,
            customer,
            snapshot_update,
        )
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    license_audit_fields = ("license_type", "license_expiry_date", "license_is_permanent")
    changed_fields = [
        field for field in license_audit_fields
        if before.get(field) != after.get(field)
    ]

    def _audit_value(value: object) -> object:
        return value.isoformat() if hasattr(value, "isoformat") else value

    operation_log_service.log(
        db=db,
        event_type=EventTypes.CUSTOMER_LICENSE_SNAPSHOT_UPDATED,
        event_action="UPDATE",
        resource_type="CUSTOMER",
        resource_id=updated_customer.id,
        operator_id=str(current_user.id),
        operator_name=getattr(current_user, "name", None),
        team_id=team_id,
        content={
            "before": {field: _audit_value(before.get(field)) for field in license_audit_fields},
            "after": {field: _audit_value(after.get(field)) for field in license_audit_fields},
            "changed_fields": changed_fields,
            "actor_id": str(current_user.id),
            "team_id": team_id,
        },
    )
    return _customer_response(db, updated_customer)


@router.post(
    "/batch/assign",
    response_model=CommandExecutionResponse,
    dependencies=[Depends(require_permission("customer:assign"))],
    summary="批量移交客户",
    description="批量移交客户（单次上限 50 条），按条安全隔离执行并返回逐条回执与锁定合同跳过明细。",
)
def batch_assign_customers(
    request: CustomerBatchAssignRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_customer_batch_assign(
        db,
        team_id=team_id,
        current_user=current_user,
        request=request,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.post(
    "/batch/return-to-pool",
    response_model=CommandExecutionResponse,
    dependencies=[Depends(require_permission("customer:return"))],
    summary="批量退回公海",
    description="批量将客户退回公海池（单次上限 50 条），按条校验权限与版本并返回逐条回执。",
)
def batch_return_customers_to_pool(
    request: CustomerBatchReturnRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_customer_batch_return(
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
    dependencies=[Depends(require_permission("customer:claim"))],
    summary="公海客户批量领取",
    description="批量领取公海客户至当前用户名下（单次上限 50 条），按条防重与版本校验。",
)
def batch_claim_customers(
    request: CustomerBatchClaimRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
) -> object:
    return execute_customer_batch_claim(
        db,
        team_id=team_id,
        current_user=current_user,
        request=request,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
    )


@router.get(
    "/{customer_id}", response_model=CustomerDetailResponse, summary="获取客户详情",
    description="返回客户信息及其所有联系人列表",
)
def get_customer(
    customer_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerDetailResponse:
    customer = _get_viewable_customer(db, customer_id, team_id, current_user)

    contacts = contact_crud.get_by_customer_id(db, customer.id, team_id)
    
    owner_info = None
    if customer.owner_id:
        from app.crud.user import user_crud
        owner = user_crud.get_by_id(db, int(customer.owner_id))
        if owner:
            owner_info = {
                'id': str(owner.id),
                'name': owner.name,
                'avatar_url': owner.avatar_url
            }
    
    creator_info = None
    if customer.creator_id:
        from app.crud.user import user_crud
        creator = user_crud.get_by_id(db, int(customer.creator_id))
        if creator:
            creator_info = {
                'id': str(creator.id),
                'name': creator.name,
                'avatar_url': creator.avatar_url
            }
    
    procurement_method_info = None
    if customer.default_procurement_method_id:
        from app.crud.procurement import procurement_method_crud
        procurement_method = procurement_method_crud.get(db, customer.default_procurement_method_id)
        if procurement_method:
            procurement_method_info = {
                'id': procurement_method.id,
                'code': procurement_method.code,
                'name': procurement_method.name,
                'is_active': procurement_method.is_active
            }
    
    industry_info = _build_customer_industry_info(db, customer.industry)
    
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    include_opportunity, include_contract, include_payment = _customer_metric_visibility(
        permission_codes
    )
    detail_rollup = load_customer_analysis_rollups(
        db,
        team_id,
        [int(customer.id)],
        license_info={int(customer.id): (customer.license_expiry_date, bool(customer.license_is_permanent))},
    ).get(int(customer.id)) or CustomerAnalysisRollup()
    license_cards = load_customer_license_cards(
        db, team_id, [int(customer.id)], today=business_now().date(), include_detail=True
    ).get(int(customer.id))
    customer_payload = {
        **customer.__dict__,
        "id": customer.public_id,
        "public_id": customer.public_id,
        **_customer_source_fields(db, customer),
        "source_lead_id": (
            source_lead.public_id
            if (source_lead := lead_crud.get_by_id(db, customer.source_lead_id, team_id))
            else None
        ),
        **product_intent_payload(customer.product_links),
        "licenses": license_cards.items if license_cards is not None else [],
        "product_names": license_cards.product_names if license_cards is not None else [],
        **_derived_status_payload(db, customer),
        **detail_rollup.to_response_dict(
            include_opportunity=include_opportunity,
            include_contract=include_contract,
            include_payment=include_payment,
        ),
    }

    return CustomerDetailResponse.model_validate(dict(
        **customer_payload,
        contacts=[_contact_response(contact, customer.public_id) for contact in contacts],
        owner_info=owner_info,
        creator_info=creator_info,
        default_procurement_method_info=procurement_method_info,
        industry_info=industry_info,
    ))


@router.put("/{customer_id}", response_model=CustomerResponse, summary="编辑客户", description="更新客户信息")
def update_customer(
    customer_id: str,
    customer_update: CustomerUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")

    if customer_update.account_name:
        _ensure_customer_name_available(db, customer_update.account_name, team_id, exclude_customer_id=customer.id)

    try:
        updated, before, after = customer_crud.update_with_audit(db, customer, customer_update)
    except ConflictException as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AcquisitionSourceError as exc:
        _raise_source_error(exc)
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CustomerLicensePermanentError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    def _audit_value(value: object) -> object:
        return value.isoformat() if hasattr(value, "isoformat") else value

    changed_fields = list(before.keys())
    if changed_fields:
        operation_log_service.log(
            db=db,
            event_type=EventTypes.CUSTOMER_UPDATED,
            event_action="UPDATE",
            resource_type="CUSTOMER",
            resource_id=updated.id,
            operator_id=str(current_user.id),
            operator_name=getattr(current_user, "name", None),
            team_id=team_id,
            content={
                "changed_fields": changed_fields,
                "before": {field: _audit_value(before[field]) for field in changed_fields},
                "after": {field: _audit_value(after[field]) for field in changed_fields},
            },
        )

    return _customer_response(db, updated)



@router.patch(
    "/{customer_id}/status", response_model=CustomerResponse, summary="更新客户状态",
    description="用于标记赢单、输单等关键状态变更",
)
async def update_customer_status(
    customer_id: str,
    status_update: CustomerStatusUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")

    new_status = status_update.status
    previous_status = customer.status
    updated_customer = customer_crud.update_status(db, customer, new_status)

    if new_status == 1:
        event_type = OutboundNotificationEventType.ACCOUNT_STATUS_WON
    elif new_status == 2:
        event_type = OutboundNotificationEventType.ACCOUNT_STATUS_LOST
    else:
        event_type = None
    if event_type is not None:
        outbound_notification_job_service.queue_committed(
            db,
            team_id=team_id,
            event_type=event_type,
            business_type="CUSTOMER",
            business_id=int(updated_customer.id),
            recipient_user_ids=[updated_customer.owner_id],
            actor_id=str(current_user.id),
            payload_json={"account_name": updated_customer.account_name},
        )

    return _customer_response(db, updated_customer)


@router.patch(
    "/{customer_id}/lose", response_model=CustomerResponse, summary="标记输单",
    description="将客户标记为输单\uff0c必须记录输单原因",
)
async def mark_customer_as_lost(
    customer_id: str,
    lose_data: CustomerLoseRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> CustomerResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")

    if customer.status == 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该客户已标记为输单"
        )

    previous_status = customer.status
    updated_customer = customer_crud.mark_as_lost(
        db, customer, lose_data.loss_reason, str(current_user.id), current_user.name
    )

    outbound_notification_job_service.queue_committed(
        db,
        team_id=team_id,
        event_type=OutboundNotificationEventType.ACCOUNT_STATUS_LOST,
        business_type="CUSTOMER",
        business_id=int(updated_customer.id),
        recipient_user_ids=[updated_customer.owner_id],
        actor_id=str(current_user.id),
        payload_json={"account_name": updated_customer.account_name},
    )

    return _customer_response(db, updated_customer)


@router.delete(
    "/{customer_id}", response_model=MessageResponse, summary="删除客户",
    description="逻辑删除\uff0c需校验权限",
)
def delete_customer(
    customer_id: str,
    customer: Customer = _customer_delete_dependency,
    db: Session = _db_dependency
) -> MessageResponse:
    del customer_id
    try:
        # 客户删除会由数据库级联清理客户档案投影;这里不再发起普通
        # Customer Intelligence refresh,避免对已不存在的客户重算。
        # 删除审计由 customer_crud.delete() 的操作日志负责。
        customer_crud.delete(db, customer, str(customer.owner_id) if customer.owner_id else None)
        return MessageResponse(message="删除成功")
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e


@router.post(
    "/{customer_id}/contacts", response_model=ContactResponse,
    status_code=status.HTTP_201_CREATED, summary="添加联系人",
    description="为指定客户添加新联系人",
)
async def create_contact(
    customer_id: str,
    contact: ContactCreate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> ContactResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "contact")

    created_contact = contact_crud.create(db, contact, customer.id, team_id)
    return _contact_response(created_contact, customer.public_id)


@router.get(
    "/{customer_id}/contacts", response_model=list[ContactResponse],
    summary="查询联系人列表", description="获取指定客户下的全部联系人",
)
def get_contacts(
    customer_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[ContactResponse]:
    customer = _get_viewable_customer(db, customer_id, team_id, current_user)

    return [
        _contact_response(contact, customer.public_id)
        for contact in contact_crud.get_by_customer_id(db, customer.id, team_id)
    ]


@router.put(
    "/contacts/{contact_id}", response_model=ContactResponse,
    summary="编辑联系人", description="更新联系人信息",
)
async def update_contact(
    contact_id: int,
    contact_update: ContactUpdate,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> ContactResponse:
    contact = contact_crud.get_by_id(db, contact_id, team_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="联系人不存在"
        )
    customer = check_customer_right(contact.customer_id, team_id, current_user, db, "contact")

    updated_contact = contact_crud.update(db, contact, contact_update)
    return _contact_response(updated_contact, customer.public_id)


@router.patch(
    "/contacts/{contact_id}/set-primary", response_model=ContactResponse,
    summary="设置主联系人", description="设置某联系人为主联系人",
)
async def set_primary_contact(
    contact_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> ContactResponse:
    contact = contact_crud.get_by_id(db, contact_id, team_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="联系人不存在"
        )
    customer = check_customer_right(contact.customer_id, team_id, current_user, db, "contact")

    updated_contact = contact_crud.set_primary(db, contact, team_id)
    return _contact_response(updated_contact, customer.public_id)


@router.delete(
    "/contacts/{contact_id}",
    response_model=MessageResponse,
    summary="删除联系人",
    description="删除联系人",
)
async def delete_contact(
    contact_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> MessageResponse:
    contact = contact_crud.get_by_id(db, contact_id, team_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="联系人不存在"
        )
    check_customer_right(contact.customer_id, team_id, current_user, db, "contact")

    try:
        contact_crud.delete(db, contact)
        return MessageResponse(message="删除成功")
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e


@router.get(
    "/statistics/summary", response_model=StatisticsResponse,
    summary="查询统计", description="查询客户统计数据",
)
def get_statistics(
    owner_id: str = Query(None, description="负责人ID"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> StatisticsResponse:
    del current_user
    return StatisticsResponse(**customer_crud.get_statistics(db, team_id, owner_id))


@router.get("/statistics/trend", response_model=list[TrendResponse], summary="查询趋势", description="查询客户创建趋势")
def get_trend(
    days: int = Query(30, ge=1, le=365, description="查询天数"),
    owner_id: str = Query(None, description="负责人ID"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> list[TrendResponse]:
    del current_user
    trend_data = customer_crud.get_trend(db, team_id, days, owner_id)
    return [TrendResponse(**item) for item in trend_data]


@router.post(
    "/{customer_id}/return-to-pool",
    response_model=None,
    dependencies=[Depends(require_permission("customer:return"))],
    summary="客户退回公海",
    description="将客户退回到公海池\uff0c解除与负责人的绑定。新客户端使用命令结果查询保证幂等和并发安全。",
)
async def return_customer_to_pool(
    customer_id: str,
    return_data: CustomerReturnRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
    expected_version_header: int | None = Header(None, alias="X-Expected-Version"),
) -> object:
    from app.crud.permission import permission_crud

    operation_id = _normalize_optional_header_text(operation_id)
    idempotency_key = _normalize_optional_header_text(idempotency_key)
    correlation_id = _normalize_optional_header_text(correlation_id)
    expected_version_header = _normalize_optional_header_int(expected_version_header)
    if operation_id is not None and len(operation_id) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    if idempotency_key is not None and len(idempotency_key) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")

    if (
        expected_version_header is not None
        and return_data.expected_version is not None
        and expected_version_header != return_data.expected_version
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="客户版本号不一致\uff0c请刷新后重试")
    expected_version = (
        return_data.expected_version
        if return_data.expected_version is not None else expected_version_header
    )
    customer = _get_customer_or_404(db, customer_id, team_id)
    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    if not ("customer:view:all" in permission_codes or customer.owner_id == str(current_user.id)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权限操作此客户")

    modern_command = operation_id is not None or idempotency_key is not None
    if not modern_command:
        try:
            previous_owner = customer.owner_id
            updated_customer = customer_crud.return_to_pool(
                db,
                customer,
                return_data.return_reason,
                team_id,
                return_data.detailed_reason,
                expected_version=expected_version,
                commit=False,
            )
            operation_log_service.log(
                db=db,
                event_type="CUSTOMER_RETURNED_TO_POOL",
                event_action="UPDATE",
                resource_type="CUSTOMER",
                resource_id=updated_customer.id,
                operator_id=str(current_user.id),
                operator_name=getattr(current_user, "name", None),
                team_id=team_id,
                commit=False,
                remark=return_data.detailed_reason,
                content={
                    "previous_owner_id": previous_owner,
                    "new_owner_id": None,
                    "return_reason": return_data.return_reason,
                    "detailed_reason": return_data.detailed_reason,
                },
            )
            db.commit()
            db.refresh(updated_customer)
        except ValueError as exc:
            db.rollback()
            code = (
                "RESOURCE_VERSION_CONFLICT"
                if str(exc) == "RESOURCE_VERSION_CONFLICT" else "CUSTOMER_RETURN_REJECTED"
            )
            message = (
                "客户已被其他操作更新\uff0c请刷新后重试"
                if code == "RESOURCE_VERSION_CONFLICT" else str(exc)
            )
            raise HTTPException(
                status_code=(
                    status.HTTP_409_CONFLICT
                    if code == "RESOURCE_VERSION_CONFLICT" else status.HTTP_400_BAD_REQUEST
                ),
                detail={"code": code, "message": message},
            ) from exc

        _queue_customer_returned_notification(
            db,
            team_id=team_id,
            customer=updated_customer,
            previous_owner=previous_owner,
            return_reason=return_data.return_reason,
            actor_id=str(current_user.id),
        )
        return CustomerReturnResponse.model_validate({
            "customer_id": updated_customer.public_id,
            "previous_owner": previous_owner,
            "returned_time": updated_customer.returned_time,
            "return_reason": updated_customer.return_reason,
            "message": "客户已成功退回公海",
        })

    fingerprint = request_fingerprint({
        "customer_id": customer_id,
        "return_reason": return_data.return_reason,
        "detailed_reason": return_data.detailed_reason,
        "expected_version": expected_version,
    })
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            command_type="CUSTOMER_RETURN_TO_POOL",
            resource_type="CUSTOMER",
            resource_public_id=customer_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
        )
    except CommandIdempotencyConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
        ) from exc
    except CommandAlreadyInProgress as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"operation_id": str(exc), "message": "退回公海正在处理中\uff0c请查询操作结果"},
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "OPERATION_CONFLICT", "message": str(exc)},
        ) from exc

    if replay:
        db.rollback()
        return command_execution_service.to_response_payload(execution)

    command_operation_id = cast("str", execution.operation_id)
    try:
        previous_owner = customer.owner_id
        updated_customer = customer_crud.return_to_pool(
            db,
            customer,
            return_data.return_reason,
            team_id,
            return_data.detailed_reason,
            expected_version=expected_version,
            commit=False,
        )
        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_RETURNED_TO_POOL",
            event_action="UPDATE",
            resource_type="CUSTOMER",
            resource_id=updated_customer.id,
            operator_id=str(current_user.id),
            operator_name=getattr(current_user, "name", None),
            team_id=team_id,
            commit=False,
            remark=return_data.detailed_reason,
            content={
                "previous_owner_id": previous_owner,
                "new_owner_id": None,
                "return_reason": return_data.return_reason,
                "detailed_reason": return_data.detailed_reason,
            },
        )
        command_execution_service.succeed(
            db,
            execution,
            data={
                "customer": _customer_response(db, updated_customer).model_dump(mode="json"),
                "previous_owner_id": previous_owner,
                "return_reason": updated_customer.return_reason,
                "message": "客户已成功退回公海",
            },
            resource=CommandResource(
                type="CUSTOMER",
                public_id=str(updated_customer.public_id),
                version=int(updated_customer.version),
            ),
            next_actions=[CommandNextAction(id="refresh-list", label="刷新客户列表", kind="continue")],
            correlation_id=correlation_id,
        )
        db.commit()
        db.refresh(updated_customer)
    except ValueError as exc:
        db.rollback()
        error_code = (
            "RESOURCE_VERSION_CONFLICT"
            if str(exc) == "RESOURCE_VERSION_CONFLICT" else "CUSTOMER_RETURN_REJECTED"
        )
        error_message = (
            "客户已被其他操作更新\uff0c请刷新后重试"
            if error_code == "RESOURCE_VERSION_CONFLICT" else str(exc)
        )
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="CUSTOMER_RETURN_TO_POOL",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.CONFLICT,
                error_code=error_code,
                error_message=error_message,
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
                if error_code == "RESOURCE_VERSION_CONFLICT" else status.HTTP_400_BAD_REQUEST
            ),
            detail={"code": error_code, "message": error_message, "operation_id": command_operation_id},
        ) from exc
    except Exception as exc:
        logger.exception("客户退回公海提交失败", extra={"operation_id": command_operation_id})
        db.rollback()
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="CUSTOMER_RETURN_TO_POOL",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.UNKNOWN,
                error_code="CUSTOMER_RETURN_UNKNOWN",
                error_message="退回公海结果暂未确认\uff0c请查询操作结果",
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "CUSTOMER_RETURN_UNKNOWN",
                "message": "退回公海结果暂未确认\uff0c请查询操作结果",
                "operation_id": command_operation_id,
            },
        ) from exc

    _queue_customer_returned_notification(
        db,
        team_id=team_id,
        customer=updated_customer,
        previous_owner=previous_owner,
        return_reason=return_data.return_reason,
        actor_id=str(current_user.id),
    )
    return command_execution_service.to_response_payload(execution)


@router.get(
    "/public/list", response_model=PaginatedResponse[CustomerListResponse], summary="查询公海客户",
    description="获取公海池中的客户列表\uff0c支持动态排序\uff0c返回主要联系人信息",
)
def get_public_customers(
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(100, ge=1, le=100, description="返回记录数"),
    status: int | None = Query(None, description="客户状态"),
    city: str | None = Query(None, description="所在城市"),
    keyword: str | None = Query(None, description="关键词搜索"),
    search: str | None = Query(None, description="统一搜索\uff0c可搜索客户名称、简称或别名"),
    order_by: str | None = Query(None, description="排序字段"),
    order_dir: str | None = Query(None, description="排序方向\uff08asc/desc\uff09"),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency
) -> PaginatedResponse[CustomerResponse]:
    permission_codes = _user_permission_codes(db, current_user.id, team_id)
    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    _require_customer_metric_field_access(
        permission_codes,
        parsed_filters or (),
        parsed_sorts or (),
    )
    customers, total = run_or_400(lambda: customer_crud.get_public_customers(
        db, team_id=team_id, skip=skip, limit=limit,
        status=status, city=city, keyword=keyword, search=search,
        order_by=order_by, order_dir=order_dir,
        filters=parsed_filters, sorts=parsed_sorts,
    ))
    page = skip // limit + 1
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return PaginatedResponse[CustomerResponse](
        items=cast(
            "list[CustomerResponse]",
            _build_customer_list_responses(
                db,
                customers,
                team_id,
                permission_codes=permission_codes,
                current_user_id=str(current_user.id),
            ),
        ),
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages
    )


@router.post(
    "/{customer_id}/claim",
    response_model=None,
    dependencies=[Depends(require_permission("customer:claim"))],
    summary="领取客户",
    description="从公海池中领取客户。新客户端使用命令结果查询保证幂等和并发安全。",
)
def claim_customer(
    customer_id: str,
    claim_data: CustomerClaimRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
    expected_version_header: int | None = Header(None, alias="X-Expected-Version"),
) -> object:
    operation_id = _normalize_optional_header_text(operation_id)
    idempotency_key = _normalize_optional_header_text(idempotency_key)
    correlation_id = _normalize_optional_header_text(correlation_id)
    expected_version_header = _normalize_optional_header_int(expected_version_header)
    if operation_id is not None and len(operation_id) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    if idempotency_key is not None and len(idempotency_key) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")

    try:
        target_owner_id = int(claim_data.owner_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="负责人ID无效") from exc
    target_user = user_crud.get_by_id(db, target_owner_id)
    if not target_user or not team_crud.is_member(db, team_id, target_owner_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="目标负责人不存在或不属于当前团队")

    if (
        expected_version_header is not None
        and claim_data.expected_version is not None
        and expected_version_header != claim_data.expected_version
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="客户版本号不一致\uff0c请刷新后重试")
    expected_version = (
        claim_data.expected_version
        if claim_data.expected_version is not None else expected_version_header
    )
    customer = _get_customer_or_404(db, customer_id, team_id)
    modern_command = operation_id is not None or idempotency_key is not None
    if not modern_command:
        try:
            updated_customer = customer_crud.claim_customer(
                db,
                customer,
                claim_data.owner_id,
                team_id,
                expected_version=expected_version,
                commit=False,
            )
            operation_log_service.log(
                db=db,
                event_type="CUSTOMER_CLAIMED",
                event_action="UPDATE",
                resource_type="CUSTOMER",
                resource_id=updated_customer.id,
                operator_id=str(current_user.id),
                operator_name=getattr(current_user, "name", None),
                team_id=team_id,
                commit=False,
                content={
                    "previous_owner_id": None,
                    "new_owner_id": updated_customer.owner_id,
                },
            )
            db.commit()
            db.refresh(updated_customer)
            return _customer_response(db, updated_customer)
        except ValueError as exc:
            db.rollback()
            code = (
                "RESOURCE_VERSION_CONFLICT"
                if str(exc) == "RESOURCE_VERSION_CONFLICT" else "CUSTOMER_CLAIM_REJECTED"
            )
            message = (
                "客户已被其他操作更新\uff0c请刷新后重试"
                if code == "RESOURCE_VERSION_CONFLICT" else str(exc)
            )
            raise HTTPException(
                status_code=(
                    status.HTTP_409_CONFLICT
                    if code == "RESOURCE_VERSION_CONFLICT" else status.HTTP_400_BAD_REQUEST
                ),
                detail={"code": code, "message": message},
            ) from exc

    fingerprint = request_fingerprint({
        "customer_id": customer_id,
        "owner_id": claim_data.owner_id,
        "expected_version": expected_version,
    })
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(current_user.id),
            command_type="CUSTOMER_CLAIM",
            resource_type="CUSTOMER",
            resource_public_id=customer_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
        )
    except CommandIdempotencyConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
        ) from exc
    except CommandAlreadyInProgress as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"operation_id": str(exc), "message": "客户领取正在处理中\uff0c请查询操作结果"},
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "OPERATION_CONFLICT", "message": str(exc)},
        ) from exc

    if replay:
        db.rollback()
        return command_execution_service.to_response_payload(execution)

    command_operation_id = cast("str", execution.operation_id)
    try:
        updated_customer = customer_crud.claim_customer(
            db,
            customer,
            claim_data.owner_id,
            team_id,
            expected_version=expected_version,
            commit=False,
        )
        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_CLAIMED",
            event_action="UPDATE",
            resource_type="CUSTOMER",
            resource_id=updated_customer.id,
            operator_id=str(current_user.id),
            operator_name=getattr(current_user, "name", None),
            team_id=team_id,
            commit=False,
            content={
                "previous_owner_id": None,
                "new_owner_id": updated_customer.owner_id,
            },
        )
        command_execution_service.succeed(
            db,
            execution,
            data={
                "customer": _customer_response(db, updated_customer).model_dump(mode="json"),
                "message": "客户领取成功",
            },
            resource=CommandResource(
                type="CUSTOMER",
                public_id=str(updated_customer.public_id),
                version=int(updated_customer.version),
            ),
            next_actions=[CommandNextAction(id="refresh-list", label="刷新客户列表", kind="continue")],
            correlation_id=correlation_id,
        )
        db.commit()
        db.refresh(updated_customer)
    except ValueError as exc:
        db.rollback()
        error_code = (
            "RESOURCE_VERSION_CONFLICT"
            if str(exc) == "RESOURCE_VERSION_CONFLICT" else "CUSTOMER_CLAIM_REJECTED"
        )
        error_message = (
            "客户已被其他操作更新\uff0c请刷新后重试"
            if error_code == "RESOURCE_VERSION_CONFLICT" else str(exc)
        )
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="CUSTOMER_CLAIM",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.CONFLICT,
                error_code=error_code,
                error_message=error_message,
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
                if error_code == "RESOURCE_VERSION_CONFLICT" else status.HTTP_400_BAD_REQUEST
            ),
            detail={"code": error_code, "message": error_message, "operation_id": command_operation_id},
        ) from exc
    except Exception as exc:
        logger.exception("客户领取提交失败", extra={"operation_id": command_operation_id})
        db.rollback()
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(current_user.id),
                command_type="CUSTOMER_CLAIM",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.UNKNOWN,
                error_code="CUSTOMER_CLAIM_UNKNOWN",
                error_message="领取结果暂未确认\uff0c请查询操作结果",
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "CUSTOMER_CLAIM_UNKNOWN",
                "message": "领取结果暂未确认\uff0c请查询操作结果",
                "operation_id": command_operation_id,
            },
        ) from exc

    return command_execution_service.to_response_payload(execution)


@router.post(
    "/{customer_id}/assign",
    response_model=None,
    summary="移交客户",
    description=(
        "有 customer:assign 权限的用户可移交客户\uff0c并可选择同步移交关联商机及其合同。"
        "新客户端使用命令结果查询保证幂等和并发安全。"
    ),
)
def assign_customer(
    customer_id: str,
    assign_data: CustomerAssignRequest,
    team_id: int = _team_dependency,
    _current_user: User = _customer_assign_dependency,
    db: Session = _db_dependency,
    operation_id: str | None = Header(None, alias="X-Operation-Id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    correlation_id: str | None = Header(None, alias="X-Correlation-Id"),
    expected_version_header: int | None = Header(None, alias="X-Expected-Version"),
) -> object:
    """Transfer a customer as one durable, auditable command.

    Requests without command headers retain the historical response shape for
    existing scripts. The migrated UI sends command headers and receives a
    durable outcome whose ``data`` contains the explicit transfer summary.
    """
    # FastAPI injects concrete header values at runtime, while direct unit
    # calls receive the ``Header(...)`` marker as the default. Normalize the
    # latter to ``None`` so the legacy function contract remains testable.
    operation_id = _normalize_optional_header_text(operation_id)
    idempotency_key = _normalize_optional_header_text(idempotency_key)
    correlation_id = _normalize_optional_header_text(correlation_id)
    expected_version_header = _normalize_optional_header_int(expected_version_header)
    if operation_id is not None and len(operation_id) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Operation-Id 必须为 1-64 个字符")
    if idempotency_key is not None and len(idempotency_key) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key 必须为 1-128 个字符")
    if (
        expected_version_header is not None
        and assign_data.expected_version is not None
        and expected_version_header != assign_data.expected_version
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="客户版本号不一致\uff0c请刷新后重试")
    expected_version = (
        assign_data.expected_version
        if assign_data.expected_version is not None else expected_version_header
    )
    legacy_scope, normalized_scope = assign_data.normalized_transfer_scope()
    modern_command = operation_id is not None or idempotency_key is not None

    try:
        target_user_id = int(assign_data.owner_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="目标负责人ID无效") from exc

    target_user = user_crud.get_by_id(db, target_user_id)
    if not target_user or not team_crud.is_member(db, team_id, target_user_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="目标负责人不存在或不属于当前团队",
        )

    customer = _get_customer_or_404(db, customer_id, team_id)
    if not modern_command:
        try:
            legacy_assignment = cast(
                "_AssignmentDetails",
                customer_crud.assign_customer(
                    db, customer, assign_data.owner_id, team_id, legacy_scope, return_details=True
                ),
            )
            updated_customer = legacy_assignment["customer"]
            previous_owner = legacy_assignment["previous_owner_id"]
            transferred_opportunities = legacy_assignment["transferred_opportunities"]
            transferred_contracts = legacy_assignment["transferred_contracts"]
            operation_log_service.log(
                db=db,
                event_type="CUSTOMER_ASSIGNED",
                event_action="UPDATE",
                resource_type="CUSTOMER",
                resource_id=updated_customer.id,
                operator_id=str(_current_user.id),
                operator_name=getattr(_current_user, "name", None),
                team_id=team_id,
                remark=assign_data.normalized_reason(),
                content={
                    "previous_owner_id": previous_owner,
                    "new_owner_id": updated_customer.owner_id,
                    "opportunity_transfer_scope": legacy_scope,
                    "transferred_opportunities": transferred_opportunities,
                    "transferred_contracts": transferred_contracts,
                },
            )
            queue_customer_transfer_notifications(
                db,
                team_id=team_id,
                customer=updated_customer,
                previous_owner_id=previous_owner,
                new_owner_id=legacy_assignment["new_owner_id"],
                transfer_scope=legacy_scope,
                transferred_opportunities=transferred_opportunities,
                transferred_contracts=transferred_contracts,
                locked_contracts=len(legacy_assignment["skipped_objects"]),
                remark=assign_data.normalized_reason(),
                operator_id=_current_user.id,
                operator_name=getattr(_current_user, "name", None),
            )
            return CustomerAssignResponse(
                customer=_customer_response(db, updated_customer),
                transferred_opportunities=transferred_opportunities,
                transferred_contracts=transferred_contracts,
                message="客户已移交",
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    fingerprint = request_fingerprint({
        "customer_id": customer_id,
        "owner_id": assign_data.owner_id,
        "transfer_scope": normalized_scope.value,
        "expected_version": expected_version,
        "reason": assign_data.normalized_reason(),
    })
    try:
        execution, replay = command_execution_service.begin(
            db,
            team_id=team_id,
            actor_id=str(_current_user.id),
            command_type="CUSTOMER_ASSIGN",
            resource_type="CUSTOMER",
            resource_public_id=customer_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            correlation_id=correlation_id,
        )
    except CommandIdempotencyConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
        ) from exc
    except CommandAlreadyInProgress as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"operation_id": str(exc), "message": "移交正在处理中\uff0c请查询操作结果"},
        ) from exc
    except CommandOperationConflict as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "OPERATION_CONFLICT", "message": str(exc)},
        ) from exc

    if replay:
        db.rollback()
        return command_execution_service.to_response_payload(execution)

    command_operation_id = cast("str", execution.operation_id)
    try:
        details = customer_crud.assign_customer(
            db,
            customer,
            assign_data.owner_id,
            team_id,
            legacy_scope,
            expected_version=expected_version,
            reason=assign_data.normalized_reason(),
            commit=False,
            return_details=True,
        )
        if not isinstance(details, dict):
            raise RuntimeError("客户移交结果格式异常")
        assignment = cast("_AssignmentDetails", details)
        updated_customer = assignment["customer"]
        if not hasattr(updated_customer, "public_id"):
            raise RuntimeError("客户移交结果缺少客户")
        assignment_result = CustomerAssignmentResult.model_validate({
            "customer": _customer_response(db, updated_customer),
            "previous_owner_id": assignment["previous_owner_id"],
            "new_owner_id": assignment["new_owner_id"],
            "transfer_scope": normalized_scope,
            "transferred_opportunities": assignment["transferred_opportunities"],
            "transferred_contracts": assignment["transferred_contracts"],
            "updated_objects": assignment["updated_objects"],
            "skipped_objects": assignment["skipped_objects"],
            "message": "客户已移交\uff0c部分锁定合同未同步" if assignment["skipped_objects"] else "客户已移交",
        })
        effects = [
            CommandEffect(
                type=str(item["object_type"]),
                public_id=str(item["public_id"]),
                status=str(item["status"]),
                detail=item.get("detail"),
            )
            for item in [*assignment["updated_objects"], *assignment["skipped_objects"]]
        ]
        operation_log_service.log(
            db=db,
            event_type="CUSTOMER_ASSIGNED",
            event_action="UPDATE",
            resource_type="CUSTOMER",
            resource_id=updated_customer.id,
            operator_id=str(_current_user.id),
            operator_name=getattr(_current_user, "name", None),
            team_id=team_id,
            commit=False,
            remark=assign_data.normalized_reason(),
            content={
                "previous_owner_id": assignment["previous_owner_id"],
                "new_owner_id": assignment["new_owner_id"],
                "transfer_scope": normalized_scope.value,
                "transferred_opportunities": assignment["transferred_opportunities"],
                "transferred_contracts": assignment["transferred_contracts"],
                "updated_objects": assignment["updated_objects"],
                "skipped_objects": assignment["skipped_objects"],
            },
        )
        command_execution_service.succeed(
            db,
            execution,
            data=assignment_result.model_dump(mode="json"),
            resource=CommandResource(
                type="CUSTOMER",
                public_id=str(updated_customer.public_id),
                version=int(updated_customer.version),
            ),
            effects=effects,
            next_actions=[
                CommandNextAction(id="view-customer", label="查看客户详情", kind="view-detail"),
                CommandNextAction(id="refresh-list", label="刷新客户列表", kind="continue"),
            ],
            correlation_id=correlation_id,
        )
        db.commit()
        db.refresh(updated_customer)
    except ValueError as exc:
        db.rollback()
        # The command record is itself the durable conflict result.
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(_current_user.id),
                command_type="CUSTOMER_ASSIGN",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            error_code = "RESOURCE_VERSION_CONFLICT" if str(exc) == "RESOURCE_VERSION_CONFLICT" else "OWNER_CHANGED"
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.CONFLICT,
                error_code=error_code,
                error_message=(
                    "客户已被其他操作更新\uff0c请刷新后重试"
                    if error_code == "RESOURCE_VERSION_CONFLICT" else str(exc)
                ),
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "RESOURCE_VERSION_CONFLICT" if str(exc) == "RESOURCE_VERSION_CONFLICT" else "OWNER_CHANGED",
                "message": (
                    "客户已被其他操作更新\uff0c请刷新后重试"
                    if str(exc) == "RESOURCE_VERSION_CONFLICT" else str(exc)
                ),
                "operation_id": command_operation_id,
            },
        ) from exc
    except Exception as exc:
        logger.exception("客户移交提交失败", extra={"operation_id": command_operation_id})
        db.rollback()
        try:
            execution, _ = command_execution_service.begin(
                db,
                team_id=team_id,
                actor_id=str(_current_user.id),
                command_type="CUSTOMER_ASSIGN",
                resource_type="CUSTOMER",
                resource_public_id=customer_id,
                operation_id=command_operation_id,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                correlation_id=correlation_id,
            )
            command_execution_service.fail(
                db,
                execution,
                status=CommandExecutionStatus.UNKNOWN,
                error_code="CUSTOMER_ASSIGN_UNKNOWN",
                error_message="移交结果暂未确认\uff0c请查询操作结果",
                retryable=True,
            )
            db.commit()
        except Exception:
            db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "CUSTOMER_ASSIGN_UNKNOWN",
                "message": "移交结果暂未确认\uff0c请查询操作结果",
                "operation_id": command_operation_id,
            },
        ) from exc

    queue_customer_transfer_notifications(
        db,
        team_id=team_id,
        customer=updated_customer,
        previous_owner_id=assignment["previous_owner_id"],
        new_owner_id=assignment["new_owner_id"],
        transfer_scope=legacy_scope,
        transferred_opportunities=assignment["transferred_opportunities"],
        transferred_contracts=assignment["transferred_contracts"],
        locked_contracts=len(assignment["skipped_objects"]),
        remark=assign_data.normalized_reason(),
        operator_id=_current_user.id,
        operator_name=getattr(_current_user, "name", None),
        idempotency_key=f"{team_id}:customer_transferred:{command_operation_id}",
    )
    return command_execution_service.to_response_payload(execution)

