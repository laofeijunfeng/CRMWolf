# ruff: noqa: RUF001 -- The amount-band labels under test use native punctuation.
"""Golden eval for the data foundation: 20 metric phrasings nobody registered, computed by the engine.

Every case names a phrasing a user could type, the ``AggregateQuery`` the loop would compile it into,
and the number an independent Python aggregation over the same fixture rows produces. No metric is
registered for any of them; that is the point (ADR 0011 §3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.lead import Lead
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.bi.relative_period import BIPeriod
from app.services.agent.data.contracts import AggregateQuery, MeasureSpec, RatioSpec, ThresholdSpec
from app.services.agent.data.measures import MeasureEngine
from app.services.agent.query.schemas import CRMFilter
from app.services.agent.tools.base import AgentToolContext
from tests.unit.test_data_measures import ALL

TODAY = date(2026, 12, 17)


@dataclass(frozen=True)
class Opp:
    id: int
    customer: int
    status: str
    total: Decimal
    purchase: str
    owner: str
    created: date
    expected: date | None = None
    actual_closing: date | None = None
    actual: Decimal | None = None


@dataclass(frozen=True)
class Ctr:
    id: int
    customer: int
    opp: int
    status: ContractStatus
    total: Decimal
    paid: Decimal
    signing: date
    owner: str


@dataclass(frozen=True)
class Plan:
    id: int
    contract: int
    status: PaymentPlanStatus
    planned: Decimal
    due: date


@dataclass(frozen=True)  # type: ignore[misc]
class Rec:
    id: int
    plan: int
    amount: Decimal
    paid_on: date
    confirmation: PaymentConfirmationStatus
    phase: str = ApprovalPhase.APPROVED.value


CUSTOMERS = [
    (1, "SaaS", "上海", "42", "cus_a"),
    (2, "FinTech", "北京", "7", "cus_b"),
    (3, "SaaS", "深圳", "42", "cus_c"),
]
OPPS = [
    Opp(20, 1, "FOLLOWING", Decimal("500000"), "new", "42", date(2026, 11, 2)),
    Opp(
        21,
        1,
        "WON",
        Decimal("300000"),
        "renewal",
        "42",
        date(2026, 11, 15),
        date(2026, 12, 1),
        date(2026, 12, 10),
        Decimal("320000"),
    ),
    Opp(22, 2, "WON", Decimal("800000"), "new", "7", date(2026, 10, 1), None, date(2026, 10, 5), Decimal("800000")),
    Opp(23, 2, "LOST", Decimal("200000"), "new", "7", date(2026, 10, 2)),
    Opp(24, 3, "FOLLOWING", Decimal("1200000"), "expansion", "42", date(2026, 12, 1), date(2026, 12, 28)),
    Opp(25, 2, "FOLLOWING", Decimal("150000"), "new", "7", date(2026, 11, 20)),
]
CONTRACTS = [
    Ctr(10, 1, 21, ContractStatus.SIGNED, Decimal("300000"), Decimal("100000"), date(2026, 12, 3), "42"),
    Ctr(11, 2, 22, ContractStatus.EFFECTIVE, Decimal("800000"), Decimal("800000"), date(2026, 10, 20), "7"),
    Ctr(12, 3, 24, ContractStatus.DRAFT, Decimal("5000000"), Decimal("0"), date(2026, 12, 10), "42"),
    Ctr(13, 1, 20, ContractStatus.SIGNED, Decimal("2000000"), Decimal("0"), date(2026, 12, 12), "7"),
    Ctr(14, 2, 22, ContractStatus.REVOKED, Decimal("100000"), Decimal("0"), date(2026, 11, 1), "7"),
]
PLANS = [
    Plan(100, 10, PaymentPlanStatus.OVERDUE, Decimal("150000"), date(2026, 11, 15)),
    Plan(101, 10, PaymentPlanStatus.PENDING, Decimal("50000"), date(2027, 1, 15)),
    Plan(102, 11, PaymentPlanStatus.COMPLETED, Decimal("800000"), date(2026, 10, 30)),
]
RECORDS = [
    Rec(200, 100, Decimal("40000"), date(2026, 11, 10), PaymentConfirmationStatus.CONFIRMED),
    Rec(201, 102, Decimal("800000"), date(2026, 10, 25), PaymentConfirmationStatus.CONFIRMED),
    Rec(202, 101, Decimal("10000"), date(2026, 12, 5), PaymentConfirmationStatus.PENDING),
]
LEADS = [(40, 1, "上海", "42", date(2026, 12, 15)), (41, 0, "北京", "7", date(2026, 11, 20))]
ACTIVITIES = [(1, datetime(2026, 12, 15, 10, 0, 0)), (3, datetime(2026, 12, 16, 10, 0, 0))]

VALID_STATUSES = {ContractStatus.SIGNED, ContractStatus.EFFECTIVE}


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for table in (
        Customer.__table__,
        CustomerMember.__table__,
        CustomerActivity.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        Lead.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session) -> AgentToolContext:
    import time

    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=ALL,
        deadline_at=time.monotonic() + 5,
    )


def _seed(db: Session) -> None:
    db.add_all(
        [
            Customer(
                id=i,
                team_id=7,
                public_id=pid,
                account_name=f"C{i}",
                city=city,
                industry=ind,
                owner_id=owner,
                creator_id=owner,
            )
            for i, ind, city, owner, pid in CUSTOMERS
        ]
    )
    db.flush()
    db.add_all(
        [
            Opportunity(
                id=o.id,
                team_id=7,
                customer_id=o.customer,
                public_id=f"opp_{o.id}",
                opportunity_number=f"OPP-{o.id}",
                opportunity_name=f"Opp {o.id}",
                product_id=1,
                procurement_method_id=1,
                user_count=10,
                unit_price=Decimal("5000"),
                license_type="standard",
                purchase_type=o.purchase,
                status={
                    "FOLLOWING": OpportunityStatus.FOLLOWING.value,
                    "WON": OpportunityStatus.WON.value,
                    "LOST": OpportunityStatus.LOST.value,
                }[o.status],
                total_amount=o.total,
                owner_id=o.owner,
                creator_id=o.owner,
                created_time=datetime.combine(o.created, datetime.min.time()),
                expected_closing_date=o.expected or date(2027, 3, 31),
                actual_closing_date=o.actual_closing,
                actual_amount=o.actual,
                current_stage_name="stage",
            )
            for o in OPPS
        ]
    )
    db.flush()
    db.add_all(
        [
            Contract(
                id=c.id,
                team_id=7,
                customer_id=c.customer,
                opportunity_id=c.opp,
                contract_number=f"C{c.id}",
                contract_name=f"Contract {c.id}",
                status=c.status,
                total_amount=c.total,
                total_paid_amount=c.paid,
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("6000"),
                signing_date=c.signing,
                owner_id=c.owner,
                creator_id=c.owner,
            )
            for c in CONTRACTS
        ]
    )
    db.flush()
    db.add_all(
        [
            PaymentPlan(
                id=p.id,
                team_id=7,
                contract_id=p.contract,
                plan_number=f"PP-{p.id}",
                stage_name="一期",
                planned_amount=p.planned,
                due_date=p.due,
                status=p.status,
            )
            for p in PLANS
        ]
    )
    db.add_all(
        [
            PaymentRecord(
                id=r.id,
                team_id=7,
                payment_plan_id=r.plan,
                actual_amount=r.amount,
                payment_date=r.paid_on,
                approval_phase=r.phase,
                confirmation_status=r.confirmation,
                record_number=f"PR-{r.id}",
                creator_id="42",
                created_time=datetime.combine(r.paid_on, datetime.min.time()),
            )
            for r in RECORDS
        ]
    )
    db.add_all(
        [
            Lead(
                id=i,
                team_id=7,
                public_id=f"lead_{i}",
                lead_name=f"Lead {i}",
                city=city,
                contact_name="x",
                contact_phone="13800000000",
                status=status,
                owner_id=owner,
                creator_id=owner,
                created_time=datetime.combine(created, datetime.min.time()),
                source="other",
            )
            for i, status, city, owner, created in LEADS
        ]
    )
    db.add_all(
        [
            CustomerActivity(
                id=i + 1,
                team_id=7,
                customer_id=cust,
                title="跟进",
                source_content="x",
                activity_kind="phone",
                occurred_at=at,
                owner_id="42",
                creator_id="42",
            )
            for i, (cust, at) in enumerate(ACTIVITIES)
        ]
    )
    db.commit()


def _bucket(result: Any, key: str = "total") -> Decimal | None:
    series = result.series[0]
    if key == "total":
        return series.buckets[0].value if series.buckets else None
    return next((b.value for b in series.buckets if b.label == key or b.key == key), None)


def _by_label(result: Any) -> dict[str, Decimal | None]:
    return {b.label: b.value for b in result.series[0].buckets}


def _d(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal(0))


@pytest.fixture(name="db")
def _db_fixture(monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setattr("app.services.agent.data.measures.business_today", lambda: TODAY)
    db = _session()
    _seed(db)
    return db


def test_g01_win_rate_by_industry_this_quarter(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            ratios=[
                RatioSpec(
                    key="win_rate",
                    label="赢单率",
                    numerator=MeasureSpec(key="won", operator="count", rule="won_opportunity"),
                    denominator=MeasureSpec(key="all", operator="count"),
                )
            ],
            group_by=["customer.industry"],
            time_field="created_time",
            period=BIPeriod(unit="quarter", offset=0),
        ),
        _ctx(db),
    )
    q4 = [o for o in OPPS if o.created >= date(2026, 10, 1)]
    expected = {
        ind: Decimal(sum(1 for o in q4 if o.status == "WON" and CUSTOMERS[o.customer - 1][1] == ind))
        / Decimal(sum(1 for o in q4 if CUSTOMERS[o.customer - 1][1] == ind))
        for ind in ("SaaS", "FinTech")
    }
    got = _by_label(result)
    assert got["SaaS"] == expected["SaaS"] and got["FinTech"] == expected["FinTech"]
    assert got["SaaS"] is not None and round(float(got["SaaS"]) * 100, 1) == 33.3


def test_g02_big_contract_share_with_a_confirmed_threshold(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同金额占比",
                    numerator=MeasureSpec(key="big", operator="sum", field="total_amount", rule="valid_contract"),
                    denominator=MeasureSpec(key="all", operator="sum", field="total_amount", rule="valid_contract"),
                )
            ],
            threshold=ThresholdSpec(field="total_amount", gte=Decimal(1000000)),
            period=BIPeriod(unit="year", offset=0),
        ),
        _ctx(db),
    )
    valid = [c for c in CONTRACTS if c.status in VALID_STATUSES]
    expected = _d([c.total for c in valid if c.total >= 1000000]) / _d([c.total for c in valid])
    assert _bucket(result) == expected
    assert result.provenance.metric_definition.endswith("门槛由你确认")


def test_g03_big_contract_share_by_industry_zero_fills_industries_without_big_contracts(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同金额占比",
                    numerator=MeasureSpec(key="big", operator="sum", field="total_amount", rule="valid_contract"),
                    denominator=MeasureSpec(key="all", operator="sum", field="total_amount", rule="valid_contract"),
                )
            ],
            group_by=["customer.industry"],
            threshold=ThresholdSpec(field="total_amount", gte=Decimal(1000000)),
            period=BIPeriod(unit="year", offset=0),
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert got["SaaS"] == Decimal(2000000) / Decimal(2300000)
    assert got["FinTech"] == Decimal(0) and result.series[0].buckets[1].display == "0.0%"


def test_g04_pipeline_by_owner(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            measures=[MeasureSpec(key="pipeline", label="商机金额", operator="sum", field="total_amount")],
            group_by=["owner_id"],
            top_n=10,
        ),
        _ctx(db),
    )
    # Person dimensions resolve names inside the team; without a users table the raw id stays as the key.
    got = {b.key: b.value for b in result.series[0].buckets}
    assert got["42"] == Decimal("2000000") and got["7"] == Decimal("1150000")


def test_g05_average_contract_by_industry(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="avg_amount", operator="avg", field="total_amount", rule="valid_contract")],
            group_by=["customer.industry"],
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert got["SaaS"] == Decimal("2300000") / 2 and got["FinTech"] == Decimal("800000")


def test_g06_contract_amount_mom(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="amount", operator="sum", field="total_amount", rule="valid_contract")],
            period=BIPeriod(unit="month", offset=0),
            compare_period="mom",
        ),
        _ctx(db),
    )
    assert _bucket(result) == Decimal("2300000")
    assert result.series[1].buckets[0].value == Decimal(0)
    assert result.comparisons[0].ratio is None  # previous is zero: no percentage, never an invented one


def test_g07_confirmed_payments_this_month(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="payment",
            measures=[MeasureSpec(key="confirmed", operator="sum", field="actual_amount", rule="confirmed_payment")],
            period=BIPeriod(unit="month", offset=0),
        ),
        _ctx(db),
    )
    expected = _d(
        [r.amount for r in RECORDS if r.confirmation == PaymentConfirmationStatus.CONFIRMED and r.paid_on.month == 12]
    )
    assert _bucket(result) == expected == Decimal(0)


def test_g08_stalled_opportunities(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity", measures=[MeasureSpec(key="stalled", operator="count", rule="stalled_opportunity")]
        ),
        _ctx(db),
    )
    fresh_customers = {cust for cust, _ in ACTIVITIES}
    expected = sum(1 for o in OPPS if o.status == "FOLLOWING" and o.customer not in fresh_customers)
    assert _bucket(result) == Decimal(expected) == Decimal(1)


def test_g09_customers_by_city(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="customer", measures=[MeasureSpec(key="customers", operator="count")], group_by=["city"]
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert got == {"上海": Decimal(1), "北京": Decimal(1), "深圳": Decimal(1)}


def test_g10_leads_by_status(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(resource="lead", measures=[MeasureSpec(key="leads", operator="count")], group_by=["status"]),
        _ctx(db),
    )
    assert sum(v for v in _by_label(result).values() if v is not None) == Decimal(len(LEADS))


def test_g11_top_fifth_contract_share(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="top_share",
                    label="金额前 20% 占比",
                    numerator=MeasureSpec(key="top", operator="sum", field="total_amount", rule="valid_contract"),
                    denominator=MeasureSpec(key="all", operator="sum", field="total_amount", rule="valid_contract"),
                )
            ],
            threshold=ThresholdSpec(field="total_amount", top_fraction=Decimal("0.2")),
            period=BIPeriod(unit="year", offset=0),
        ),
        _ctx(db),
    )
    valid_sorted = sorted((c.total for c in CONTRACTS if c.status in VALID_STATUSES), reverse=True)
    keep = max(1, -(-len(valid_sorted) * 2 // 10))
    cutoff = valid_sorted[keep - 1]
    expected = _d([t for t in valid_sorted if t >= cutoff]) / _d(valid_sorted)
    assert result.resolved_threshold is not None and result.resolved_threshold.gte == cutoff == Decimal(2000000)
    assert _bucket(result) == expected


def test_g12_opportunities_per_customer(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            ratios=[
                RatioSpec(
                    key="per_customer",
                    label="每客户商机数",
                    numerator=MeasureSpec(key="opps", operator="count"),
                    denominator=MeasureSpec(key="customers", operator="count", field="customer_id"),
                )
            ],
        ),
        _ctx(db),
    )
    assert _bucket(result) == Decimal(len(OPPS)) / Decimal(len(CUSTOMERS))


def test_g13_valid_contracts_mom(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="contract_count", operator="count")],
            period=BIPeriod(unit="month", offset=0),
            compare_period="mom",
        ),
        _ctx(db),
    )
    assert _bucket(result) == Decimal(2) and result.series[1].buckets[0].value == Decimal(0)
    assert result.comparisons[0].absolute_display == "2"


def test_g14_overdue_unpaid_amount(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="payment_plan",
            measures=[MeasureSpec(key="overdue_amount", operator="sum", field="planned_amount")],
        ),
        _ctx(db),
    )
    overdue = [p for p in PLANS if p.status == PaymentPlanStatus.OVERDUE]
    paid = _d(
        [r.amount for r in RECORDS if r.plan in {p.id for p in overdue} and r.phase == ApprovalPhase.APPROVED.value]
    )
    expected = _d([p.planned for p in overdue]) - paid
    assert _bucket(result) == expected == Decimal("110000")


def test_g15_plans_by_status(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="payment_plan", measures=[MeasureSpec(key="plans", operator="count")], group_by=["status"]
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert sum(v for v in got.values() if v is not None) == Decimal(len(PLANS)) and set(got) == {
        "OVERDUE",
        "PENDING",
        "COMPLETED",
    }


def test_g16_leads_this_week(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="lead",
            measures=[MeasureSpec(key="leads", operator="count")],
            period=BIPeriod(unit="week", offset=0),
        ),
        _ctx(db),
    )
    assert _bucket(result) == Decimal(1)  # created Dec 15; the Nov lead is outside the week


def test_g17_signed_amount_last_60_days(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="signed", operator="sum", field="total_amount", rule="valid_contract")],
            period=BIPeriod(unit="day", offset=0, length=60),
        ),
        _ctx(db),
    )
    expected = _d([c.total for c in CONTRACTS if c.status in VALID_STATUSES and c.signing >= date(2026, 10, 18)])
    assert _bucket(result) == expected == Decimal("3100000")


def test_g18_pipeline_by_amount_band(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity", measures=[MeasureSpec(key="opps", operator="count")], group_by=["amount_band"]
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert got["10–50 万"] == Decimal(4) and got["50–100 万"] == Decimal(1) and got["100 万以上"] == Decimal(1)


def test_g19_won_amount_by_purchase_type(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            measures=[MeasureSpec(key="won_amount", operator="sum", field="actual_amount", rule="won_opportunity")],
            group_by=["purchase_type"],
        ),
        _ctx(db),
    )
    got = _by_label(result)
    assert got["new"] == Decimal("800000") and got["renewal"] == Decimal("320000")


def test_g20_opportunities_expected_to_close_this_month(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            measures=[MeasureSpec(key="closing", operator="count")],
            time_field="expected_closing_date",
            period=BIPeriod(unit="month", offset=0),
        ),
        _ctx(db),
    )
    # The current month runs to today (Dec 17), so an expected closing on Dec 28 is not in it (CRM-286).
    expected = sum(1 for o in OPPS if o.expected is not None and date(2026, 12, 1) <= o.expected <= TODAY)
    assert _bucket(result) == Decimal(expected) == Decimal(1)
    assert result.provenance.time_window is not None and result.provenance.time_window.start == date(2026, 12, 1)


def test_a_filter_on_a_numeric_registered_field_narrows_the_measure(db: Session) -> None:
    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="big_count", operator="count")],
            filters=[
                CRMFilter(field="total_amount", operator="gte", value=1000000),
                CRMFilter(field="status", operator="eq", value="SIGNED"),
            ],
        ),
        _ctx(db),
    )
    assert _bucket(result) == Decimal(1)  # only contract 13 is signed and ≥ ¥1M


@pytest.mark.asyncio
async def test_g21_registered_derived_payment_rate_is_computed_by_the_compiler(db: Session) -> None:
    """回款率 is a registered derived metric: the loop asks for it by key and the compiler resolves it."""
    from app.services.agent.bi.executor import BIAnalyticsExecutor
    from app.services.agent.query.executor import CRMQueryExecutionError
    from app.services.agent.query.schemas import CRMMetric, CRMQuerySpec

    spec = MeasureSpec(key="payment_rate", operator="sum", field="actual_amount")
    result = MeasureEngine().run(AggregateQuery(resource="payment", measures=[spec]), _ctx(db))

    assert result.status == "SUCCESS"
    assert result.series[0].metric_key == "payment_rate"
    assert "已确认回款金额 / 看板合同金额" in result.definitions[0].definition
    # The same number the semantic layer's own executor produces for the same scope.
    reference = await BIAnalyticsExecutor().execute(
        CRMQuerySpec(
            resource="payment",
            projection=["payment_rate"],
            metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        ),
        _ctx(db),
    )
    assert _bucket(result) == reference.series[0].buckets[0].value

    # 「本月回款率」: the payment theme's own business date (payment_date) is not the contract theme's, so the
    # period binds on created_time, which both themes own (the dashboard parity case). It computes instead of
    # raising "unknown dimension 'payment_date' on theme 'contract'".
    monthly = MeasureEngine().run(
        AggregateQuery(resource="payment", measures=[spec], period=BIPeriod(unit="month", offset=0)),
        _ctx(db),
    )
    assert monthly.status in {"SUCCESS", "EMPTY"} and monthly.provenance.time_window is not None
    assert any(flt.field == "created_time" for q in monthly.executed_queries for flt in q.filters)
    assert not any(flt.field == "payment_date" for q in monthly.executed_queries for flt in q.filters)

    # The model naming the theme's own default date is the same as naming none: it binds on created_time too.
    named_default = MeasureEngine().run(
        AggregateQuery(
            resource="payment", measures=[spec], time_field="payment_date", period=BIPeriod(unit="month", offset=0)
        ),
        _ctx(db),
    )
    assert named_default.provenance.time_window == monthly.provenance.time_window
    assert all(flt.field == "created_time" for q in named_default.executed_queries for flt in q.filters)

    # Any other date the denominator lacks is refused with the dates that work, never reinterpreted.
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        MeasureEngine().run(
            AggregateQuery(
                resource="payment",
                measures=[spec],
                time_field="confirmed_time",
                period=BIPeriod(unit="month", offset=0),
            ),
            _ctx(db),
        )
    assert excinfo.value.error.code == "QUERY_INVALID"
    assert "created_time" in excinfo.value.error.message
