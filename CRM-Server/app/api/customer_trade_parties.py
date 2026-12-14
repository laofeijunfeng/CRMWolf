from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.customer_relations import _build_customer_summaries, _get_viewable_customer_ids
from app.core.database import get_db
from app.core.deps import (
    check_customer_right,
    check_customer_view_permission,
    get_current_active_user,
    get_current_user_team,
    user_can_view_customer,
)
from app.crud.customer import customer_crud
from app.crud.customer_trade_party import (
    DuplicateTradePartyError,
    customer_trade_party_crud,
)
from app.models.customer import Customer
from app.models.customer_trade_party import CustomerTradeParty
from app.models.invoice import InvoiceTitle
from app.models.user import User
from app.schemas.customer_trade_party import TradePartyCandidateResponse, TradePartyCreate, TradePartyResponse
from app.schemas.procurement import MessageResponse

router = APIRouter(
    prefix="/v1/customers",
    tags=["客户管理"],
)

_team_dependency = Depends(get_current_user_team)
_ACTIVE_USER = Depends(get_current_active_user)
_DB = Depends(get_db)


def _invoice_title_counts(db: Session, team_id: int, customer_ids: set[int]) -> dict[int, int]:
    if not customer_ids:
        return {}
    rows = (
        db.query(InvoiceTitle.customer_id, func.count(InvoiceTitle.id))
        .filter(InvoiceTitle.team_id == team_id, InvoiceTitle.customer_id.in_(customer_ids))
        .group_by(InvoiceTitle.customer_id)
        .all()
    )
    return {int(customer_id): int(count) for customer_id, count in rows}


def _trade_party_responses(
    db: Session,
    team_id: int,
    rows: list[CustomerTradeParty],
    *,
    viewable_customer_ids: set[int] | None,
) -> list[TradePartyResponse]:
    """列表只返回当前用户可见的交易主体; 不可见的行整行隐藏."""
    visible_rows = [
        row for row in rows
        if viewable_customer_ids is None or int(row.trade_party_customer_id) in viewable_customer_ids
    ]
    if not visible_rows:
        return []
    customers = (
        db.query(Customer)
        .filter(
            Customer.team_id == team_id,
            Customer.id.in_({int(row.trade_party_customer_id) for row in visible_rows}),
        )
        .all()
    )
    summaries = _build_customer_summaries(db, team_id, customers)
    title_counts = _invoice_title_counts(db, team_id, {int(customer.id) for customer in customers})
    responses: list[TradePartyResponse] = []
    for row in visible_rows:
        summary = summaries.get(int(row.trade_party_customer_id))
        if summary is None:
            continue
        responses.append(
            TradePartyResponse(
                id=int(row.id),
                is_default=bool(row.is_default),
                invoice_title_count=title_counts.get(int(row.trade_party_customer_id), 0),
                trade_party=summary,
                created_time=row.created_time,
                updated_time=row.updated_time,
            )
        )
    return responses


@router.get(
    "/{customer_id}/trade-parties",
    response_model=list[TradePartyResponse],
    summary="查询客户交易主体列表(仅返回当前用户可见主体)",
)
def list_trade_parties(
    customer_id: str,
    team_id: int = _team_dependency,
    db: Session = _DB,
    current_user: User = _ACTIVE_USER,
) -> list[TradePartyResponse]:
    customer = check_customer_view_permission(customer_id, team_id, current_user, db)
    rows = customer_trade_party_crud.list_for_customer(db, team_id, int(customer.id))
    viewable_ids = _get_viewable_customer_ids(db, team_id, current_user.id)
    return _trade_party_responses(db, team_id, rows, viewable_customer_ids=viewable_ids)


@router.get(
    "/{customer_id}/trade-party-candidates",
    response_model=list[TradePartyCandidateResponse],
    summary="搜索可作为交易主体的客户候选(关联客户在前, 仅返回当前用户可见客户)",
)
def search_trade_party_candidates(
    customer_id: str,
    q: str | None = Query(default=None, max_length=100, description="客户名称或城市关键词"),
    limit: int = Query(default=20, ge=1, le=50, description="返回数量上限"),
    team_id: int = _team_dependency,
    db: Session = _DB,
    current_user: User = _ACTIVE_USER,
) -> list[TradePartyCandidateResponse]:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    viewable_ids = _get_viewable_customer_ids(db, team_id, current_user.id)
    candidates = customer_trade_party_crud.search_candidates(
        db,
        team_id=team_id,
        customer_id=int(customer.id),
        viewable_customer_ids=viewable_ids,
        query=q,
        limit=limit,
    )
    if not candidates:
        return []
    summaries = _build_customer_summaries(db, team_id, [candidate for candidate, _direction in candidates])
    title_counts = _invoice_title_counts(db, team_id, {int(summary_id) for summary_id in summaries})
    responses: list[TradePartyCandidateResponse] = []
    for candidate, direction in candidates:
        summary = summaries.get(int(candidate.id))
        if summary is None:
            continue
        responses.append(
            TradePartyCandidateResponse(
                customer=summary,
                invoice_title_count=title_counts.get(int(candidate.id), 0),
                relation_direction=direction,
            )
        )
    return responses


@router.post(
    "/{customer_id}/trade-parties",
    response_model=TradePartyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="新增交易主体",
)
def create_trade_party(
    customer_id: str,
    payload: TradePartyCreate,
    team_id: int = _team_dependency,
    db: Session = _DB,
    current_user: User = _ACTIVE_USER,
) -> TradePartyResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    trade_party = customer_crud.get_by_public_id(db, payload.trade_party_customer_id, team_id)
    if trade_party is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="交易主体客户不存在")
    if int(trade_party.id) == int(customer.id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能把客户自己设为交易主体")
    if not user_can_view_customer(db, team_id, int(trade_party.id), current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅支持选择自己有权限查看的客户")
    try:
        row = customer_trade_party_crud.create(
            db,
            team_id=team_id,
            customer_id=int(customer.id),
            trade_party_customer_id=int(trade_party.id),
            is_default=payload.is_default,
            operator_id=str(current_user.id),
        )
    except DuplicateTradePartyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _trade_party_responses(db, team_id, [row], viewable_customer_ids=None)[0]


def _get_accessible_row_or_404(
    db: Session,
    *,
    team_id: int,
    customer_id: int,
    row_id: int,
    user_id: int,
) -> CustomerTradeParty:
    row = customer_trade_party_crud.get_by_id(db, team_id, row_id)
    if row is None or int(row.customer_id) != customer_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="交易主体不存在")
    if not user_can_view_customer(db, team_id, int(row.trade_party_customer_id), user_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="交易主体不存在")
    return row


@router.patch(
    "/{customer_id}/trade-parties/{trade_party_id}/set-default",
    response_model=TradePartyResponse,
    summary="设为默认交易主体(自动取消旧默认)",
)
def set_default_trade_party(
    customer_id: str,
    trade_party_id: int,
    team_id: int = _team_dependency,
    db: Session = _DB,
    current_user: User = _ACTIVE_USER,
) -> TradePartyResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    row = _get_accessible_row_or_404(
        db,
        team_id=team_id,
        customer_id=int(customer.id),
        row_id=trade_party_id,
        user_id=current_user.id,
    )
    updated = customer_trade_party_crud.set_default(db, row)
    return _trade_party_responses(db, team_id, [updated], viewable_customer_ids=None)[0]


@router.delete(
    "/{customer_id}/trade-parties/{trade_party_id}",
    response_model=MessageResponse,
    summary="移除交易主体(已使用的商机和合同保留原主体)",
)
def delete_trade_party(
    customer_id: str,
    trade_party_id: int,
    team_id: int = _team_dependency,
    db: Session = _DB,
    current_user: User = _ACTIVE_USER,
) -> MessageResponse:
    customer = check_customer_right(customer_id, team_id, current_user, db, "profile")
    row = _get_accessible_row_or_404(
        db,
        team_id=team_id,
        customer_id=int(customer.id),
        row_id=trade_party_id,
        user_id=current_user.id,
    )
    customer_trade_party_crud.delete(db, row)
    return MessageResponse(message="已移除交易主体")
