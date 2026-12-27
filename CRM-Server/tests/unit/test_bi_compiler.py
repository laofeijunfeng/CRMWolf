"""Unit tests for the deterministic BI SQLAlchemy aggregate compiler."""
# ruff: noqa: RUF001 -- Chinese user-facing labels use native punctuation.

from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.team import UserTeam
from app.models.user import User
from app.services.agent.bi.compiler import (
    AggregateCompiler,
    AggregateWindow,
    _composite_key,
    bucket_key,
    coarsen_grain,
    shift_window,
)
from app.services.agent.bi.scope_guard import resolve_scope
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import (
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    CRMSort,
)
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
    for table in (
        Customer.__table__,
        CustomerMember.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        User.__table__,
        UserTeam.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] | None = None) -> AgentToolContext:
    all_perms = frozenset(
        {
            "customer:view:all",
            "opportunity:view:all",
            "contract:view:all",
            "payment:view:all",
        }
    )
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions if permissions is not None else all_perms,
        deadline_at=time.monotonic() + 5,
    )


def _run_spec(db: Session, spec: CRMQuerySpec, *, permissions: frozenset[str] | None = None):
    ctx = _ctx(db, permissions)
    compiler = AggregateCompiler(DEFAULT_SEMANTIC_REGISTRY)
    base = DEFAULT_SEMANTIC_REGISTRY.get(spec.resource)
    involved = compiler.involved_themes(spec)
    scope = resolve_scope(ctx, base, involved, spec.scope)
    return compiler.run(spec, scope, lambda stmt: db.execute(stmt).all())


def _seed_fanout_data(db: Session) -> None:
    db.add(
        Customer(
            id=1,
            team_id=7,
            public_id="cus_acme",
            account_name="Acme Corp",
            city="Shanghai",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.flush()
    db.add(
        Contract(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_id=1,
            contract_number="CON-10",
            contract_name="Acme Annual",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("300000"),
            total_paid_amount=Decimal("100000"),
            signing_date=date(2026, 1, 15),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 1, 15, 10, 0, 0),
        )
    )
    db.flush()
    # 3 payment plans under 1 contract: 2 overdue, 1 pending
    db.add_all(
        [
            PaymentPlan(
                id=100,
                team_id=7,
                contract_id=10,
                plan_number="PP-100",
                stage_name="一期",
                planned_amount=Decimal("100000"),
                due_date=date(2026, 2, 1),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=101,
                team_id=7,
                contract_id=10,
                plan_number="PP-101",
                stage_name="二期",
                planned_amount=Decimal("100000"),
                due_date=date(2026, 3, 1),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=102,
                team_id=7,
                contract_id=10,
                plan_number="PP-102",
                stage_name="三期",
                planned_amount=Decimal("100000"),
                due_date=date(2026, 4, 1),
                status=PaymentPlanStatus.PENDING,
            ),
        ]
    )
    db.flush()
    # 2 payment records under plan 100 (1 approved, 1 pending approval) + 1 approved under plan 101
    db.add_all(
        [
            PaymentRecord(
                id=200,
                team_id=7,
                payment_plan_id=100,
                actual_amount=Decimal("40000"),
                payment_date=date(2026, 2, 10),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-200",
                creator_id="42",
                created_time=datetime(2026, 2, 10, 9, 0, 0),
            ),
            PaymentRecord(
                id=201,
                team_id=7,
                payment_plan_id=100,
                actual_amount=Decimal("25000"),
                payment_date=date(2026, 2, 12),
                approval_phase=ApprovalPhase.DRAFT.value,
                confirmation_status=PaymentConfirmationStatus.PENDING,
                record_number="PR-201",
                creator_id="42",
                created_time=datetime(2026, 2, 12, 9, 0, 0),
            ),
            PaymentRecord(
                id=202,
                team_id=7,
                payment_plan_id=101,
                actual_amount=Decimal("30000"),
                payment_date=date(2026, 3, 5),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-202",
                creator_id="42",
                created_time=datetime(2026, 3, 5, 9, 0, 0),
            ),
        ]
    )
    db.commit()


def test_no_fanout_on_contract_and_approved_unpaid_overdue_amount() -> None:
    db = _make_session()
    _seed_fanout_data(db)

    contract_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count", "contract_total_amount"],
        metrics=[
            CRMMetric(key="contract_count", operator="count"),
            CRMMetric(key="contract_total_amount", operator="sum", field="total_amount"),
        ],
    )
    contract_res = _run_spec(db, contract_spec)
    by_metric = {s.metric_key: s.buckets[0].value for s in contract_res.series}
    assert by_metric["contract_count"] == Decimal("1")
    assert by_metric["contract_total_amount"] == Decimal("300000")

    overdue_spec = CRMQuerySpec(
        resource="payment_plan",
        projection=["overdue_amount"],
        metrics=[CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")],
    )
    overdue_res = _run_spec(db, overdue_spec)
    # Plan 100: 100000 - 40000 (approved only) = 60000; Plan 101: 100000 - 30000 = 70000; total = 130000
    assert overdue_res.series[0].buckets[0].value == Decimal("130000")


def test_unpaid_plan_rule_joins_contract_from_the_registry_without_fanout() -> None:
    db = _make_session()
    _seed_fanout_data(db)
    # Unrelated contracts: without the join the rule's Contract columns would cross-join every row.
    db.add_all(
        Contract(
            id=10 + offset,
            team_id=team,
            customer_id=1,
            opportunity_id=1,
            contract_number=f"CON-{10 + offset}",
            contract_name="Unrelated",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("1"),
            total_paid_amount=Decimal("0"),
            user_count=1,
            license_type="enterprise",
            standard_unit_price=Decimal("1"),
            owner_id="42",
            creator_id="42",
        )
        for offset, team in ((1, 7), (2, 7), (3, 8))
    )
    db.commit()

    res = _run_spec(
        db,
        CRMQuerySpec(
            resource="payment_plan",
            projection=["outstanding_amount"],
            metrics=[CRMMetric(key="outstanding_amount", operator="sum", field="planned_amount")],
        ),
    )
    # Every incomplete plan under a valid contract, approved payments deducted; the completed plan is excluded.
    assert res.series[0].buckets[0].value == Decimal("230000")


def test_time_axis_boundaries_and_zero_fill() -> None:
    db = _make_session()
    _seed_fanout_data(db)

    assert bucket_key(date(2026, 1, 1), "week") == ("2026-W01", "2026-W01")
    assert bucket_key(date(2026, 3, 31), "quarter") == ("2026-Q1", "2026-Q1")
    assert bucket_key(date(2026, 4, 1), "month") == ("2026-04", "2026-04")

    spec = CRMQuerySpec(
        resource="payment",
        projection=["payment_count", "payment_avg_amount"],
        metrics=[
            CRMMetric(key="payment_count", operator="count"),
            CRMMetric(key="payment_avg_amount", operator="avg", field="actual_amount"),
        ],
        filters=[
            CRMFilter(field="payment_date", operator="between", value=["2026-01-01", "2026-03-31"]),
        ],
        time_field="payment_date",
        time_grain="month",
    )
    res = _run_spec(db, spec)
    count_series = next(s for s in res.series if s.metric_key == "payment_count")
    avg_series = next(s for s in res.series if s.metric_key == "payment_avg_amount")

    assert [b.key for b in count_series.buckets] == ["2026-01", "2026-02", "2026-03"]
    assert [b.value for b in count_series.buckets] == [Decimal("0"), Decimal("2"), Decimal("1")]
    # Empty bucket for avg must be None, not 0
    assert avg_series.buckets[0].value is None
    assert avg_series.buckets[0].display is None
    assert avg_series.buckets[1].value == Decimal("32500")
    assert avg_series.buckets[2].value == Decimal("30000")


def test_coarsen_grain_and_limit_exceeded() -> None:
    assert coarsen_grain("day", datetime(2026, 1, 1), datetime(2026, 6, 1)) == "week"
    assert coarsen_grain("day", datetime(2024, 1, 1), datetime(2026, 6, 1)) == "month"
    with pytest.raises(CRMQueryExecutionError) as exc_info:
        coarsen_grain("month", datetime(2015, 1, 1), datetime(2026, 6, 1))
    assert exc_info.value.error.code == "QUERY_LIMIT_EXCEEDED"


def test_shift_window_calendar_and_previous_period() -> None:
    win = AggregateWindow(field="created_time", start=datetime(2026, 3, 1), end_exclusive=datetime(2026, 4, 1))
    mom = shift_window(win, "mom")
    assert mom.start == datetime(2026, 2, 1)
    assert mom.end_exclusive == datetime(2026, 3, 1)

    yoy = shift_window(win, "yoy")
    assert yoy.start == datetime(2025, 3, 1)
    assert yoy.end_exclusive == datetime(2025, 4, 1)

    prev = shift_window(
        AggregateWindow(field="created_time", start=datetime(2026, 3, 10), end_exclusive=datetime(2026, 3, 20)),
        "previous_period",
    )
    assert prev.start == datetime(2026, 2, 28)
    assert prev.end_exclusive == datetime(2026, 3, 10)


def test_derived_payment_rate_and_zero_denominator_returns_none() -> None:
    db = _make_session()
    _seed_fanout_data(db)

    spec_nonzero = CRMQuerySpec(
        resource="payment",
        projection=["payment_rate"],
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        filters=[
            CRMFilter(field="created_time", operator="between", value=["2026-01-01", "2026-03-31"]),
        ],
    )
    res = _run_spec(db, spec_nonzero)
    # Confirmed payments = 40000 + 30000 = 70000; dashboard contract amount = 300000
    assert res.series[0].value_format == "ratio"
    assert res.series[0].buckets[0].value == Decimal("70000") / Decimal("300000")

    spec_zero = CRMQuerySpec(
        resource="payment",
        projection=["payment_rate"],
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        filters=[
            CRMFilter(field="created_time", operator="between", value=["2026-02-01", "2026-03-31"]),
        ],
    )
    res_zero = _run_spec(db, spec_zero)
    assert res_zero.series[0].buckets[0].value is None
    assert res_zero.series[0].buckets[0].display is None


def test_top_n_entity_ref_and_truncation_warning() -> None:
    db = _make_session()
    for idx in range(1, 4):
        db.add(
            Customer(
                id=idx,
                team_id=7,
                public_id=f"cus_{idx}",
                account_name=f"Customer {idx}",
                city="Shanghai",
                industry=f"Ind-{idx}",
                owner_id="42",
                creator_id="42",
            )
        )
    db.flush()
    for idx in range(1, 4):
        db.add(
            Opportunity(
                id=100 + idx,
                team_id=7,
                customer_id=idx,
                public_id=f"opp_{idx}",
                opportunity_name=f"Deal {idx}",
                status=OpportunityStatus.WON.value,
                total_amount=Decimal(idx * 10000),
                actual_amount=Decimal(idx * 10000),
                opportunity_number=f"OPP-{idx}",
                user_count=10,
                unit_price=Decimal("1000"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 3, 1),
                actual_closing_date=date(2026, 3, 1),
                owner_id="42",
                creator_id="42",
            )
        )
    db.commit()

    spec = CRMQuerySpec(
        resource="opportunity",
        projection=["customer", "won_amount"],
        metrics=[CRMMetric(key="won_amount", operator="sum", field="actual_amount")],
        group_by=["customer"],
        sorts=[CRMSort(field="won_amount", direction="desc")],
        top_n=2,
    )
    res = _run_spec(db, spec)
    buckets = res.series[0].buckets
    assert len(buckets) == 2
    assert buckets[0].value == Decimal("30000")
    assert buckets[0].entity_ref is not None
    assert buckets[0].entity_ref.resource == "customer"
    assert buckets[0].entity_ref.public_id == "cus_3"
    assert buckets[0].entity_ref.display_name == "Customer 3"
    assert any(w.code == "RESULT_TRUNCATED" for w in res.warnings)


def test_top_n_with_time_axis_caps_series_groups_with_truncation_warning() -> None:
    db = _make_session()
    for idx in range(1, 5):
        db.add(
            Customer(
                id=idx,
                team_id=7,
                public_id=f"cus_{idx}",
                account_name=f"Cust {idx}",
                city="Shanghai",
                industry=f"Industry-{idx}",
                owner_id="42",
                creator_id="42",
            )
        )
    db.flush()
    for idx in range(1, 5):
        db.add(
            Opportunity(
                id=200 + idx,
                team_id=7,
                customer_id=idx,
                opportunity_name=f"Opp {idx}",
                status=OpportunityStatus.WON.value,
                total_amount=Decimal(idx * 5000),
                actual_amount=Decimal(idx * 5000),
                opportunity_number=f"OPP-T-{idx}",
                user_count=5,
                unit_price=Decimal("1000"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 2, 10),
                actual_closing_date=date(2026, 2, 10),
                owner_id="42",
                creator_id="42",
            )
        )
    db.commit()

    spec = CRMQuerySpec(
        resource="opportunity",
        projection=["customer.industry", "won_amount"],
        metrics=[CRMMetric(key="won_amount", operator="sum", field="actual_amount")],
        group_by=["customer.industry"],
        filters=[
            CRMFilter(field="actual_closing_date", operator="between", value=["2026-01-01", "2026-03-31"]),
        ],
        time_field="actual_closing_date",
        time_grain="month",
        sorts=[CRMSort(field="won_amount", direction="desc")],
        top_n=2,
    )
    res = _run_spec(db, spec)
    assert len(res.series) == 2
    assert "Industry-4" in res.series[0].label
    assert "Industry-3" in res.series[1].label
    assert any(w.code == "RESULT_TRUNCATED" for w in res.warnings)


def _seed_person_contracts(db: Session) -> None:
    db.add_all([
        User(id=42, email="wangming@example.com", name="王明"),
        User(id=99, email="liuxue@example.com", name="李雪"),
        User(id=7, email="chen@example.com", name="陈涛"),
        UserTeam(user_id=42, team_id=7),
        UserTeam(user_id=7, team_id=7),
        # Same id belongs to another team only; it must not resolve inside team 7.
        UserTeam(user_id=99, team_id=8),
    ])
    db.add(Customer(
        id=1, team_id=7, public_id="cus_1", account_name="Acme", city="上海", industry="软件",
        owner_id="42", creator_id="42",
    ))
    db.add(Customer(
        id=2, team_id=7, public_id="cus_2", account_name="Beta", city="北京", industry="制造",
        owner_id=None, creator_id="2",
    ))
    db.flush()
    rows = [
        (11, "2", Decimal("100"), date(2026, 1, 10)),
        (12, "7", Decimal("200"), date(2026, 1, 20)),
        (13, "99", Decimal("300"), date(2026, 2, 5)),
        (14, "42", Decimal("400"), date(2026, 2, 15)),
    ]
    for idx, owner, amount, signed in rows:
        db.add(Contract(
            id=idx, team_id=7, customer_id=1, opportunity_id=idx, contract_number=f"HT-{idx}",
            contract_name=f"合同 {idx}", total_amount=amount, total_paid_amount=Decimal("0"),
            status=ContractStatus.EFFECTIVE, signing_date=signed, user_count=1, license_type="standard",
            standard_unit_price=amount, owner_id=owner, creator_id=owner,
            created_time=datetime.combine(signed, datetime.min.time()),
        ))
    db.commit()


def test_person_dimension_labels_show_team_member_names_and_keep_keys() -> None:
    db = _make_session()
    _seed_person_contracts(db)

    spec = CRMQuerySpec(
        resource="contract",
        projection=["signing_date", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-02-28"])],
        group_by=["owner_id"], top_n=10, time_field="signing_date", time_grain="month",
    )
    res = _run_spec(db, spec)
    # Series keys keep the stored ids; labels show names or the placeholder.
    by_label = {series.label: [(b.key, b.value) for b in series.buckets] for series in res.series}
    # Two unresolved members stay distinguishable from each other.
    assert set(by_label) == {
        "王明 · 合同金额", "陈涛 · 合同金额", "未知成员 · 合同金额", "未知成员（2） · 合同金额",
    }
    assert by_label["王明 · 合同金额"] == [("2026-01", Decimal(0)), ("2026-02", Decimal("400.00"))]
    assert by_label["陈涛 · 合同金额"] == [("2026-01", Decimal("200.00")), ("2026-02", Decimal(0))]
    assert sorted(sum(value for _, value in buckets) for buckets in by_label.values()) == [
        Decimal("100.00"), Decimal("200.00"), Decimal("300.00"), Decimal("400.00"),
    ]
    # The keyed series id still encodes the stored owner id, not the display name.
    assert {series.key for series in res.series} == {
        _composite_key(["contract_total_amount", key]) for key in ("42", "2", "7", "99")
    }


def test_person_dimension_categorical_labels_and_unset_bucket() -> None:
    db = _make_session()
    _seed_person_contracts(db)

    contract_spec = CRMQuerySpec(
        resource="contract",
        projection=["owner_id", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        group_by=["owner_id"],
        sorts=[CRMSort(field="contract_total_amount", direction="desc")],
        top_n=10,
    )
    res = _run_spec(db, contract_spec)
    assert [(b.key, b.label, b.value) for b in res.series[0].buckets] == [
        ("42", "王明", Decimal("400.00")),
        ("99", "未知成员", Decimal("300.00")),
        ("7", "陈涛", Decimal("200.00")),
        ("2", "未知成员（2）", Decimal("100.00")),
    ]

    # A person dimension can be combined with others; unset stays 未设置, never a member id.
    customer_spec = CRMQuerySpec(
        resource="customer",
        projection=["owner_id", "customer_count"],
        metrics=[CRMMetric(key="customer_count", operator="count")],
        group_by=["owner_id"],
    )
    cust_res = _run_spec(db, customer_spec)
    assert {(b.key, b.label) for b in cust_res.series[0].buckets} == {
        ("42", "王明"),
        ("__null__", "未设置"),
    }


def test_person_name_lookup_is_scoped_and_failure_degrades_to_placeholder() -> None:
    db = _make_session()
    _seed_person_contracts(db)

    seen: list[str] = []

    def runner(stmt):
        seen.append(str(stmt))
        return db.execute(stmt).all()

    ctx = _ctx(db)
    compiler = AggregateCompiler(DEFAULT_SEMANTIC_REGISTRY)
    spec = CRMQuerySpec(
        resource="contract",
        projection=["owner_id", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        group_by=["owner_id"], top_n=10,
    )
    base = DEFAULT_SEMANTIC_REGISTRY.get("contract")
    scope = resolve_scope(ctx, base, compiler.involved_themes(spec), spec.scope)

    # Compare period reuses one cached name lookup instead of querying twice.
    compare_spec = spec.model_copy(update={
        "filters": [CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-02-28"])],
        "time_field": "signing_date", "time_grain": "month", "compare_period": "previous_period",
    })
    compiler.run(compare_spec, scope, runner)
    person_queries = [sql for sql in seen if "JOIN user_teams" in sql]
    assert len(person_queries) == 1
    assert "user_teams.team_id = :team_id_1" in person_queries[0] or "user_teams.team_id = ?" in person_queries[0]

    # A failed name lookup must not fail the aggregate.
    def failing_runner(stmt):
        if "users" in str(stmt):
            raise RuntimeError("name lookup unavailable")
        return db.execute(stmt).all()

    failed = compiler.run(spec, scope, failing_runner)
    assert {b.key: b.value for b in failed.series[0].buckets} == {
        "42": Decimal("400.00"), "7": Decimal("200.00"), "99": Decimal("300.00"), "2": Decimal("100.00"),
    }
    # Every unresolved member degrades to a numbered placeholder; the raw id is never shown.
    labels = [b.label for b in failed.series[0].buckets]
    assert all(label.startswith("未知成员") for label in labels) and len(set(labels)) == 4


def test_no_person_dimension_adds_no_name_query() -> None:
    db = _make_session()
    _seed_person_contracts(db)
    seen: list[str] = []

    def runner(stmt):
        seen.append(str(stmt))
        return db.execute(stmt).all()

    ctx = _ctx(db)
    compiler = AggregateCompiler(DEFAULT_SEMANTIC_REGISTRY)
    spec = CRMQuerySpec(
        resource="contract",
        projection=["status", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        group_by=["status"],
    )
    base = DEFAULT_SEMANTIC_REGISTRY.get("contract")
    scope = resolve_scope(ctx, base, compiler.involved_themes(spec), spec.scope)
    compiler.run(spec, scope, runner)
    assert not any("user_teams" in sql for sql in seen)
