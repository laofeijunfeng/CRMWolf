# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Cross-object timeline: subjects, sources, ordering, finance clipping (CRM-292)."""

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
from app.models.deal_journey import CustomerDealJourneyEvent, DealJourneyEventType
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.procurement import OpportunityStageSnapshot
from app.models.sales_commitment import FollowUpTask, FollowUpTaskStatus
from app.services.agent.data.contracts import TimelineQuery
from app.services.agent.data.timeline import TimelineEngine
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import EntityRef
from app.services.agent.tools.base import AgentToolContext

ALL = frozenset(
    {"customer:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all", "invoice:view:all"}
)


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
        OpportunityStageSnapshot.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        FollowUpTask.__table__,
        CustomerDealJourneyEvent.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] = ALL, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _seed(db: Session) -> None:
    db.add(
        Customer(
            id=1,
            team_id=7,
            public_id="cus_a",
            account_name="Alpha",
            city="Shanghai",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.add(
        Customer(
            id=2,
            team_id=8,
            public_id="cus_other",
            account_name="Other",
            city="Shanghai",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.flush()
    db.add(
        Opportunity(
            id=20,
            team_id=7,
            customer_id=1,
            public_id="opp_20",
            opportunity_number="OPP-20",
            opportunity_name="POC",
            product_id=1,
            procurement_method_id=1,
            user_count=10,
            unit_price=Decimal("5000"),
            license_type="standard",
            purchase_type="new",
            expected_closing_date=date(2026, 12, 31),
            status=OpportunityStatus.FOLLOWING.value,
            total_amount=Decimal("420000"),
            owner_id="42",
            creator_id="42",
            current_stage_name="方案确认",
        )
    )
    db.flush()
    db.add(
        OpportunityStageSnapshot(
            id=100,
            team_id=7,
            opportunity_id=20,
            procurement_stage_template_id=1,
            stage_name="方案确认",
            win_probability=60,
            template_sort_order=2,
            template_code="proposal",
            snapshot_version=1,
            entered_at=datetime(2026, 12, 12, 10, 0, 0),
        )
    )
    db.add(
        Contract(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_id=20,
            contract_number="HT-1207",
            contract_name="POC 生产环境授权",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("340000"),
            total_paid_amount=Decimal("0"),
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("1000"),
            signing_date=date(2026, 12, 7),
            owner_id="7",
            creator_id="7",
        )
    )
    db.flush()
    db.add(
        PaymentPlan(
            id=200,
            team_id=7,
            contract_id=10,
            plan_number="PP-200",
            stage_name="一期",
            planned_amount=Decimal("340000"),
            due_date=date(2026, 12, 12),
            status=PaymentPlanStatus.OVERDUE,
        )
    )
    db.flush()
    db.add(
        PaymentRecord(
            id=300,
            team_id=7,
            payment_plan_id=200,
            actual_amount=Decimal("100000"),
            payment_date=date(2026, 12, 14),
            approval_phase="approved",
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            record_number="PR-300",
            creator_id="7",
            created_time=datetime(2026, 12, 14, 9, 0, 0),
        )
    )
    db.add(
        CustomerActivity(
            id=400,
            team_id=7,
            customer_id=1,
            title="线上会：验收标准要改",
            summary="法务 12-23 前反馈",
            activity_kind="meeting",
            source_content="...",
            occurred_at=datetime(2026, 12, 11, 14, 0, 0),
            owner_id="42",
            creator_id="42",
        )
    )
    db.add(
        CustomerActivity(
            id=401,
            team_id=8,
            customer_id=2,
            title="别的团队",
            summary="",
            activity_kind="phone",
            source_content="...",
            occurred_at=datetime(2026, 12, 16, 14, 0, 0),
            owner_id="42",
            creator_id="42",
        )
    )
    db.flush()
    db.add(
        FollowUpTask(
            id=500,
            team_id=7,
            customer_id=1,
            public_id="fut_500",
            owner_id="42",
            creator_id="42",
            title="给出部署方案",
            description="12-17 前",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 12, 17, 18, 0, 0),
            source_type="X",
            source_key="k",
            task_hash="h1",
        )
    )
    db.add(
        FollowUpTask(
            id=501,
            team_id=7,
            customer_id=1,
            public_id="fut_501",
            owner_id="42",
            creator_id="42",
            title="更新验收文档",
            status=FollowUpTaskStatus.COMPLETED,
            due_at=datetime(2026, 12, 10, 18, 0, 0),
            completed_at=datetime(2026, 12, 10, 11, 0, 0),
            source_type="X",
            source_key="k2",
            task_hash="h2",
        )
    )
    db.add(
        CustomerDealJourneyEvent(
            id=600,
            team_id=7,
            deal_journey_id=1,
            customer_id=1,
            event_type=DealJourneyEventType.OPPORTUNITY_WON,
            event_time=datetime(2026, 12, 9, 9, 0, 0),
            source_type="opportunity",
            summary="商机赢单",
            actor_id="42",
        )
    )
    db.add(
        CustomerDealJourneyEvent(
            id=601,
            team_id=7,
            deal_journey_id=1,
            customer_id=1,
            event_type=DealJourneyEventType.INVOICE_ISSUED,
            event_time=datetime(2026, 12, 8, 9, 0, 0),
            source_type="invoice_application",
            summary="发票已开具",
        )
    )
    db.commit()


CUSTOMER = EntityRef(ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha")


def test_customer_timeline_merges_every_source_newest_first_with_record_refs() -> None:
    db = _session()
    _seed(db)

    result = TimelineEngine().run(TimelineQuery(subject=CUSTOMER, since="2026-12-01", until="2026-12-31"), _ctx(db))

    kinds = [entry.kind for entry in result.entries]
    assert kinds == [
        "task",
        "payment",
        "stage",
        "payment_plan",
        "activity",
        "task",
        "journey_event",
        "journey_event",
        "contract",
    ]
    assert result.entries[0].title == "跟进任务到期：给出部署方案"
    assert result.entries[0].entity_ref is not None and result.entries[0].entity_ref.resource == "follow_up_task"
    assert result.entries[1].title.startswith("回款：PR-300") and "已确认" in result.entries[1].title
    assert result.entries[2].title == "商机阶段：方案确认"
    assert result.entries[2].entity_ref is not None and result.entries[2].entity_ref.public_id == "opp_20"
    assert result.entries[5].title == "完成跟进任务：更新验收文档"
    assert result.entries[-1].title == "合同签约：POC 生产环境授权"
    assert result.scope_clipped is False and result.truncated is False
    # Another team's activity for the same owner never shows up.
    assert all(entry.title != "别的团队" for entry in result.entries)


def test_finance_sources_are_clipped_and_named_without_the_permission() -> None:
    db = _session()
    _seed(db)

    result = TimelineEngine().run(
        TimelineQuery(subject=CUSTOMER, since="2026-12-01", until="2026-12-31"),
        _ctx(db, frozenset({"customer:view:all"})),
    )

    kinds = {entry.kind for entry in result.entries}
    assert kinds == {"activity", "task"}
    assert result.scope_clipped is True
    assert result.scope_clip_reason == "；".join(
        [
            "无 opportunity:view:own，已略去商机阶段与里程碑",
            "无 contract:view:own，已略去合同签约与作废",
            "无 payment:view:own，已略去回款计划、回款记录与回款里程碑",
            "无 invoice:view:own，已略去发票里程碑",
        ]
    )
    assert all(entry.title != "发票已开具" for entry in result.entries)


def test_own_scope_payment_permission_keeps_the_timeline_running_and_scopes_before_the_cap() -> None:
    db = _session()
    _seed(db)
    # A sales rep with payment:view:own (not :all): the scope predicate must be applied before the
    # per-source limit; after it, SQLAlchemy refuses the query and the whole timeline fails.
    own = frozenset(p if p != "payment:view:all" else "payment:view:own" for p in ALL)
    query = TimelineQuery(subject=CUSTOMER, since="2026-12-01", until="2026-12-31")

    owner = TimelineEngine().run(query, _ctx(db, own, user_id=7))
    assert {"payment", "payment_plan"} <= {entry.kind for entry in owner.entries}
    assert any("PP-200" in entry.title for entry in owner.entries)

    other = TimelineEngine().run(query, _ctx(db, own, user_id=42))
    # The only contract (and its plan) belongs to another owner: nothing of it leaks, and nothing crashes.
    assert not {"payment", "payment_plan"} & {entry.kind for entry in other.entries}
    assert all("PP-200" not in entry.title for entry in other.entries)


def test_opportunity_and_contract_subjects_scope_to_their_own_rows() -> None:
    db = _session()
    _seed(db)

    opp = TimelineEngine().run(
        TimelineQuery(
            subject=EntityRef(
                ref_id="eref_opportunity_opp_20", resource="opportunity", public_id="opp_20", display_name="POC"
            )
        ),
        _ctx(db),
    )
    assert {entry.kind for entry in opp.entries} >= {"stage", "contract", "payment"}
    assert all(
        entry.entity_ref is None or entry.entity_ref.public_id != "opp_20" or entry.kind == "stage"
        for entry in opp.entries
    )

    contract = TimelineEngine().run(
        TimelineQuery(
            subject=EntityRef(ref_id="eref_contract_10", resource="contract", public_id="10", display_name="POC"),
            limit=3,
        ),
        _ctx(db, frozenset({"contract:view:all", "payment:view:all"})),
    )
    # A contract inherits its customer's activities and tasks; they are the only follow-up rows it has.
    assert [entry.kind for entry in contract.entries] == ["task", "payment", "payment_plan"]
    assert contract.truncated is True


def test_invisible_subjects_are_denied_not_empty() -> None:
    db = _session()
    _seed(db)

    own = frozenset({"customer:view:own", "contract:view:own", "opportunity:view:own"})
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        TimelineEngine().run(TimelineQuery(subject=CUSTOMER), _ctx(db, own, user_id=99))
    assert excinfo.value.error.code == "PERMISSION_DENIED"

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        TimelineEngine().run(
            TimelineQuery(
                subject=EntityRef(ref_id="eref_contract_10", resource="contract", public_id="10", display_name="POC")
            ),
            _ctx(db, frozenset({"contract:view:own"})),
        )
    assert excinfo.value.error.code == "PERMISSION_DENIED"

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        TimelineEngine().run(
            TimelineQuery(
                subject=EntityRef(ref_id="eref_payment_1", resource="payment", public_id="1", display_name="x")
            ),
            _ctx(db),
        )
    assert excinfo.value.error.code == "QUERY_INVALID"


def test_business_journey_timeline_is_refused_with_the_customer_alternative() -> None:
    """Decision Q5=A (CRM-305): no journey timeline source; the refusal names the customer timeline instead."""
    db = _session()
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        TimelineEngine().run(
            TimelineQuery(
                subject=EntityRef(
                    ref_id="eref_business_journey_djy_1",
                    resource="business_journey",
                    public_id="djy_1",
                    display_name="宁德时代订阅",
                )
            ),
            _ctx(db),
        )
    assert excinfo.value.error.code == "QUERY_UNSUPPORTED"
    assert "业务旅程暂不支持时间线" in excinfo.value.error.message
    assert "客户的时间线" in excinfo.value.error.message
