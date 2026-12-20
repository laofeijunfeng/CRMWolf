"""所属业务旅程的只读引用(v2 单据抬头「所属业务旅程」链接).

合同、回款计划、回款记录、发票的详情响应带上旅程的对外 ID、名称与旅程自己的客户
\uff08对外 ID、名称\uff09, 前端「所属业务旅程」链接据此直接打开旅程, 不用再查.
只读, 只在详情接口调用; 团队范围由调用方传入的 team_id 约束.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney


def resolve_deal_journey_ref(
    db: Session,
    deal_journey_id: int | None,
    team_id: int | None = None,
) -> dict[str, Any] | None:
    """按旅程内部 ID 取旅程引用; 不存在或越团队返回 None."""
    if deal_journey_id is None:
        return None
    query = db.query(CustomerDealJourney).filter(CustomerDealJourney.id == deal_journey_id)
    if team_id is not None:
        query = query.filter(CustomerDealJourney.team_id == team_id)
    journey = query.first()
    if journey is None:
        return None
    customer_query = db.query(Customer).filter(Customer.id == journey.customer_id)
    if team_id is not None:
        customer_query = customer_query.filter(Customer.team_id == team_id)
    customer = customer_query.first()
    return {
        "deal_journey_public_id": journey.public_id,
        "deal_journey_name": journey.name,
        "deal_journey_customer_public_id": customer.public_id if customer is not None else None,
        "deal_journey_customer_name": customer.account_name if customer is not None else None,
    }
