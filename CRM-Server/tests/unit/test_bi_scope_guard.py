"""Unit tests for the BI multi-tenant scope intersection guard."""
# ruff: noqa: RUF001

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.bi.scope_guard import apply_theme_scope, resolve_scope
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.tools.base import AgentToolContext


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        Customer.__table__,
        CustomerMember.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
    ]
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(
    db: Session,
    *,
    permissions: frozenset[str],
    team_id: int = 7,
    user_id: int = 42,
) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=team_id,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _seed_scope_data(db: Session) -> None:
    # Team 7: c1 owned by 42, c2 active member 42, c3 inactive member 42, c4 owned by 99
    # Team 8: c5 owned by 42 (cross-team must never leak)
    db.add_all(
        [
            Customer(
                id=1,
                team_id=7,
                public_id="cus_1",
                account_name="Owned",
                city="Shanghai",
                owner_id="42",
                creator_id="42",
            ),
            Customer(
                id=2,
                team_id=7,
                public_id="cus_2",
                account_name="Member",
                city="Shanghai",
                owner_id="99",
                creator_id="99",
            ),
            Customer(
                id=3,
                team_id=7,
                public_id="cus_3",
                account_name="Inactive",
                city="Shanghai",
                owner_id="99",
                creator_id="99",
            ),
            Customer(
                id=4,
                team_id=7,
                public_id="cus_4",
                account_name="Other",
                city="Shanghai",
                owner_id="99",
                creator_id="99",
            ),
            Customer(
                id=5,
                team_id=8,
                public_id="cus_5",
                account_name="OtherTeam",
                city="Shanghai",
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            CustomerMember(team_id=7, customer_id=2, user_id="42", created_by="99", is_active=True),
            CustomerMember(team_id=7, customer_id=3, user_id="42", created_by="99", is_active=False),
            # Active member in wrong team must not expose team 7 customer 4
            CustomerMember(team_id=8, customer_id=4, user_id="42", created_by="99", is_active=True),
        ]
    )
    db.add_all(
        [
            Opportunity(
                id=10,
                team_id=7,
                customer_id=1,
                opportunity_name="Opp Owned",
                status=OpportunityStatus.FOLLOWING.value,
                total_amount=Decimal("1000"),
                opportunity_number="OPP-10",
                user_count=10,
                unit_price=Decimal("100"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 5, 1),
                owner_id="42",
                creator_id="42",
            ),
            Opportunity(
                id=11,
                team_id=7,
                customer_id=4,
                opportunity_name="Opp Other Cust",
                status=OpportunityStatus.FOLLOWING.value,
                total_amount=Decimal("2000"),
                opportunity_number="OPP-11",
                user_count=10,
                unit_price=Decimal("200"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 5, 1),
                owner_id="99",
                creator_id="99",
            ),
            Opportunity(
                id=12,
                team_id=8,
                customer_id=5,
                opportunity_name="Opp Other Team",
                status=OpportunityStatus.FOLLOWING.value,
                total_amount=Decimal("3000"),
                opportunity_number="OPP-12",
                user_count=10,
                unit_price=Decimal("300"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 5, 1),
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            Contract(
                id=20,
                team_id=7,
                customer_id=1,
                contract_number="CON-20",
                contract_name="Own Contract",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("5000"),
                total_paid_amount=Decimal("1000"),
                signing_date=date(2026, 1, 10),
                opportunity_id=10,
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("500"),
                owner_id="42",
                creator_id="99",
            ),
            Contract(
                id=21,
                team_id=7,
                customer_id=4,
                contract_number="CON-21",
                contract_name="Created Contract",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("6000"),
                total_paid_amount=Decimal("2000"),
                signing_date=date(2026, 1, 10),
                opportunity_id=11,
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("600"),
                owner_id="99",
                creator_id="42",
            ),
            Contract(
                id=22,
                team_id=8,
                customer_id=5,
                contract_number="CON-22",
                contract_name="Other Team Contract",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("7000"),
                total_paid_amount=Decimal("0"),
                signing_date=date(2026, 1, 10),
                opportunity_id=12,
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("700"),
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            PaymentPlan(
                id=30,
                team_id=7,
                contract_id=20,
                plan_number="PP-30",
                stage_name="首款",
                planned_amount=Decimal("5000"),
                due_date=date(2026, 2, 1),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=31,
                team_id=7,
                contract_id=21,
                plan_number="PP-31",
                stage_name="首款",
                planned_amount=Decimal("6000"),
                due_date=date(2026, 2, 1),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=32,
                team_id=8,
                contract_id=22,
                plan_number="PP-32",
                stage_name="首款",
                planned_amount=Decimal("7000"),
                due_date=date(2026, 2, 1),
                status=PaymentPlanStatus.OVERDUE,
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            PaymentRecord(
                id=40,
                team_id=7,
                payment_plan_id=30,
                actual_amount=Decimal("1000"),
                payment_date=date(2026, 2, 5),
                approval_phase=ApprovalPhase.APPROVED.value,
                record_number="PR-40",
                creator_id="42",
            ),
            PaymentRecord(
                id=41,
                team_id=7,
                payment_plan_id=31,
                actual_amount=Decimal("2000"),
                payment_date=date(2026, 2, 5),
                approval_phase=ApprovalPhase.APPROVED.value,
                record_number="PR-41",
                creator_id="99",
            ),
            PaymentRecord(
                id=42,
                team_id=8,
                payment_plan_id=32,
                actual_amount=Decimal("3000"),
                payment_date=date(2026, 2, 5),
                approval_phase=ApprovalPhase.APPROVED.value,
                record_number="PR-42",
                creator_id="42",
            ),
        ]
    )
    db.commit()


def test_mine_forces_own_without_clipping() -> None:
    db = _make_session()
    ctx = _ctx(db, permissions=frozenset({"opportunity:view:all", "customer:view:own"}))
    opp = DEFAULT_SEMANTIC_REGISTRY.get("opportunity")
    cust = DEFAULT_SEMANTIC_REGISTRY.get("customer")

    res = resolve_scope(ctx, opp, (opp, cust), "mine")

    assert res.scope_clipped is False
    assert res.clip_reason is None
    assert res.effective_scope_label == "仅本人"
    assert res.mode_for("opportunity") == "own"
    assert res.mode_for("customer") == "own"
    assert res.verify_route_scope("opportunity") == "mine"


def test_team_clips_joined_theme_lacking_all_permission() -> None:
    db = _make_session()
    ctx = _ctx(db, permissions=frozenset({"opportunity:view:all", "customer:view:own"}))
    opp = DEFAULT_SEMANTIC_REGISTRY.get("opportunity")
    cust = DEFAULT_SEMANTIC_REGISTRY.get("customer")

    res = resolve_scope(ctx, opp, (opp, cust), "team")

    assert res.scope_clipped is True
    assert res.clip_reason == "无 customer:view:all，已裁剪为本人负责或参与的客户"
    assert res.effective_scope_label == "团队（部分主题仅本人）"
    assert res.mode_for("opportunity") == "all"
    assert res.mode_for("customer") == "own"
    assert res.verify_route_scope("opportunity") == "team"


def test_missing_both_permissions_raises_permission_denied() -> None:
    db = _make_session()
    ctx = _ctx(db, permissions=frozenset({"opportunity:view:all"}))
    opp = DEFAULT_SEMANTIC_REGISTRY.get("opportunity")
    cust = DEFAULT_SEMANTIC_REGISTRY.get("customer")

    with pytest.raises(CRMQueryExecutionError) as exc_info:
        resolve_scope(ctx, opp, (opp, cust), "accessible")

    assert exc_info.value.error.code == "PERMISSION_DENIED"


def test_customer_own_predicate_enforces_team_and_active_member() -> None:
    db = _make_session()
    _seed_scope_data(db)
    cust = DEFAULT_SEMANTIC_REGISTRY.get("customer")
    ctx = _ctx(db, permissions=frozenset({"customer:view:own"}))
    res = resolve_scope(ctx, cust, (cust,), "accessible")

    stmt = select(Customer.id).where(apply_theme_scope(cust, res))
    ids = set(db.scalars(stmt).all())

    assert ids == {1, 2}


def test_payment_plan_and_payment_own_predicates_use_contract_owner_and_creator() -> None:
    db = _make_session()
    _seed_scope_data(db)
    plan_theme = DEFAULT_SEMANTIC_REGISTRY.get("payment_plan")
    pay_theme = DEFAULT_SEMANTIC_REGISTRY.get("payment")
    ctx = _ctx(db, permissions=frozenset({"payment:view:own"}))

    plan_scope = resolve_scope(ctx, plan_theme, (plan_theme,), "mine")
    plan_stmt = (
        select(PaymentPlan.id)
        .outerjoin(Contract, (PaymentPlan.contract_id == Contract.id) & (Contract.team_id == 7))
        .where(apply_theme_scope(plan_theme, plan_scope))
    )
    assert set(db.scalars(plan_stmt).all()) == {30}

    pay_scope = resolve_scope(ctx, pay_theme, (pay_theme,), "mine")
    pay_stmt = (
        select(PaymentRecord.id)
        .outerjoin(PaymentPlan, (PaymentRecord.payment_plan_id == PaymentPlan.id) & (PaymentPlan.team_id == 7))
        .outerjoin(Contract, (PaymentPlan.contract_id == Contract.id) & (Contract.team_id == 7))
        .where(apply_theme_scope(pay_theme, pay_scope))
    )
    # Contract 21 has creator_id="42" (even though PaymentRecord 41 creator_id="99")
    assert set(db.scalars(pay_stmt).all()) == {41}
