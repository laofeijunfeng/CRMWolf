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
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.bi.answer_contract import BIRequest, BIRequestTarget
from app.services.agent.bi.attribution_evidence import OVERDUE_EMPTY_TEXT, STATUS_TITLE
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.bi.orchestrator import (
    BIActionValidationError,
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    BIOrchestrationResult,
    BIPlannerOutput,
    ProcessStepSnapshot,
    _clarification_description,
    build_analysis_context,
    read_authorized_customer_activities,
    sanitize_attribution_text,
    validate_issued_clarification,
    validate_issued_refinement,
)
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    CRMAnalyticsResult,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    EntityRef,
    ProvenanceMetadata,
    QueryError,
    VerifyRoute,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.composer import AgentUIComposer
from app.services.agent.ui.schemas import (
    AnalysisContextBlock,
    ChartBlock,
    InteractionBlock,
    MetricGroupBlock,
    NoticeBlock,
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
    def __init__(self, output: BIPlannerOutput, *, request: BIRequest | None = None) -> None:
        if request is None:
            if output.mode == "attribution":
                raise ValueError("Attribution fixtures require an explicit BI request purpose")
            request = BIRequest(
                purpose="clarify" if output.mode == "clarify" else "report",
                targets=[BIRequestTarget.from_spec(output.query_spec)] if output.query_spec is not None else [],
            )
        self._request = request
        self._output = output
        self.calls: int = 0

    async def extract_request(self, db: Session, **kwargs) -> BIRequest:
        return self._request

    async def plan(self, db: Session, **kwargs) -> BIPlannerOutput:
        self.calls += 1
        return self._output


class _FakeSynthesizer:
    def __init__(self, text: str) -> None:
        self._text = text
        self.received_activities: list[AttributionActivityEvidence] = []
        self.calls = 0

    async def synthesize(
        self,
        db: Session,
        *,
        team_id: int,
        question: str,
        focus: str | None,
        activities: list[AttributionActivityEvidence],
        deadline_at: float | None = None,
    ) -> str:
        self.calls += 1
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


def _payment_series(
    key: str, metric_key: str, label: str, role: str, value_format: str, values: list[Decimal], comparison_kind=None
) -> AggregateSeries:
    return AggregateSeries(
        key=key,
        label=label,
        metric_key=metric_key,
        value_format=value_format,
        role=role,
        comparison_kind=comparison_kind,
        buckets=[
            AggregateBucket(key=month, label=month, value=value, display=f"{value}")
            for month, value in zip(["2026-01", "2026-02", "2026-03"], values, strict=True)
        ],
    )


def _payment_result(metrics: list[CRMMetric], series: list[AggregateSeries]) -> BIOrchestrationResult:
    return BIOrchestrationResult(
        kind="analytics",
        analytics_result=CRMAnalyticsResult(
            query_id="q_payment",
            resource="payment",
            status="SUCCESS",
            executed_query=CRMQuerySpec(
                resource="payment",
                projection=[metric.key for metric in metrics],
                metrics=metrics,
                filters=[CRMFilter(field="created_time", operator="between", value=["2026-01-01", "2026-03-31"])],
                time_grain="month",
                compare_period="previous_period",
            ),
            series=series,
            provenance=ProvenanceMetadata(
                metric_definition="test",
                time_window=None,
                scope_label="团队全部数据",
                scope_clipped=False,
                verify_route=VerifyRoute(name="Payments"),
            ),
        ),
    )


def test_s3_ratio_and_amount_metrics_are_tabulated_not_plotted_on_one_axis():
    composer = AgentUIComposer()
    rate_metric = CRMMetric(key="payment_rate", operator="sum", field="actual_amount")
    amount_metric = CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")
    rate = _payment_series(
        "payment_rate", "payment_rate", "回款率", "primary", "ratio", [Decimal("0.5"), Decimal("0.6"), Decimal("0.4")]
    )
    amount = _payment_series(
        "confirmed_payment_amount",
        "confirmed_payment_amount",
        "已确认回款金额",
        "primary",
        "money",
        [Decimal(100), Decimal(120), Decimal(80)],
    )
    rate_cmp = _payment_series(
        "payment_rate__previous_period",
        "payment_rate",
        "回款率（对比）",
        "comparison",
        "ratio",
        [Decimal("0.7"), Decimal("0.5"), Decimal("0.6")],
        "previous_period",
    )
    amount_cmp = _payment_series(
        "confirmed_payment_amount__previous_period",
        "confirmed_payment_amount",
        "已确认回款金额（对比）",
        "comparison",
        "money",
        [Decimal(90), Decimal(110), Decimal(70)],
        "previous_period",
    )

    # A ratio and an amount cannot share one y axis: every series is tabulated instead.
    mixed_ui = composer.compose_bi_result(
        _payment_result([rate_metric, amount_metric], [rate, amount, rate_cmp, amount_cmp])
    )
    assert not any(isinstance(b, ChartBlock) for b in mixed_ui.body.blocks)
    table = next(b for b in mixed_ui.body.blocks if isinstance(b, TableBlock))
    assert [column.label for column in table.columns] == [
        "分组",
        "回款率",
        "已确认回款金额",
        "回款率（对比）",
        "已确认回款金额（对比）",
    ]
    assert len(table.rows) == 3

    single_ui = composer.compose_bi_result(_payment_result([rate_metric], [rate, rate_cmp]))
    chart = next(b for b in single_ui.body.blocks if isinstance(b, ChartBlock))
    assert [series.key for series in chart.series] == ["payment_rate", "payment_rate__previous_period"]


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

    # Noncomparative customer context still uses authorized evidence and sanitizes synthesis.
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-02-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        projection=["contract_total_amount"],
    )
    synth = _FakeSynthesizer("阿尔法科技（cust_alpha / eref_123）的跟进记录显示财务审批延迟。")
    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(mode="attribution", query_spec=spec, attribution_focus="合同跟进背景"),
            request=BIRequest(purpose="customer_context", targets=[BIRequestTarget.from_spec(spec)]),
        ),
        synthesizer=synth,
    )
    emitted: list[list[ProcessStepSnapshot]] = []

    async def _on_step(steps: list[ProcessStepSnapshot]) -> None:
        emitted.append(steps)

    result = await orchestrator.handle_question(
        text="结合客户跟进记录，说明最近合同的签约背景",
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
    assert synth.calls == 1
    assert {e.customer_ref.public_id: e.summary for e in synth.received_activities} == {
        "cust_alpha": "客户财务表示二期预算审批延迟到下月。",
        "cust_beta": "贝塔制造技术评审阻塞，待补充安全合规文档。",
    }

    composed = AgentUIComposer().compose_bi_result(result)
    assert any(isinstance(b, TableBlock) for b in composed.body.blocks)
    assert any(isinstance(b, TextBlock) and "审批延迟" in b.text for b in composed.body.blocks)


@pytest.mark.asyncio
async def test_s3_comparative_request_blocks_synthesis_when_planner_omits_comparison(monkeypatch):
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        projection=["contract_total_amount"],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-03-01", "2026-03-31"])],
    )
    request = BIRequest(
        purpose="attribution",
        targets=[
            BIRequestTarget(
                metric_keys=["contract_total_amount"],
                filters=spec.filters,
                time_field="signing_date",
                compare_period="mom",
            ),
        ],
    )

    def unexpected_activity_read(*args, **kwargs):
        pytest.fail("An unaligned customer breakdown must not trigger activity reads")

    monkeypatch.setattr(
        "app.services.agent.bi.orchestrator.read_authorized_customer_activities",
        unexpected_activity_read,
    )
    synth = _FakeSynthesizer("客户财务审批推迟导致签约下降。")
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec), request=request),
        synthesizer=synth,
    ).handle_question(
        text="三月合同金额为什么比二月下降，哪些客户有贡献？",
        tool_context=_ctx(db),
        conversation_id=103,
    )

    assert result.kind == "analytics"
    assert synth.calls == 0
    assert result.attribution_text is None
    blocks = AgentUIComposer().compose_bi_result(result).body.blocks
    assert any(isinstance(b, NoticeBlock) and b.tone == "warning" and "贡献" in b.text for b in blocks)


@pytest.mark.asyncio
@pytest.mark.parametrize("reject_overdue", [False, True], ids=["both-queries", "overdue-rejected"])
async def test_payment_rate_attribution_gives_evidence_and_never_a_cause(reject_overdue, monkeypatch):
    db = _make_session()
    _seed_bi_data(db)
    for i, (contract_id, owner, paid_at, amount) in enumerate([
        (101, "42", date(2026, 2, 18), "300000"),
        (102, "99", date(2026, 3, 18), "180000"),
    ], start=1):
        db.add(PaymentPlan(
            id=i, team_id=7, contract_id=contract_id, plan_number=f"PP-{i}", stage_name="首期",
            planned_amount=Decimal(amount), due_date=paid_at, status=PaymentPlanStatus.COMPLETED,
        ))
        db.flush()
        db.add(PaymentRecord(
            id=i, team_id=7, payment_plan_id=i, actual_amount=Decimal(amount), payment_date=paid_at,
            confirmation_status=PaymentConfirmationStatus.CONFIRMED, record_number=f"PR-{i}",
            creator_id=owner, created_time=datetime.combine(paid_at, datetime.min.time()),
        ))
    db.commit()
    spec = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        projection=["payment_rate"],
        filters=[CRMFilter(field="created_time", operator="between", value=["2026-03-01", "2026-03-31"])],
        time_field="created_time",
        time_grain="month",
        compare_period="mom",
    )

    class Executor(BIAnalyticsExecutor):
        async def execute(self, query, context):
            if query.group_by and reject_overdue:
                raise CRMQueryExecutionError(QueryError(
                    code="PERMISSION_DENIED", message="overdue customers not authorized", retryable=False,
                ))
            return await super().execute(query, context)

    synth = _FakeSynthesizer("贝塔制造的预算审批导致回款率下降。")
    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(mode="attribution", query_spec=spec),
            request=BIRequest(purpose="attribution", targets=[BIRequestTarget.from_spec(spec)]),
        ),
        executor=Executor(),
        synthesizer=synth,
    )
    emitted = []

    async def on_step(steps):
        emitted.append(list(steps))

    result = await orchestrator.handle_question(
        text="按创建时间看三月回款率为什么比二月低，哪些客户有贡献？",
        tool_context=_ctx(db), conversation_id=107, on_step=on_step,
    )
    blocks = AgentUIComposer().compose_bi_result(result).body.blocks
    assert result.evidence is not None
    # The rate is answered as a table against the previous month, in points, all from the server.
    trend = next(b for b in blocks if isinstance(b, TableBlock) and b.id == "b_table_1")
    assert [(col.key, col.label) for col in trend.columns] == [
        ("dim", "月份"), ("payment_rate", "本期回款率"),
        ("payment_rate__mom", "上期回款率"), ("payment_rate__delta", "变化"),
    ]
    assert [
        (cell.column_key, cell.value.value if cell.value.kind == "number" else cell.value.display)
        for cell in trend.rows[0].cells
    ] == [("dim", "2026-03"), ("payment_rate", 1.2), ("payment_rate__mom", 1.5), ("payment_rate__delta", "-30.0pt")]
    status = next(b for b in blocks if isinstance(b, NoticeBlock) and b.id == "b_notice_bi_status_1")
    assert status.title == STATUS_TITLE and status.tone == "info"
    # A decline is never explained: no synthesis, no activity-based text, no contribution claim.
    assert synth.calls == 0 and result.attribution_text is None
    assert not any(isinstance(b, TextBlock) for b in blocks)
    assert not any(isinstance(b, NoticeBlock) and "贡献" in b.text for b in blocks)
    statuses = {s["key"]: s["status"] for s in result.process_steps}
    assert statuses["evidence_trend"] == "COMPLETED" and statuses["attribution"] == "SKIPPED"
    assert next(s for s in emitted[-1] if s.key == "attribution").status == "SKIPPED"
    assert not any(b.type == "table" and b.id == "b_table_1_supplement" for b in blocks)  # no overdue plans seeded
    if reject_overdue:
        assert statuses["evidence_overdue"] == "FAILED"
        assert next(s for s in emitted[-1] if s.key == "evidence_overdue").status == "FAILED"
        assert any(isinstance(b, NoticeBlock) and "逾期未回款金额" in (b.title or "") for b in blocks)
        assert not any(isinstance(b, NoticeBlock) and b.text == OVERDUE_EMPTY_TEXT for b in blocks)
    else:
        assert statuses["evidence_overdue"] == "COMPLETED"
        assert any(isinstance(b, NoticeBlock) and b.text == OVERDUE_EMPTY_TEXT for b in blocks)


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
        metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
        filters=[CRMFilter(field="payment_date", operator="gte", value="2026-01-01")],
        projection=["confirmed_payment_amount"],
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


def test_theme_catalog_prompt_exposes_derived_metric_numerator_fields():
    from app.services.agent.bi.orchestrator import _theme_catalog_prompt
    from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY

    catalog = _theme_catalog_prompt(DEFAULT_SEMANTIC_REGISTRY, frozenset({"contract:view:all", "payment:view:all"}))
    payment_theme = next(item for item in catalog if item["resource"] == "payment")
    payment_rate = next(item for item in payment_theme["derived_metrics"] if item["key"] == "payment_rate")
    assert payment_rate["operator"] == "sum"
    assert payment_rate["field"] == "actual_amount"
    assert payment_rate["group_by_allowed"] is False
    assert "created_time" in payment_rate["allowed_time_fields"]


def test_sanitize_bi_query_spec_repairs_derived_metric_and_projection_drift():
    from app.services.agent.bi.orchestrator import sanitize_bi_query_spec
    from app.services.agent.query.policy import QueryPolicyValidator

    db = _make_session()
    drifted = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="payment_rate", operator="count", field=None)],
        filters=[CRMFilter(field="payment_date", operator="between", value=["2026-10-16", "2026-12-14"])],
        group_by=["contract.customer"],
        projection=["id"],
        time_field="payment_date",
        compare_period="previous_period",
    )
    repaired = sanitize_bi_query_spec(drifted)
    assert repaired.metrics[0].operator == "sum"
    assert repaired.metrics[0].field == "actual_amount"
    assert repaired.group_by == []
    assert repaired.time_field == "created_time"
    assert repaired.filters[0].field == "created_time"
    assert repaired.projection == ["payment_rate"]
    QueryPolicyValidator().validate(repaired, _ctx(db))


def test_sanitize_bi_query_spec_adds_top_n_for_entity_group_by_and_clears_orphan_time_field():
    from app.services.agent.bi.orchestrator import sanitize_bi_query_spec
    from app.services.agent.query.policy import QueryPolicyValidator

    db = _make_session()
    drifted = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
        filters=[CRMFilter(field="payment_date", operator="between", value=["2026-01-01", "2026-12-14"])],
        group_by=["contract.customer"],
        projection=["id"],
        time_field="payment_date",
    )
    repaired = sanitize_bi_query_spec(drifted)
    assert repaired.top_n == 10
    assert repaired.time_field is None
    assert repaired.projection == ["contract.customer", "confirmed_payment_amount"]
    QueryPolicyValidator().validate(repaired, _ctx(db))


def _clarify_plan(title: str = "确认业绩口径") -> BIPlannerOutput:
    q1 = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        projection=["contract_total_amount"],
    )
    payment = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
        filters=[CRMFilter(field="payment_date", operator="between", value=["2026-02-01", "2026-02-28"])],
        projection=["confirmed_payment_amount"],
    )
    return BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title=title,
            prompt="“业绩”可按不同业务口径统计，请选择您要查看的口径：",
            options=[
                BIClarificationOption(
                    value="contract_amount", label="合同签约金额", description="按已签约合同总金额统计",
                    locked_definition="合同签约金额", query_spec=q1,
                ),
                BIClarificationOption(
                    value="paid_amount", label="已确认回款金额", description="按实际已确认回款统计",
                    locked_definition="已确认回款金额", query_spec=payment,
                ),
            ],
        ),
    )


@pytest.mark.asyncio
async def test_s5_clarification_drops_prior_context_and_states_time_range():
    db = _make_session()
    _seed_bi_data(db)
    previous = build_analysis_context(
        CRMQuerySpec(
            resource="payment",
            metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            filters=[CRMFilter(field="payment_date", operator="between", value=["2026-01-01", "2026-03-31"])],
            projection=["contract_total_amount"],
        ),
    )
    orchestrator = BIAnalyticsOrchestrator(planner=_FakePlanner(_clarify_plan()))
    result = await orchestrator.handle_question(
        text="看看本季度业绩", tool_context=_ctx(db), conversation_id=105,
        previous_context=previous,
    )
    assert result.kind == "clarification"
    assert result.analysis_context is None
    assert result.interaction_block is not None and result.issued_clarification is not None
    assert result.issued_clarification.base_context == previous

    composed = AgentUIComposer().compose_bi_result(result)
    assert not any(isinstance(b, AnalysisContextBlock) for b in composed.body.blocks)
    assert composed.body.metadata.analysis_context_chips is None
    card = next(b for b in composed.body.blocks if isinstance(b, InteractionBlock))
    assert card.hint == (
        "单选，点击即查。各口径的时间范围见选项说明；上一轮的筛选条件不会带入本次查询。"
    )
    assert [opt.description for opt in card.options] == [
        "按已签约合同总金额统计；时间范围 2026-01-01~03-31",
        "按实际已确认回款统计；时间范围 2026-02-01~02-28",
    ]
    assert result.issued_clarification.title == card.hint
    # The authenticated card survives the wire audit unchanged.
    from app.services.agent.ui._bi_evidence import authenticated_bi_clarification

    assert authenticated_bi_clarification(result) == card.model_dump(mode="json")


@pytest.mark.asyncio
async def test_s5_clarification_shares_one_time_range_in_hint():
    db = _make_session()
    _seed_bi_data(db)
    plan = _clarify_plan()
    assert plan.clarification is not None
    q1 = plan.clarification.options[0].query_spec
    other = plan.clarification.options[1].model_copy(update={
        "query_spec": q1.model_copy(update={"resource": "contract"}),
    })
    plan = BIPlannerOutput(
        mode="clarify",
        clarification=plan.clarification.model_copy(update={"options": [plan.clarification.options[0], other]}),
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan)).handle_question(
        text="看看本季度业绩", tool_context=_ctx(db), conversation_id=106,
    )
    assert result.interaction_block is not None
    assert result.interaction_block.hint == (
        "单选，点击即查。时间范围 2026-01-01~03-31；上一轮的筛选条件不会带入本次查询。"
    )
    assert [opt.description for opt in result.interaction_block.options] == [
        "按已签约合同总金额统计", "按实际已确认回款统计",
    ]


@pytest.mark.asyncio
async def test_unregistered_metric_target_fails_closed_and_names_item():
    db = _make_session()
    _seed_bi_data(db)
    plan = BIPlannerOutput(
        mode="query",
        query_spec=CRMQuerySpec(
            resource="contract",
            metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
            projection=["contract_total_amount"],
        ),
    )
    request = BIRequest(
        purpose="report",
        targets=[BIRequestTarget(
            metric_keys=["大合同金额占比", "contract_total_amount"],
            filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        )],
        unresolved=[{"phrase": "大合同金额占比", "reason": "unregistered_metric"}],
    )
    orchestrator = BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request))
    result = await orchestrator.handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=107,
    )
    assert result.analytics_result is None
    assert [(item.item, item.reason) for item in result.unanswered] == [
        ("大合同金额占比", "unregistered_metric"),
    ]
    composed = AgentUIComposer().compose_bi_result(result)
    assert not any(isinstance(b, MetricGroupBlock) for b in composed.body.blocks)
    # Nothing was answered and the concept is the only item: the status names it directly (M3).
    notice = next(b for b in composed.body.blocks if isinstance(b, NoticeBlock))
    assert notice.id == "b_notice_bi_status_1"
    assert notice.title == "这项没有回答：大合同金额占比"
    assert notice.text == "没有登记「大合同金额占比」这个指标或它的计算规则，所以没有给出数字。"
    assert "这项没有回答：大合同金额占比" in composed.content
    # A forged or altered notice is withheld by the wire audit.
    from app.services.agent.ui._bi_evidence import audit_bi_blocks

    forged = [notice.model_dump(mode="json")]
    forged[0]["title"] = "没有回答：合同总额"
    retained, limitations = audit_bi_blocks(result, forged)
    # The forged block is replaced by the server-rebuilt one, never displayed as sent.
    trusted = [block for block in retained if block["id"].startswith("b_notice_bi_status_")]
    assert [block["title"] for block in trusted] == ["这项没有回答：大合同金额占比"]
    assert "没有回答：合同总额" not in str(retained)
    assert "部分展示数据无法与对应查询结果核对，已不予展示。" in limitations


@pytest.mark.asyncio
async def test_unresolved_phrase_must_come_from_the_question_and_skip_answered_items():
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        projection=["contract_total_amount"],
    )
    request = BIRequest(
        purpose="report",
        targets=[BIRequestTarget.from_spec(spec)],
        unresolved=[
            {"phrase": "客户健康度分数", "reason": "unregistered_metric"},
            {"phrase": "健康度", "reason": "unregistered_metric"},
            {"phrase": "合同金额", "reason": "unclear_condition"},
        ],
    )
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec), request=request),
    ).handle_question(
        text="本季度合同金额和客户健康度分数", tool_context=_ctx(db), conversation_id=108,
    )
    assert result.analytics_result is not None
    # Only the unmet item survives: not an invented phrase, not the answered metric description.
    assert [(item.item, item.reason) for item in result.unanswered] == [
        ("客户健康度分数", "unregistered_metric"),
    ]
    assert result.limitations == ()


@pytest.mark.asyncio
async def test_unnamed_unregistered_target_still_disclosed_as_limitation():
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        projection=["contract_total_amount"],
    )
    request = BIRequest(
        purpose="report",
        targets=[
            BIRequestTarget.from_spec(spec),
            BIRequestTarget(
                metric_keys=["big_contract_ratio", "contract_total_amount"],
                filters=spec.filters,
            ),
        ],
        unresolved=[{"phrase": "客户流失率", "reason": "unregistered_metric"}],
    )
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec), request=request),
    ).handle_question(
        text="本季度合同金额、大合同占比和客户流失率", tool_context=_ctx(db), conversation_id=109,
    )
    assert result.analytics_result is not None
    assert [item.item for item in result.unanswered] == ["客户流失率"]
    # The dropped-but-unnamed target cannot disappear silently: the answer status counts it.
    assert result.answer_status is not None
    assert (result.answer_status.answered, result.answer_status.unanswered, result.answer_status.unnamed) == (1, 1, 1)
    assert not any("部分要求没有可用的登记口径" in text for text in result.limitations)


@pytest.mark.asyncio
async def test_answered_measure_double_listed_in_unresolved_is_not_reported_unanswered():
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        projection=["contract_total_amount"],
    )
    request = BIRequest(
        purpose="report",
        targets=[BIRequestTarget.from_spec(spec)],
        unresolved=[{"phrase": "一季度合同金额", "reason": "unclear_condition"}],
    )
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec), request=request),
    ).handle_question(
        text="一季度合同金额是多少", tool_context=_ctx(db), conversation_id=110,
    )
    assert result.analytics_result is not None
    assert result.unanswered == ()
    # A phrase that only repeats an answered measure is not an unmet requirement.
    assert not any("部分要求没有可用的登记口径" in text for text in result.limitations)


def test_clarification_description_reserves_room_for_the_time_range():
    long_option = BIClarificationOption(
        value="signed", label="有效合同签约额", description="说明" * 150, locked_definition="有效合同签约额",
        query_spec=CRMQuerySpec(
            resource="contract",
            metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            projection=["contract_total_amount"],
        ),
    )
    text = _clarification_description(long_option, (date(2026, 1, 1), date(2026, 3, 31)), per_option=True)
    assert text is not None and len(text) <= 300
    assert text.endswith("时间范围 2026-01-01~03-31")
    assert _clarification_description(long_option, None, per_option=True) == "说明" * 150


@pytest.mark.asyncio
async def test_clarification_hint_discloses_filters_inherited_from_prior_context():
    db = _make_session()
    _seed_bi_data(db)
    prior_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"]),
            CRMFilter(field="status", operator="eq", value=ContractStatus.EFFECTIVE),
        ],
        projection=["contract_total_amount"],
    )
    previous = build_analysis_context(prior_spec)
    inherited = _clarify_plan().clarification
    assert inherited is not None
    option = inherited.options[0].model_copy(update={"query_spec": prior_spec})
    plan = BIPlannerOutput(
        mode="clarify",
        clarification=inherited.model_copy(update={"options": [option, inherited.options[1]]}),
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan)).handle_question(
        text="看看本季度业绩", tool_context=_ctx(db), conversation_id=111, previous_context=previous,
    )
    card = result.interaction_block
    assert card is not None
    assert card.hint.endswith("选项说明中列出的条件即全部查询条件。")
    assert "上一轮的筛选条件不会带入本次查询" not in card.hint
    assert "含条件：合同状态=EFFECTIVE" in (card.options[0].description or "")
    assert "含条件" not in (card.options[1].description or "")


@pytest.mark.asyncio
async def test_prior_round_query_is_not_answered_alongside_an_unmet_requirement():
    db = _make_session()
    _seed_bi_data(db)
    prior_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-10-01", "2026-12-15"])],
        group_by=["amount_band"], projection=["amount_band", "contract_total_amount"],
    )
    previous = build_analysis_context(prior_spec)
    request = BIRequest(
        purpose="report",
        targets=[BIRequestTarget.from_spec(prior_spec)],
        unresolved=[{"phrase": "大合同金额占比", "reason": "unregistered_metric"}],
    )
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=prior_spec), request=request),
    ).handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=112, previous_context=previous,
    )
    # The prior round's amount-band query is not this question's obligation; no number is shown.
    assert result.analytics_result is None and result.supplemental_result is None
    assert result.kind == "analytics"
    assert [(item.item, item.reason) for item in result.unanswered] == [
        ("大合同金额占比", "unregistered_metric"),
    ]


@pytest.mark.asyncio
async def test_explicit_followup_still_inherits_the_prior_query():
    db = _make_session()
    _seed_bi_data(db)
    prior_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-10-01", "2026-12-15"])],
        group_by=["amount_band"], projection=["amount_band", "contract_total_amount"],
    )
    previous = build_analysis_context(prior_spec)
    monthly = prior_spec.model_copy(update={"time_grain": "month", "time_field": "signing_date"})
    request = BIRequest(purpose="report", targets=[BIRequestTarget.from_spec(monthly)])
    result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=monthly), request=request),
    ).handle_question(
        text="把这个再按月看", tool_context=_ctx(db), conversation_id=113, previous_context=previous,
    )
    assert result.analytics_result is not None
    assert result.unanswered == ()


@pytest.mark.asyncio
async def test_clarification_keeps_unregistered_items_the_card_does_not_name():
    db = _make_session()
    _seed_bi_data(db)
    plan = _clarify_plan()
    assert plan.clarification is not None
    request = BIRequest(
        purpose="clarify",
        targets=[],
        unresolved=[
            {"phrase": "大合同金额占比", "reason": "unregistered_metric"},
            {"phrase": "大合同", "reason": "unclear_condition"},
        ],
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=114,
    )
    card = result.interaction_block
    assert card is not None
    # The card asks about the ambiguous 「大合同」 but never mentions the unregistered share.
    assert "大合同金额占比" not in "\n".join([card.prompt, *(o.label or "" for o in card.options)])
    assert [(item.item, item.reason) for item in result.unanswered] == [
        ("大合同金额占比", "unregistered_metric"),
    ]


@pytest.mark.asyncio
async def test_clarification_that_names_the_item_reports_nothing_unanswered():
    db = _make_session()
    _seed_bi_data(db)
    plan = _clarify_plan(title="确认业绩口径")
    request = BIRequest(
        purpose="clarify",
        targets=[],
        unresolved=[{"phrase": "业绩", "reason": "unregistered_metric"}],
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看看本月业绩", tool_context=_ctx(db), conversation_id=115,
    )
    assert result.interaction_block is not None
    assert result.unanswered == ()


def _contract_count_target(**extra):
    return BIRequestTarget(metric_keys=["contract_count"], **{"period": {"unit": "quarter"}, **extra})


@pytest.mark.asyncio
async def test_registered_term_nomination_yields_the_same_server_authored_card():
    db = _make_session()
    _seed_bi_data(db)
    # The planner's own judgement is irrelevant for a registered term: the server authors the card.
    plan = BIPlannerOutput(mode="query", query_spec=CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
        projection=["contract_count"],
    ))
    request = BIRequest(
        purpose="report", targets=[], ambiguities=[{"key": "performance", "phrase": "业绩"}],
        period={"unit": "month"},
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看看本月业绩", tool_context=_ctx(db), conversation_id=116,
    )
    assert result.kind == "clarification"
    card = result.interaction_block
    assert card is not None and card.state == "ACTIVE" and card.business_action == "bi_clarify"
    assert card.prompt == "「业绩」有 3 种统计口径，请选择"
    assert [(option.value, option.label, option.description) for option in card.options] == [
        ("contract_signed_amount", "有效合同签约额", "按签署日期统计，自动剔除草稿、撤销与软删合同"),
        ("confirmed_payment_amount", "已确认回款额", "按到账日期统计已确认的回款"),
        ("won_opportunity_amount", "赢单商机金额", "按赢单日期统计已赢单的商机金额"),
    ]
    today = date.today()
    assert card.hint == (
        f"单选，点击即查。时间范围 {today.replace(day=1).isoformat()}~{today.strftime('%m-%d')}；"
        "上一轮的筛选条件不会带入本次查询。"
    )
    assert result.answer_status is not None and result.answer_status.waiting is True
    assert result.unanswered == () and result.limitations == ()
    issued = result.issued_clarification
    assert issued is not None and issued.ambiguity_key == "performance"
    windows = {
        option.query_spec.resource: [flt.value for flt in option.query_spec.filters]
        for option in issued.options
    }
    month_window = [today.replace(day=1).isoformat(), today.isoformat()]
    assert windows == {"contract": [month_window], "payment": [month_window], "opportunity": [month_window]}


@pytest.mark.asyncio
async def test_registered_term_among_other_items_is_a_named_item_with_the_candidates_as_follow_ups():
    db = _make_session()
    _seed_bi_data(db)
    spec = CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
        filters=[CRMFilter(field="signing_date", operator="gte", value="2026-01-01")],
        projection=["contract_count"],
    )
    request = BIRequest(
        purpose="report",
        targets=[
            BIRequestTarget(
                metric_keys=["contract_count"], filters=spec.filters,
                period={"unit": "quarter"},
            ),
        ],
        ambiguities=[{"key": "performance", "phrase": "业绩"}],
    )
    plan = BIPlannerOutput(mode="query", query_spec=spec, period={"unit": "quarter"})
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看看本季度业绩和合同数", tool_context=_ctx(db), conversation_id=117,
    )
    # Other items were asked too: answer them, name the ambiguous term, offer its candidates (Q2-A).
    assert result.kind == "analytics" and result.interaction_block is None
    assert result.analytics_result is not None
    assert [(item.item, item.reason) for item in result.unanswered] == [("业绩", "ambiguous_term")]
    assert [action.label for action in result.unanswered[0].actions] == [
        "有效合同签约额", "已确认回款额", "赢单商机金额",
    ]
    # The answered metric keeps its own suggestions; the term's candidates are issued alongside them.
    assert {action.action_id for action in result.unanswered[0].actions} <= set(result.issued_refinements)
    assert result.answer_status is not None
    assert (result.answer_status.answered, result.answer_status.unanswered) == (1, 1)


@pytest.mark.asyncio
async def test_locked_registered_term_is_answered_with_the_chosen_candidate_without_a_card():
    db = _make_session()
    _seed_bi_data(db)
    previous = build_analysis_context(
        CRMQuerySpec(
            resource="payment",
            metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
            filters=[CRMFilter(field="payment_date", operator="gte", value="2026-01-01")],
            projection=["confirmed_payment_amount"],
        ),
        locked_definitions={"performance": "已确认回款额"},
    )
    request = BIRequest(
        purpose="report", targets=[], ambiguities=[{"key": "performance", "phrase": "业绩"}],
        period={"unit": "month", "offset": -1},
    )
    plan = BIPlannerOutput(mode="query", query_spec=previous.spec)
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="上月业绩呢", tool_context=_ctx(db), conversation_id=118, previous_context=previous,
    )
    assert result.kind == "analytics" and result.interaction_block is None
    executed = result.analytics_result.executed_query
    assert [metric.key for metric in executed.metrics] == ["confirmed_payment_amount"]
    today = date.today()
    last_month_end = today.replace(day=1) - timedelta(days=1)
    assert [flt.value for flt in executed.filters] == [
        [last_month_end.replace(day=1).isoformat(), last_month_end.isoformat()],
    ]


@pytest.mark.asyncio
async def test_registered_concept_without_candidates_is_unanswered_with_registered_follow_ups():
    db = _make_session()
    _seed_bi_data(db)
    request = BIRequest(
        purpose="report", targets=[], ambiguities=[{"key": "health", "phrase": "客户健康度分数"}],
        unresolved=[{"phrase": "客户健康度分数", "reason": "unregistered_metric"}],
        period={"unit": "quarter"},
    )
    plan = BIPlannerOutput(mode="query", query_spec=CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
        projection=["contract_count"],
    ))
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看一下本季度客户健康度分数", tool_context=_ctx(db), conversation_id=119,
    )
    assert result.interaction_block is None and result.analytics_result is None
    assert [(item.item, item.reason) for item in result.unanswered] == [("客户健康度分数", "unregistered_metric")]
    assert [action.label for action in result.unanswered[0].actions] == ["客户状态分布", "已确认回款额", "赢单金额"]
    composed = AgentUIComposer().compose_bi_result(result)
    status = next(b for b in composed.body.blocks if isinstance(b, NoticeBlock) and b.id == "b_notice_bi_status_1")
    assert status.title == "这项没有回答：客户健康度分数"
    assert [action.label for action in status.actions] == ["客户状态分布", "已确认回款额", "赢单金额"]
    assert not any(isinstance(b, (MetricGroupBlock, ChartBlock, TableBlock)) for b in composed.body.blocks)


@pytest.mark.asyncio
async def test_two_metrics_with_one_period_share_one_resolved_window():
    db = _make_session()
    _seed_bi_data(db)
    request = BIRequest(
        purpose="report",
        targets=[
            BIRequestTarget(metric_keys=["contract_total_amount"], time_field="signing_date",
                            period={"unit": "quarter"}),
            BIRequestTarget(metric_keys=["payment_rate"], time_field="created_time",
                            period={"unit": "quarter"}),
        ],
    )
    plan = BIPlannerOutput(
        mode="query",
        query_spec=CRMQuerySpec(
            resource="contract", metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            projection=["contract_total_amount"],
        ),
        period={"unit": "quarter"},
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看看本季度签约总额和回款率", tool_context=_ctx(db), conversation_id=120,
    )
    main, supplemental = result.analytics_result, result.supplemental_result
    assert main is not None and supplemental is not None
    today = date.today()
    quarter_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    expected = [quarter_start.isoformat(), today.isoformat()]
    windows = {
        result.executed_query.resource: flt.value
        for result in (main, supplemental) for flt in result.executed_query.filters
    }
    assert windows == {"contract": expected, "payment": expected}
    assert result.answer_status is None and result.unanswered == ()


@pytest.mark.asyncio
async def test_rejected_combination_offers_executable_neighbours_without_a_confirm_sentence():
    db = _make_session()
    _seed_bi_data(db)
    request = BIRequest(
        purpose="report",
        targets=[BIRequestTarget(
            metric_keys=["payment_rate"], group_by=["amount_band"], time_field="created_time",
            period={"unit": "quarter"},
        )],
    )
    invalid = CRMQuerySpec(
        resource="payment", metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        group_by=["amount_band"], projection=["amount_band", "payment_rate"],
    )
    plan = BIPlannerOutput(mode="query", query_spec=invalid, period={"unit": "quarter"})
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看一下本季度回款率和金额段", tool_context=_ctx(db), conversation_id=121,
    )
    # Neither model said clarify; the combination cannot run. No option-less text, a named item and ways forward.
    assert result.interaction_block is None and result.analytics_result is None
    assert not any("请先确认分析口径" in text or "尚未执行查询" in text for text in result.limitations)
    assert len(result.unanswered) == 1 and result.unanswered[0].reason == "unclear_condition"
    assert [action.label for action in result.unanswered[0].actions] == ["已确认回款金额按回款金额段", "回款率"]
    for action in result.unanswered[0].actions:
        record = result.issued_refinements[action.action_id]
        assert record.base_context is None and record.target_spec.metrics


@pytest.mark.asyncio
async def test_model_nominated_clarification_is_decided_by_the_planner_alone(monkeypatch):
    db = _make_session()
    _seed_bi_data(db)
    plan = BIPlannerOutput(mode="clarify", clarification=BIClarificationPlan(
        ambiguity_key="size", title="确认大单口径", prompt="「大单」按哪个金额阈值算？", options=[
            BIClarificationOption(
                value="signed", label="合同签约金额", locked_definition="合同签约金额", query_spec=CRMQuerySpec(
                    resource="contract",
                    metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                    projection=["contract_total_amount"],
                ),
            ),
            BIClarificationOption(
                value="count", label="合同数量", locked_definition="合同数量", query_spec=CRMQuerySpec(
                    resource="contract", metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
                    projection=["contract_count"],
                ),
            ),
        ],
    ), period={"unit": "quarter"})
    # The extractor says report: the planner's nomination alone decides, and the period binds every option.
    request = BIRequest(purpose="report", targets=[], period={"unit": "quarter"})
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="看看本季度大单", tool_context=_ctx(db), conversation_id=122,
    )
    assert result.kind == "clarification" and result.interaction_block is not None
    today = date.today()
    quarter_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    assert all(
        [flt.value for flt in option.query_spec.filters] == [[quarter_start.isoformat(), today.isoformat()]]
        for option in result.issued_clarification.options
    ) if result.issued_clarification is not None else False


@pytest.mark.asyncio
async def test_turn_period_does_not_override_an_explicit_date_window_on_another_target():
    from app.services.agent.bi.answer_contract import requested_specs
    from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY

    db = _make_session()
    _seed_bi_data(db)
    # "上月回款和 2026 年一季度签约": the relative word belongs to one target, the other has explicit dates.
    request = BIRequest(
        purpose="report",
        period={"unit": "month", "offset": -1},
        targets=[
            BIRequestTarget(metric_keys=["confirmed_payment_amount"], time_field="payment_date"),
            BIRequestTarget(
                metric_keys=["contract_total_amount"], time_field="signing_date",
                filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
            ),
        ],
    )
    plan = BIPlannerOutput(mode="query", query_spec=CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        projection=["contract_total_amount"],
    ))
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="上月回款和 2026 年一季度签约", tool_context=_ctx(db), conversation_id=123,
    )
    windows = {
        executed.executed_query.resource: [flt.value for flt in executed.executed_query.filters]
        for executed in (result.analytics_result, result.supplemental_result) if executed is not None
    }
    assert windows["contract"] == [["2026-01-01", "2026-03-31"]]
    today = date.today()
    last_month_end = today.replace(day=1) - timedelta(days=1)
    assert windows["payment"] == [[last_month_end.replace(day=1).isoformat(), last_month_end.isoformat()]]
    # A target's own period still replaces the dates the model wrote for that same target.
    own = BIRequest(
        purpose="report",
        targets=[BIRequestTarget(
            metric_keys=["contract_total_amount"], period={"unit": "quarter"},
            filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        )],
    )
    specs, _unknown = requested_specs(own, DEFAULT_SEMANTIC_REGISTRY)
    quarter_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    assert [flt.value for flt in specs[0].filters] == [[quarter_start.isoformat(), today.isoformat()]]


@pytest.mark.asyncio
async def test_planner_leftover_does_not_replace_server_issued_follow_ups():
    db = _make_session()
    _seed_bi_data(db)
    # The extractor nominates two executable neighbours; the planner also says clarify, but only
    # one of its options is executable. One option is not a choice and must not shrink the way forward.
    # A derived metric cannot be grouped: the policy rejects this option outright.
    blocked = CRMQuerySpec(
        resource="payment", metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        group_by=["amount_band"], projection=["amount_band", "payment_rate"],
    )
    plan = BIPlannerOutput(mode="clarify", clarification=BIClarificationPlan(
        ambiguity_key="big_contract", title="确认大合同口径", prompt="「大合同」按什么口径看？", options=[
            BIClarificationOption(
                value="band", label="按金额段看", locked_definition="按金额段看", query_spec=CRMQuerySpec(
                    resource="contract",
                    metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                    group_by=["amount_band"], projection=["amount_band", "contract_total_amount"],
                ),
            ),
            BIClarificationOption(
                value="overdue", label="逾期金额", locked_definition="逾期金额", query_spec=blocked,
            ),
        ],
    ))
    request = BIRequest(
        purpose="report", targets=[],
        unresolved=[{
            "phrase": "大合同金额占比", "reason": "unregistered_metric",
            "follow_ups": [
                {"metric_keys": ["contract_total_amount"], "group_by": ["amount_band"]},
                {"metric_keys": ["contract_count"], "group_by": ["amount_band"]},
            ],
        }],
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=124,
    )
    assert result.interaction_block is None
    assert [item.item for item in result.unanswered] == ["大合同金额占比"]
    assert [action.label for action in result.unanswered[0].actions] == [
        "合同金额按合同金额段", "合同数按合同金额段",
    ]
    composed = AgentUIComposer().compose_bi_result(result)
    status = next(b for b in composed.body.blocks if isinstance(b, NoticeBlock) and b.id == "b_notice_bi_status_1")
    assert [action.label for action in status.actions] == ["合同金额按合同金额段", "合同数按合同金额段"]


@pytest.mark.asyncio
async def test_planner_card_does_not_override_an_unregistered_concept_that_has_a_way_forward():
    db = _make_session()
    _seed_bi_data(db)
    # gpt-5-5 on 「本季度大合同金额占比多少」: the planner invents thresholds ("最高一档 / 最高两档")
    # and asks. The concept is unregistered and the server already issued executable follow-ups,
    # so the item stays unanswered with those follow-ups instead of a card of invented thresholds.
    band_spec = CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        group_by=["amount_band"], projection=["amount_band", "contract_total_amount"],
    )
    plan = BIPlannerOutput(mode="clarify", clarification=BIClarificationPlan(
        ambiguity_key="big_contract", title="确认大合同口径",
        prompt="「大合同」尚未定义，请选择按哪个金额段判定", options=[
            BIClarificationOption(
                value="top_band", label="最高合同金额段", locked_definition="最高合同金额段", query_spec=band_spec,
            ),
            BIClarificationOption(
                value="all", label="全部合同金额", locked_definition="全部合同金额",
                query_spec=band_spec.model_copy(update={"group_by": [], "projection": ["contract_total_amount"]}),
            ),
        ],
    ))
    request = BIRequest(
        purpose="report", targets=[],
        unresolved=[{
            "phrase": "大合同金额占比", "reason": "unregistered_metric",
            "follow_ups": [
                {"metric_keys": ["contract_total_amount"], "group_by": ["amount_band"]},
                {"metric_keys": ["contract_count"], "group_by": ["amount_band"]},
            ],
        }],
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=request)).handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=125,
    )
    assert result.interaction_block is None
    assert [(item.item, item.reason) for item in result.unanswered] == [("大合同金额占比", "unregistered_metric")]
    assert [action.label for action in result.unanswered[0].actions] == [
        "合同金额按合同金额段", "合同数按合同金额段",
    ]


@pytest.mark.asyncio
async def test_single_nominated_follow_up_gets_a_server_derived_sibling():
    from app.services.agent.bi.orchestrator import _sibling_follow_up

    db = _make_session()
    _seed_bi_data(db)
    plan = BIPlannerOutput(mode="query", query_spec=CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
        projection=["contract_count"],
    ))
    grouped = BIRequest(
        purpose="report", targets=[],
        unresolved=[{
            "phrase": "大合同金额占比", "reason": "unregistered_metric",
            # One nominated target carrying two measures: one button, so the server adds the totals.
            "follow_ups": [{"metric_keys": ["contract_total_amount", "contract_count"], "group_by": ["amount_band"]}],
        }],
    )
    result = await BIAnalyticsOrchestrator(planner=_FakePlanner(plan, request=grouped)).handle_question(
        text="本季度大合同金额占比多少", tool_context=_ctx(db), conversation_id=126,
    )
    assert [action.label for action in result.unanswered[0].actions] == [
        "合同金额、合同数按合同金额段", "合同金额、合同数",
    ]
    # An ungrouped single measure is cut by the theme's amount band instead.
    plain = CRMQuerySpec(
        resource="contract", metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        projection=["contract_total_amount"],
    )
    sibling = _sibling_follow_up(plain, DEFAULT_SEMANTIC_REGISTRY)
    assert sibling is not None and sibling[0] == "合同金额按合同金额段" and sibling[1].group_by == ["amount_band"]
