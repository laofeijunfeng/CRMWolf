from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import check_customer_view_permission, get_current_active_user, get_current_user_team
from app.crud.deal_journey import deal_journey_crud
from app.models.user import User
from app.schemas.customer_timeline import CustomerTimelineResponse, CustomerTimelineType
from app.services.customer_timeline_service import build_customer_timeline
from app.utils.public_id import is_deal_journey_public_id

router = APIRouter(prefix="/v1/customers", tags=["客户动态"])


@router.get(
    "/{customer_public_id}/timeline",
    response_model=CustomerTimelineResponse,
    summary="客户动态统一时间线",
)
def get_customer_timeline(
    customer_public_id: str,
    timeline_type: CustomerTimelineType = Query("all", alias="type", description="条目类型"),
    deal_journey_id: str | None = Query(None, description="业务旅程对外ID"),
    keyword: str | None = Query(None, max_length=100, description="按标题/摘要/正文/记录人搜索"),
    skip: int = Query(0, ge=0, description="跳过记录数"),
    limit: int = Query(50, ge=1, le=100, description="每页数量"),
    team_id: int = Depends(get_current_user_team),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> CustomerTimelineResponse:
    if deal_journey_id is not None and not is_deal_journey_public_id(deal_journey_id):
        raise HTTPException(status_code=404, detail="业务旅程不存在")
    customer = check_customer_view_permission(customer_public_id, team_id, current_user, db)
    journey = None
    if deal_journey_id is not None:
        journey = deal_journey_crud.get_by_public_id(db, deal_journey_id, team_id, customer_id=int(customer.id))
        if journey is None:
            raise HTTPException(status_code=404, detail="业务旅程不存在")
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
    )
