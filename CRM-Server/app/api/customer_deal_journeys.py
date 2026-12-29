from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import check_customer_view_permission, get_current_active_user, get_current_user_team
from app.crud.customer_member import customer_member_crud
from app.crud.deal_journey import deal_journey_crud
from app.crud.permission import permission_crud
from app.models.user import User
from app.schemas.deal_journey import (
    BusinessJourneyListItem,
    CustomerDealJourneyRecommendationResponse,
    CustomerDealJourneyResponse,
)
from app.services.business_journey_presenter import customer_journey_responses, list_items
from app.services.business_journey_query_service import (
    BusinessJourneyQueryRequest,
    business_journey_query_service,
)
from app.services.deal_journey_service import deal_journey_service
from app.utils.public_id import is_deal_journey_public_id

router = APIRouter(prefix="/v1/customers", tags=["客户业务旅程"])

_team_dependency = Depends(get_current_user_team)
_ACTIVE_USER = Depends(get_current_active_user)
_DB = Depends(get_db)



@router.get("/{customer_public_id}/deal-journeys", response_model=list[CustomerDealJourneyResponse])
def list_customer_deal_journeys(
    customer_public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> list[CustomerDealJourneyResponse]:
    customer = check_customer_view_permission(customer_public_id, team_id, current_user, db)
    journeys = deal_journey_crud.list_by_customer(db, team_id=team_id, customer_id=int(customer.id))
    return customer_journey_responses(db, team_id, journeys)



@router.get(
    "/{customer_public_id}/deal-journeys/recommended",
    response_model=CustomerDealJourneyRecommendationResponse,
)
def get_recommended_customer_deal_journey(
    customer_public_id: str,
    team_id: int = _team_dependency,
    current_user: User = _ACTIVE_USER,
    db: Session = _DB,
) -> CustomerDealJourneyRecommendationResponse:
    customer = check_customer_view_permission(customer_public_id, team_id, current_user, db)
    rec = deal_journey_service.recommend_for_customer(
        db,
        int(customer.id),
        team_id,
        operator_user_id=current_user.id,
    )
    active_responses = customer_journey_responses(db, team_id, list(rec.active_journeys))
    return CustomerDealJourneyRecommendationResponse(
        recommended_journey_public_id=rec.journey.public_id if rec.journey is not None else None,
        recommended_journey_name=rec.journey.name if rec.journey is not None else None,
        reason=rec.reason,
        active_journeys=active_responses,
    )

@router.get(
    "/{customer_public_id}/deal-journeys/{journey_public_id}",
    response_model=CustomerDealJourneyResponse,
)
def get_customer_deal_journey(
    customer_public_id: str,
    journey_public_id: str,
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> CustomerDealJourneyResponse:
    if not is_deal_journey_public_id(journey_public_id):
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    customer = check_customer_view_permission(customer_public_id, team_id, current_user, db)
    journey = deal_journey_crud.get_by_public_id(
        db, journey_public_id, team_id, customer_id=int(customer.id)
    )
    if journey is None:
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    return customer_journey_responses(db, team_id, [journey])[0]


@router.get(
    "/{customer_public_id}/trade-party-deal-journeys",
    response_model=list[BusinessJourneyListItem],
)
def list_customer_trade_party_deal_journeys(
    customer_public_id: str,
    team_id: int = _team_dependency,
    current_user: User = _ACTIVE_USER,
    db: Session = _DB,
) -> list[BusinessJourneyListItem]:
    """Read-only: journeys whose primary opportunity currently signs for this customer.

    Rows keep their own customer and follow the journey-list visibility, so the
    customer detail card lists exactly the journeys the viewer can open.
    """
    customer = check_customer_view_permission(customer_public_id, team_id, current_user, db)
    permission_codes = frozenset(
        permission.code
        for permission in permission_crud.get_user_permissions(db, current_user.id, team_id)
    )
    request = BusinessJourneyQueryRequest(
        team_id=team_id,
        user_id=current_user.id,
        permission_codes=permission_codes,
    )
    rows = business_journey_query_service.list_trade_party_journeys(
        db,
        request=request,
        trade_party_customer_id=int(customer.id),
    )
    return list_items(
        db,
        rows,
        permission_codes=request.permission_codes,
        # 合同汇总按行自己的客户判成员, 不按被查看客户 (不放开其他客户的合同)
        member_customer_ids=frozenset(
            customer_member_crud.active_customer_ids(
                db, team_id, current_user.id, [int(row.customer.id) for row in rows]
            )
        ),
    )
