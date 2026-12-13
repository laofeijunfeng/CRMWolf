"""Unit tests for BIAnalyticsOrchestrator, S1-S5 composition, AnalysisContext, and attribution."""
# ruff: noqa: RUF001

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentRecord
from app.services.agent.bi.orchestrator import (
    BIActionValidationError,
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    BIPlannerOutput,
    ProcessStepSnapshot,
    build_analysis_context,
    read_authorized_customer_activities,
    sanitize_attribution_text,
    validate_issued_clarification,
    validate_issued_refinement,
)
from app.services.agent.query.schemas import (
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    EntityRef,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.composer import AgentUIComposer
from app.services.agent.ui.schemas import (
    AnalysisContextBlock,
    ChartBlock,
    InteractionBlock,
    MetricGroupBlock,
    TableBlock,
    TextBlock,
)

if TYPE_CHECKING:
    from app.services.agent.bi.orchestrator import AnalysisContextState, AttributionActivityEvidence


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
        CustomerActivity.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(
    db: Session,
    *,
    team_id: int = 7,
    user_id: int = 42,
    permissions: frozenset[str] | None = None,
) -> AgentToolContext:
    perms = (
        permissions
        if permissions is not None
        else frozenset({"customer:view:all", "contract:view:all", "opportunity:view:all", "payment:view:all"})
    )
    return AgentToolContext(
        db=db,
        team_id=team_id,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=perms,
        workflow_id="wf_bi_orch_test",
        deadline_at=time.monotonic() + 10,
    )


def _seed_bi_data(db: Session) -> tuple[Customer, Customer]:
    cust_a = Customer(
        id=1,
        public_id="cust_alpha",
        team_id=7,
        owner_id="42",
        creator_id="42",
        account_name="阿尔法科技",
        industry="软件",
        city="上海",
    )
    cust_b = Customer(
        id=2,
        public_id="cust_beta",
        team_id=7,
        owner_id="99",
        creator_id="99",
        account_name="贝塔制造",
        industry="制造",
        city="深圳",
    )
    db.add_all([cust_a, cust_b])
    db.flush()
    db.add_all(
        [
            Contract(
                id=101,
                team_id=7,
                customer_id=1,
                opportunity_id=10,
                contract_number="HT-2026-01",
                contract_name="阿尔法年度订阅",
                total_amount=Decimal("200000.00"),
                total_paid_amount=Decimal("50000.00"),
                status=ContractStatus.EFFECTIVE,
                signing_date=date(2026, 2, 10),
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("20000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 10, 10, 0, 0),
            ),
            Contract(
                id=102,
                team_id=7,
                customer_id=2,
                opportunity_id=11,
                contract_number="HT-2026-02",
                contract_name="贝塔二期扩容",
                total_amount=Decimal("100000.00"),
                total_paid_amount=Decimal("30000.00"),
                status=ContractStatus.EFFECTIVE,
                signing_date=date(2026, 3, 12),
                user_count=10,
                license_type="standard",
                standard_unit_price=Decimal("10000"),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 3, 12, 10, 0, 0),
            ),
            Contract(
                id=103,
                team_id=7,
                customer_id=1,
                opportunity_id=12,
                contract_number="HT-2026-03",
                contract_name="阿尔法增购",
                total_amount=Decimal("50000.00"),
                total_paid_amount=Decimal("0.00"),
                status=ContractStatus.SIGNED,
                signing_date=date(2026, 3, 20),
                user_count=5,
                license_type="standard",
                standard_unit_price=Decimal("10000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 3, 20, 10, 0, 0),
            ),
            CustomerActivity(
                id=501,
                team_id=7,
                customer_id=1,
                creator_id="42",
                owner_id="42",
                activity_kind="FOLLOW_UP",
                occurred_at=datetime(2026, 3, 18, 15, 0, 0),
                summary="客户财务表示二期预算审批延迟到下月。",
                source_content="客户财务表示二期预算审批延迟到下月。",
            ),
            CustomerActivity(
                id=502,
                team_id=7,
                customer_id=2,
                creator_id="99",
                owner_id="99",
                activity_kind="FOLLOW_UP",
                occurred_at=datetime(2026, 3, 19, 11, 0, 0),
                summary="贝塔制造技术评审阻塞，待补充安全合规文档。",
                source_content="贝塔制造技术评审阻塞，待补充安全合规文档。",
            ),
        ]
    )
    db.commit()
    return cust_a, cust_b


class _FakePlanner:
    def __init__(self, output: BIPlannerOutput) -> None:
        self._output = output
        self.calls: int = 0

    async def plan(self, db: Session, **kwargs) -> BIPlannerOutput:
        self.calls += 1
        return self._output


class _FakeSynthesizer:
    def __init__(self, text: str) -> None:
        self._text = text
        self.received_activities: list[AttributionActivityEvidence] = []

    async def synthesize(
        self,
        db: Session,
        *,
        team_id: int,
        question: str,
        focus: str | None,
        activities: list[AttributionActivityEvidence],
    ) -> str:
        self.received_activities = list(activities)
        return sanitize_attribution_text(self._text)


@pytest.mark.asyncio
async def test_s1_metric_group_and_s4_refinement_lifecycle():
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-02-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        projection=["contract_total_amount"],
    )
    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec)),
    )
    result = await orchestrator.handle_question(
        text="2到3月合同总额多少",
        tool_context=_ctx(db),
        conversation_id=101,
    )
    assert result.kind == "analytics"
    assert result.analytics_result is not None
    assert result.analysis_context is not None
    assert len(result.suggested_actions) >= 1

    composed = AgentUIComposer().compose_bi_result(result)
    assert any(isinstance(b, AnalysisContextBlock) for b in composed.body.blocks)
    metric_blocks = [b for b in composed.body.blocks if isinstance(b, MetricGroupBlock)]
    assert len(metric_blocks) == 1
    assert metric_blocks[0].provenance is not None
    assert metric_blocks[0].provenance.verify_route is not None
    assert metric_blocks[0].metrics[0].value.value == 350000.0

    # Validate issued refinement lifecycle: valid -> expired / wrong user / already consumed
    first_action = result.suggested_actions[0]
    record = result.issued_refinements[first_action.action_id]
    validated = validate_issued_refinement(record, conversation_id=101, team_id=7, user_id=42)
    assert validated.action_id == first_action.action_id

    with pytest.raises(BIActionValidationError) as invalid_exc:
        validate_issued_refinement(record, conversation_id=101, team_id=7, user_id=999)
    assert invalid_exc.value.code == "ACTION_INVALID"

    expired = record.model_copy(update={"expires_at": (datetime.now(UTC) - timedelta(seconds=5)).isoformat()})
    with pytest.raises(BIActionValidationError) as expired_exc:
        validate_issued_refinement(expired, conversation_id=101, team_id=7, user_id=42)
    assert expired_exc.value.code == "ACTION_EXPIRED"

    consumed = record.model_copy(update={"consumed_at": datetime.now(UTC).isoformat()})
    with pytest.raises(BIActionValidationError) as consumed_exc:
        validate_issued_refinement(consumed, conversation_id=101, team_id=7, user_id=42)
    assert consumed_exc.value.code == "ACTION_ALREADY_CONSUMED"


@pytest.mark.asyncio
async def test_s2_trend_line_chart_and_entity_table_projection():
    db = _make_session()
    _seed_bi_data(db)
    composer = AgentUIComposer()
    orchestrator = BIAnalyticsOrchestrator()

    # S2a: monthly trend -> ChartBlock(kind="line")
    trend_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-01-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        time_field="signing_date",
        time_grain="month",
        chart_hint="line",
        projection=["contract_total_amount"],
    )
    trend_res = await orchestrator.execute_spec(spec=trend_spec, tool_context=_ctx(db), conversation_id=102)
    trend_ui = composer.compose_bi_result(trend_res)
    charts = [b for b in trend_ui.body.blocks if isinstance(b, ChartBlock)]
    assert len(charts) == 1
    assert charts[0].chart_type == "line"
    assert charts[0].provenance is not None

    # S2b: entity-grouped -> TableBlock with clickable entity_ref
    entity_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-01-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        group_by=["customer"],
        top_n=10,
        projection=["customer", "contract_total_amount"],
    )
    entity_res = await orchestrator.execute_spec(spec=entity_spec, tool_context=_ctx(db), conversation_id=102)
    entity_ui = composer.compose_bi_result(entity_res)
    tables = [b for b in entity_ui.body.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1
    assert any(cell.entity_ref is not None for row in tables[0].rows for cell in row.cells)


@pytest.mark.asyncio
async def test_s3_attribution_permission_scoping_sanitization_and_process_steps():
    db = _make_session()
    _seed_bi_data(db)

    # Verify strict customer:view:own scoping in read_authorized_customer_activities
    refs = [
        EntityRef(ref_id="eref_cust_1", resource="customer", public_id="cust_alpha", display_name="阿尔法科技"),
        EntityRef(ref_id="eref_cust_2", resource="customer", public_id="cust_beta", display_name="贝塔制造"),
    ]
    own_evidence = read_authorized_customer_activities(
        db,
        team_id=7,
        user_id=42,
        permission_codes=frozenset({"customer:view:own"}),
        customer_refs=refs,
    )
    assert len(own_evidence) == 1
    assert own_evidence[0].customer_ref.public_id == "cust_alpha"

    none_evidence = read_authorized_customer_activities(
        db,
        team_id=7,
        user_id=42,
        permission_codes=frozenset(),
        customer_refs=refs,
    )
    assert none_evidence == []

    # Run full S3 attribution with on_step callback and internal-ID sanitization
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-02-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        projection=["contract_total_amount"],
    )
    synth = _FakeSynthesizer("阿尔法科技（cust_alpha / eref_123）因财务审批延迟导致签约节奏放缓。")
    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="attribution", query_spec=spec, attribution_focus="签约下滑原因")),
        synthesizer=synth,
    )
    emitted: list[list[ProcessStepSnapshot]] = []

    async def _on_step(steps: list[ProcessStepSnapshot]) -> None:
        emitted.append(steps)

    result = await orchestrator.handle_question(
        text="为什么最近合同金额下降了",
        tool_context=_ctx(db),
        conversation_id=103,
        on_step=_on_step,
    )
    assert result.kind == "analytics"
    assert len(emitted) >= 3
    assert emitted[-1][-1].status == "COMPLETED"
    assert result.attribution_text is not None
    assert "cust_alpha" not in result.attribution_text
    assert "eref_123" not in result.attribution_text
    assert len(synth.received_activities) == 2

    composed = AgentUIComposer().compose_bi_result(result)
    assert any(isinstance(b, TableBlock) for b in composed.body.blocks)
    assert any(isinstance(b, TextBlock) and "审批延迟" in b.text for b in composed.body.blocks)


def test_s4_analysis_context_inheritance_and_s5_clarification_validation():
    spec_1 = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="gte", value="2026-01-01")],
        projection=["contract_total_amount"],
    )
    ctx_1: AnalysisContextState = build_analysis_context(
        spec_1,
        locked_definitions={"performance": "合同金额"},
    )
    assert all(item.origin == "current" for item in ctx_1.items)
    assert ctx_1.locked_definitions["performance"] == "合同金额"

    spec_2 = spec_1.model_copy(update={"group_by": ["status"]})
    ctx_2 = build_analysis_context(spec_2, previous=ctx_1)
    assert ctx_2.locked_definitions["performance"] == "合同金额"
    origins = {item.target: item.origin for item in ctx_2.items}
    assert origins["metric"] == "inherited"
    assert origins["dimension"] == "current"


@pytest.mark.asyncio
async def test_s5_clarification_interaction_block_and_validation():
    db = _make_session()
    opt_a_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="gte", value="2026-01-01")],
        projection=["contract_total_amount"],
    )
    opt_b_spec = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="paid_amount", operator="sum", field="amount")],
        filters=[CRMFilter(field="payment_date", operator="gte", value="2026-01-01")],
        projection=["paid_amount"],
    )
    clarify_plan = BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title="确认业绩口径",
            prompt="“业绩”可按不同业务口径统计，请选择您要查看的口径：",
            options=[
                BIClarificationOption(
                    value="contract_amount",
                    label="合同签约金额",
                    description="按已签约合同总金额统计",
                    locked_definition="合同签约金额",
                    query_spec=opt_a_spec,
                ),
                BIClarificationOption(
                    value="paid_amount",
                    label="已确认回款金额",
                    description="按实际已确认回款统计",
                    locked_definition="已确认回款金额",
                    query_spec=opt_b_spec,
                ),
            ],
        ),
    )
    orchestrator = BIAnalyticsOrchestrator(planner=_FakePlanner(clarify_plan))
    result = await orchestrator.handle_question(
        text="看看今年业绩怎么样",
        tool_context=_ctx(db),
        conversation_id=104,
    )
    assert result.kind == "clarification"
    assert result.interaction_block is not None
    assert isinstance(result.interaction_block, InteractionBlock)
    assert result.interaction_block.interaction_type == "choice"
    assert result.interaction_block.business_action == "bi_clarify"
    assert result.interaction_block.state == "ACTIVE"
    assert result.interaction_block.submit_action_id is not None
    assert result.issued_clarification is not None

    composed = AgentUIComposer().compose_bi_clarification(result)
    assert any(isinstance(b, InteractionBlock) for b in composed.body.blocks)

    record = result.issued_clarification
    validated, option = validate_issued_clarification(
        record,
        value="contract_amount",
        conversation_id=104,
        team_id=7,
        user_id=42,
    )
    assert validated.submit_action_id == record.submit_action_id
    assert option.locked_definition == "合同签约金额"

    with pytest.raises(BIActionValidationError) as bad_val:
        validate_issued_clarification(record, value="unknown", conversation_id=104, team_id=7, user_id=42)
    assert bad_val.value.code == "ACTION_INVALID"
