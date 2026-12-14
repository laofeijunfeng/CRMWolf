from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import case, or_
from sqlalchemy.exc import IntegrityError

from app.crud.customer_relation import resolve_perspective
from app.models.customer import Customer
from app.models.customer_relation import CustomerRelation, CustomerRelationDirection
from app.models.customer_trade_party import CustomerTradeParty
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class DuplicateTradePartyError(Exception):
    """该客户已经在交易主体列表里。"""


class CustomerTradePartyCRUD:
    def get_by_id(self, db: Session, team_id: int, row_id: int) -> CustomerTradeParty | None:
        return (
            db.query(CustomerTradeParty)
            .filter(CustomerTradeParty.team_id == team_id, CustomerTradeParty.id == row_id)
            .first()
        )

    def list_for_customer(self, db: Session, team_id: int, customer_id: int) -> list[CustomerTradeParty]:
        """默认项在前, 其余按添加时间倒序."""
        return (
            db.query(CustomerTradeParty)
            .filter(
                CustomerTradeParty.team_id == team_id,
                CustomerTradeParty.customer_id == customer_id,
            )
            .order_by(
                CustomerTradeParty.is_default.desc(),
                CustomerTradeParty.created_time.desc(),
                CustomerTradeParty.id.desc(),
            )
            .all()
        )

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        trade_party_customer_id: int,
        is_default: bool,
        operator_id: str,
    ) -> CustomerTradeParty:
        if is_default:
            self._clear_default(db, team_id, customer_id)
        now = business_now()
        row = CustomerTradeParty(
            team_id=team_id,
            customer_id=customer_id,
            trade_party_customer_id=trade_party_customer_id,
            is_default=is_default,
            created_by=operator_id,
            created_time=now,
            updated_time=now,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise DuplicateTradePartyError("该客户已在交易主体列表里") from exc
        db.refresh(row)
        return row

    def set_default(self, db: Session, row: CustomerTradeParty) -> CustomerTradeParty:
        """设为默认并取消旧默认; 移除默认项后不再自动补位."""
        self._clear_default(db, int(row.team_id), int(row.customer_id), keep_id=int(row.id))
        row.is_default = True
        row.updated_time = business_now()
        db.commit()
        db.refresh(row)
        return row

    def delete(self, db: Session, row: CustomerTradeParty) -> None:
        db.delete(row)
        db.commit()

    @staticmethod
    def _clear_default(db: Session, team_id: int, customer_id: int, *, keep_id: int | None = None) -> None:
        query = db.query(CustomerTradeParty).filter(
            CustomerTradeParty.team_id == team_id,
            CustomerTradeParty.customer_id == customer_id,
            CustomerTradeParty.is_default.is_(True),
        )
        if keep_id is not None:
            query = query.filter(CustomerTradeParty.id != keep_id)
        for existing in query.all():
            existing.is_default = False
            existing.updated_time = business_now()
        db.flush()

    def search_candidates(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        viewable_customer_ids: set[int] | None,
        query: str | None,
        limit: int = 20,
    ) -> list[tuple[Customer, CustomerRelationDirection | None]]:
        """关联客户排前面, 其余按最后修改时间; 排除自身和已在列表里的客户."""
        configured_ids = {
            int(row[0])
            for row in db.query(CustomerTradeParty.trade_party_customer_id).filter(
                CustomerTradeParty.team_id == team_id,
                CustomerTradeParty.customer_id == customer_id,
            ).all()
        }
        related_directions: dict[int, CustomerRelationDirection] = {}
        for relation in (
            db.query(CustomerRelation)
            .filter(
                CustomerRelation.team_id == team_id,
                or_(
                    CustomerRelation.source_customer_id == customer_id,
                    CustomerRelation.target_customer_id == customer_id,
                ),
            )
            .all()
        ):
            other_id, direction = resolve_perspective(relation, customer_id)
            related_directions.setdefault(other_id, direction)

        criteria = [
            Customer.team_id == team_id,
            Customer.id != customer_id,
        ]
        if configured_ids:
            criteria.append(Customer.id.notin_(configured_ids))
        customers = db.query(Customer).filter(*criteria)
        if viewable_customer_ids is not None:
            if not viewable_customer_ids:
                return []
            customers = customers.filter(Customer.id.in_(viewable_customer_ids))
        keyword = (query or "").strip()
        if keyword:
            customers = customers.filter(
                or_(
                    Customer.account_name.ilike(f"%{keyword}%"),
                    Customer.city.ilike(f"%{keyword}%"),
                )
            )
        related_ids = set(related_directions)
        if related_ids:
            customers = customers.order_by(
                case((Customer.id.in_(related_ids), 0), else_=1),
                Customer.last_modified_time.desc(),
                Customer.id.desc(),
            )
        else:
            customers = customers.order_by(Customer.last_modified_time.desc(), Customer.id.desc())
        rows = customers.limit(limit).all()
        return [(customer, related_directions.get(int(customer.id))) for customer in rows]


customer_trade_party_crud = CustomerTradePartyCRUD()
