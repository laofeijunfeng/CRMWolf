from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.core.list_query import optional_request_list_query, run_or_400
from app.core.list_query.catalogs.business_journeys import JOURNEY_METRIC_FIELD_PERMISSIONS
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.crud.permission import permission_crud
from app.models.customer import CustomerMember
from app.schemas.common import PaginatedResponse
from app.schemas.customer import OwnerListResponse
from app.schemas.deal_journey import (
    BusinessJourneyBoardResponse,
    BusinessJourneyChartResponse,
    BusinessJourneyChartSegmentResponse,
    BusinessJourneyDetailResponse,
    BusinessJourneyListItem,
    ChartCardKey,
)
from app.services.business_journey_presenter import board_response, detail_response, list_items
from app.services.business_journey_query_service import (
    JOURNEY_VIEW_PERMISSIONS,
    BusinessJourneyQueryRequest,
    BusinessJourneyQueryRow,
    JourneyScopeTab,
    business_journey_query_service,
)
from app.utils.public_id import is_deal_journey_public_id
from app.utils.time import business_today

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.core.list_query.types import FilterCondition, SortCondition

router = APIRouter(prefix="/v1/business-journeys", tags=["业务旅程"])
_VIEW_ACCESS_LEVELS = tuple(
    level for level, rank in ACCESS_LEVEL_RANK.items() if rank >= ACCESS_LEVEL_RANK["VIEW"]
)


def _permission_codes(db: Session, *, user_id: int, team_id: int) -> frozenset[str]:
    return frozenset(
        permission.code
        for permission in permission_crud.get_user_permissions(db, user_id, team_id)
    )


def _require_view_access(
    db: Session,
    *,
    user_id: int,
    team_id: int,
    permission_codes: frozenset[str],
) -> None:
    if permission_codes & JOURNEY_VIEW_PERMISSIONS:
        return
    has_membership = (
        db.query(CustomerMember.id)
        .filter(
            CustomerMember.team_id == team_id,
            CustomerMember.user_id == str(user_id),
            CustomerMember.is_active.is_(True),
            CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
        )
        .first()
        is not None
    )
    if not has_membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="缺少业务旅程查看权限",
        )


def _require_metric_field_access(
    permission_codes: frozenset[str],
    filters: list[FilterCondition],
    sorts: list[SortCondition],
) -> None:
    """按旅程的金额字段筛选或排序，先要有对应模块的查看权限；否则筛选结果本身就会泄露金额。"""
    def require(field_name: str) -> None:
        rule = JOURNEY_METRIC_FIELD_PERMISSIONS.get(field_name)
        if rule is None:
            return
        label, (own_code, all_code) = rule
        if not permission_codes & {own_code, all_code}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"按{label}筛选或排序需要 {own_code} 或 {all_code}",
            )

    for flt in filters:
        require(flt.field)
    for sort in sorts:
        require(sort.field)


def _query_request(
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    tab: JourneyScopeTab,
    search: str | None,
    filters: str | None,
    sorts: str | None,
) -> BusinessJourneyQueryRequest:
    parsed_filters, parsed_sorts = optional_request_list_query(
        filters_raw=filters,
        sorts_raw=sorts,
    )
    _require_metric_field_access(permission_codes, parsed_filters or [], parsed_sorts or [])
    return BusinessJourneyQueryRequest(
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        tab=tab,
        search=search,
        filters=parsed_filters,
        sorts=parsed_sorts,
    )


def _authorized_request(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    tab: JourneyScopeTab,
    search: str | None,
    filters: str | None,
    sorts: str | None,
) -> BusinessJourneyQueryRequest:
    permission_codes = _permission_codes(db, user_id=user_id, team_id=team_id)
    _require_view_access(
        db,
        user_id=user_id,
        team_id=team_id,
        permission_codes=permission_codes,
    )
    return _query_request(
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )


def _member_customer_ids(
    db: Session,
    rows: list[BusinessJourneyQueryRow],
    *,
    team_id: int,
    user_id: int,
) -> frozenset[int]:
    """viewer 作为有效协作成员的客户集合, 按行自己的客户判定 (替其他客户签约的旅程也按行客户)."""
    return frozenset(
        customer_member_crud.active_customer_ids(
            db, team_id, user_id, [int(row.customer.id) for row in rows]
        )
    )


@router.get("", response_model=PaginatedResponse[BusinessJourneyListItem])
def list_business_journeys(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=1000),
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = Query("all"),
    search: str | None = Query(None),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[BusinessJourneyListItem]:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )
    rows, total = run_or_400(
        lambda: business_journey_query_service.paginate(
            db,
            request=request,
            skip=skip,
            limit=limit,
        )
    )
    return PaginatedResponse(
        items=list_items(
            db,
            rows,
            permission_codes=request.permission_codes,
            member_customer_ids=_member_customer_ids(db, rows, team_id=team_id, user_id=current_user.id),
        ),
        total=total,
        page=skip // limit + 1,
        page_size=limit,
        total_pages=(total + limit - 1) // limit if total else 0,
    )


@router.get("/board", response_model=BusinessJourneyBoardResponse)
def get_business_journey_board(
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = Query("all"),
    search: str | None = Query(None),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    limit: int = Query(500, ge=1, le=1000),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> BusinessJourneyBoardResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )
    rows, total, truncated = run_or_400(
        lambda: business_journey_query_service.list_for_board(
            db,
            request=request,
            limit=limit,
        )
    )
    return board_response(
        db,
        team_id=team_id,
        rows=rows,
        total=total,
        truncated=truncated,
        permission_codes=request.permission_codes,
        member_customer_ids=_member_customer_ids(db, rows, team_id=team_id, user_id=current_user.id),
    )


@router.get("/owner-options", response_model=OwnerListResponse)
def get_business_journey_owner_options(
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = Query("all"),
    search: str | None = Query(None),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> OwnerListResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )
    options = run_or_400(
        lambda: business_journey_query_service.owner_options(db, request=request)
    )
    return OwnerListResponse(data=options)



@router.get("/chart", response_model=BusinessJourneyChartResponse)
def get_business_journey_chart(
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = Query("all"),
    search: str | None = Query(None),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> BusinessJourneyChartResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )
    return run_or_400(
        lambda: business_journey_query_service.chart(db, request=request, today=business_today())
    )


@router.get("/chart/segment", response_model=BusinessJourneyChartSegmentResponse)
def get_business_journey_chart_segment(
    card: ChartCardKey,
    segment: str = Query(min_length=1, max_length=100),
    tab: Literal["all", "active", "completed", "lost", "approval_rejected"] = Query("all"),
    search: str | None = Query(None),
    filters: str | None = Query(None, description="通用筛选条件 JSON"),
    sorts: str | None = Query(None, description="通用排序条件 JSON"),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=200),
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> BusinessJourneyChartSegmentResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab=tab,
        search=search,
        filters=filters,
        sorts=sorts,
    )
    return run_or_400(
        lambda: business_journey_query_service.chart_segment(
            db,
            request=request,
            card=card,
            segment=segment,
            today=business_today(),
            skip=skip,
            limit=limit,
        )
    )


@router.get("/{journey_public_id}", response_model=BusinessJourneyDetailResponse)
def get_business_journey_detail(
    journey_public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> BusinessJourneyDetailResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab="all",
        search=None,
        filters=None,
        sorts=None,
    )
    if not is_deal_journey_public_id(journey_public_id):
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    row = business_journey_query_service.get_by_public_id(
        db,
        request=request,
        journey_public_id=journey_public_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    return detail_response(
        db,
        team_id=team_id,
        row=row,
        permission_codes=request.permission_codes,
        member_customer_ids=_member_customer_ids(db, [row], team_id=team_id, user_id=current_user.id),
        viewer_id=current_user.id,
    )
