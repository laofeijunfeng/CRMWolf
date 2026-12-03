from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.customer_relation import (
    CustomerRelation,
    CustomerRelationDirection,
    CustomerRelationType,
)
from app.utils.time import business_now

# direction -> (relation_type, current_is_source)
# current_is_source=True  => canonical (source=current, target=related)
# current_is_source=False => canonical (source=related, target=current)
# Symmetric relations always canonicalize source=min(a,b), target=max(a,b).
_DIRECTION_TO_CANONICAL: dict[CustomerRelationDirection, tuple[CustomerRelationType, bool | None]] = {
    CustomerRelationDirection.PARENT_GROUP: (CustomerRelationType.GROUP_SUBSIDIARY, False),
    CustomerRelationDirection.SUBSIDIARY: (CustomerRelationType.GROUP_SUBSIDIARY, True),
    CustomerRelationDirection.SIBLING: (CustomerRelationType.SIBLING, None),
    CustomerRelationDirection.REFERRER: (CustomerRelationType.REFERRAL, False),
    CustomerRelationDirection.REFERRED: (CustomerRelationType.REFERRAL, True),
    CustomerRelationDirection.OLD_ENTITY: (CustomerRelationType.ENTITY_CHANGE, False),
    CustomerRelationDirection.NEW_ENTITY: (CustomerRelationType.ENTITY_CHANGE, True),
    CustomerRelationDirection.OTHER: (CustomerRelationType.OTHER, None),
}

_CANONICAL_TO_DIRECTION: dict[tuple[CustomerRelationType, bool], CustomerRelationDirection] = {
    (CustomerRelationType.GROUP_SUBSIDIARY, True): CustomerRelationDirection.SUBSIDIARY,
    (CustomerRelationType.GROUP_SUBSIDIARY, False): CustomerRelationDirection.PARENT_GROUP,
    (CustomerRelationType.SIBLING, True): CustomerRelationDirection.SIBLING,
    (CustomerRelationType.SIBLING, False): CustomerRelationDirection.SIBLING,
    (CustomerRelationType.REFERRAL, True): CustomerRelationDirection.REFERRED,
    (CustomerRelationType.REFERRAL, False): CustomerRelationDirection.REFERRER,
    (CustomerRelationType.ENTITY_CHANGE, True): CustomerRelationDirection.NEW_ENTITY,
    (CustomerRelationType.ENTITY_CHANGE, False): CustomerRelationDirection.OLD_ENTITY,
    (CustomerRelationType.OTHER, True): CustomerRelationDirection.OTHER,
    (CustomerRelationType.OTHER, False): CustomerRelationDirection.OTHER,
}


class DuplicateCustomerRelationError(Exception):
    """同一对客户在同一关系类型下已存在关联。"""


class SelfCustomerRelationError(Exception):
    """客户不能关联自身。"""


def canonicalize_relation(
    current_customer_id: int,
    related_customer_id: int,
    direction: CustomerRelationDirection,
) -> tuple[CustomerRelationType, int, int, int, int]:
    """将当前客户视角的关系方向映射为规范存储元组 (relation_type, source_id, target_id, pair_low_id, pair_high_id)。"""
    if current_customer_id == related_customer_id:
        raise SelfCustomerRelationError("不能关联客户自身")

    relation_type, current_is_source = _DIRECTION_TO_CANONICAL[direction]
    pair_low_id = min(current_customer_id, related_customer_id)
    pair_high_id = max(current_customer_id, related_customer_id)

    if current_is_source is None:
        source_id, target_id = pair_low_id, pair_high_id
    elif current_is_source:
        source_id, target_id = current_customer_id, related_customer_id
    else:
        source_id, target_id = related_customer_id, current_customer_id

    return relation_type, source_id, target_id, pair_low_id, pair_high_id


def resolve_perspective(
    relation: CustomerRelation,
    current_customer_id: int,
) -> tuple[int, CustomerRelationDirection]:
    """从当前客户视角解析 (对方客户ID, 对方关系方向标签)。"""
    relation_type = CustomerRelationType(relation.relation_type)
    if relation.source_customer_id == current_customer_id:
        return relation.target_customer_id, _CANONICAL_TO_DIRECTION[(relation_type, True)]
    return relation.source_customer_id, _CANONICAL_TO_DIRECTION[(relation_type, False)]


class CustomerRelationCRUD:
    def get_by_id(self, db: Session, team_id: int, relation_id: int) -> CustomerRelation | None:
        return (
            db.query(CustomerRelation)
            .filter(
                CustomerRelation.team_id == team_id,
                CustomerRelation.id == relation_id,
            )
            .first()
        )

    def list_for_customer(
        self,
        db: Session,
        team_id: int,
        customer_id: int,
    ) -> list[CustomerRelation]:
        return (
            db.query(CustomerRelation)
            .filter(
                CustomerRelation.team_id == team_id,
                or_(
                    CustomerRelation.source_customer_id == customer_id,
                    CustomerRelation.target_customer_id == customer_id,
                ),
            )
            .order_by(CustomerRelation.created_time.desc(), CustomerRelation.id.desc())
            .all()
        )

    def get_existing_pair(
        self,
        db: Session,
        team_id: int,
        customer_a_id: int,
        customer_b_id: int,
        relation_type: CustomerRelationType,
    ) -> CustomerRelation | None:
        pair_low_id = min(customer_a_id, customer_b_id)
        pair_high_id = max(customer_a_id, customer_b_id)
        return (
            db.query(CustomerRelation)
            .filter(
                CustomerRelation.team_id == team_id,
                CustomerRelation.pair_low_id == pair_low_id,
                CustomerRelation.pair_high_id == pair_high_id,
                CustomerRelation.relation_type == relation_type.value,
            )
            .first()
        )

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        current_customer_id: int,
        related_customer_id: int,
        direction: CustomerRelationDirection,
        remark: str | None,
        operator_id: str,
    ) -> CustomerRelation:
        relation_type, source_id, target_id, pair_low_id, pair_high_id = canonicalize_relation(
            current_customer_id=current_customer_id,
            related_customer_id=related_customer_id,
            direction=direction,
        )
        existing = self.get_existing_pair(db, team_id, source_id, target_id, relation_type)
        if existing is not None:
            raise DuplicateCustomerRelationError("这两家客户已存在相同类型的关联关系")

        now = business_now()
        relation = CustomerRelation(
            team_id=team_id,
            source_customer_id=source_id,
            target_customer_id=target_id,
            pair_low_id=pair_low_id,
            pair_high_id=pair_high_id,
            relation_type=relation_type.value,
            remark=remark,
            created_by=operator_id,
            updated_by=operator_id,
            created_time=now,
            updated_time=now,
        )
        db.add(relation)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise DuplicateCustomerRelationError("这两家客户已存在相同类型的关联关系") from exc
        db.refresh(relation)
        return relation

    def update_remark(
        self,
        db: Session,
        relation: CustomerRelation,
        *,
        remark: str | None,
        operator_id: str,
    ) -> CustomerRelation:
        relation.remark = remark
        relation.updated_by = operator_id
        relation.updated_time = business_now()
        db.commit()
        db.refresh(relation)
        return relation

    def delete(self, db: Session, relation: CustomerRelation) -> None:
        db.delete(relation)
        db.commit()

    def search_candidates(
        self,
        db: Session,
        *,
        team_id: int,
        exclude_customer_id: int,
        viewable_customer_ids: set[int] | None,
        query: str | None,
        limit: int = 20,
    ) -> list[Customer]:
        q = db.query(Customer).filter(
            Customer.team_id == team_id,
            Customer.id != exclude_customer_id,
        )
        if viewable_customer_ids is not None:
            if not viewable_customer_ids:
                return []
            q = q.filter(Customer.id.in_(viewable_customer_ids))

        if query:
            keyword = query.strip()
            if keyword:
                q = q.filter(
                    or_(
                        Customer.account_name.ilike(f"%{keyword}%"),
                        Customer.city.ilike(f"%{keyword}%"),
                    )
                )

        return q.order_by(Customer.last_modified_time.desc(), Customer.id.desc()).limit(limit).all()


customer_relation_crud = CustomerRelationCRUD()
