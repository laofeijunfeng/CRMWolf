"""客户多维分析: 聚合口径、团队隔离、预设视图筛选一致、默认列表无聚合子查询、NULLS LAST 排序."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable
from sqlalchemy.types import BigInteger

from app.constants.approval_phase import ApprovalPhase
from app.core.list_query.catalogs.customers import CUSTOMERS_LIST_QUERY_CATALOG
from app.core.list_query.engine import apply_list_query
from app.core.list_query.types import FilterCondition, ListQueryContext, SortCondition
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer
from app.models.customer_activity import CustomerActivity
from app.models.deployment import DeploymentInfo
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.sales_commitment import FollowUpTask, FollowUpTaskStatus
from app.services.customer_analysis_rollup import load_customer_analysis_rollups
from app.services.customer_analysis_rules import NO, YES, PaymentHealth


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(_element, _compiler, **_kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        Customer.__table__,
        Contact.__table__,
        CustomerActivity.__table__,
        FollowUpTask.__table__,
        DeploymentInfo.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
    ]
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(table))
    session_cls = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_cls()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_dataset(db, now: datetime):
    today = now.date()
    c1 = Customer(
        id=1,
        team_id=1,
        public_id="cus_sleep",
        account_name="沉睡大客户",
        city="上海",
        owner_id=10,
        creator_id=10,
        license_expiry_date=today - timedelta(days=3),
        license_is_permanent=False,
    )
    c2 = Customer(
        id=2,
        team_id=1,
        public_id="cus_stall",
        account_name="停滞商机客户",
        city="上海",
        owner_id=10,
        creator_id=10,
        license_expiry_date=today + timedelta(days=20),
        license_is_permanent=False,
    )
    c3 = Customer(
        id=3,
        team_id=1,
        public_id="cus_never",
        account_name="从未触达永久客户",
        city="上海",
        owner_id=10,
        creator_id=10,
        license_expiry_date=today + timedelta(days=5),
        license_is_permanent=True,
    )
    c_other_team = Customer(
        id=4,
        team_id=2,
        public_id="cus_t2",
        account_name="他团队客户",
        city="上海",
        owner_id=20,
        creator_id=20,
    )
    db.add_all([c1, c2, c3, c_other_team])
    db.flush()

    db.add_all([
        CustomerActivity(
            id=1,
            team_id=1,
            customer_id=1,
            activity_kind="visit",
            occurred_at=now - timedelta(days=40),
            next_follow_time=now - timedelta(days=2),
            summary="旧拜访",
            source_content="旧拜访记录",
            creator_id=10,
            owner_id=10,
        ),
        CustomerActivity(
            id=2,
            team_id=1,
            customer_id=2,
            activity_kind="call",
            occurred_at=now - timedelta(days=15),
            next_follow_time=now + timedelta(days=5),
            summary="电话跟进",
            source_content="电话跟进记录",
            creator_id=10,
            owner_id=10,
        ),
        CustomerActivity(
            id=3,
            team_id=1,
            customer_id=2,
            activity_kind="meeting",
            occurred_at=now - timedelta(days=20),
            summary="会议",
            source_content="会议记录",
            creator_id=10,
            owner_id=10,
        ),
        # Cross-team activity targeting customer 1 must be ignored for team 1
        CustomerActivity(
            id=4,
            team_id=2,
            customer_id=1,
            activity_kind="call",
            occurred_at=now - timedelta(days=1),
            summary="他团队串数",
            source_content="他团队串数记录",
            creator_id=20,
            owner_id=20,
        ),
    ])

    db.add_all([
        FollowUpTask(
            id=1,
            team_id=1,
            customer_id=1,
            title="逾期回访",
            status=FollowUpTaskStatus.OPEN,
            due_at=now - timedelta(days=1),
            owner_id=10,
            creator_id=10,
            source_type="manual",
            source_key="k1",
            task_hash="h1",
        ),
        FollowUpTask(
            id=2,
            team_id=1,
            customer_id=2,
            title="已完成任务不计逾期",
            status=FollowUpTaskStatus.COMPLETED,
            due_at=now - timedelta(days=10),
            owner_id=10,
            creator_id=10,
            source_type="manual",
            source_key="k2",
            task_hash="h2",
        ),
    ])

    db.add_all([
        DeploymentInfo(id=1, team_id=1, customer_id=1, deployment_name="prod", server_address="https://prod.example.com"),
        DeploymentInfo(id=2, team_id=1, customer_id=1, deployment_name="staging", server_address="https://staging.example.com"),
    ])

    db.add_all([
        Opportunity(
            id=1,
            team_id=1,
            customer_id=2,
            opportunity_name="在途低概率",
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("50000"),
            win_probability=30,
            current_stage_name="需求调研",
            opportunity_number="OPP-001",
            user_count=10,
            unit_price=Decimal("5000"),
            license_type="standard",
            purchase_type="new",
            expected_closing_date=today + timedelta(days=30),
            owner_id=10,
            creator_id=10,
        ),
        Opportunity(
            id=2,
            team_id=1,
            customer_id=2,
            opportunity_name="在途高概率",
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("150000"),
            win_probability=40,
            current_win_probability=80,
            current_stage_name="商务谈判",
            opportunity_number="OPP-002",
            user_count=30,
            unit_price=Decimal("5000"),
            license_type="enterprise",
            purchase_type="new",
            expected_closing_date=today + timedelta(days=30),
            owner_id=10,
            creator_id=10,
        ),
        Opportunity(
            id=3,
            team_id=1,
            customer_id=1,
            opportunity_name="已赢单",
            status=OpportunityStatus.WON.value,
            total_amount=Decimal("200000"),
            opportunity_number="OPP-003",
            user_count=40,
            unit_price=Decimal("5000"),
            license_type="enterprise",
            purchase_type="new",
            expected_closing_date=today - timedelta(days=60),
            owner_id=10,
            creator_id=10,
        ),
        Opportunity(
            id=4,
            team_id=1,
            customer_id=3,
            opportunity_name="已输单",
            status=OpportunityStatus.LOST.value,
            total_amount=Decimal("80000"),
            opportunity_number="OPP-004",
            user_count=16,
            unit_price=Decimal("5000"),
            license_type="standard",
            purchase_type="new",
            expected_closing_date=today - timedelta(days=30),
            owner_id=10,
            creator_id=10,
        ),
    ])

    db.add_all([
        Contract(
            id=1,
            team_id=1,
            customer_id=1,
            contract_number="HT-001",
            contract_name="有效大合同",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("200000"),
            total_paid_amount=Decimal("40000"),
            signing_date=today - timedelta(days=60),
            opportunity_id=3,
            user_count=40,
            license_type="enterprise",
            standard_unit_price=Decimal("5000"),
            owner_id=10,
            creator_id=10,
        ),
        Contract(
            id=2,
            team_id=1,
            customer_id=1,
            contract_number="HT-002",
            contract_name="草稿合同",
            status=ContractStatus.DRAFT,
            total_amount=Decimal("999999"),
            opportunity_id=3,
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("5000"),
            owner_id=10,
            creator_id=10,
        ),
        Contract(
            id=3,
            team_id=1,
            customer_id=1,
            contract_number="HT-003",
            contract_name="撤销合同",
            status=ContractStatus.REVOKED,
            total_amount=Decimal("888888"),
            revoked_at=now,
            opportunity_id=3,
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("5000"),
            owner_id=10,
            creator_id=10,
        ),
        Contract(
            id=4,
            team_id=1,
            customer_id=2,
            contract_number="HT-004",
            contract_name="结清合同",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("50000"),
            total_paid_amount=Decimal("50000"),
            signing_date=today - timedelta(days=10),
            opportunity_id=1,
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("5000"),
            owner_id=10,
            creator_id=10,
        ),
    ])
    db.flush()

    db.add_all([
        PaymentPlan(
            id=1,
            team_id=1,
            contract_id=1,
            plan_number="PP-001",
            stage_name="首付款",
            planned_amount=Decimal("100000"),
            due_date=today - timedelta(days=10),
            status=PaymentPlanStatus.OVERDUE,
        ),
        PaymentPlan(
            id=2,
            team_id=1,
            contract_id=1,
            plan_number="PP-002",
            stage_name="尾款",
            planned_amount=Decimal("100000"),
            due_date=today + timedelta(days=30),
            status=PaymentPlanStatus.PENDING,
        ),
        PaymentPlan(
            id=3,
            team_id=1,
            contract_id=4,
            plan_number="PP-003",
            stage_name="全款",
            planned_amount=Decimal("50000"),
            due_date=today - timedelta(days=5),
            status=PaymentPlanStatus.COMPLETED,
        ),
    ])
    db.flush()

    db.add_all([
        PaymentRecord(
            id=1,
            team_id=1,
            payment_plan_id=1,
            actual_amount=Decimal("40000"),
            payment_date=today - timedelta(days=12),
            approval_phase=ApprovalPhase.APPROVED.value,
            record_number="PR-001",
            creator_id=10,
        ),
        # Pending payment record MUST NOT count toward paid amount
        PaymentRecord(
            id=2,
            team_id=1,
            payment_plan_id=1,
            actual_amount=Decimal("60000"),
            payment_date=today - timedelta(days=1),
            approval_phase=ApprovalPhase.PENDING_REVIEW.value,
            record_number="PR-002",
            creator_id=10,
        ),
        PaymentRecord(
            id=3,
            team_id=1,
            payment_plan_id=3,
            actual_amount=Decimal("50000"),
            payment_date=today - timedelta(days=5),
            approval_phase=ApprovalPhase.APPROVED.value,
            record_number="PR-003",
            creator_id=10,
        ),
    ])

    db.add_all([
        Contact(id=1, team_id=1, customer_id=1, name="张总", mobile="13800000001", is_decision_maker=True),
        Contact(id=2, team_id=1, customer_id=1, name="李工", mobile="13800000002", is_decision_maker=False),
        Contact(id=3, team_id=1, customer_id=2, name="王工", mobile="13800000003", is_decision_maker=False),
    ])
    db.commit()


def test_rollup_aggregates_all_dimensions_and_isolates_team(db_session):
    now = datetime(2026, 10, 16, 12, 0, 0)
    _seed_dataset(db_session, now)

    rollups = load_customer_analysis_rollups(db_session, team_id=1, customer_ids=[1, 2, 3], now=now)

    r1 = rollups[1]
    assert r1.days_since_last_touchpoint == 40
    assert r1.last_touchpoint_kind == "visit"
    assert r1.touchpoint_count_30d == 0
    assert r1.has_overdue_followup == YES
    assert r1.days_until_license_expiry == -3
    assert r1.deployment_count == 2
    assert r1.open_opportunity_count == 0
    assert r1.won_opportunity_count == 1
    assert r1.contract_count == 1
    assert r1.total_contract_amount == Decimal("200000")
    assert r1.total_paid_amount == Decimal("40000")
    assert r1.pending_payment_amount == Decimal("160000")
    assert r1.overdue_payment_amount == Decimal("60000")
    assert r1.payment_health_status == PaymentHealth.OVERDUE
    assert r1.contact_count == 2
    assert r1.has_decision_maker == YES

    r2 = rollups[2]
    assert r2.days_since_last_touchpoint == 15
    assert r2.last_touchpoint_kind == "call"
    assert r2.touchpoint_count_30d == 2
    assert r2.has_overdue_followup == NO
    assert r2.days_until_license_expiry == 20
    assert r2.open_opportunity_count == 2
    assert r2.open_opportunity_amount == Decimal("200000")
    assert r2.highest_opportunity_stage == "商务谈判"
    assert r2.contract_count == 1
    assert r2.total_paid_amount == Decimal("50000")
    assert r2.pending_payment_amount == Decimal("0")
    assert r2.overdue_payment_amount == Decimal("0")
    assert r2.payment_health_status == PaymentHealth.COMPLETED
    assert r2.contact_count == 1
    assert r2.has_decision_maker == NO

    r3 = rollups[3]
    assert r3.last_touchpoint_at is None
    assert r3.days_since_last_touchpoint is None
    assert r3.days_until_license_expiry is None
    assert r3.lost_opportunity_count == 1
    assert r3.payment_health_status == PaymentHealth.NONE
    assert r3.contact_count == 0
    assert r3.has_decision_maker == NO


def test_preset_filters_match_rollup_and_nulls_last_sorts(db_session):
    now = datetime(2026, 10, 16, 12, 0, 0)
    _seed_dataset(db_session, now)
    ctx = ListQueryContext(db=db_session, team_id=1, today=now.date(), now=now)
    base = db_session.query(Customer).filter(Customer.team_id == 1)

    q1 = apply_list_query(
        base,
        CUSTOMERS_LIST_QUERY_CATALOG,
        filters=[
            FilterCondition(field="total_contract_amount", op="gte", value=100000),
            FilterCondition(field="days_since_last_touchpoint", op="gte", value=30),
        ],
        sorts=[],
        context=ctx,
    )
    assert [c.id for c in q1.all()] == [1]

    q2 = apply_list_query(
        base,
        CUSTOMERS_LIST_QUERY_CATALOG,
        filters=[
            FilterCondition(field="open_opportunity_count", op="gte", value=1),
            FilterCondition(field="days_since_last_touchpoint", op="gte", value=14),
        ],
        sorts=[],
        context=ctx,
    )
    assert [c.id for c in q2.all()] == [2]

    q3 = apply_list_query(
        base,
        CUSTOMERS_LIST_QUERY_CATALOG,
        filters=[FilterCondition(field="overdue_payment_amount", op="gt", value=0)],
        sorts=[],
        context=ctx,
    )
    assert [c.id for c in q3.all()] == [1]

    q_desc = apply_list_query(
        base,
        CUSTOMERS_LIST_QUERY_CATALOG,
        filters=[],
        sorts=[SortCondition(field="days_since_last_touchpoint", direction="desc")],
        context=ctx,
    )
    assert [c.id for c in q_desc.all()] == [1, 2, 3]

    q_asc = apply_list_query(
        base,
        CUSTOMERS_LIST_QUERY_CATALOG,
        filters=[],
        sorts=[SortCondition(field="days_since_last_touchpoint", direction="asc")],
        context=ctx,
    )
    assert [c.id for c in q_asc.all()] == [2, 1, 3]


def test_default_list_sql_contains_no_analysis_subqueries(db_session):
    now = datetime(2026, 10, 16, 12, 0, 0)
    ctx = ListQueryContext(db=db_session, team_id=1, today=now.date(), now=now)
    base = db_session.query(Customer).filter(Customer.team_id == 1)
    stmt = apply_list_query(base, CUSTOMERS_LIST_QUERY_CATALOG, filters=[], sorts=[], context=ctx)
    sql = str(stmt.statement.compile(dialect=mysql.dialect()))
    for table_name in (
        "crm_customer_activities",
        "crm_follow_up_tasks",
        "crm_opportunities",
        "crm_contracts",
        "crm_payment_plans",
        "crm_payment_records",
        "crm_contacts",
    ):
        assert table_name not in sql
