# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Business journey aggregation (CRM-305): the theme reads the same caliber as the page and enforces the
same visibility and field-level permissions as the journey list.
"""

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
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney
from app.models.lead import Lead
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.data.catalog import build_data_catalog
from app.services.agent.data.contracts import AggregateQuery, MeasureSpec, RatioSpec, ThresholdSpec
from app.services.agent.data.measures import MeasureEngine
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter
from app.services.agent.tools.base import AgentToolContext
from app.services.journey_metric_rules import load_journey_metrics

TEAM = 7
ME = "42"
COLLEAGUE = "7"
OWN = frozenset({"customer:view:own", "opportunity:view:own", "contract:view:own", "payment:view:own"})
ALL = OWN | {"customer:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all"}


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
        CustomerDealJourney.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str], user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=TEAM,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _seed(db: Session) -> dict[str, int]:
    """The three CRM-301 samples plus one journey owned by a colleague and one in another team."""

    db.add_all(
        [
            Customer(id=1, team_id=TEAM, public_id="cus_ningde", account_name="宁德时代", city="宁德", owner_id=ME, creator_id=ME),
            Customer(id=2, team_id=TEAM, public_id="cus_byd", account_name="比亚迪", city="深圳", owner_id=ME, creator_id=ME),
            Customer(id=3, team_id=TEAM, public_id="cus_shishun", account_name="广西时顺", city="南宁", owner_id=ME, creator_id=ME),
            Customer(id=4, team_id=TEAM, public_id="cus_other", account_name="同事的客户", city="杭州", owner_id=COLLEAGUE, creator_id=COLLEAGUE),
            Customer(id=5, team_id=8, public_id="cus_probe", account_name="别团队客户", city="上海", owner_id=ME, creator_id=ME),
        ]
    )
    db.flush()
    journeys: dict[str, int] = {}
    for key, customer, name, owner in (
        ("ningde", 1, "宁德时代订阅", ME),
        ("byd", 2, "比亚迪扩容", ME),
        ("shishun", 3, "广西时顺新购", ME),
        ("other", 4, "同事的旅程", COLLEAGUE),
        ("probe", 5, "别团队旅程", ME),
    ):
        team_id = 8 if key == "probe" else TEAM
        db.flush()
        journey = CustomerDealJourney(team_id=team_id, customer_id=customer, name=name, status="ACTIVE")
        db.add(journey)
        db.flush()
        opportunity = Opportunity(
            team_id=team_id,
            public_id=f"opp_{key}",
            opportunity_number=f"OPP-{key}",
            opportunity_name=f"{name}商机",
            customer_id=customer,
            status=OpportunityStatus.FOLLOWING.value,
            current_stage_name="商务谈判",
            total_amount=Decimal(
                {"ningde": "480000", "byd": "720000", "shishun": "100000", "other": "50000", "probe": "9000000"}[key]
            ),
            user_count=10,
            unit_price=Decimal("10000"),
            license_type="SUBSCRIPTION",
            purchase_type="NEW",
            expected_closing_date=date(2026, 12, 30),
            owner_id=owner,
            creator_id=owner,
            created_time=datetime(2026, 6, 1, 9, 0, 0),
        )
        db.add(opportunity)
        db.flush()
        journey.primary_opportunity_id = opportunity.id
        journeys[key] = journey.id
    db.flush()

    def contract(key: str, amount: str, status: str = ContractStatus.SIGNED) -> None:
        db.add(
            Contract(
                team_id=8 if key == "probe" else TEAM,
                customer_id={"ningde": 1, "byd": 2, "shishun": 3, "other": 4, "probe": 5}[key],
                opportunity_id=db.query(Opportunity).filter(Opportunity.public_id == f"opp_{key}").first().id,
                deal_journey_id=journeys[key],
                contract_number=f"CON-{key}",
                contract_name=f"合同{key}",
                status=status,
                approval_phase=ApprovalPhase.APPROVED.value,
                total_amount=Decimal(amount),
                total_paid_amount=Decimal(0),
                user_count=10,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("1000"),
                signing_date=date(2026, 8, 1),
                owner_id=ME,
                creator_id=ME,
            )
        )

    contract("ningde", "548000")
    contract("byd", "720000")
    contract("shishun", "100000")
    contract("other", "50000")
    contract("probe", "9000000")
    db.flush()

    def plan(key: str, contract_number: str, amount: str) -> PaymentPlan:
        row = PaymentPlan(
            team_id=8 if key == "probe" else TEAM,
            contract_id=db.query(Contract).filter(Contract.contract_number == f"CON-{key}").first().id,
            deal_journey_id=journeys[key],
            plan_number=f"PP-{key}",
            stage_name="首期",
            planned_amount=Decimal(amount),
            due_date=date(2026, 9, 1),
            status=PaymentPlanStatus.PENDING,
        )
        db.add(row)
        db.flush()
        return row

    def record(key: str, plan_row: PaymentPlan, amount: str) -> None:
        db.add(
            PaymentRecord(
                team_id=8 if key == "probe" else TEAM,
                payment_plan_id=plan_row.id,
                deal_journey_id=journeys[key],
                record_number=f"PR-{key}",
                actual_amount=Decimal(amount),
                payment_date=date(2026, 9, 20),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                creator_id=ME,
            )
        )

    record("ningde", plan("ningde", "CON-ningde", "548000"), "356000")
    record("byd", plan("byd", "CON-byd", "720000"), "576000")
    db.commit()
    return journeys


def _run(db: Session, query: AggregateQuery, permissions: frozenset[str] = ALL, user_id: int = 42):
    return MeasureEngine().run(query, _ctx(db, permissions, user_id))


def _total(result, key: str) -> Decimal | None:
    series = next(item for item in result.series if item.key == key)
    return series.buckets[0].value


def test_the_theme_sums_the_same_numbers_the_page_loads() -> None:
    db = _session()
    journeys = _seed(db)
    visible = [journeys[key] for key in ("ningde", "byd", "shishun", "other")]
    loaded = load_journey_metrics(db, TEAM, visible)

    result = _run(
        db,
        AggregateQuery(
            resource="business_journey",
            measures=[
                MeasureSpec(key="journey_count", operator="count"),
                MeasureSpec(key="journey_amount_total", operator="sum", field="amount"),
                MeasureSpec(key="journey_contract_amount_total", operator="sum", field="contract_amount"),
                MeasureSpec(key="journey_planned_amount_total", operator="sum", field="planned_amount"),
                MeasureSpec(key="journey_paid_amount_total", operator="sum", field="paid_amount"),
                MeasureSpec(key="journey_payment_remaining_total", operator="sum", field="payment_remaining_amount"),
                MeasureSpec(key="journey_payment_progress_avg", operator="avg", field="payment_progress"),
            ],
        ),
    )
    assert _total(result, "journey_count") == Decimal(4)
    assert _total(result, "journey_amount_total") == Decimal(480000 + 720000 + 100000 + 50000)
    assert _total(result, "journey_contract_amount_total") == sum(
        (loaded[j].contract_amount for j in visible if loaded[j].contract_amount is not None), Decimal(0)
    ) == Decimal(548000 + 720000 + 100000 + 50000)
    assert _total(result, "journey_planned_amount_total") == Decimal(548000 + 720000)
    assert _total(result, "journey_paid_amount_total") == Decimal(356000 + 576000)
    assert _total(result, "journey_payment_remaining_total") == Decimal(192000 + 144000)
    # Progress averages only journeys with a plan base: (65 + 80) / 2, never a made-up 0 for 广西时顺.
    assert _total(result, "journey_payment_progress_avg") == Decimal("72.5")
    definition = result.provenance.metric_definition
    assert "合同金额合计：各旅程未删除、未撤销合同（含草稿）的金额合计" in definition
    assert result.provenance.verify_route.name == "BusinessJourneys"


def test_filtering_on_a_derived_metric_matches_the_page_and_null_never_matches() -> None:
    db = _session()
    _seed(db)
    result = _run(
        db,
        AggregateQuery(
            resource="business_journey",
            measures=[MeasureSpec(key="journey_count", operator="count")],
            filters=[CRMFilter(field="payment_remaining_amount", operator="gte", value=100000)],
        ),
    )
    assert _total(result, "journey_count") == Decimal(2)  # 宁德时代 19.2 万、比亚迪 14.4 万；广西时顺没有计划，不命中
    grouped = _run(
        db,
        AggregateQuery(
            resource="business_journey",
            measures=[MeasureSpec(key="journey_contract_amount_total", operator="sum", field="contract_amount")],
            group_by=["status"],
        ),
    )
    assert [(bucket.key, bucket.value) for bucket in grouped.series[0].buckets] == [
        ("ACTIVE", Decimal(548000 + 720000 + 100000 + 50000))
    ]


def test_field_level_permission_rejects_contract_and_payment_fields_without_the_grant() -> None:
    db = _session()
    _seed(db)
    no_contract = ALL - {"contract:view:own", "contract:view:all"}
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        _run(db, AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_contract_amount_total", operator="sum", field="contract_amount")]), no_contract)
    assert excinfo.value.error.code == "PERMISSION_DENIED"
    assert "按合同金额计算或筛选需要 contract:view:all 或 contract:view:own" in excinfo.value.error.message
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        _run(
            db,
            AggregateQuery(
                resource="business_journey",
                measures=[MeasureSpec(key="journey_count", operator="count")],
                filters=[CRMFilter(field="payment_remaining_amount", operator="gte", value=100000)],
            ),
            ALL - {"payment:view:own", "payment:view:all"},
        )
    assert "按待回款金额计算或筛选需要 payment:view:all 或 payment:view:own" in excinfo.value.error.message
    # The journey count itself stays available: the journey rule, not the metric fields, gates it.
    assert _total(_run(db, AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_count", operator="count")]), no_contract), "journey_count") == Decimal(4)


def test_scope_follows_the_journey_page_rule_and_discloses_clipping() -> None:
    db = _session()
    journeys = _seed(db)
    # ``other`` belongs to a colleague: an own-scope caller does not see it, a team-wide caller does.
    own = _run(db, AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_count", operator="count")]), OWN)
    assert _total(own, "journey_count") == Decimal(3)
    assert own.provenance.scope_clipped is True
    assert own.provenance.scope_clip_reason == "无 customer:view:all 或 opportunity:view:all，已裁剪为本人负责或参与的业务旅程"
    assert own.provenance.scope_label == "本人负责或参与"
    team = _run(db, AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_count", operator="count")]), ALL)
    assert _total(team, "journey_count") == Decimal(4)
    assert team.provenance.scope_label == "团队全部数据" and team.provenance.scope_clipped is False
    # A collaboration member without any view grant still aggregates the member customers (page rule).
    db.add(CustomerMember(id=1, team_id=TEAM, customer_id=4, user_id="42", created_by=COLLEAGUE, is_active=True))
    db.commit()
    member = _run(db, AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_count", operator="count")]), frozenset())
    assert _total(member, "journey_count") == Decimal(1)
    # No grant and no membership: the directory does not list the object and the query is refused with the rule.
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        _run(
            db,
            AggregateQuery(resource="business_journey", measures=[MeasureSpec(key="journey_count", operator="count")]),
            frozenset(),
            user_id=99,
        )
    assert "customer:view:own" in excinfo.value.error.message and "opportunity:view:own" in excinfo.value.error.message
    catalog = build_data_catalog(frozenset())
    assert "business_journey" not in {obj.resource for obj in catalog.objects}
    # The other team's journey is never counted, whatever the caller holds.
    assert journeys["probe"] not in load_journey_metrics(db, TEAM, [journeys["probe"]])


def test_directory_offers_the_journey_theme_and_hides_guarded_fields() -> None:
    own = next(obj for obj in build_data_catalog(OWN).objects if obj.resource == "business_journey")
    assert own.aggregable and own.record_query and own.scope == "own"
    assert own.business_date == "last_event_at"
    labels = {field.key: field.label for field in own.fields}
    assert labels["contract_amount"] == "合同金额" and labels["payment_progress"] == "回款进度"
    assert "journey_contract_amount_total" in {metric.key for metric in own.named_metrics}
    without_contract = next(
        obj for obj in build_data_catalog(OWN - {"contract:view:own", "contract:view:all"}).objects if obj.resource == "business_journey"
    )
    assert "contract_amount" not in {field.key for field in without_contract.fields}
    assert "journey_contract_amount_total" not in {metric.key for metric in without_contract.named_metrics}
    assert "journey_count" in {metric.key for metric in without_contract.named_metrics}
    assert "customer" in without_contract.relations and "opportunity" in without_contract.relations


def test_a_threshold_on_a_derived_field_reads_the_same_rows_the_page_loads() -> None:
    """The threshold universe is the joined derived column: a second join of the same source would double it."""
    db = _session()
    journeys = _seed(db)
    visible = [journeys[key] for key in ("ningde", "byd", "shishun", "other")]
    loaded = load_journey_metrics(db, TEAM, visible)
    amounts = sorted(
        (loaded[j].contract_amount for j in visible if loaded[j].contract_amount is not None), reverse=True
    )
    result = _run(
        db,
        AggregateQuery(
            resource="business_journey",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大旅程合同占比",
                    numerator=MeasureSpec(key="big_amount", operator="sum", field="contract_amount"),
                    denominator=MeasureSpec(key="all_amount", operator="sum", field="contract_amount"),
                )
            ],
            threshold=ThresholdSpec(field="contract_amount", top_fraction=Decimal("0.5")),
        ),
    )
    # 720000 / 548000 / 100000 / 50000: the top half of four journeys cuts at the second one.
    assert amounts[:2] == [Decimal(720000), Decimal(548000)]
    assert result.resolved_threshold is not None and result.resolved_threshold.gte == Decimal(548000)
    total = sum(amounts, Decimal(0))
    assert _total(result, "big_share") == (Decimal(720000) + Decimal(548000)) / total


def test_a_generic_measure_over_a_derived_field_names_the_registered_caliber() -> None:
    """The model may nominate 「sum of 待回款金额」 by hand; the caption still carries the registered definition."""
    db = _session()
    _seed(db)
    result = _run(
        db,
        AggregateQuery(
            resource="business_journey",
            measures=[MeasureSpec(key="remaining_sum", operator="sum", field="payment_remaining_amount")],
        ),
    )
    definition = result.definitions[0]
    assert definition.label == "待回款金额合计"
    assert definition.definition == (
        "各旅程待回款金额的合计；待回款金额：旅程下未作废回款计划的计划金额，减去已确认入账的回款记录金额，"
        "最低为 0；没有回款计划时为空"
    )
    assert definition.definition in result.provenance.metric_definition

