from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.core.list_query import optional_request_list_query, run_or_400
from app.core.list_query.catalogs.business_journeys import JOURNEY_METRIC_FIELD_PERMISSIONS
from app.core.list_query.types import ListQueryContext
from app.core.list_summary import compute_python_numeric_stats, execute_list_summary
from app.core.list_summary.catalogs import BUSINESS_JOURNEYS_SUMMARY_SPECS
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.crud.permission import permission_crud
from app.models.customer import CustomerMember
from app.models.deal_journey import CustomerDealJourney
from app.models.opportunity import Opportunity
from app.schemas.common import PaginatedResponse
from app.schemas.customer import OwnerListResponse
from app.schemas.customer_timeline import CustomerTimelineResponse, CustomerTimelineType
from app.schemas.deal_journey import (
    BusinessJourneyBoardResponse,
    BusinessJourneyDetailResponse,
    BusinessJourneyListItem,
)
from app.schemas.list_summary import BusinessJourneyListSummaryRequest, ListSummaryResponse
from app.services.business_journey_presenter import board_response, detail_response, list_items
from app.services.business_journey_query_service import (
    JOURNEY_VIEW_PERMISSIONS,
    BusinessJourneyQueryRequest,
    BusinessJourneyQueryRow,
    JourneyScopeTab,
    business_journey_query_service,
)
from app.services.customer_timeline_service import build_customer_timeline
from app.services.deal_journey_progress import load_cumulative_progress_percentages
from app.utils.public_id import is_deal_journey_public_id

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.core.list_query.types import FilterCondition, SortCondition
    from app.models.user import User

router = APIRouter(prefix="/v1/business-journeys", tags=["业务旅程"])
_VIEW_ACCESS_LEVELS = tuple(
    level for level, rank in ACCESS_LEVEL_RANK.items() if rank >= ACCESS_LEVEL_RANK["VIEW"]
)
_PROGRESS_BATCH_SIZE = 500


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


def _collect_journey_progress_values(
    db: Session,
    *,
    team_id: int,
    query: Any,
) -> list[int]:
    """Stream matched journey/opportunity scalar projections in bounded batches."""
    base_pair_query = (
        query.order_by(None)
        .enable_eagerloads(False)
        .with_entities(
            CustomerDealJourney.id,
            Opportunity.id,
            Opportunity.status,
            Opportunity.approval_phase,
            Opportunity.current_win_probability,
            Opportunity.win_probability,
        )
        .order_by(CustomerDealJourney.id.asc())
    )
    progress_values: list[int] = []
    last_journey_id: int | None = None
    while True:
        batch_query = base_pair_query
        if last_journey_id is not None:
            batch_query = batch_query.filter(CustomerDealJourney.id > last_journey_id)
        batch = batch_query.limit(_PROGRESS_BATCH_SIZE).all()
        if not batch:
            break
        journey_stubs = [SimpleNamespace(id=int(row[0])) for row in batch]
        opportunity_by_journey = {
            int(row[0]): (
                SimpleNamespace(
                    status=row[2],
                    approval_phase=row[3],
                    current_win_probability=row[4],
                    win_probability=row[5],
                )
                if row[1] is not None
                else None
            )
            for row in batch
        }
        progress_map = load_cumulative_progress_percentages(
            db,
            team_id,
            cast("Any", journey_stubs),
            primary_opportunity_by_journey=cast("Any", opportunity_by_journey),
        )
        for row in batch:
            progress_values.append(progress_map.get(int(row[0]), 0))
        last_journey_id = int(batch[-1][0])
        if len(batch) < _PROGRESS_BATCH_SIZE:
            break
    return progress_values


@router.post("/summary", response_model=ListSummaryResponse)
def summarize_business_journeys(
    payload: BusinessJourneyListSummaryRequest,
    team_id: int = Depends(get_current_user_team),
    current_user=Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ListSummaryResponse:
    permission_codes = _permission_codes(db, user_id=current_user.id, team_id=team_id)
    _require_view_access(
        db,
        user_id=current_user.id,
        team_id=team_id,
        permission_codes=permission_codes,
    )
    _require_metric_field_access(permission_codes, payload.filters, [])
    query_req = BusinessJourneyQueryRequest(
        team_id=team_id,
        user_id=current_user.id,
        permission_codes=permission_codes,
        tab=payload.tab,
        search=payload.search,
        filters=payload.filters,
        sorts=None,
    )
    query = run_or_400(lambda: business_journey_query_service.query_base(db, request=query_req))
    progress_values = _collect_journey_progress_values(db, team_id=team_id, query=query)
    return execute_list_summary(
        db,
        query,
        context=ListQueryContext(
            db=db,
            team_id=team_id,
            current_user_id=str(current_user.id),
        ),
        specs=BUSINESS_JOURNEYS_SUMMARY_SPECS,
        permission_codes=set(permission_codes),
        extra_columns={
            "cumulative_progress_percent": compute_python_numeric_stats(
                progress_values,
                kind="percent",
            ),
        },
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


@router.get(
    "/{journey_public_id}/timeline",
    response_model=CustomerTimelineResponse,
    summary="业务旅程动态统一时间线",
)
def get_business_journey_timeline(
    journey_public_id: str,
    timeline_type: CustomerTimelineType = Query("all", alias="type", description="条目类型"),
    keyword: str | None = Query(None, max_length=100, description="按标题/摘要/正文/记录人搜索"),
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(50, ge=1, le=100, description="每页数量"),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> CustomerTimelineResponse:
    request = _authorized_request(
        db,
        team_id=team_id,
        user_id=current_user.id,
        tab="all",
        search=None,
        filters=None,
        sorts=None,
    )
    visible = business_journey_query_service.get_visible_journey_and_customer(
        db,
        request=request,
        journey_public_id=journey_public_id,
    )
    if visible is None:
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    journey, customer = visible
    return build_customer_timeline(
        db,
        team_id=team_id,
        customer=customer,
        current_user=current_user,
        timeline_type=timeline_type,
        journey=journey,
        keyword=(keyword or "").strip() or None,
        skip=skip,
        limit=limit,
        locked_to_journey=True,
    )
