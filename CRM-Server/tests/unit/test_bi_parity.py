"""Parity tests comparing BIAnalyticsExecutor against dashboard, rollup, and chart stats."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import BigInteger, create_engine, func
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deployment import DeploymentInfo
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.product import Product
from app.models.sales_commitment import FollowUpTask
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.dashboard import DashboardGlobalFilters, DashboardWidgetConfig
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.query.schemas import CRMFilter, CRMMetric, CRMQuerySpec
from app.services.agent.tools.base import AgentToolContext
from app.services.customer_analysis_rollup import load_customer_analysis_rollups
from app.services.dashboard.query_engine import dashboard_query_engine


def _date_range(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    end_exclusive = end_date + timedelta(days=1)
    return (
        datetime(start_date.year, start_date.month, start_date.day),
        datetime(end_exclusive.year, end_exclusive.month, end_exclusive.day),
    )


def _safe_rate(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return float(
        (Decimal(str(numerator)) / Decimal(str(denominator)) * Decimal(100)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    )

@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    for table in (
        Customer.__table__,
        CustomerMember.__table__,
        Contact.__table__,
        CustomerActivity.__table__,
        FollowUpTask.__table__,
        DeploymentInfo.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        Product.__table__,
        User.__table__,
        UserTeam.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=frozenset(
            {"customer:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all"}
        ),
        deadline_at=time.monotonic() + 5,
    )


def _seed_parity_dataset(db: Session) -> tuple[list[Contract], list[Opportunity]]:
    db.add_all(
        [
            Customer(
                id=1,
                team_id=7,
                public_id="cus_1",
                account_name="Alpha",
                city="Shanghai",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
            Customer(
                id=2,
                team_id=7,
                public_id="cus_2",
                account_name="Beta",
                city="Beijing",
                industry="FinTech",
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()

    opps = [
        Opportunity(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_name="Opp Follow",
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("50000"),
            opportunity_number="OPP-10",
            user_count=10,
            unit_price=Decimal("5000"),
            license_type="standard",
            purchase_type="new",
            expected_closing_date=date(2026, 3, 1),
            owner_id="42",
            creator_id="42",
        ),
        Opportunity(
            id=11,
            team_id=7,
            customer_id=1,
            opportunity_name="Opp Won",
            status=OpportunityStatus.WON.value,
            total_amount=Decimal("120000"),
            actual_amount=Decimal("115000"),
            opportunity_number="OPP-11",
            user_count=20,
            unit_price=Decimal("6000"),
            license_type="enterprise",
            purchase_type="new",
            expected_closing_date=date(2026, 2, 15),
            actual_closing_date=date(2026, 2, 15),
            owner_id="42",
            creator_id="42",
        ),
        Opportunity(
            id=12,
            team_id=7,
            customer_id=2,
            opportunity_name="Opp Lost",
            status=OpportunityStatus.LOST.value,
            total_amount=Decimal("80000"),
            opportunity_number="OPP-12",
            user_count=10,
            unit_price=Decimal("8000"),
            license_type="standard",
            purchase_type="renewal",
            expected_closing_date=date(2026, 2, 20),
            owner_id="42",
            creator_id="42",
        ),
    ]
    db.add_all(opps)
    db.flush()

    contracts = [
        Contract(
            id=20,
            team_id=7,
            customer_id=1,
            contract_number="CON-20",
            contract_name="Signed Small",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("80000"),
            total_paid_amount=Decimal("30000"),
            signing_date=date(2026, 2, 10),
            opportunity_id=11,
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("8000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 10, 10, 0, 0),
        ),
        Contract(
            id=21,
            team_id=7,
            customer_id=2,
            contract_number="CON-21",
            contract_name="Signed Large",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("600000"),
            total_paid_amount=Decimal("200000"),
            signing_date=date(2026, 2, 12),
            opportunity_id=11,
            user_count=100,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 12, 10, 0, 0),
        ),
        # DRAFT is included by sales_dashboard but excluded by valid_contract_clause
        Contract(
            id=22,
            team_id=7,
            customer_id=1,
            contract_number="CON-22",
            contract_name="Draft Deal",
            status=ContractStatus.DRAFT,
            total_amount=Decimal("120000"),
            total_paid_amount=Decimal("0"),
            signing_date=date(2026, 2, 15),
            opportunity_id=10,
            user_count=20,
            license_type="standard",
            standard_unit_price=Decimal("6000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 15, 10, 0, 0),
        ),
        # REVOKED excluded by both
        Contract(
            id=23,
            team_id=7,
            customer_id=2,
            contract_number="CON-23",
            contract_name="Revoked Deal",
            status=ContractStatus.REVOKED,
            total_amount=Decimal("999999"),
            total_paid_amount=Decimal("0"),
            signing_date=date(2026, 2, 16),
            opportunity_id=12,
            user_count=20,
            license_type="standard",
            standard_unit_price=Decimal("6000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 16, 10, 0, 0),
        ),
    ]
    db.add_all(contracts)
    db.flush()

    db.add_all(
        [
            PaymentPlan(
                id=30,
                team_id=7,
                contract_id=20,
                plan_number="PP-30",
                stage_name="一期",
                planned_amount=Decimal("50000"),
                due_date=date(2026, 2, 20),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=31,
                team_id=7,
                contract_id=21,
                plan_number="PP-31",
                stage_name="一期",
                planned_amount=Decimal("200000"),
                due_date=date(2026, 2, 25),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on DRAFT contract must NOT count toward overdue_amount
            PaymentPlan(
                id=32,
                team_id=7,
                contract_id=22,
                plan_number="PP-32",
                stage_name="一期",
                planned_amount=Decimal("120000"),
                due_date=date(2026, 2, 25),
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
                actual_amount=Decimal("30000"),
                payment_date=date(2026, 2, 21),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-40",
                creator_id="42",
                created_time=datetime(2026, 2, 21, 10, 0, 0),
            ),
            PaymentRecord(
                id=41,
                team_id=7,
                payment_plan_id=31,
                actual_amount=Decimal("50000"),
                payment_date=date(2026, 2, 26),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.PENDING,
                record_number="PR-41",
                creator_id="42",
                created_time=datetime(2026, 2, 26, 10, 0, 0),
            ),
        ]
    )
    db.commit()
    return contracts, opps


@pytest.mark.asyncio
async def test_parity_with_sales_dashboard_contracts_payments_and_rate() -> None:
    db = _make_session()
    _seed_parity_dataset(db)
    executor = BIAnalyticsExecutor()
    ctx = _ctx(db)

    start_dt, end_dt = _date_range(date(2026, 2, 1), date(2026, 2, 28))
    dash_count, dash_amount = (
        db.query(func.count(Contract.id), func.coalesce(func.sum(Contract.total_amount), 0))
        .filter(
            Contract.team_id == 7,
            Contract.deleted_at.is_(None),
            Contract.status != ContractStatus.REVOKED,
            Contract.created_time >= start_dt,
            Contract.created_time < end_dt,
        )
        .one()
    )
    dash_confirmed = (
        db.query(func.coalesce(func.sum(PaymentRecord.actual_amount), 0))
        .filter(
            PaymentRecord.team_id == 7,
            PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED,
            PaymentRecord.created_time >= start_dt,
            PaymentRecord.created_time < end_dt,
        )
        .scalar()
    )

    bi_contracts = await executor.execute(
        CRMQuerySpec(
            resource="contract",
            projection=["dashboard_contract_count", "dashboard_contract_amount"],
            metrics=[
                CRMMetric(key="dashboard_contract_count", operator="count"),
                CRMMetric(key="dashboard_contract_amount", operator="sum", field="total_amount"),
            ],
            filters=[CRMFilter(field="created_time", operator="between", value=["2026-02-01", "2026-02-28"])],
        ),
        ctx,
    )
    contract_vals = {s.metric_key: s.buckets[0].value for s in bi_contracts.series}
    assert contract_vals["dashboard_contract_count"] == Decimal(dash_count)
    assert contract_vals["dashboard_contract_amount"] == Decimal(str(dash_amount))

    bi_payments = await executor.execute(
        CRMQuerySpec(
            resource="payment",
            projection=["confirmed_payment_amount", "payment_rate"],
            metrics=[
                CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount"),
                CRMMetric(key="payment_rate", operator="sum", field="actual_amount"),
            ],
            filters=[CRMFilter(field="created_time", operator="between", value=["2026-02-01", "2026-02-28"])],
        ),
        ctx,
    )
    pay_vals = {s.metric_key: s.buckets[0].value for s in bi_payments.series}
    assert pay_vals["confirmed_payment_amount"] == Decimal(str(dash_confirmed))
    ratio = pay_vals["payment_rate"]
    assert ratio is not None
    bi_rate_pct = float((ratio * Decimal(100)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    assert bi_rate_pct == _safe_rate(float(dash_confirmed), float(dash_amount))


@pytest.mark.asyncio
async def test_parity_with_customer_analysis_rollup_overdue_amount() -> None:
    db = _make_session()
    _seed_parity_dataset(db)
    executor = BIAnalyticsExecutor()

    rollups = load_customer_analysis_rollups(db, 7, [1, 2])
    expected_overdue = sum((Decimal(str(r.overdue_payment_amount)) for r in rollups.values()), Decimal(0))

    bi_res = await executor.execute(
        CRMQuerySpec(
            resource="payment_plan",
            projection=["overdue_amount"],
            metrics=[CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")],
        ),
        _ctx(db),
    )
    assert bi_res.series[0].buckets[0].value == expected_overdue


@pytest.mark.asyncio
async def test_parity_with_dashboard_query_engine_contract_license_type_and_amount_band() -> None:
    db = _make_session()
    _seed_parity_dataset(db)

    executor = BIAnalyticsExecutor()
    ctx = _ctx(db)

    for dim in ("license_type", "amount_band"):
        res = await executor.execute(
            CRMQuerySpec(
                resource="contract",
                projection=[dim, "contract_count", "contract_total_amount"],
                metrics=[
                    CRMMetric(key="contract_count", operator="count"),
                    CRMMetric(key="contract_total_amount", operator="sum", field="total_amount"),
                ],
                group_by=[dim],
            ),
            ctx,
        )
        counts = {b.key: b.value for b in next(s for s in res.series if s.metric_key == "contract_count").buckets}
        amounts = {
            b.key: b.value for b in next(s for s in res.series if s.metric_key == "contract_total_amount").buckets
        }

        dash_cnt = dashboard_query_engine.execute_query(
            db,
            team_id=7,
            user_id=42,
            permission_codes=ctx.permission_codes,
            config=DashboardWidgetConfig(
                object_key="contract",
                metric_op="count",
                base_rule="valid_contract",
                primary_dimension=dim,
                chart_type="bar",
            ),
            global_filters=DashboardGlobalFilters(),
        )
        dash_amt = dashboard_query_engine.execute_query(
            db,
            team_id=7,
            user_id=42,
            permission_codes=ctx.permission_codes,
            config=DashboardWidgetConfig(
                object_key="contract",
                metric_op="sum",
                metric_field="total_amount",
                base_rule="valid_contract",
                primary_dimension=dim,
                chart_type="bar",
            ),
            global_filters=DashboardGlobalFilters(),
        )
        d_counts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_cnt.series[0].points}
        d_amounts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_amt.series[0].points}
        assert set(d_counts) <= set(counts)
        for key, val in counts.items():
            assert d_counts.get(key, Decimal("0")) == val
        for key, val in amounts.items():
            assert d_amounts.get(key, Decimal("0.00")) == val


@pytest.mark.asyncio
async def test_parity_with_dashboard_query_engine_opportunity_status() -> None:
    db = _make_session()
    _seed_parity_dataset(db)

    executor = BIAnalyticsExecutor()
    ctx = _ctx(db)
    res = await executor.execute(
        CRMQuerySpec(
            resource="opportunity",
            projection=["status", "opportunity_count", "opportunity_total_amount"],
            metrics=[
                CRMMetric(key="opportunity_count", operator="count"),
                CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount"),
            ],
            group_by=["status"],
        ),
        ctx,
    )
    counts = {b.key: b.value for b in next(s for s in res.series if s.metric_key == "opportunity_count").buckets}
    amounts = {
        b.key: b.value for b in next(s for s in res.series if s.metric_key == "opportunity_total_amount").buckets
    }

    dash_cnt = dashboard_query_engine.execute_query(
        db,
        team_id=7,
        user_id=42,
        permission_codes=ctx.permission_codes,
        config=DashboardWidgetConfig(
            object_key="opportunity",
            metric_op="count",
            primary_dimension="status",
            chart_type="bar",
        ),
        global_filters=DashboardGlobalFilters(),
    )
    dash_amt = dashboard_query_engine.execute_query(
        db,
        team_id=7,
        user_id=42,
        permission_codes=ctx.permission_codes,
        config=DashboardWidgetConfig(
            object_key="opportunity",
            metric_op="sum",
            metric_field="total_amount",
            primary_dimension="status",
            chart_type="bar",
        ),
        global_filters=DashboardGlobalFilters(),
    )
    d_counts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_cnt.series[0].points}
    d_amounts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_amt.series[0].points}
    assert set(d_counts) <= set(counts)
    for key, val in counts.items():
        assert d_counts.get(key, Decimal("0")) == val
    for key, val in amounts.items():
        assert d_amounts.get(key, Decimal("0.00")) == val
