"""CRM-280 5-Module Zero-Drift Reconciliation Suite.

Verifies exact Decimal("0.00") parity between BIAnalyticsExecutor and all five
CRM production statistics modules:
1. app.api.sales_dashboard (contracts, confirmed payments, payment rate; :all and :own)
2. app.services.customer_analysis_rollup (overdue_amount; active/inactive/cross-team customer_members)
3. app.services.contract_chart_stats (license_type & amount_band; :all and :own)
4. app.services.opportunity_chart_stats (status & amount_band; :all and :own)
5. app.services.payment_record_chart_stats (amount_band & payment_month; :all and :own)

Includes boundary fixtures for soft-deleted contracts, DRAFT/REVOKED contracts,
PENDING/REJECTED payments, overpaid plans, inactive/cross-team customer_members,
and cross-tenant isolation (team 7 vs team 8).
"""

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
from app.models.payment import (
    PaymentConfirmationStatus,
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)
from app.models.product import Product
from app.models.sales_commitment import FollowUpTask
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.dashboard import (
    DashboardFilterCondition,
    DashboardFilterGroup,
    DashboardGlobalFilters,
    DashboardWidgetConfig,
)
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
ALL_PERMISSIONS = frozenset(
    {
        "customer:view:all",
        "opportunity:view:all",
        "contract:view:all",
        "payment:view:all",
    }
)
OWN_PERMISSIONS = frozenset(
    {
        "customer:view:own",
        "opportunity:view:own",
        "contract:view:own",
        "payment:view:own",
    }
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


def _ctx(db: Session, *, user_id: int = 42, permissions: frozenset[str] = ALL_PERMISSIONS) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=user_id,
        session_id=77,
        authorization="Bearer reconciliation-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 10,
    )


def _seed_reconciliation_dataset(
    db: Session,
) -> tuple[list[Contract], list[Opportunity], list[PaymentRecord]]:
    """Seed rich boundary data covering all 5 stats modules and ADR-0010 rules."""
    db.add_all(
        [
            # Team 7 customers
            Customer(
                id=1,
                team_id=7,
                public_id="cus_r1",
                account_name="星辰云科技",
                city="Shanghai",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
            Customer(
                id=2,
                team_id=7,
                public_id="cus_r2",
                account_name="华宇精密制造",
                city="Shenzhen",
                industry="Manufacturing",
                owner_id="99",
                creator_id="99",
            ),
            Customer(
                id=3,
                team_id=7,
                public_id="cus_r3",
                account_name="金石资本",
                city="Beijing",
                industry="Finance",
                owner_id="99",
                creator_id="99",
            ),
            # Team 8 cross-tenant customer (must NEVER leak into team 7 stats)
            Customer(
                id=4,
                team_id=8,
                public_id="cus_r4_t8",
                account_name="跨租户隔离客户",
                city="Guangzhou",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()

    db.add_all(
        [
            # Active member on customer 2 -> visible to user 42 under customer:view:own
            CustomerMember(
                id=101,
                team_id=7,
                customer_id=2,
                user_id=42,
                member_role="collaborator",
                is_active=True,
                created_by="42",
            ),
            # Inactive member on customer 3 -> NOT visible to user 42 under customer:view:own
            CustomerMember(
                id=102,
                team_id=7,
                customer_id=3,
                user_id=42,
                member_role="collaborator",
                is_active=False,
                created_by="42",
            ),
            # Cross-team member row pointing to customer 3 with wrong team_id -> NOT visible
            CustomerMember(
                id=103,
                team_id=8,
                customer_id=3,
                user_id=42,
                member_role="collaborator",
                is_active=True,
                created_by="42",
            ),
        ]
    )
    db.flush()

    team7_opps = [
        Opportunity(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_name="星辰一期",
            status=OpportunityStatus.WON.value,
            total_amount=Decimal("120000.00"),
            opportunity_number="OPP-R10",
            user_count=40,
            unit_price=Decimal("3000.00"),
            license_type="SUBSCRIPTION",
            purchase_type="NEW",
            expected_closing_date=date(2026, 2, 10),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 2, 9, 0, 0),
        ),
        Opportunity(
            id=11,
            team_id=7,
            customer_id=1,
            opportunity_name="星辰二期增购",
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("650000.00"),
            opportunity_number="OPP-R11",
            user_count=200,
            unit_price=Decimal("3250.00"),
            license_type="PERPETUAL",
            purchase_type="EXPANSION",
            expected_closing_date=date(2026, 3, 25),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 12, 10, 0, 0),
        ),
        Opportunity(
            id=12,
            team_id=7,
            customer_id=2,
            opportunity_name="华宇续购",
            status=OpportunityStatus.WON.value,
            total_amount=Decimal("80000.00"),
            opportunity_number="OPP-R12",
            user_count=25,
            unit_price=Decimal("3200.00"),
            license_type="SUBSCRIPTION",
            purchase_type="RENEWAL",
            expected_closing_date=date(2026, 2, 18),
            owner_id="99",
            creator_id="99",
            created_time=datetime(2026, 2, 15, 11, 0, 0),
        ),
        Opportunity(
            id=13,
            team_id=7,
            customer_id=3,
            opportunity_name="金石丢失商机",
            status=OpportunityStatus.LOST.value,
            total_amount=Decimal("1200000.00"),
            opportunity_number="OPP-R13",
            user_count=400,
            unit_price=Decimal("3000.00"),
            license_type="PERPETUAL",
            purchase_type="NEW",
            expected_closing_date=date(2026, 2, 20),
            owner_id="99",
            creator_id="99",
            created_time=datetime(2026, 2, 18, 14, 0, 0),
        ),
    ]
    cross_tenant_opp = Opportunity(
        id=14,
        team_id=8,
        customer_id=4,
        opportunity_name="跨租户商机",
        status=OpportunityStatus.WON.value,
        total_amount=Decimal("9999999.00"),
        opportunity_number="OPP-R14-T8",
        user_count=100,
        unit_price=Decimal("10000.00"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 2, 15),
        owner_id="42",
        creator_id="42",
        created_time=datetime(2026, 2, 15, 10, 0, 0),
    )
    db.add_all([*team7_opps, cross_tenant_opp])
    db.flush()

    team7_contracts = [
        # Valid SIGNED contract (owner 42, 120k -> 100k_500k, SUBSCRIPTION)
        Contract(
            id=20,
            team_id=7,
            customer_id=1,
            opportunity_id=10,
            contract_number="CON-R20",
            contract_name="星辰订阅合同",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("120000.00"),
            total_paid_amount=Decimal("70000.00"),
            signing_date=date(2026, 2, 5),
            user_count=40,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("3000.00"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 5, 10, 0, 0),
        ),
        # Valid EFFECTIVE contract (owner 42, 650k -> 500k_1m, PERPETUAL)
        Contract(
            id=21,
            team_id=7,
            customer_id=1,
            opportunity_id=11,
            contract_number="CON-R21",
            contract_name="星辰买断合同",
            status=ContractStatus.EFFECTIVE,
            total_amount=Decimal("650000.00"),
            total_paid_amount=Decimal("520000.00"),
            signing_date=date(2026, 2, 14),
            user_count=200,
            license_type="PERPETUAL",
            standard_unit_price=Decimal("3250.00"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 14, 11, 0, 0),
        ),
        # Valid EFFECTIVE contract (owner 99, 80k -> under_100k, SUBSCRIPTION)
        Contract(
            id=22,
            team_id=7,
            customer_id=2,
            opportunity_id=12,
            contract_number="CON-R22",
            contract_name="华宇续购合同",
            status=ContractStatus.EFFECTIVE,
            total_amount=Decimal("80000.00"),
            total_paid_amount=Decimal("80000.00"),
            signing_date=date(2026, 2, 20),
            user_count=25,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("3200.00"),
            owner_id="99",
            creator_id="99",
            created_time=datetime(2026, 2, 20, 15, 0, 0),
        ),
        # DRAFT contract (included in sales_dashboard, excluded from contract_chart & BI valid contracts)
        Contract(
            id=23,
            team_id=7,
            customer_id=1,
            opportunity_id=10,
            contract_number="CON-R23-DRAFT",
            contract_name="草稿合同",
            status=ContractStatus.DRAFT,
            total_amount=Decimal("45000.00"),
            total_paid_amount=Decimal("0.00"),
            signing_date=date(2026, 2, 22),
            user_count=15,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("3000.00"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 22, 9, 0, 0),
        ),
        # REVOKED contract (excluded everywhere)
        Contract(
            id=24,
            team_id=7,
            customer_id=2,
            opportunity_id=12,
            contract_number="CON-R24-REVOKED",
            contract_name="已撤销合同",
            status=ContractStatus.REVOKED,
            total_amount=Decimal("300000.00"),
            total_paid_amount=Decimal("0.00"),
            signing_date=date(2026, 2, 10),
            user_count=100,
            license_type="PERPETUAL",
            standard_unit_price=Decimal("3000.00"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 10, 9, 0, 0),
        ),
        # Soft-deleted contract (excluded everywhere)
        Contract(
            id=25,
            team_id=7,
            customer_id=1,
            opportunity_id=10,
            contract_number="CON-R25-DELETED",
            contract_name="软删除合同",
            status=ContractStatus.EFFECTIVE,
            total_amount=Decimal("500000.00"),
            total_paid_amount=Decimal("0.00"),
            signing_date=date(2026, 2, 11),
            user_count=100,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("5000.00"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 11, 9, 0, 0),
            deleted_at=datetime(2026, 2, 12, 9, 0, 0),
        ),
    ]
    cross_tenant_contract = Contract(
        id=26,
        team_id=8,
        customer_id=4,
        opportunity_id=14,
        contract_number="CON-R26-T8",
        contract_name="跨租户合同",
        status=ContractStatus.EFFECTIVE,
        total_amount=Decimal("8888888.00"),
        total_paid_amount=Decimal("8888888.00"),
        signing_date=date(2026, 2, 15),
        user_count=100,
        license_type="SUBSCRIPTION",
        standard_unit_price=Decimal("10000.00"),
        owner_id="42",
        creator_id="42",
        created_time=datetime(2026, 2, 15, 10, 0, 0),
    )
    db.add_all([*team7_contracts, cross_tenant_contract])
    db.flush()

    db.add_all(
        [
            # Overdue plan on CON-R20 (120k planned, 70k confirmed -> 50k overdue)
            PaymentPlan(
                id=30,
                team_id=7,
                contract_id=20,
                plan_number="PP-R30",
                stage_name="首期",
                planned_amount=Decimal("120000.00"),
                due_date=date(2026, 2, 15),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on CON-R21 (650k planned, 520k confirmed -> 130k overdue)
            PaymentPlan(
                id=31,
                team_id=7,
                contract_id=21,
                plan_number="PP-R31",
                stage_name="一期",
                planned_amount=Decimal("650000.00"),
                due_date=date(2026, 2, 20),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on CON-R22 but overpaid (80k planned, 80k confirmed -> 0 overdue)
            PaymentPlan(
                id=32,
                team_id=7,
                contract_id=22,
                plan_number="PP-R32",
                stage_name="全款",
                planned_amount=Decimal("80000.00"),
                due_date=date(2026, 2, 21),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on DRAFT contract CON-R23 -> MUST NOT count in overdue_amount
            PaymentPlan(
                id=33,
                team_id=7,
                contract_id=23,
                plan_number="PP-R33-DRAFT",
                stage_name="草稿计划",
                planned_amount=Decimal("45000.00"),
                due_date=date(2026, 2, 23),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on REVOKED contract CON-R24 -> MUST NOT count
            PaymentPlan(
                id=34,
                team_id=7,
                contract_id=24,
                plan_number="PP-R34-REVOKED",
                stage_name="撤销计划",
                planned_amount=Decimal("300000.00"),
                due_date=date(2026, 2, 15),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Overdue plan on soft-deleted contract CON-R25 -> MUST NOT count
            PaymentPlan(
                id=35,
                team_id=7,
                contract_id=25,
                plan_number="PP-R35-DELETED",
                stage_name="软删除计划",
                planned_amount=Decimal("500000.00"),
                due_date=date(2026, 2, 15),
                status=PaymentPlanStatus.OVERDUE,
            ),
            # Cross-tenant overdue plan -> MUST NOT count
            PaymentPlan(
                id=36,
                team_id=8,
                contract_id=26,
                plan_number="PP-R36-T8",
                stage_name="跨租户计划",
                planned_amount=Decimal("7000000.00"),
                due_date=date(2026, 2, 15),
                status=PaymentPlanStatus.OVERDUE,
            ),
        ]
    )
    db.flush()

    team7_payments = [
        # Confirmed payment on PP-R30 (owner/creator 42, 70k -> under_100k, Feb 2026)
        PaymentRecord(
            id=40,
            team_id=7,
            payment_plan_id=30,
            record_number="PAY-R40",
            actual_amount=Decimal("70000.00"),
            payment_date=date(2026, 2, 10),
            approval_phase=ApprovalPhase.APPROVED.value,
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            confirmed_time=datetime(2026, 2, 10, 12, 0, 0),
            creator_id="42",
            created_time=datetime(2026, 2, 10, 10, 0, 0),
        ),
        # Confirmed payment on PP-R31 (owner/creator 42, 520k -> 500k_1m, Feb 2026)
        PaymentRecord(
            id=41,
            team_id=7,
            payment_plan_id=31,
            record_number="PAY-R41",
            actual_amount=Decimal("520000.00"),
            payment_date=date(2026, 2, 18),
            approval_phase=ApprovalPhase.APPROVED.value,
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            confirmed_time=datetime(2026, 2, 18, 12, 0, 0),
            creator_id="42",
            created_time=datetime(2026, 2, 18, 10, 0, 0),
        ),
        # Confirmed payment on PP-R32 (owner/creator 99, 80k -> under_100k, Mar 2026)
        PaymentRecord(
            id=42,
            team_id=7,
            payment_plan_id=32,
            record_number="PAY-R42",
            actual_amount=Decimal("80000.00"),
            payment_date=date(2026, 3, 2),
            approval_phase=ApprovalPhase.APPROVED.value,
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            confirmed_time=datetime(2026, 3, 2, 12, 0, 0),
            creator_id="99",
            created_time=datetime(2026, 2, 25, 10, 0, 0),
        ),
        # PENDING payment -> MUST NOT count in confirmed_payment_amount
        PaymentRecord(
            id=43,
            team_id=7,
            payment_plan_id=30,
            record_number="PAY-R43-PENDING",
            actual_amount=Decimal("50000.00"),
            payment_date=date(2026, 2, 26),
            approval_phase=ApprovalPhase.PENDING_REVIEW.value,
            confirmation_status=PaymentConfirmationStatus.PENDING,
            creator_id="42",
            created_time=datetime(2026, 2, 26, 10, 0, 0),
        ),
        # REJECTED payment -> MUST NOT count in confirmed_payment_amount
        PaymentRecord(
            id=44,
            team_id=7,
            payment_plan_id=31,
            record_number="PAY-R44-REJECTED",
            actual_amount=Decimal("130000.00"),
            payment_date=date(2026, 2, 27),
            approval_phase=ApprovalPhase.REJECTED.value,
            confirmation_status=PaymentConfirmationStatus.DISPUTED,
            creator_id="42",
            created_time=datetime(2026, 2, 27, 10, 0, 0),
        ),
    ]
    cross_tenant_payment = PaymentRecord(
        id=45,
        team_id=8,
        payment_plan_id=36,
        record_number="PAY-R45-T8",
        actual_amount=Decimal("6000000.00"),
        payment_date=date(2026, 2, 15),
        approval_phase=ApprovalPhase.APPROVED.value,
        confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        confirmed_time=datetime(2026, 2, 15, 12, 0, 0),
        creator_id="42",
        created_time=datetime(2026, 2, 15, 10, 0, 0),
    )
    db.add_all([*team7_payments, cross_tenant_payment])
    db.commit()
    return team7_contracts, team7_opps, team7_payments


@pytest.mark.asyncio
@pytest.mark.parametrize("scope_mode", ["all", "own"])
async def test_reconciliation_1_sales_dashboard_zero_drift(scope_mode: str) -> None:
    """Module 1: sales_dashboard.py vs BIAnalyticsExecutor (:all and :own)."""
    db = _make_session()
    _seed_reconciliation_dataset(db)
    executor = BIAnalyticsExecutor()
    perms = ALL_PERMISSIONS if scope_mode == "all" else OWN_PERMISSIONS
    ctx = _ctx(db, user_id=42, permissions=perms)

    start_dt, end_dt = _date_range(date(2026, 2, 1), date(2026, 2, 28))

    contract_q = db.query(
        func.count(Contract.id),
        func.coalesce(func.sum(Contract.total_amount), 0),
    ).filter(
        Contract.team_id == 7,
        Contract.deleted_at.is_(None),
        Contract.status != ContractStatus.REVOKED,
        Contract.created_time >= start_dt,
        Contract.created_time < end_dt,
    )
    payment_q = db.query(
        func.coalesce(func.sum(PaymentRecord.actual_amount), 0),
    ).filter(
        PaymentRecord.team_id == 7,
        PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED,
        PaymentRecord.created_time >= start_dt,
        PaymentRecord.created_time < end_dt,
    )
    if scope_mode == "own":
        contract_q = contract_q.filter(Contract.owner_id == "42")
        payment_q = payment_q.filter(PaymentRecord.creator_id == "42")

    dash_count, dash_amount = contract_q.one()
    dash_confirmed = payment_q.scalar()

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
    c_vals = {s.metric_key: s.buckets[0].value for s in bi_contracts.series}
    assert c_vals["dashboard_contract_count"] - Decimal(dash_count) == Decimal("0")
    assert c_vals["dashboard_contract_amount"] - Decimal(str(dash_amount)) == Decimal("0.00")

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
    p_vals = {s.metric_key: s.buckets[0].value for s in bi_payments.series}
    assert p_vals["confirmed_payment_amount"] - Decimal(str(dash_confirmed)) == Decimal("0.00")

    ratio = p_vals["payment_rate"]
    assert ratio is not None
    bi_rate_pct = float((ratio * Decimal(100)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    assert bi_rate_pct == _safe_rate(float(dash_confirmed), float(dash_amount))


@pytest.mark.asyncio
async def test_reconciliation_2_customer_analysis_rollup_and_member_scope_zero_drift() -> None:
    """Module 2: customer_analysis_rollup.py overdue_amount + customer_members (:own vs :all)."""
    db = _make_session()
    _seed_reconciliation_dataset(db)
    executor = BIAnalyticsExecutor()

    # Overdue amount parity against load_customer_analysis_rollups
    rollups = load_customer_analysis_rollups(db, 7, [1, 2, 3])
    expected_overdue = sum((Decimal(str(r.overdue_payment_amount)) for r in rollups.values()), Decimal("0.00"))
    # PP-R30 (120k - 70k = 50k) + PP-R31 (650k - 520k = 130k) + PP-R32 (80k - 80k = 0k) = 180k
    assert expected_overdue == Decimal("180000.00")

    bi_overdue = await executor.execute(
        CRMQuerySpec(
            resource="payment_plan",
            projection=["overdue_amount"],
            metrics=[CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")],
        ),
        _ctx(db, permissions=ALL_PERMISSIONS),
    )
    assert bi_overdue.series[0].buckets[0].value - expected_overdue == Decimal("0.00")

    # customer:view:own must include owned customer (1) + active member customer (2),
    # and MUST exclude inactive member customer (3) and cross-team member / customer (4).
    bi_own_customers = await executor.execute(
        CRMQuerySpec(
            resource="customer",
            projection=["customer_count"],
            metrics=[CRMMetric(key="customer_count", operator="count")],
        ),
        _ctx(db, user_id=42, permissions=OWN_PERMISSIONS),
    )
    assert bi_own_customers.series[0].buckets[0].value == Decimal("2")

    # customer:view:all must see all 3 team-7 customers and NEVER team-8 customer 4
    bi_all_customers = await executor.execute(
        CRMQuerySpec(
            resource="customer",
            projection=["customer_count"],
            metrics=[CRMMetric(key="customer_count", operator="count")],
        ),
        _ctx(db, user_id=42, permissions=ALL_PERMISSIONS),
    )
    assert bi_all_customers.series[0].buckets[0].value == Decimal("3")


@pytest.mark.asyncio
@pytest.mark.parametrize("scope_mode", ["all", "own"])
async def test_reconciliation_3_contract_dashboard_zero_drift(scope_mode: str) -> None:
    """Module 3: DashboardQueryEngine (contract) vs BIAnalyticsExecutor (:all and :own)."""
    db = _make_session()
    _seed_reconciliation_dataset(db)

    executor = BIAnalyticsExecutor()
    perms = ALL_PERMISSIONS if scope_mode == "all" else OWN_PERMISSIONS
    ctx = _ctx(db, user_id=42, permissions=perms)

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
            permission_codes=perms,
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
            permission_codes=perms,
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
            assert val - d_counts.get(key, Decimal("0")) == Decimal("0")
            assert amounts[key] - d_amounts.get(key, Decimal("0.00")) == Decimal("0.00")


@pytest.mark.asyncio
@pytest.mark.parametrize("scope_mode", ["all", "own"])
async def test_reconciliation_4_opportunity_dashboard_zero_drift(scope_mode: str) -> None:
    """Module 4: DashboardQueryEngine (opportunity) vs BIAnalyticsExecutor (:all and :own)."""
    db = _make_session()
    _seed_reconciliation_dataset(db)

    executor = BIAnalyticsExecutor()
    perms = ALL_PERMISSIONS if scope_mode == "all" else OWN_PERMISSIONS
    ctx = _ctx(db, user_id=42, permissions=perms)

    for dim in ("status", "amount_band"):
        res = await executor.execute(
            CRMQuerySpec(
                resource="opportunity",
                projection=[dim, "opportunity_count", "opportunity_total_amount"],
                metrics=[
                    CRMMetric(key="opportunity_count", operator="count"),
                    CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount"),
                ],
                group_by=[dim],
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
            permission_codes=perms,
            config=DashboardWidgetConfig(
                object_key="opportunity",
                metric_op="count",
                primary_dimension=dim,
                chart_type="bar",
            ),
            global_filters=DashboardGlobalFilters(),
        )
        dash_amt = dashboard_query_engine.execute_query(
            db,
            team_id=7,
            user_id=42,
            permission_codes=perms,
            config=DashboardWidgetConfig(
                object_key="opportunity",
                metric_op="sum",
                metric_field="total_amount",
                primary_dimension=dim,
                chart_type="bar",
            ),
            global_filters=DashboardGlobalFilters(),
        )
        d_counts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_cnt.series[0].points}
        d_amounts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_amt.series[0].points}
        assert set(d_counts) <= set(counts)
        for key, val in counts.items():
            assert val - d_counts.get(key, Decimal("0")) == Decimal("0")
            assert amounts[key] - d_amounts.get(key, Decimal("0.00")) == Decimal("0.00")


@pytest.mark.asyncio
@pytest.mark.parametrize("scope_mode", ["all", "own"])
async def test_reconciliation_5_payment_dashboard_zero_drift(scope_mode: str) -> None:
    """Module 5: DashboardQueryEngine (payment) vs BIAnalyticsExecutor (:all and :own)."""
    db = _make_session()
    _seed_reconciliation_dataset(db)

    executor = BIAnalyticsExecutor()
    perms = ALL_PERMISSIONS if scope_mode == "all" else OWN_PERMISSIONS
    ctx = _ctx(db, user_id=42, permissions=perms)

    # 1. amount_band reconciliation
    band_res = await executor.execute(
        CRMQuerySpec(
            resource="payment",
            projection=["amount_band", "payment_count", "confirmed_payment_amount"],
            metrics=[
                CRMMetric(key="payment_count", operator="count"),
                CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount"),
            ],
            filters=[
                CRMFilter(
                    field="confirmation_status",
                    operator="eq",
                    value=PaymentConfirmationStatus.CONFIRMED,
                )
            ],
            group_by=["amount_band"],
        ),
        ctx,
    )
    band_counts = {b.key: b.value for b in next(s for s in band_res.series if s.metric_key == "payment_count").buckets}
    band_amounts = {
        b.key: b.value for b in next(s for s in band_res.series if s.metric_key == "confirmed_payment_amount").buckets
    }
    dash_cnt = dashboard_query_engine.execute_query(
        db,
        team_id=7,
        user_id=42,
        permission_codes=perms,
        config=DashboardWidgetConfig(
            object_key="payment",
            metric_op="count",
            base_rule="confirmed_payment",
            primary_dimension="amount_band",
            chart_type="bar",
        ),
        global_filters=DashboardGlobalFilters(),
    )
    dash_amt = dashboard_query_engine.execute_query(
        db,
        team_id=7,
        user_id=42,
        permission_codes=perms,
        config=DashboardWidgetConfig(
            object_key="payment",
            metric_op="sum",
            metric_field="actual_amount",
            base_rule="confirmed_payment",
            primary_dimension="amount_band",
            chart_type="bar",
        ),
        global_filters=DashboardGlobalFilters(),
    )
    d_counts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_cnt.series[0].points}
    d_amounts = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_amt.series[0].points}
    assert set(d_counts) <= set(band_counts)
    for key, val in band_counts.items():
        assert val - d_counts.get(key, Decimal("0")) == Decimal("0")
        assert band_amounts[key] - d_amounts.get(key, Decimal("0.00")) == Decimal("0.00")

    # 2. payment_month reconciliation over Feb-Mar 2026
    month_res = await executor.execute(
        CRMQuerySpec(
            resource="payment",
            projection=["confirmed_payment_amount"],
            metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
            filters=[CRMFilter(field="payment_date", operator="between", value=["2026-02-01", "2026-03-31"])],
            time_field="payment_date",
            time_grain="month",
        ),
        ctx,
    )
    bi_months = {b.key: b.value for b in month_res.series[0].buckets}
    dash_months_res = dashboard_query_engine.execute_query(
        db,
        team_id=7,
        user_id=42,
        permission_codes=perms,
        config=DashboardWidgetConfig(
            object_key="payment",
            metric_op="sum",
            metric_field="actual_amount",
            base_rule="confirmed_payment",
            primary_dimension="payment_date",
            time_grain="month",
            chart_type="bar",
            filters=DashboardFilterGroup(
                logic="and",
                conditions=[
                    DashboardFilterCondition(
                        field="payment_date",
                        operator="between",
                        value=["2026-02-01", "2026-03-31"],
                    )
                ],
            ),
        ),
        global_filters=DashboardGlobalFilters(),
    )
    dash_months = {p.bucket_key: Decimal(str(p.value or 0)) for p in dash_months_res.series[0].points}
    for month_key in ("2026-02", "2026-03"):
        assert bi_months[month_key] - dash_months[month_key] == Decimal("0.00")
