# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Generic measures over registered fields: validation, ratios, thresholds, provenance (CRM-292)."""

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

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.lead import Lead
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentRecord
from app.services.agent.bi.relative_period import BIPeriod
from app.services.agent.data.contracts import AggregateQuery, MeasureSpec, RatioSpec, ThresholdSpec
from app.services.agent.data.measures import MeasureEngine, amount_label
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter, CRMSort
from app.services.agent.tools.base import AgentToolContext

TEAM = 7
ALL = frozenset({"customer:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all", "lead:view:all"})
OWN = frozenset({"customer:view:own", "opportunity:view:own", "contract:view:own", "payment:view:own"})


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


def _ctx(db: Session, permissions: frozenset[str] = ALL, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=TEAM,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _seed(db: Session) -> None:
    db.add_all(
        [
            Customer(
                id=1,
                team_id=TEAM,
                public_id="cus_a",
                account_name="Alpha",
                city="Shanghai",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
            Customer(
                id=2,
                team_id=TEAM,
                public_id="cus_b",
                account_name="Beta",
                city="Beijing",
                industry="FinTech",
                owner_id="7",
                creator_id="7",
            ),
            Customer(
                id=3,
                team_id=8,
                public_id="cus_x",
                account_name="OtherTeam",
                city="Shanghai",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()
    rows = [
        Contract(
            id=10,
            team_id=TEAM,
            customer_id=1,
            opportunity_id=1,
            contract_number="C10",
            contract_name="Big SaaS",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("2000000"),
            total_paid_amount=Decimal("500000"),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            signing_date=date(2026, 12, 3),
            owner_id="42",
            creator_id="42",
        ),
        Contract(
            id=11,
            team_id=TEAM,
            customer_id=1,
            opportunity_id=1,
            contract_number="C11",
            contract_name="Small SaaS",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("300000"),
            total_paid_amount=Decimal("0"),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            signing_date=date(2026, 12, 5),
            owner_id="7",
            creator_id="7",
        ),
        Contract(
            id=12,
            team_id=TEAM,
            customer_id=2,
            opportunity_id=2,
            contract_number="C12",
            contract_name="Mid FinTech",
            status=ContractStatus.EFFECTIVE,
            total_amount=Decimal("800000"),
            total_paid_amount=Decimal("800000"),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            signing_date=date(2026, 11, 10),
            owner_id="42",
            creator_id="42",
        ),
        Contract(
            id=13,
            team_id=TEAM,
            customer_id=2,
            opportunity_id=2,
            contract_number="C13",
            contract_name="Draft FinTech",
            status=ContractStatus.DRAFT,
            total_amount=Decimal("5000000"),
            total_paid_amount=Decimal("0"),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            signing_date=date(2026, 12, 10),
            owner_id="42",
            creator_id="42",
        ),
        Contract(
            id=14,
            team_id=8,
            customer_id=3,
            opportunity_id=3,
            contract_number="C14",
            contract_name="Other team",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("9000000"),
            total_paid_amount=Decimal("0"),
            user_count=50,
            license_type="enterprise",
            standard_unit_price=Decimal("6000"),
            signing_date=date(2026, 12, 1),
            owner_id="42",
            creator_id="42",
        ),
    ]
    db.add_all(rows)
    db.flush()
    db.add_all(
        [
            Opportunity(
                id=20,
                team_id=TEAM,
                customer_id=1,
                public_id="opp_20",
                opportunity_name="Stalled",
                opportunity_number="OPP-20",
                product_id=1,
                procurement_method_id=1,
                user_count=10,
                unit_price=Decimal("5000"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 12, 31),
                status=OpportunityStatus.FOLLOWING.value,
                total_amount=Decimal("1000"),
                owner_id="42",
                creator_id="42",
                current_stage_name="初步接触",
            ),
            Opportunity(
                id=21,
                team_id=TEAM,
                customer_id=2,
                public_id="opp_21",
                opportunity_name="Active",
                opportunity_number="OPP-21",
                product_id=1,
                procurement_method_id=1,
                user_count=10,
                unit_price=Decimal("5000"),
                license_type="standard",
                purchase_type="new",
                expected_closing_date=date(2026, 12, 31),
                status=OpportunityStatus.FOLLOWING.value,
                total_amount=Decimal("2000"),
                owner_id="42",
                creator_id="42",
                current_stage_name="需求确认",
            ),
        ]
    )
    db.flush()
    db.add(
        CustomerActivity(
            id=30,
            team_id=TEAM,
            customer_id=2,
            title="最近跟进",
            source_content="聊了",
            activity_kind="phone",
            occurred_at=datetime(2026, 12, 15, 10, 0, 0),
            owner_id="42",
            creator_id="42",
        )
    )
    db.commit()


def _run(db: Session, query: AggregateQuery, permissions: frozenset[str] = ALL) -> MeasureEngine:
    return MeasureEngine().run(query, _ctx(db, permissions))  # type: ignore[return-value]


def test_generic_sum_with_registered_rule_groups_by_a_joined_dimension() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            measures=[
                MeasureSpec(key="valid_amount", operator="sum", field="total_amount", rule="valid_contract"),
                MeasureSpec(key="contract_rows", operator="count"),
            ],
            group_by=["customer.industry"],
            sorts=[CRMSort(field="valid_amount", direction="desc")],
        ),
        _ctx(db),
    )

    assert result.status == "SUCCESS"
    assert [s.key for s in result.series] == ["valid_amount", "contract_rows"]
    saas = next(b for b in result.series[0].buckets if b.label == "SaaS")
    fintech = next(b for b in result.series[0].buckets if b.label == "FinTech")
    assert saas.value == Decimal("2300000") and saas.display == "¥2,300,000.00"
    assert fintech.value == Decimal("800000")
    assert result.definitions[0].definition == "有效合同的合同金额合计"
    assert "有效合同的合同金额合计" in result.provenance.metric_definition
    assert result.provenance.scope_label == "团队全部数据"


def test_ratio_with_confirmed_threshold_divides_per_group_and_discloses_the_threshold() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同金额占比",
                    numerator=MeasureSpec(
                        key="big_amount", operator="sum", field="total_amount", rule="valid_contract"
                    ),
                    denominator=MeasureSpec(
                        key="all_amount", operator="sum", field="total_amount", rule="valid_contract"
                    ),
                    numerator_filters=[CRMFilter(field="total_amount", operator="gte", value=1000000)],
                )
            ],
            group_by=["customer.industry"],
            threshold=ThresholdSpec(field="total_amount", gte=Decimal(1000000)),
            period=BIPeriod(unit="month", offset=0),
        ),
        _ctx(db),
    )

    assert [s.key for s in result.series] == ["big_share"]
    assert result.series[0].value_format == "ratio"
    saas = next(b for b in result.series[0].buckets if b.label == "SaaS")
    fintech = next(b for b in result.series[0].buckets if b.label == "FinTech")
    assert saas.value == Decimal(2000000) / Decimal(2300000) and saas.display == "87.0%"
    assert fintech.value is None  # no valid FinTech contract in December: no ratio, not a fake zero
    assert result.resolved_threshold is not None and result.resolved_threshold.gte == Decimal(1000000)
    assert result.definitions[0].definition.endswith("门槛由你确认")
    assert result.provenance.time_window is not None
    assert result.provenance.time_window.start == date(2026, 12, 1)
    # December only: the November contract is outside the bound period on the business date.
    assert all(bucket.value is None or bucket.key for bucket in result.series[0].buckets)


def test_top_fraction_threshold_is_resolved_by_the_server_from_the_visible_rows() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="top_share",
                    label="金额前 50% 占比",
                    numerator=MeasureSpec(
                        key="top_amount", operator="sum", field="total_amount", rule="valid_contract"
                    ),
                    denominator=MeasureSpec(
                        key="all_amount", operator="sum", field="total_amount", rule="valid_contract"
                    ),
                )
            ],
            threshold=ThresholdSpec(field="total_amount", top_fraction=Decimal("0.5")),
            period=BIPeriod(unit="year", offset=0),
        ),
        _ctx(db),
    )

    assert result.resolved_threshold is not None
    # Visible valid contracts: 2,000,000 / 300,000 / 800,000 → top half keeps two rows, cutoff 800,000.
    assert result.resolved_threshold.gte == Decimal(800000)
    assert result.resolved_threshold.from_top_fraction == Decimal("0.5")
    assert result.series[0].buckets[0].value == Decimal("2800000") / Decimal("3100000")


def test_own_scope_clips_and_discloses_without_leaking_another_team() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(resource="contract", measures=[MeasureSpec(key="amount", operator="sum", field="total_amount")]),
        _ctx(db, OWN),
    )

    # "accessible" for an own-only user is the established BI semantics: narrowed and disclosed as such.
    assert result.provenance.scope_clipped is True
    assert result.provenance.scope_clip_reason == "无 contract:view:all，已裁剪为本人负责的合同"
    assert result.provenance.scope_label == "仅本人"
    # Owner 42 in team 7: 2,000,000 + 800,000 + 5,000,000 (draft counts: no rule) ; team 8 row never leaks.
    assert result.series[0].buckets[0].value == Decimal("7800000")

    denied = pytest.raises(CRMQueryExecutionError, match="需要")
    with denied:
        MeasureEngine().run(
            AggregateQuery(
                resource="contract", measures=[MeasureSpec(key="amount", operator="sum", field="total_amount")]
            ),
            _ctx(db, frozenset({"customer:view:all"})),
        )


def test_registered_rule_for_stalled_opportunities_counts_only_quiet_customers() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="opportunity",
            measures=[
                MeasureSpec(key="stalled", operator="count", rule="stalled_opportunity"),
                MeasureSpec(key="all_open", operator="count"),
            ],
        ),
        _ctx(db),
    )

    assert result.series[0].buckets[0].value == Decimal(1)  # only customer 1 has no recent activity
    assert result.series[1].buckets[0].value == Decimal(2)
    assert result.definitions[0].definition == "在跟且 16 天以上没有新跟进的商机"


def _q(**kwargs: object) -> AggregateQuery:
    return AggregateQuery(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("query", "code"),
    [
        (_q(resource="contract", measures=[MeasureSpec(key="x", operator="sum", field="status")]), "QUERY_INVALID"),
        (_q(resource="contract", measures=[MeasureSpec(key="x", operator="sum", field="nope")]), "QUERY_INVALID"),
        # A metric key put in the rule slot is a refused query, not a server fault.
        (
            _q(
                resource="payment_plan",
                measures=[MeasureSpec(key="x", operator="sum", field="planned_amount", rule="outstanding_amount")],
            ),
            "QUERY_INVALID",
        ),
        (
            _q(
                resource="contract",
                measures=[MeasureSpec(key="x", operator="avg", field="total_amount", rule="won_opportunity")],
            ),
            "QUERY_INVALID",
        ),
        (
            _q(
                resource="contract",
                measures=[MeasureSpec(key="x", operator="sum", field="total_amount")],
                group_by=["account_name"],
            ),
            "QUERY_INVALID",
        ),
        (
            _q(resource="customer", measures=[MeasureSpec(key="x", operator="count")], time_grain="month"),
            "QUERY_INVALID",
        ),
        (
            _q(resource="contract", measures=[MeasureSpec(key="contract_count", operator="sum", field="total_amount")]),
            "QUERY_INVALID",
        ),
        (_q(resource="contact", measures=[MeasureSpec(key="x", operator="count")]), "QUERY_UNSUPPORTED"),
    ],
)
def test_invalid_measures_are_rejected_with_a_typed_error(query: AggregateQuery, code: str) -> None:
    db = _session()
    _seed(db)
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        MeasureEngine().run(query, _ctx(db))
    assert excinfo.value.error.code == code


def test_named_metric_keys_resolve_to_the_registered_caliber() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(resource="contract", measures=[MeasureSpec(key="contract_count", operator="count")]),
        _ctx(db),
    )

    assert result.series[0].buckets[0].value == Decimal(3)  # drafts are not valid contracts
    assert result.definitions[0].definition == "有效合同数量"


def test_registered_average_divides_by_a_deduplicated_count_and_cannot_be_bucketed() -> None:
    db = _session()
    _seed(db)
    db.add(
        Opportunity(
            id=22,
            team_id=TEAM,
            customer_id=1,
            public_id="opp_22",
            opportunity_name="Second for Alpha",
            opportunity_number="OPP-22",
            product_id=1,
            procurement_method_id=1,
            user_count=10,
            unit_price=Decimal("5000"),
            license_type="standard",
            purchase_type="new",
            expected_closing_date=date(2026, 12, 31),
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("1000"),
            owner_id="42",
            creator_id="42",
            current_stage_name="初步接触",
        )
    )
    db.commit()
    measure = MeasureSpec(key="opportunities_per_customer", operator="count")

    result = MeasureEngine().run(
        AggregateQuery(resource="opportunity", measures=[measure]), _ctx(db)
    )

    assert result.series[0].buckets[0].display == "1.5"  # 3 opportunities over 2 distinct customers
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        MeasureEngine().run(
            AggregateQuery(resource="opportunity", measures=[measure], time_field="created_time", time_grain="month"),
            _ctx(db),
        )
    assert excinfo.value.error.code == "QUERY_INVALID"  # per-bucket distinct counts never add up


def test_ratio_comparison_is_computed_from_summed_sides_not_from_averages() -> None:
    db = _session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="paid_rate",
                    label="回款率",
                    numerator=MeasureSpec(key="paid", operator="sum", field="total_paid_amount"),
                    denominator=MeasureSpec(key="total", operator="sum", field="total_amount"),
                )
            ],
            period=BIPeriod(unit="month", offset=0),
            compare_period="mom",
        ),
        _ctx(db),
    )

    assert [s.role for s in result.series] == ["primary", "comparison"]
    # No rule on either side: December paid 500,000 of 7,300,000 (the draft counts); November 800,000 / 800,000.
    assert result.series[0].buckets[0].value == Decimal("500000") / Decimal("7300000")
    assert result.series[1].buckets[0].value == Decimal(1)
    assert result.comparisons[0].absolute_display == "-93.2pt"


def test_amount_label_uses_wan_for_round_ten_thousands() -> None:
    assert amount_label(Decimal(1000000)) == "¥100万"
    assert amount_label(Decimal("123456.78")) == "¥123,456.78"
