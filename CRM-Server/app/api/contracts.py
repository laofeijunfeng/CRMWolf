import logging
import os
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, TypedDict, cast
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Query as OrmQuery
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.deps import (
    ContractFinanceView,
    check_contract_delete_permission,
    check_contract_edit_permission,
    check_contract_view_permission,
    check_customer_view_permission,
    check_opportunity_view_permission,
    contract_finance_view,
    customer_contract_owner_scope,
    get_current_active_user,
    get_current_user_team,
    require_permission,
    require_view_scope_user_id,
    user_can_read_contract,
    user_is_customer_collaborator,
    view_scope_from_codes,
)
from app.core.list_export import (
    CONTRACTS_LIST_EXPORT_CATALOG,
    create_list_export_file,
    iter_batches,
    list_export_file_response,
    run_list_export_or_400,
)
from app.core.list_query import (
    enforce_owner_view_scope,
    optional_request_list_query,
    run_or_400,
    uses_unified_list_query,
)
from app.core.list_query.license_status import license_expiry_text
from app.crud.contract import ApprovalService, contract_crud
from app.crud.customer import contact_crud
from app.crud.opportunity import opportunity_crud
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.contract import (
    ContractChangeCreate,
    ContractChangeResponse,
    ContractChartBucketContracts,
    ContractChartResponse,
    ContractCreate,
    ContractDetailResponse,
    ContractFinancialSnapshotResponse,
    ContractInternalCreate,
    ContractListResponse,
    ContractResponse,
    ContractRevokeCreate,
    ContractRevokeFulfillmentSnapshotResponse,
    ContractRevokeResponse,
    ContractStatusEnum,
    ContractTradePartyBilling,
    ContractUpdate,
    MessageResponse,
    contract_change_response,
    contract_revoke_response,
    fulfillment_snapshot_for_view,
)
from app.schemas.list_export import ContractListExportRequest
from app.services import contract_chart_stats
from app.services.contract_change import (
    ContractChangeAttachment,
    ContractChangeError,
    ContractNotFoundError,
    contract_change_service,
)
from app.services.contract_revoke import (
    ContractNotFoundError as RevokeContractNotFoundError,
)
from app.services.contract_revoke import (
    ContractRevokeAttachment,
    ContractRevokeError,
    contract_revoke_service,
)
from app.services.customer_analysis_rules import non_revoked_contract_clause
from app.services.deal_journey_ref import resolve_deal_journey_ref
from app.services.file_storage import FileStorageError, file_storage_service
from app.services.outbound_notification_job_service import outbound_notification_job_service
from app.services.trade_party import trade_party_display_fields
from app.utils.public_id import is_opportunity_public_id

if TYPE_CHECKING:
    from app.models.approval import Approval

_team_dependency = Depends(get_current_user_team)
_user_dependency = Depends(get_current_active_user)
_db_dependency = Depends(get_db)
_contract_view_dependency = Depends(check_contract_view_permission)
_contract_edit_dependency = Depends(check_contract_edit_permission)
_contract_delete_dependency = Depends(check_contract_delete_permission)
_required_contract_file = File(..., description="合同邮件附件\uff08PDF/DOCX\uff0c必传\uff09")
_optional_change_file = File(None)
_optional_revoke_file = File(None)
_standard_unit_price_query = Query(None, description="按客单价筛选")
_standard_unit_price_exclude_query = Query(None, description="排除的客单价")
_signing_date_start_query = Query(None, description="签署日期起始")
_signing_date_end_query = Query(None, description="签署日期结束")
_effective_date_start_query = Query(None, description="生效日期起始")
_effective_date_end_query = Query(None, description="生效日期结束")
_expiry_date_start_query = Query(None, description="到期日期起始")
_expiry_date_end_query = Query(None, description="到期日期结束")
_license_expiry_date_start_query = Query(
    None, description="授权时间起始\uff0c按最新已签发正式 License 到期时间筛选",
)
_license_expiry_date_end_query = Query(
    None, description="授权时间结束\uff0c按最新已签发正式 License 到期时间筛选",
)
_status_query = Query(
    None,
    description=(
        "按合同状态筛选\uff0c可选值\uff1aDRAFT(草稿)、PENDING_REVIEW(待审核)、SIGNED(已签署)、"
        "EXPIRED(已到期)、TERMINATED(已终止)"
    ),
)
_chart_standard_unit_price_query = Query(None)
_chart_standard_unit_price_exclude_query = Query(None)
_chart_signing_date_start_query = Query(None)
_chart_signing_date_end_query = Query(None)
_chart_effective_date_start_query = Query(None)
_chart_effective_date_end_query = Query(None)
_chart_expiry_date_start_query = Query(None)
_chart_expiry_date_end_query = Query(None)
_chart_license_expiry_date_start_query = Query(None)
_chart_license_expiry_date_end_query = Query(None)

logger = logging.getLogger(__name__)


class _UserInfo(TypedDict):
    id: str
    name: str | None
    email: str | None
    mobile: str | None
    avatar_url: str | None


class _CustomerInfo(TypedDict):
    id: str
    public_id: str
    account_name: str | None


class _OpportunityInfo(TypedDict):
    id: str
    opportunity_name: str | None
    purchase_type: str | None


class _LicenseInfo(TypedDict):
    authorized_users: int | None
    expiry_date: date | None
    is_permanent: bool


router = APIRouter(prefix="/v1/contracts", tags=["合同管理"])


def _queue_pending_approval_notification(
    db: Session, approval: "Approval | None", *, actor_id: str | None = None,
) -> None:
    if approval is None or approval.current_node_id is None:
        return
    try:
        request = outbound_notification_job_service.enqueue_pending_for_approval(
            db,
            approval=approval,
            team_id=int(approval.team_id),
            actor_id=actor_id,
        )
    except Exception as notify_error:
        logger.error(
            "合同审批通知入队失败\uff08contract_id=%s\uff09: %s",
            getattr(approval, "business_id", None),
            notify_error,
            exc_info=True,
        )
        return
    outbound_notification_job_service.commit_and_kick(db, request)


def _get_user_basic_info(db: Session, user_id: str | None) -> _UserInfo | None:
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
        "avatar_url": user_data[4]
    }


def _get_customer_basic_info(db: Session, customer_id: int | None) -> _CustomerInfo | None:
    if not customer_id:
        return None
    customer_data = db.execute(text("""
        SELECT public_id, account_name
        FROM crm_customers
        WHERE id = :customer_id
    """), {"customer_id": customer_id}).first()
    if not customer_data:
        return None
    return {
        "id": customer_data[0],
        "public_id": customer_data[0],
        "account_name": customer_data[1],
    }


def _get_opportunity_list_info(db: Session, opportunity_id: int | None) -> _OpportunityInfo | None:
    if not opportunity_id:
        return None

    opportunity_data = db.execute(text("""
        SELECT public_id, opportunity_name, purchase_type
        FROM crm_opportunities
        WHERE id = :opportunity_id
    """), {"opportunity_id": opportunity_id}).first()

    if not opportunity_data:
        return None

    return {
        "id": opportunity_data[0],
        "opportunity_name": opportunity_data[1],
        "purchase_type": opportunity_data[2],
    }



def _ensure_opportunity_ready_for_contract(db: Session, opportunity: Opportunity, team_id: int) -> None:
    from app.models.opportunity import OpportunityStatus
    from app.services.opportunity_presenter import resolve_opportunity_approval_phase

    if opportunity.status != OpportunityStatus.WON.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只能从赢单商机创建合同"
        )
    if resolve_opportunity_approval_phase(db, opportunity, team_id) != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="商机审批通过后才能创建合同"
        )


def _get_opportunity_by_public_id_or_404(db: Session, opportunity_id: str, team_id: int) -> Opportunity:
    if not is_opportunity_public_id(opportunity_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在"
        )

    opportunity = opportunity_crud.get_by_public_id(db, opportunity_id, team_id)
    if not opportunity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="商机不存在"
        )
    return opportunity


def _get_latest_official_license_info(db: Session, contract_id: int | None) -> _LicenseInfo | None:
    if not contract_id:
        return None

    license_data = db.execute(text("""
        SELECT authorized_users, expiry_date, is_permanent
        FROM crm_license_applications
        WHERE contract_id = :contract_id
          AND license_type = 'OFFICIAL'
          AND status = 'ISSUED'
        ORDER BY last_modified_time DESC, id DESC
        LIMIT 1
    """), {"contract_id": contract_id}).first()

    if not license_data:
        return None

    return {
        "authorized_users": license_data[0],
        "expiry_date": license_data[1],
        "is_permanent": bool(license_data[2]),
    }


def _trade_party_hidden_map(
    db: Session, team_id: int, viewer_id: int | None, customer_ids: Iterable[int | None]
) -> dict[int, bool]:
    """查看人看不到作为交易主体的客户时, 合同响应里不给主体ID和名称; 没有查看人上下文时一律隐藏."""
    from app.services.trade_party import trade_party_is_visible

    hidden: dict[int, bool] = {}
    for customer_id in customer_ids:
        if customer_id is None or int(customer_id) in hidden:
            continue
        hidden[int(customer_id)] = (
            viewer_id is None or not trade_party_is_visible(db, team_id, int(customer_id), viewer_id)
        )
    return hidden


def _contract_trade_party_hidden(
    db: Session, team_id: int, contract: Contract, viewer_id: int | None
) -> bool:
    if contract.trade_party_customer_id is None:
        return False
    return _trade_party_hidden_map(db, team_id, viewer_id, [contract.trade_party_customer_id])[
        int(contract.trade_party_customer_id)
    ]


def _contract_response_base(
    db: Session,
    contract: Contract,
    *,
    customer_info: _CustomerInfo | None = None,
    opportunity_info: _OpportunityInfo | None = None,
    trade_party_info: _CustomerInfo | None = None,
    resolve_trade_party: bool = True,
    trade_party_hidden: bool = False,
) -> dict[str, Any]:
    if customer_info is None:
        customer_info = _get_customer_basic_info(db, contract.customer_id)
    if opportunity_info is None:
        opportunity_info = _get_opportunity_list_info(db, contract.opportunity_id)
    if resolve_trade_party:
        trade_party_info = _get_customer_basic_info(db, contract.trade_party_customer_id)
    if trade_party_hidden:
        trade_party_info = None
    return {
        "id": contract.id,
        "contract_number": contract.contract_number,
        "contract_name": contract.contract_name,
        "customer_id": customer_info["id"] if customer_info else None,
        "opportunity_id": opportunity_info["id"] if opportunity_info else None,
        "trade_party_customer_id": trade_party_info["id"] if trade_party_info else None,
        "trade_party_name": trade_party_info["account_name"] if trade_party_info else None,
        "trade_party_hidden": trade_party_hidden,
        "signing_contact_id": contract.signing_contact_id,
        "user_count": contract.user_count,
        "total_amount": float(contract.total_amount),
        "license_type": contract.license_type,
        "subscription_years": contract.subscription_years,
        "standard_unit_price": float(contract.standard_unit_price),
        "status": contract.status,
        "approval_phase": contract.approval_phase,
        "signing_date": contract.signing_date,
        "effective_date": contract.effective_date,
        "expiry_date": contract.expiry_date,
        "revoked_at": contract.revoked_at,
        "owner_id": contract.owner_id,
        "creator_id": contract.creator_id,
        "created_time": contract.created_time,
        "last_modified_time": contract.last_modified_time,
        "contract_file_path": contract.contract_file_path,
        "contract_file_name": contract.contract_file_name,
        "contract_file_size": contract.contract_file_size,
        "contract_file_mime_type": contract.contract_file_mime_type,
    }


def _contract_list_response_dict(
    db: Session,
    contract: Contract,
    *,
    customer_info: _CustomerInfo | None = None,
    opportunity_info: _OpportunityInfo | None = None,
    viewer_id: int | None = None,
    trade_party_hidden: bool | None = None,
) -> dict[str, Any]:
    customer_info = customer_info if customer_info is not None else _get_customer_basic_info(db, contract.customer_id)
    opportunity_info = (
        opportunity_info
        if opportunity_info is not None
        else _get_opportunity_list_info(db, contract.opportunity_id)
    )
    latest_license = _get_latest_official_license_info(db, contract.id)

    hidden = trade_party_hidden
    if hidden is None:
        hidden = _contract_trade_party_hidden(db, int(contract.team_id), contract, viewer_id)
    contract_dict = _contract_response_base(db, contract, trade_party_hidden=hidden)
    contract_dict.update({
        "customer_name": customer_info["account_name"] if customer_info else None,
        "opportunity_name": opportunity_info["opportunity_name"] if opportunity_info else None,
        "purchase_type": opportunity_info["purchase_type"] if opportunity_info else None,
        "license_authorized_users": (
            latest_license["authorized_users"] if latest_license else contract.user_count
        ),
        "license_expiry_date": latest_license["expiry_date"] if latest_license else None,
        "license_is_permanent": bool(latest_license and latest_license["is_permanent"]),
        "customer_info": customer_info,
        "opportunity_info": (
            {
                "id": opportunity_info["id"],
                "opportunity_name": opportunity_info["opportunity_name"],
            }
            if opportunity_info
            else None
        ),
        "owner_info": _get_user_basic_info(db, contract.owner_id),
        "creator_info": _get_user_basic_info(db, contract.creator_id),
    })
    return contract_dict


def _trade_party_detail_fields(
    db: Session, team_id: int, contract: Contract, current_user: User, perm_codes: set[str]
) -> dict[str, Any]:
    """合同详情里的交易主体: 展示字段按查看人可见性给, 开票与付款信息按抬头读取权限给。"""
    from app.crud.invoice import invoice_title_crud
    from app.permissions.catalog import INVOICE_TITLE_READ_CODES

    fields = trade_party_display_fields(db, team_id, contract.trade_party_customer_id, current_user.id)
    trade_party_customer = (
        db.query(Customer).filter(Customer.id == contract.trade_party_customer_id, Customer.team_id == team_id).first()
        if contract.trade_party_customer_id
        else None
    )
    if fields["trade_party_hidden"]:
        # 看不到主体就什么都不给: 不查它的默认抬头, 也不返回开票信息.
        return {
            "trade_party_customer_id": None,
            "trade_party_name": None,
            "trade_party_hidden": True,
            "trade_party_info": None,
            "trade_party_billing": None,
        }
    trade_party_info: _CustomerInfo | None = {
        "id": trade_party_customer.public_id,
        "public_id": trade_party_customer.public_id,
        "account_name": trade_party_customer.account_name,
    } if trade_party_customer else None

    billing: ContractTradePartyBilling | None = None
    # 默认付款方 = 交易主体名称; 未指定主体时就是客户自己。
    payer = trade_party_customer or db.query(Customer).filter(Customer.id == contract.customer_id).first()
    can_read_titles = bool(perm_codes & INVOICE_TITLE_READ_CODES) or (
        "customer:billing_edit:own" in perm_codes
        and payer is not None
        and str(payer.owner_id) == str(current_user.id)
    )
    if can_read_titles:
        default_title = (
            invoice_title_crud.get_default_title(db, int(contract.trade_party_customer_id), team_id)
            if contract.trade_party_customer_id
            else None
        )
        billing = ContractTradePartyBilling(
            default_invoice_title=default_title.title if default_title else None,
            taxpayer_id=default_title.taxpayer_id if default_title else None,
            bank_name=default_title.bank_name if default_title else None,
            bank_account=default_title.bank_account if default_title else None,
            default_payer_name=payer.account_name if payer else None,
        )
    return {
        "trade_party_customer_id": fields["trade_party_customer_id"],
        "trade_party_name": (
            trade_party_customer.account_name if trade_party_customer else None
        ),
        "trade_party_hidden": fields["trade_party_hidden"],
        "trade_party_info": trade_party_info,
        "trade_party_billing": billing,
    }


def _parse_contract_payload(contract_payload: str) -> ContractCreate:
    try:
        return ContractCreate.model_validate_json(contract_payload)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"合同参数格式错误\uff1a{e}",
        ) from e


def _contract_file_content_type(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    content_type_map = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    return content_type_map.get(ext, "application/octet-stream")


def _content_disposition(filename: str) -> str:
    safe_filename = os.path.basename(filename).replace("\r", "").replace("\n", "")
    fallback_name = safe_filename.encode("ascii", "ignore").decode("ascii") or "contract_file"
    quoted_name = quote(safe_filename, safe="")
    return f"attachment; filename=\"{fallback_name}\"; filename*=UTF-8''{quoted_name}"


def _lock_created_contract_for_file_commit(
    db: Session, contract: Contract, *, team_id: int,
) -> Contract:
    """Fence the file transaction on the owning customer before touching the contract."""
    if int(contract.team_id) != int(team_id):
        raise ValueError("合同所属团队已变更\uff0c请重试")
    customer_id = int(contract.customer_id)
    with db.no_autoflush:
        locked = db.query(Contract).filter(
            Contract.id == contract.id, Contract.team_id == team_id,
        ).populate_existing().with_for_update().one_or_none()
    if locked is None or int(locked.customer_id) != customer_id:
        db.rollback()
        raise ValueError("合同所属客户已变更\uff0c请重试")
    return locked


def _discard_contract_after_file_failure(db: Session, contract: Contract, *, team_id: int) -> None:
    """Remove a just-created contract whose attachment could not be stored.

    ``contract_crud.create`` already committed the contract and re-derived its
    journey status with that unpaid draft in scope. Removing the contract puts
    the journey back where it was, so the status is re-derived again before the
    commit (CRM-311).
    """
    from app.services.deal_journey_service import deal_journey_service

    locked = _lock_created_contract_for_file_commit(db, contract, team_id=team_id)
    deal_journey_id = locked.deal_journey_id
    db.delete(locked)
    deal_journey_service.refresh_closure_status(db, deal_journey_id)
    db.commit()


@router.post(
    "/",
    response_model=ContractResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission("contract:create"))],
    summary="创建合同",
    description="""
手动创建新合同\uff0c系统自动生成合同编号并计算标准单价。

**功能说明\uff1a**
- 创建合同实例\uff0c自动生成唯一合同编号
- 根据合同金额、用户数、授权模式计算标准单价
- 根据授权模式和订阅年限计算到期日期
- 初始状态为草稿\uff08DRAFT\uff09\uff0c可编辑

**业务场景\uff1a**
- 销售人员为客户创建合同
- 商务谈判达成后建立合同记录
""",
)
async def create_contract(
    contract_payload: str = Form(..., description="合同 JSON 数据"),
    file: UploadFile = _required_contract_file,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractResponse:
    contract = _parse_contract_payload(contract_payload)
    file_content = await file.read()
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请上传合同邮件附件"
        )

    customer = check_customer_view_permission(contract.customer_id, team_id, current_user, db)

    opportunity = _get_opportunity_by_public_id_or_404(db, contract.opportunity_id, team_id)

    contact = contact_crud.get_by_id(db, contract.signing_contact_id, team_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="联系人不存在"
        )

    # 签约人必须属于交易主体(商机没指定主体时就是客户自己).
    if contact.customer_id != (opportunity.trade_party_customer_id or customer.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="签约人不属于该交易主体"
        )

    if opportunity.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="商机关联的客户与合同客户不一致"
        )

    _ensure_opportunity_ready_for_contract(db, opportunity, team_id)

    internal_contract = ContractInternalCreate(
        contract_name=contract.contract_name,
        customer_id=customer.id,
        opportunity_id=opportunity.id,
        signing_contact_id=contract.signing_contact_id,
        user_count=contract.user_count,
        total_amount=contract.total_amount,
        license_type=contract.license_type,
        subscription_years=contract.subscription_years,
        signing_date=contract.signing_date,
        effective_date=contract.effective_date,
        owner_id=contract.owner_id,
    )

    try:
        db_contract = contract_crud.create(
            db=db,
            obj_in=internal_contract,
            creator_id=str(current_user.id),
            team_id=team_id
        )

        try:
            contract_file_path = file_storage_service.save_contract_file(
                team_id=team_id,
                contract_id=db_contract.id,
                filename=file.filename,
                content=file_content,
            )
        except FileStorageError as file_error:
            _discard_contract_after_file_failure(db, db_contract, team_id=team_id)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(file_error)
            ) from file_error

        db_contract = _lock_created_contract_for_file_commit(db, db_contract, team_id=team_id)
        db_contract.contract_file_path = contract_file_path
        db_contract.contract_file_name = file.filename
        db_contract.contract_file_size = len(file_content)
        db_contract.contract_file_mime_type = file.content_type
        db.commit()
        db.refresh(db_contract)

        # 提交审批并入队通知
        approval = ApprovalService.submit_for_approval(db, db_contract.id)
        _queue_pending_approval_notification(db, approval, actor_id=str(current_user.id))

        return ContractResponse(**_contract_response_base(
            db, db_contract, trade_party_hidden=_contract_trade_party_hidden(db, team_id, db_contract, current_user.id)
        ))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e


@router.get(
    "/{contract_id}/file",
    summary="下载合同附件",
    description="下载或预览合同邮件附件。仅支持 PDF / DOCX。",
)
async def download_contract_file(
    contract_id: int,
    contract: Contract = _contract_view_dependency,
) -> Response:
    if not contract.contract_file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该合同未上传附件",
        )

    try:
        full_path = file_storage_service.get_full_path(contract.contract_file_path)
    except FileStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="文件路径非法",
        ) from exc

    if not os.path.exists(full_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="文件不存在",
        )

    with open(full_path, "rb") as f:
        content = f.read()

    filename = contract.contract_file_name or (
        f"contract_{contract_id}{os.path.splitext(contract.contract_file_path)[1].lower()}"
    )
    return Response(
        content=content,
        media_type=contract.contract_file_mime_type or _contract_file_content_type(contract.contract_file_path),
        headers={
            "Content-Disposition": _content_disposition(filename)
        },
    )


@router.post(
    "/from-opportunity/{opportunity_id}",
    dependencies=[Depends(require_permission("contract:create"))],
    response_model=ContractResponse,
    status_code=status.HTTP_201_CREATED,
    summary="根据商机创建合同",
    description="""
从赢单商机快速创建合同\uff0c简化销售流程。

**功能说明\uff1a**
- 根据赢单商机快速生成合同
- 自动使用商机的实际成交金额
- 自动关联客户和签约联系人
- 生成的合同为草稿状态

**业务场景\uff1a**
- 商机赢单后直接生成合同
- 减少手动创建合同的工作量
""",
)
async def create_contract_from_opportunity(
    opportunity_id: str,
    contract_name: str = Form(..., description="合同名称\uff0c如\uff1aXX公司软件采购合同"),
    signing_contact_id: int = Form(..., description="签约联系人ID\uff0c必须是该商机的客户下的联系人"),
    file: UploadFile = _required_contract_file,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractResponse:
    from app.models.opportunity import OpportunityStatus

    opportunity = _get_opportunity_by_public_id_or_404(db, opportunity_id, team_id)
    check_customer_view_permission(cast("str", opportunity.customer_id), team_id, current_user, db)

    if opportunity.status != OpportunityStatus.WON.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只能从赢单商机创建合同"
        )

    file_content = await file.read()
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请上传合同邮件附件"
        )

    contact = contact_crud.get_by_id(db, signing_contact_id, team_id)
    if not contact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="联系人不存在"
        )

    # 签约人必须属于交易主体(商机没指定主体时就是商机关联的客户).
    if contact.customer_id != (opportunity.trade_party_customer_id or opportunity.customer_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="签约人不属于该交易主体"
        )

    try:
        db_contract = contract_crud.create_from_opportunity(
            db=db,
            opportunity_id=opportunity.id,
            customer_id=opportunity.customer_id,
            signing_contact_id=signing_contact_id,
            contract_name=contract_name,
            creator_id=str(current_user.id),
            team_id=team_id
        )

        try:
            contract_file_path = file_storage_service.save_contract_file(
                team_id=team_id,
                contract_id=db_contract.id,
                filename=file.filename,
                content=file_content,
            )
        except FileStorageError as file_error:
            _discard_contract_after_file_failure(db, db_contract, team_id=team_id)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(file_error)
            ) from file_error

        db_contract = _lock_created_contract_for_file_commit(db, db_contract, team_id=team_id)
        db_contract.contract_file_path = contract_file_path
        db_contract.contract_file_name = file.filename
        db_contract.contract_file_size = len(file_content)
        db_contract.contract_file_mime_type = file.content_type
        db.commit()
        db.refresh(db_contract)

        # 提交审批并入队通知
        approval = ApprovalService.submit_for_approval(db, db_contract.id)
        _queue_pending_approval_notification(db, approval, actor_id=str(current_user.id))

        return ContractResponse(**_contract_response_base(
            db, db_contract, trade_party_hidden=_contract_trade_party_hidden(db, team_id, db_contract, current_user.id)
        ))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e


@router.get("/", response_model=PaginatedResponse[ContractListResponse], summary="查询合同列表", description="""
查询合同列表\uff0c支持多条件筛选和分页。

**功能说明\uff1a**
- 支持分页查询合同列表
- 可按客户、状态、授权模式等多条件筛选
- 返回合同及其关联的客户、商机、创建人信息

**业务场景\uff1a**
- 查看所有合同
- 按客户筛选合同
- 按状态筛选草稿、审批中、已签署等合同
""")
def get_contracts(
    skip: int = Query(0, ge=0, description="分页跳过记录数\uff0c从0开始\uff0c默认为0表示第一页"),
    limit: int = Query(100, ge=1, le=100, description="每页记录数\uff0c默认100\uff0c最大100"),
    customer_id: str | None = Query(None, description="按客户对外ID筛选\uff0c传入客户ID后只返回该客户的合同"),
    contract_status: str | None = Query(None, alias="status", description="按合同状态筛选\uff0c多个值用逗号分隔"),
    status_exclude: str | None = Query(None, description="排除的合同状态\uff0c多个值用逗号分隔"),
    license_type: str | None = Query(None, description="按授权模式筛选\uff0c多个值用逗号分隔"),
    license_type_exclude: str | None = Query(None, description="排除的授权模式\uff0c多个值用逗号分隔"),
    purchase_type: str | None = Query(None, description="按采购类型筛选\uff0c多个值用逗号分隔"),
    purchase_type_exclude: str | None = Query(None, description="排除的采购类型\uff0c多个值用逗号分隔"),
    subscription_years: int | None = Query(None, description="按采购年限筛选"),
    subscription_years_exclude: int | None = Query(None, description="排除的采购年限"),
    license_authorized_users: int | None = Query(
        None, description="按授权数量筛选\uff0c优先使用最新已签发正式 License 授权数量",
    ),
    license_authorized_users_exclude: int | None = Query(None, description="排除的授权数量"),
    standard_unit_price: Decimal | None = _standard_unit_price_query,
    standard_unit_price_exclude: Decimal | None = _standard_unit_price_exclude_query,
    contract_number: str | None = Query(None, description="按合同编号模糊搜索\uff0c支持部分匹配"),
    keyword: str | None = Query(None, description="关键词搜索\uff0c可搜索合同名称、合同编号等字段"),
    search: str | None = Query(None, description="统一搜索\uff0c可搜索合同编号、合同名称、客户或商机"),
    customer_keyword: str | None = Query(None, description="客户名称关键词"),
    opportunity_keyword: str | None = Query(None, description="商机名称关键词"),
    owner_id: str | None = Query(None, description="按合同负责人ID筛选"),
    owner_id_exclude: str | None = Query(None, description="排除的合同负责人ID\uff0c多个值用逗号分隔"),
    signing_date_start: date | None = _signing_date_start_query,
    signing_date_end: date | None = _signing_date_end_query,
    effective_date_start: date | None = _effective_date_start_query,
    effective_date_end: date | None = _effective_date_end_query,
    expiry_date_start: date | None = _expiry_date_start_query,
    expiry_date_end: date | None = _expiry_date_end_query,
    license_expiry_date_start: date | None = _license_expiry_date_start_query,
    license_expiry_date_end: date | None = _license_expiry_date_end_query,
    order_by: str | None = Query(None, description="排序字段"),
    order_dir: str | None = Query(None, description="排序方向\uff08asc/desc\uff09"),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> PaginatedResponse[ContractListResponse]:
    has_view_all = require_view_scope_user_id(db, current_user, team_id, "contract") is None

    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    if uses_unified_list_query(filters=parsed_filters, sorts=parsed_sorts):
        actual_owner_id = enforce_owner_view_scope(
            parsed_filters or [],
            current_user_id=str(current_user.id),
            has_view_all=has_view_all,
            permission_detail="只能查看自己负责的合同\uff0c或需要 contract:view:all 权限查看他人数据",
        )
    else:
        actual_owner_id = owner_id
        requested_owner_ids = (
            [item.strip() for item in actual_owner_id.split(",") if item.strip()] if actual_owner_id else []
        )
        if (
            requested_owner_ids
            and any(item != str(current_user.id) for item in requested_owner_ids)
            and not has_view_all
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能查看自己负责的合同\uff0c或需要 contract:view:all 权限查看他人数据"
            )
        if actual_owner_id is None and not has_view_all:
            actual_owner_id = str(current_user.id)

    internal_customer_id = None
    if customer_id:
        customer = check_customer_view_permission(customer_id, team_id, current_user, db)
        internal_customer_id = customer.id

    contracts, total = run_or_400(lambda: contract_crud.get_multi(
        db=db,
        team_id=team_id,
        skip=skip,
        limit=limit,
        customer_id=internal_customer_id,
        status=contract_status,
        status_exclude=status_exclude,
        license_type=license_type,
        license_type_exclude=license_type_exclude,
        purchase_type=purchase_type,
        purchase_type_exclude=purchase_type_exclude,
        subscription_years=subscription_years,
        subscription_years_exclude=subscription_years_exclude,
        license_authorized_users=license_authorized_users,
        license_authorized_users_exclude=license_authorized_users_exclude,
        standard_unit_price=standard_unit_price,
        standard_unit_price_exclude=standard_unit_price_exclude,
        contract_number=contract_number,
        keyword=keyword,
        search=search,
        customer_keyword=customer_keyword,
        opportunity_keyword=opportunity_keyword,
        owner_id=actual_owner_id,
        owner_id_exclude=owner_id_exclude,
        signing_date_start=signing_date_start,
        signing_date_end=signing_date_end,
        effective_date_start=effective_date_start,
        effective_date_end=effective_date_end,
        expiry_date_start=expiry_date_start,
        expiry_date_end=expiry_date_end,
        license_expiry_date_start=license_expiry_date_start,
        license_expiry_date_end=license_expiry_date_end,
        order_by=order_by,
        order_dir=order_dir,
        filters=parsed_filters,
        sorts=parsed_sorts,
    ))
    
    hidden_map = _trade_party_hidden_map(
        db, team_id, current_user.id, [contract.trade_party_customer_id for contract in contracts]
    )
    result = []
    for contract in contracts:
        result.append(ContractListResponse(**_contract_list_response_dict(
            db,
            contract,
            trade_party_hidden=hidden_map.get(contract.trade_party_customer_id or 0, False),
        )))
    
    page = skip // limit + 1
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return PaginatedResponse[ContractListResponse](
        items=result,
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages
    )


def _build_contract_list_responses(
    projection_db: Session, contracts: list[Contract], team_id: int, viewer_id: int | None = None,
) -> list[ContractListResponse]:
    """Batch-project contract ORM rows into list responses with display info."""
    contract_ids = [c.id for c in contracts]
    customer_ids = {c.customer_id for c in contracts if c.customer_id}
    opportunity_ids = {c.opportunity_id for c in contracts if c.opportunity_id}
    user_ids = {uid for c in contracts for uid in (c.owner_id, c.creator_id) if uid}

    customers = {}
    if customer_ids:
        customer_rows = projection_db.query(Customer).filter(
            Customer.team_id == team_id, Customer.id.in_(customer_ids)
        ).all()
        customers = {c.id: c for c in customer_rows}

    opportunities = {}
    if opportunity_ids:
        opportunity_rows = projection_db.query(Opportunity).filter(
            Opportunity.id.in_(opportunity_ids)
        ).all()
        opportunities = {o.id: o for o in opportunity_rows}
    trade_party_ids = {c.trade_party_customer_id for c in contracts if c.trade_party_customer_id}
    trade_parties = {}
    if trade_party_ids:
        trade_party_rows = projection_db.query(Customer).filter(
            Customer.team_id == team_id, Customer.id.in_(trade_party_ids)
        ).all()
        trade_parties = {c.id: c for c in trade_party_rows}
    trade_party_hidden = (
        _trade_party_hidden_map(projection_db, team_id, viewer_id, trade_party_ids)
        if trade_party_ids
        else {}
    )

    users_info = {}
    if user_ids:
        user_placeholders = ','.join(f':user_{i}' for i in range(len(user_ids)))
        user_rows = projection_db.execute(text(f"""
            SELECT id, name, avatar_url FROM users WHERE id IN ({user_placeholders})
        """), {f'user_{i}': int(uid) for i, uid in enumerate(user_ids)}).fetchall()
        users_info = {str(row[0]): {"id": str(row[0]), "name": row[1], "avatar_url": row[2]} for row in user_rows}

    latest_licenses: dict[int, _LicenseInfo] = {}
    if contract_ids:
        placeholders = ','.join(f':contract_{i}' for i in range(len(contract_ids)))
        license_rows = projection_db.execute(text(f"""
            SELECT contract_id, authorized_users, expiry_date, is_permanent
            FROM crm_license_applications
            WHERE contract_id IN ({placeholders})
              AND license_type = 'OFFICIAL'
              AND status = 'ISSUED'
            ORDER BY last_modified_time DESC, id DESC
        """), {f'contract_{i}': cid for i, cid in enumerate(contract_ids)}).fetchall()
        for row in license_rows:
            latest_licenses.setdefault(
                row[0], {"authorized_users": row[1], "expiry_date": row[2], "is_permanent": bool(row[3])}
            )

    result = []
    for contract in contracts:
        customer = customers.get(contract.customer_id)
        opportunity = opportunities.get(contract.opportunity_id)
        latest_license = latest_licenses.get(contract.id)
        customer_info: _CustomerInfo | None = {
            "id": customer.public_id,
            "public_id": customer.public_id,
            "account_name": customer.account_name,
        } if customer else None
        opportunity_info: _OpportunityInfo | None = {
            "id": opportunity.public_id,
            "opportunity_name": opportunity.opportunity_name,
            "purchase_type": opportunity.purchase_type,
        } if opportunity else None
        trade_party_id = contract.trade_party_customer_id
        trade_party = trade_parties.get(trade_party_id) if trade_party_id is not None else None
        hidden = trade_party_hidden.get(trade_party_id, False) if trade_party_id is not None else False
        trade_party_info: _CustomerInfo | None = {
            "id": trade_party.public_id,
            "public_id": trade_party.public_id,
            "account_name": trade_party.account_name,
        } if trade_party else None
        contract_dict = _contract_response_base(
            projection_db,
            contract,
            customer_info=customer_info,
            opportunity_info=opportunity_info,
            trade_party_info=trade_party_info,
            resolve_trade_party=False,
            trade_party_hidden=hidden,
        )
        contract_dict.update({
            "customer_name": customer_info["account_name"] if customer_info else None,
            "opportunity_name": opportunity_info["opportunity_name"] if opportunity_info else None,
            "purchase_type": opportunity_info["purchase_type"] if opportunity_info else None,
            "license_authorized_users": (
                latest_license["authorized_users"] if latest_license else contract.user_count
            ),
            "license_expiry_date": latest_license["expiry_date"] if latest_license else None,
            "license_is_permanent": bool(latest_license and latest_license["is_permanent"]),
            "customer_info": customer_info,
            "opportunity_info": (
                {"id": opportunity_info["id"], "opportunity_name": opportunity_info["opportunity_name"]}
                if opportunity_info
                else None
            ),
            "owner_info": users_info.get(str(contract.owner_id)),
            "creator_info": users_info.get(str(contract.creator_id)),
        })
        result.append(ContractListResponse(**contract_dict))

    return result


CONTRACT_STATUS_LABELS = {"DRAFT": "草稿", "PENDING_REVIEW": "审批中", "SIGNED": "已签署", "EXPIRED": "已到期"}
LICENSE_TYPE_LABELS = {"SUBSCRIPTION": "订阅", "PERPETUAL": "买断"}
PURCHASE_TYPE_LABELS = {"NEW": "新购", "RENEWAL": "续购", "EXPANSION": "增购"}


def _contract_export_row(item: ContractListResponse) -> dict[str, object]:
    purchase_type = item.purchase_type
    return {
        "contract_number": item.contract_number,
        "contract_name": item.contract_name,
        "customer_name": item.customer_name,
        "opportunity_name": item.opportunity_name,
        "total_amount": item.total_amount,
        "license_type": LICENSE_TYPE_LABELS.get(item.license_type, item.license_type),
        "purchase_type": PURCHASE_TYPE_LABELS.get(purchase_type, purchase_type) if purchase_type is not None else None,
        "subscription_years": item.subscription_years,
        "license_authorized_users": item.license_authorized_users,
        "standard_unit_price": item.standard_unit_price,
        "license_expiry_date": license_expiry_text(item.license_expiry_date, item.license_is_permanent),
        "signing_date": item.signing_date,
        "created_time": item.created_time,
        "owner": item.owner_info.name if item.owner_info else None,
    }


def _iter_contract_export_rows(
    stream: "OrmQuery[Contract]",
    team_id: int,
    projection_session_factory: Callable[[], Session] = SessionLocal,
) -> Iterator[dict[str, object]]:
    for batch in iter_batches(stream, 500):
        projection_db = projection_session_factory()
        try:
            for item in _build_contract_list_responses(projection_db, batch, team_id):
                yield _contract_export_row(item)
        finally:
            projection_db.close()


@router.post(
    "/export",
    dependencies=[Depends(require_permission("contract:export"))],
    summary="导出合同列表",
    description="按当前筛选条件导出全部匹配合同为 Excel",
)
def export_contracts(
    request: ContractListExportRequest,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> FileResponse:
    from app.crud.permission import permission_crud

    permission_codes = {
        p.code
        for p in permission_crud.get_user_permissions(db, current_user.id, team_id)
    }
    has_view_all = "contract:view:all" in permission_codes
    owner_id = enforce_owner_view_scope(
        request.filters,
        current_user_id=str(current_user.id),
        has_view_all=has_view_all,
        permission_detail="只能查看自己负责的合同\uff0c或需要 contract:view:all 权限查看他人数据",
    )

    query = run_or_400(lambda: contract_crud.build_list_query(
        db,
        team_id=team_id,
        status=request.tab if request.tab != "all" else None,
        owner_id=owner_id,
        search=request.search,
        filters=request.filters,
        sorts=request.sorts,
    ))
    stream = query.enable_eagerloads(False).execution_options(stream_results=True).yield_per(500)
    rows = _iter_contract_export_rows(stream, team_id, projection_session_factory=SessionLocal)
    generated = run_list_export_or_400(lambda: create_list_export_file(
        catalog=CONTRACTS_LIST_EXPORT_CATALOG,
        selected_keys=request.fields,
        rows=rows,
        file_stem=(
            f"合同列表-"
            f"{CONTRACT_STATUS_LABELS.get(request.tab, '全部合同') if request.tab != 'all' else '全部合同'}"
        ),
    ))
    return list_export_file_response(generated)


@router.get(
    "/opportunity/{opportunity_id}",
    response_model=ContractListResponse | None,
    summary="根据商机获取合同",
    description="""
获取指定商机关联的合同信息。

**功能说明\uff1a**
- 根据商机对外ID查询其关联的合同
- 返回合同的完整列表信息

**业务场景\uff1a**
- 在商机详情页查看关联的合同
- 确认商机是否已生成合同
- 了解商机的合同转化情况
""",
)
def get_contract_by_opportunity(
    opportunity_id: str,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractListResponse | None:
    from app.crud.permission import permission_crud

    opportunity = check_opportunity_view_permission(opportunity_id, team_id, current_user, db)
    contract = contract_crud.get_by_opportunity_id(db, opportunity.id, team_id)
    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    if contract is None:
        # 还没有合同: 有合同查看范围的人、该客户的协作成员看到空; 其他人沿用 403
        has_contract_scope = view_scope_from_codes(permission_codes, "contract") is not None
        if not has_contract_scope and not user_is_customer_collaborator(
            db, team_id, opportunity.customer_id, current_user.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="缺少权限: contract:view:own 或 contract:view:all",
            )
        return None
    if not user_can_read_contract(db, team_id, contract, current_user.id, permission_codes):
        # 非该客户协作成员: 查看自己的合同 -> 只看负责人是自己的
        owner_id = require_view_scope_user_id(db, current_user, team_id, "contract")
        if owner_id is not None and contract.owner_id != owner_id:
            return None

    customer_info = _get_customer_basic_info(db, contract.customer_id)
    opportunity_info: _OpportunityInfo = {
        "id": opportunity.public_id,
        "opportunity_name": opportunity.opportunity_name,
        "purchase_type": opportunity.purchase_type,
    }
    contract_dict = _contract_list_response_dict(
        db,
        contract,
        customer_info=customer_info,
        opportunity_info=opportunity_info,
        viewer_id=current_user.id,
    )
    return ContractListResponse(**contract_dict)


class _ChartQuery:
    def __init__(
        self,
        *,
        customer_public_id: str | None = None,
        status: str | None = None,
        status_exclude: str | None = None,
        contract_number: str | None = None,
        license_type: str | None = None,
        license_type_exclude: str | None = None,
        purchase_type: str | None = None,
        purchase_type_exclude: str | None = None,
        subscription_years: int | None = None,
        subscription_years_exclude: int | None = None,
        license_authorized_users: int | None = None,
        license_authorized_users_exclude: int | None = None,
        standard_unit_price: Decimal | None = None,
        standard_unit_price_exclude: Decimal | None = None,
        keyword: str | None = None,
        customer_keyword: str | None = None,
        opportunity_keyword: str | None = None,
        search: str | None = None,
        owner_id: str | None = None,
        owner_id_exclude: str | None = None,
        signing_date_start: date | None = None,
        signing_date_end: date | None = None,
        effective_date_start: date | None = None,
        effective_date_end: date | None = None,
        expiry_date_start: date | None = None,
        expiry_date_end: date | None = None,
        license_expiry_date_start: date | None = None,
        license_expiry_date_end: date | None = None,
        filters: str | None = None,
        sorts: str | None = None,
        team_id: int,
        current_user: User,
        db: Session,
    ) -> None:
        self.customer_public_id = customer_public_id
        self.status = status
        self.status_exclude = status_exclude
        self.contract_number = contract_number
        self.license_type = license_type
        self.license_type_exclude = license_type_exclude
        self.purchase_type = purchase_type
        self.purchase_type_exclude = purchase_type_exclude
        self.subscription_years = subscription_years
        self.subscription_years_exclude = subscription_years_exclude
        self.license_authorized_users = license_authorized_users
        self.license_authorized_users_exclude = license_authorized_users_exclude
        self.standard_unit_price = standard_unit_price
        self.standard_unit_price_exclude = standard_unit_price_exclude
        self.keyword = keyword
        self.customer_keyword = customer_keyword
        self.opportunity_keyword = opportunity_keyword
        self.search = search
        self.owner_id = owner_id
        self.owner_id_exclude = owner_id_exclude
        self.signing_date_start = signing_date_start
        self.signing_date_end = signing_date_end
        self.effective_date_start = effective_date_start
        self.effective_date_end = effective_date_end
        self.expiry_date_start = expiry_date_start
        self.expiry_date_end = expiry_date_end
        self.license_expiry_date_start = license_expiry_date_start
        self.license_expiry_date_end = license_expiry_date_end
        self.filters = filters
        self.sorts = sorts
        self.team_id = team_id
        self.current_user = current_user
        self.db = db


def _chart_query(
    customer_public_id: str | None = Query(None, alias="customer_id"),
    status: str | None = Query(None),
    status_exclude: str | None = Query(None),
    contract_number: str | None = Query(None),
    license_type: str | None = Query(None),
    license_type_exclude: str | None = Query(None),
    purchase_type: str | None = Query(None),
    purchase_type_exclude: str | None = Query(None),
    subscription_years: int | None = Query(None),
    subscription_years_exclude: int | None = Query(None),
    license_authorized_users: int | None = Query(None),
    license_authorized_users_exclude: int | None = Query(None),
    standard_unit_price: Decimal | None = _chart_standard_unit_price_query,
    standard_unit_price_exclude: Decimal | None = _chart_standard_unit_price_exclude_query,
    keyword: str | None = Query(None),
    customer_keyword: str | None = Query(None),
    opportunity_keyword: str | None = Query(None),
    search: str | None = Query(None),
    owner_id: str | None = Query(None),
    owner_id_exclude: str | None = Query(None),
    signing_date_start: date | None = _chart_signing_date_start_query,
    signing_date_end: date | None = _chart_signing_date_end_query,
    effective_date_start: date | None = _chart_effective_date_start_query,
    effective_date_end: date | None = _chart_effective_date_end_query,
    expiry_date_start: date | None = _chart_expiry_date_start_query,
    expiry_date_end: date | None = _chart_expiry_date_end_query,
    license_expiry_date_start: date | None = _chart_license_expiry_date_start_query,
    license_expiry_date_end: date | None = _chart_license_expiry_date_end_query,
    filters: str | None = Query(None),
    sorts: str | None = Query(None),
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> _ChartQuery:
    return _ChartQuery(
        customer_public_id=customer_public_id,
        status=status,
        status_exclude=status_exclude,
        contract_number=contract_number,
        license_type=license_type,
        license_type_exclude=license_type_exclude,
        purchase_type=purchase_type,
        purchase_type_exclude=purchase_type_exclude,
        subscription_years=subscription_years,
        subscription_years_exclude=subscription_years_exclude,
        license_authorized_users=license_authorized_users,
        license_authorized_users_exclude=license_authorized_users_exclude,
        standard_unit_price=standard_unit_price,
        standard_unit_price_exclude=standard_unit_price_exclude,
        keyword=keyword,
        customer_keyword=customer_keyword,
        opportunity_keyword=opportunity_keyword,
        search=search,
        owner_id=owner_id,
        owner_id_exclude=owner_id_exclude,
        signing_date_start=signing_date_start,
        signing_date_end=signing_date_end,
        effective_date_start=effective_date_start,
        effective_date_end=effective_date_end,
        expiry_date_start=expiry_date_start,
        expiry_date_end=expiry_date_end,
        license_expiry_date_start=license_expiry_date_start,
        license_expiry_date_end=license_expiry_date_end,
        filters=filters,
        sorts=sorts,
        team_id=team_id,
        current_user=current_user,
        db=db,
    )

_chart_dependency = Depends(_chart_query)



def _chart_population(query: _ChartQuery) -> list[Contract]:
    has_view_all = (
        require_view_scope_user_id(query.db, query.current_user, query.team_id, "contract") is None
    )
    parsed_filters, parsed_sorts = optional_request_list_query(filters_raw=query.filters, sorts_raw=query.sorts)
    current_user_id = str(query.current_user.id)
    resolved_customer_id = None
    if query.customer_public_id:
        customer = check_customer_view_permission(query.customer_public_id, query.team_id, query.current_user, query.db)
        resolved_customer_id = customer.id
    if uses_unified_list_query(filters=parsed_filters, sorts=parsed_sorts):
        actual_owner_id = enforce_owner_view_scope(
            parsed_filters or [],
            current_user_id=current_user_id,
            has_view_all=has_view_all,
            permission_detail="只能查看自己负责的合同\uff0c或需要 contract:view:all 权限查看他人数据",
        )
    else:
        actual_owner_id = query.owner_id
        requested_owner_ids = (
            [item.strip() for item in actual_owner_id.split(",") if item.strip()] if actual_owner_id else []
        )
        if requested_owner_ids and any(item != current_user_id for item in requested_owner_ids) and not has_view_all:
            raise HTTPException(
                status_code=403,
                detail="只能查看自己负责的合同\uff0c或需要 contract:view:all 权限查看他人数据",
            )
        if actual_owner_id is None and not has_view_all:
            actual_owner_id = current_user_id
    return run_or_400(lambda: contract_crud.build_population_query(
        query.db,
        team_id=query.team_id,
        customer_id=resolved_customer_id,
        status=query.status,
        status_exclude=query.status_exclude,
        contract_number=query.contract_number,
        license_type=query.license_type,
        license_type_exclude=query.license_type_exclude,
        purchase_type=query.purchase_type,
        purchase_type_exclude=query.purchase_type_exclude,
        subscription_years=query.subscription_years,
        subscription_years_exclude=query.subscription_years_exclude,
        license_authorized_users=query.license_authorized_users,
        license_authorized_users_exclude=query.license_authorized_users_exclude,
        standard_unit_price=query.standard_unit_price,
        standard_unit_price_exclude=query.standard_unit_price_exclude,
        keyword=query.keyword,
        customer_keyword=query.customer_keyword,
        opportunity_keyword=query.opportunity_keyword,
        search=query.search,
        owner_id=actual_owner_id,
        owner_id_exclude=query.owner_id_exclude,
        signing_date_start=query.signing_date_start,
        signing_date_end=query.signing_date_end,
        effective_date_start=query.effective_date_start,
        effective_date_end=query.effective_date_end,
        expiry_date_start=query.expiry_date_start,
        expiry_date_end=query.expiry_date_end,
        license_expiry_date_start=query.license_expiry_date_start,
        license_expiry_date_end=query.license_expiry_date_end,
        filters=parsed_filters,
        sorts=parsed_sorts,
    ).filter(non_revoked_contract_clause()).all())


@router.get("/chart", response_model=ContractChartResponse, summary="查询合同图表")
def get_contract_chart(query: _ChartQuery = _chart_dependency) -> ContractChartResponse:
    population = _chart_population(query)
    payload = contract_chart_stats.build_contract_chart(query.db, query.team_id, population)
    return ContractChartResponse.model_validate(payload)


@router.get("/chart/contracts", response_model=ContractChartBucketContracts, summary="查询图表一段里的合同")
def get_contract_chart_bucket_contracts(
    chart: str = Query(...),
    bucket: str = Query(...),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    query: _ChartQuery = _chart_dependency,
) -> ContractChartBucketContracts:
    population = _chart_population(query)
    try:
        total, contracts = contract_chart_stats.list_chart_bucket_contracts(
            query.db, query.team_id, population, chart, bucket, skip=skip, limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未知图表") from exc
    return ContractChartBucketContracts.model_validate({
        "chart": chart, "bucket": bucket, "total": total, "contracts": contracts,
    })


@router.post(
    "/{contract_id}/changes",
    response_model=ContractChangeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="申请变更合同",
)
async def create_contract_change(
    contract_id: int,
    change_payload: str = Form(...),
    file: UploadFile | None = _optional_change_file,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractChangeResponse:
    try:
        payload = ContractChangeCreate.model_validate_json(change_payload)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    attachment = None
    if file is not None:
        content = await file.read()
        attachment = ContractChangeAttachment(file.filename or "", content, file.content_type)
    user_name = str(getattr(current_user, "name", None) or getattr(current_user, "username", None) or current_user.id)
    try:
        change = contract_change_service.create_request(
            db,
            team_id=team_id,
            contract_id=contract_id,
            actor_id=str(current_user.id),
            actor_name=user_name,
            new_amount=payload.new_amount,
            reason=payload.reason,
            attachment=attachment,
        )
    except ContractNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ContractChangeError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    return contract_change_response(change)


@router.get("/{contract_id}/changes", response_model=list[ContractChangeResponse], summary="查询合同变更记录")
def list_contract_changes(
    contract_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> list[ContractChangeResponse]:
    check_contract_view_permission(contract_id, team_id, current_user, db)
    return [contract_change_response(item) for item in contract_change_service.list_history(db, team_id, contract_id)]


@router.get(
    "/{contract_id}/changes/pending",
    response_model=ContractChangeResponse | None,
    summary="查询审批中的合同变更",
)
def get_pending_contract_change(
    contract_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractChangeResponse | None:
    check_contract_view_permission(contract_id, team_id, current_user, db)
    change = contract_change_service.get_pending(db, team_id, contract_id)
    return contract_change_response(change) if change else None


@router.post(
    "/{contract_id}/revokes",
    response_model=ContractRevokeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="申请撤销合同",
)
async def create_contract_revoke(
    contract_id: int,
    revoke_payload: str = Form(...),
    file: UploadFile | None = _optional_revoke_file,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractRevokeResponse:
    try:
        payload = ContractRevokeCreate.model_validate_json(revoke_payload)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    attachment = None
    if file is not None:
        content = await file.read()
        attachment = ContractRevokeAttachment(file.filename or "", content, file.content_type)
    user_name = str(getattr(current_user, "name", None) or getattr(current_user, "username", None) or current_user.id)
    try:
        revoke = contract_revoke_service.create_request(
            db,
            team_id=team_id,
            contract_id=contract_id,
            actor_id=str(current_user.id),
            actor_name=user_name,
            reason=payload.reason,
            attachment=attachment,
        )
    except RevokeContractNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ContractRevokeError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    # 创建人自己发起的撤销: 履约快照完整给 (能发起撤销的只有创建人 / 负责人)
    return contract_revoke_response(revoke, finance_view=None)


def _viewer_finance_view(db: Session, team_id: int, contract: Contract, current_user: User) -> ContractFinanceView:
    """查看人在一份合同下能看到的回款 / 发票数字; 撤销记录里的履约快照与合同详情的顶层字段同一条口径 (CRM-302)."""
    from app.crud.permission import permission_crud

    permission_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    return contract_finance_view(contract, current_user.id, permission_codes)


@router.get("/{contract_id}/revokes", response_model=list[ContractRevokeResponse], summary="查询合同撤销记录")
def list_contract_revokes(
    contract_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> list[ContractRevokeResponse]:
    contract = check_contract_view_permission(contract_id, team_id, current_user, db)
    finance_view = _viewer_finance_view(db, team_id, contract, current_user)
    return [
        contract_revoke_response(item, finance_view=finance_view)
        for item in contract_revoke_service.list_history(db, team_id, contract_id)
    ]


@router.get(
    "/{contract_id}/revokes/pending",
    response_model=ContractRevokeResponse | None,
    summary="查询审批中的合同撤销",
)
def get_pending_contract_revoke(
    contract_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractRevokeResponse | None:
    contract = check_contract_view_permission(contract_id, team_id, current_user, db)
    pending = contract_revoke_service.get_pending(db, team_id, contract_id)
    if pending is None:
        return None
    return contract_revoke_response(pending, finance_view=_viewer_finance_view(db, team_id, contract, current_user))


@router.get("/{contract_id}", response_model=ContractDetailResponse, summary="获取合同详情", description="""
获取指定合同的完整详情\uff0c包括关联的客户、商机、联系人等信息。

**功能说明\uff1a**
- 返回合同的完整信息
- 包含关联的客户、商机、签约联系人、创建人详情
- 支持查看合同的完整上下文信息

**业务场景\uff1a**
- 查看合同详情
- 核对合同关联信息
- 了解合同的完整上下文
""")
def get_contract(
    contract_id: int,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractDetailResponse:
    contract = check_contract_view_permission(contract_id, team_id, current_user, db)
    
    customer_info = _get_customer_basic_info(db, contract.customer_id)
    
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
                "opportunity_name": opportunity_data[1]
            }
    
    contact_info = None
    if contract.signing_contact_id:
        contact_data = db.execute(text("""
            SELECT id, name, mobile
            FROM crm_contacts
            WHERE id = :contact_id
        """), {"contact_id": contract.signing_contact_id}).first()
        
        if contact_data:
            contact_info = {
                "id": contact_data[0],
                "name": contact_data[1],
                "mobile": contact_data[2]
            }
    
    contract_dict = _contract_response_base(db, contract)
    contract_dict.update(resolve_deal_journey_ref(db, contract.deal_journey_id, team_id) or {})
    pending_change = contract_change_service.get_pending(db, team_id, contract.id)
    change_history = contract_change_service.list_history(db, team_id, contract.id)
    from app.crud.permission import permission_crud

    perm_codes = {p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id)}
    contract_dict.update(_trade_party_detail_fields(db, team_id, contract, current_user, perm_codes))
    finance_view = contract_finance_view(contract, current_user.id, perm_codes)
    can_view_payment, can_view_invoice = finance_view
    snapshot = (
        contract_change_service.get_financial_snapshot(db, team_id, contract.id)
        if (can_view_payment or can_view_invoice)
        else None
    )
    pending_revoke = contract_revoke_service.get_pending(db, team_id, contract.id)
    revoke_history = contract_revoke_service.list_history(db, team_id, contract.id)
    can_request_revoke, revoke_disabled_reason, revoke_snapshot = (
        contract_revoke_service.evaluate_request_eligibility(db, contract, str(current_user.id))
    )
    can_request_change = (
        contract_change_service.can_request(contract, str(current_user.id))
        and pending_change is None
        and pending_revoke is None
    )
    disabled_reason = None
    if pending_change is not None:
        disabled_reason = "已有一条变更在审批中，审批结束前不能再次发起"
    elif pending_revoke is not None:
        disabled_reason = "该合同存在审批中的撤销申请，审批结束前不能发起变更"
    elif not contract_change_service.can_request(contract, str(current_user.id)):
        disabled_reason = "只有合同创建人可以申请变更合同"
    contract_dict.update({
        "customer_info": customer_info,
        "opportunity_info": opportunity_info,
        "contact_info": contact_info,
        "owner_info": _get_user_basic_info(db, contract.owner_id),
        "creator_info": _get_user_basic_info(db, contract.creator_id),
        "can_request_change": can_request_change,
        "change_disabled_reason": disabled_reason,
        "pending_change": contract_change_response(pending_change) if pending_change else None,
        "change_history": [contract_change_response(item) for item in change_history],
        "financial_snapshot": (
            ContractFinancialSnapshotResponse(
                paid_amount=snapshot.paid_amount if can_view_payment else 0,
                invoiced_amount=snapshot.invoiced_amount if can_view_invoice else 0,
                planned_amount=snapshot.planned_amount if can_view_payment else 0,
                floor_amount=max(
                    snapshot.paid_amount if can_view_payment else 0,
                    snapshot.invoiced_amount if can_view_invoice else 0,
                ),
            )
            if snapshot is not None
            else None
        ),
        "can_request_revoke": can_request_revoke,
        "revoke_disabled_reason": revoke_disabled_reason,
        "pending_revoke": (
            contract_revoke_response(pending_revoke, finance_view=finance_view) if pending_revoke else None
        ),
        "revoke_history": [contract_revoke_response(item, finance_view=finance_view) for item in revoke_history],
        "revoke_fulfillment_snapshot": (
            ContractRevokeFulfillmentSnapshotResponse(
                **fulfillment_snapshot_for_view(revoke_snapshot.to_dict(), finance_view)
            )
            if finance_view.any
            else None
        ),
    })
    
    return ContractDetailResponse(**contract_dict)


@router.get(
    "/customer/{customer_id}",
    response_model=list[ContractListResponse],
    summary="获取客户合同列表",
    description="""
获取指定客户的所有合同记录。

**功能说明\uff1a**
- 按客户ID筛选该客户的所有合同
- 支持分页和状态筛选
- 返回合同及客户基本信息

**业务场景\uff1a**
- 在客户详情页查看该客户的合同列表
- 了解客户的历史合同情况
- 按状态查看客户的不同阶段合同
""",
)
def get_customer_contracts(
    customer_id: str,
    skip: int = Query(0, ge=0, description="分页跳过记录数\uff0c从0开始"),
    limit: int = Query(100, ge=1, le=100, description="每页记录数\uff0c默认100\uff0c最大100"),
    status: ContractStatusEnum | None = _status_query,
    team_id: int = _team_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> list[ContractListResponse]:
    customer = check_customer_view_permission(customer_id, team_id, current_user, db)
    owner_id = customer_contract_owner_scope(db, team_id, customer.id, current_user)

    contracts, _total = contract_crud.get_by_customer_id(
        db=db,
        customer_id=customer.id,
        team_id=team_id,
        skip=skip,
        limit=limit,
        status=status,
        owner_id=owner_id,
    )
    
    hidden_map = _trade_party_hidden_map(
        db, team_id, current_user.id, [contract.trade_party_customer_id for contract in contracts]
    )
    result = []
    for contract in contracts:
        customer_info: _CustomerInfo = {
            "id": customer.public_id,
            "public_id": customer.public_id,
            "account_name": customer.account_name
        }
        result.append(ContractListResponse(**_contract_list_response_dict(
            db,
            contract,
            customer_info=customer_info,
            trade_party_hidden=hidden_map.get(contract.trade_party_customer_id or 0, False),
        )))
    
    return result


@router.put("/{contract_id}", response_model=ContractResponse, summary="编辑合同", description="""
更新合同信息\uff0c仅草稿状态的合同可编辑。

**功能说明\uff1a**
- 修改草稿状态的合同信息
- 支持修改合同基本信息
- 修改后自动重新计算标准单价和到期日期

**业务场景\uff1a**
- 草拟阶段修改合同内容
- 调整合同金额或其他条款

**业务规则\uff1a**
- 只能编辑草稿\uff08DRAFT\uff09状态的合同
- 不能修改客户ID、商机ID等核心关联关系
- 修改金额或用户数会自动重新计算标准单价

**注意事项\uff1a**
- 已提交审批或已签署的合同不可编辑
- 修改后标准单价会自动更新
""")
async def update_contract(
    contract_id: int,
    contract_update: ContractUpdate,
    contract: Contract = _contract_edit_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> ContractResponse:
    del contract_id
    # check_contract_edit_permission 已处理存在性和权限检查
    # 这里只需检查状态
    
    if contract.status != ContractStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只能编辑草稿状态的合同"
        )
    
    try:
        updated_contract = contract_crud.update(
            db=db,
            db_obj=contract,
            obj_in=contract_update
        )
        return ContractResponse(**_contract_response_base(
            db,
            updated_contract,
            trade_party_hidden=_contract_trade_party_hidden(
                db, int(updated_contract.team_id), updated_contract, current_user.id
            ),
        ))
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e


@router.delete("/{contract_id}", response_model=MessageResponse, summary="删除合同", description="""
删除指定合同\uff0c仅草稿且未处于审批中/审批通过的合同可删除。

**功能说明\uff1a**
- 删除未提交审批或审批拒绝后回到草稿状态的合同
- 删除后不可恢复\uff0c请谨慎操作

**业务场景\uff1a**
- 删除错误的草稿合同
- 清理无效的合同数据

**业务规则\uff1a**
- 只能删除草稿\uff08DRAFT\uff09状态且 approval_phase 不是 pending_review/approved 的合同
- 审批中、审批通过或已进入后续业务状态的合同不可删除

**注意事项\uff1a**
- 删除操作不可逆\uff0c请谨慎
- 建议在删除前确认合同状态
- 删除后合同相关的回款计划也会被清理
""")
async def delete_contract(
    contract_id: int,
    contract: Contract = _contract_delete_dependency,
    current_user: User = _user_dependency,
    db: Session = _db_dependency,
) -> MessageResponse:
    # check_contract_delete_permission 已处理存在性和权限检查
    # 业务状态和审批状态由 CRUD 层统一拦截
    if not contract:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="合同不存在"
        )
    
    try:
        contract_crud.delete(db, contract_id)
        return MessageResponse(message="合同删除成功")
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        ) from e
