"""Customer follow-up policy and per-right customer authorization behavior."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.core.deps import has_customer_right
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.services.customer_activity_access_policy import (
    CustomerActivityAccessDeniedError,
    CustomerActivityAccessPolicy,
    CustomerActivityCustomerNotFoundError,
)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


def _db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(
        engine,
        tables=[Customer.__table__, CustomerMember.__table__, CustomerProduct.__table__],
    )
    return engine, sessionmaker(bind=engine)()


def _seed_customer(db, *, owner_id: str = "99") -> Customer:
    customer = Customer(
        public_id="cus_activity_policy",
        team_id=1,
        account_name="上海星云科技",
        city="上海",
        owner_id=owner_id,
        creator_id="2",
    )
    db.add(customer)
    db.flush()
    return customer


def _add_member(db, customer: Customer, *, user_id: str, access_level: str) -> None:
    db.add(
        CustomerMember(
            team_id=1,
            customer_id=customer.id,
            user_id=user_id,
            member_role="COLLABORATOR",
            access_level=access_level,
            is_active=True,
            created_by="99",
        )
    )
    db.commit()


def _granted_rights(db, customer: Customer, permission_codes: frozenset[str]) -> set[str]:
    return {
        right
        for right in ("profile", "contact", "billing", "member")
        if has_customer_right(db, customer, 1, 2, right, permission_codes)
    }


def test_policy_authorizes_team_wide_editor() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)

        resolved = CustomerActivityAccessPolicy().resolve_customer(
            db,
            customer_identifier=customer.public_id,
            team_id=1,
            user_id=2,
            permission_codes=frozenset({"customer:follow_up:all"}),
        )

        assert resolved.id == customer.id
    finally:
        db.close()
        engine.dispose()


def test_policy_authorizes_active_follow_up_member_without_owner_permission() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)
        db.add(
            CustomerMember(
                team_id=1,
                customer_id=customer.id,
                user_id="2",
                member_role="COLLABORATOR",
                access_level="FOLLOW_UP",
                is_active=True,
                created_by="2",
            )
        )
        db.commit()

        resolved = CustomerActivityAccessPolicy().resolve_customer(
            db,
            customer_identifier=customer.public_id,
            team_id=1,
            user_id=2,
            permission_codes=frozenset(),
        )

        assert resolved.id == customer.id
    finally:
        db.close()
        engine.dispose()


def test_policy_authorizes_owner_with_activity_permission() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db, owner_id="2")

        resolved = CustomerActivityAccessPolicy().resolve_customer(
            db,
            customer_identifier=customer.public_id,
            team_id=1,
            user_id=2,
            permission_codes=frozenset({"customer:follow_up:own"}),
        )

        assert resolved.id == customer.id
    finally:
        db.close()
        engine.dispose()


def test_policy_denies_unrelated_user() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)

        with pytest.raises(CustomerActivityAccessDeniedError):
            CustomerActivityAccessPolicy().resolve_customer(
                db,
                customer_identifier=customer.public_id,
                team_id=1,
                user_id=2,
                permission_codes=frozenset({"customer:follow_up:own"}),
            )
    finally:
        db.close()
        engine.dispose()


def test_policy_hides_cross_team_customer_as_not_found() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)

        with pytest.raises(CustomerActivityCustomerNotFoundError):
            CustomerActivityAccessPolicy().resolve_customer(
                db,
                customer_identifier=customer.public_id,
                team_id=2,
                user_id=2,
                permission_codes=frozenset({"customer:follow_up:all"}),
            )
    finally:
        db.close()
        engine.dispose()


def test_view_all_and_follow_up_all_only_follow_up_any_customer() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)
        codes = frozenset({"customer:view:all", "customer:follow_up:all"})

        resolved = CustomerActivityAccessPolicy().resolve_customer(
            db,
            customer_identifier=customer.public_id,
            team_id=1,
            user_id=2,
            permission_codes=codes,
        )

        assert resolved.id == customer.id
        assert _granted_rights(db, customer, codes) == set()
    finally:
        db.close()
        engine.dispose()


def test_follow_up_member_can_only_follow_up() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)
        _add_member(db, customer, user_id="2", access_level="FOLLOW_UP")

        assert _granted_rights(db, customer, frozenset()) == set()
    finally:
        db.close()
        engine.dispose()


def test_edit_member_gets_every_right_except_member_management() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db)
        _add_member(db, customer, user_id="2", access_level="EDIT")

        assert _granted_rights(db, customer, frozenset()) == {"profile", "contact", "billing"}
        CustomerActivityAccessPolicy().resolve_customer(
            db,
            customer_identifier=customer.public_id,
            team_id=1,
            user_id=2,
            permission_codes=frozenset(),
        )
    finally:
        db.close()
        engine.dispose()


def test_owner_rights_follow_own_codes_only() -> None:
    engine, db = _db_session()
    try:
        customer = _seed_customer(db, owner_id="2")
        codes = frozenset({"customer:profile_edit:own", "customer:member_manage:own", "customer:billing_edit:all"})

        assert _granted_rights(db, customer, codes) == {"profile", "member", "billing"}
    finally:
        db.close()
        engine.dispose()
