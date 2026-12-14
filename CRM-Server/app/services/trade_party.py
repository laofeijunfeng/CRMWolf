"""交易主体 (CRM-283): 签约/付款/收票相对方的归属规则.

商机和合同各自保存创建时的主体快照; 为空表示客户自己. 签约人/开票抬头/实际付款方三条规则
都通过这里取归属对象, 不要在调用方手写 `trade_party_customer_id or customer_id`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from app.models.customer import Customer

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.orm import Session

    from app.models.contract import Contract
    from app.models.opportunity import Opportunity


def effective_trade_party_id(owner: Opportunity | Contract) -> int:
    """归属对象: 显式主体, 否则客户自己."""
    trade_party_id = owner.trade_party_customer_id
    return int(trade_party_id) if trade_party_id is not None else int(owner.customer_id)


def default_trade_party_id(db: Session, team_id: int, customer_id: int) -> int | None:
    """客户的默认交易主体; 没有配置或没有默认时为 None (即客户自己)."""
    from app.models.customer_trade_party import CustomerTradeParty

    row = (
        db.query(CustomerTradeParty.trade_party_customer_id)
        .filter(
            CustomerTradeParty.team_id == team_id,
            CustomerTradeParty.customer_id == customer_id,
            CustomerTradeParty.is_default.is_(True),
        )
        .order_by(CustomerTradeParty.id.asc())
        .first()
    )
    return int(row[0]) if row else None


def trade_party_ids_of_customer(db: Session, team_id: int, customer_id: int) -> set[int]:
    """客户卡片上配置过的交易主体 (商机下拉的可选范围)."""
    from app.models.customer_trade_party import CustomerTradeParty

    rows = (
        db.query(CustomerTradeParty.trade_party_customer_id)
        .filter(
            CustomerTradeParty.team_id == team_id,
            CustomerTradeParty.customer_id == customer_id,
        )
        .all()
    )
    return {int(row[0]) for row in rows}


def customer_names_by_id(
    db: Session, team_id: int, customer_ids: Iterable[int | None]
) -> dict[int, str]:
    """一次查询取一批客户名 (列表投影用, 避免逐行懒加载)."""
    ids = {int(customer_id) for customer_id in customer_ids if customer_id is not None}
    if not ids:
        return {}
    rows = (
        db.query(Customer.id, Customer.account_name)
        .filter(Customer.team_id == team_id, Customer.id.in_(ids))
        .all()
    )
    return {int(row[0]): row[1] for row in rows}


def trade_party_is_visible(db: Session, team_id: int, customer_id: int | None, user_id: int) -> bool:
    """当前用户能否看到作为交易主体的客户; 未设置主体时无需校验."""
    if customer_id is None:
        return True
    from app.core.deps import user_can_view_customer

    return user_can_view_customer(db, team_id, int(customer_id), user_id)


class TradePartyDisplayFields(TypedDict):
    """响应里的交易主体展示字段。"""

    trade_party_customer_id: str | None
    trade_party_name: str | None
    trade_party_hidden: bool


def trade_party_display_fields(
    db: Session, team_id: int, trade_party_customer_id: int | None, viewer_id: int | None
) -> TradePartyDisplayFields:
    """响应里的主体展示字段: 未设置为空; 设置了但查看人无权看到时只给 hidden 标记, 不给名称和 ID."""
    empty = TradePartyDisplayFields(trade_party_customer_id=None, trade_party_name=None, trade_party_hidden=False)
    if trade_party_customer_id is None:
        return empty
    if viewer_id is not None and not trade_party_is_visible(db, team_id, int(trade_party_customer_id), viewer_id):
        return TradePartyDisplayFields(trade_party_customer_id=None, trade_party_name=None, trade_party_hidden=True)
    row = (
        db.query(Customer.public_id, Customer.account_name)
        .filter(Customer.id == int(trade_party_customer_id), Customer.team_id == team_id)
        .first()
    )
    if row is None:
        return empty
    return {"trade_party_customer_id": row[0], "trade_party_name": row[1], "trade_party_hidden": False}
