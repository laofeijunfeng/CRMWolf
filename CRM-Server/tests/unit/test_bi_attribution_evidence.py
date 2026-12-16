"""Payment-rate attribution answers with the server-owned evidence pack (CRM-287)."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import calendar
import time
from datetime import date, datetime, timedelta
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
from app.models.opportunity import Opportunity
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.bi.answer_contract import BIRequest, BIRequestTarget
from app.services.agent.bi.attribution_evidence import (
    DELTA_COLUMN_LABEL,
    LATEST_ACTIVITY_COLUMN,
    OVERDUE_CAPTION,
    OVERDUE_CUSTOMER_GROUP,
    OVERDUE_EMPTY_TEXT,
    SKIPPED_STEP_DESCRIPTION,
    SKIPPED_STEP_TITLE,
    STATUS_TEXT,
    STATUS_TITLE,
    TREND_CAPTION,
    PaymentRateEvidence,
)
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.bi.orchestrator import (
    BIAnalyticsOrchestrator,
    BIOrchestrationResult,
    BIPlannerOutput,
    _validate_exact_spec,
    build_analysis_context,
)
from app.services.agent.bi.semantic_registry import MetricDefinition, SemanticRegistryError, ThemeDefinition
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.policy import QueryPolicyError
from app.services.agent.query.schemas import CRMFilter, CRMMetric, CRMQuerySpec
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui._bi_evidence import audit_bi_blocks, prioritized_bi_blocks
from app.services.agent.ui.composer import AgentUIComposer
from app.utils.time import business_today

ALL = frozenset({"customer:view:all", "contract:view:all", "opportunity:view:all", "payment:view:all"})
RATE = CRMMetric(key="payment_rate", operator="sum", field="actual_amount")
QUESTION = "近期回款率为什么下降？哪些客户影响了回款？"
DELTA_COLUMN = "payment_rate__delta"


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for table in (
        Customer.__table__, CustomerMember.__table__, CustomerActivity.__table__, Opportunity.__table__,
        Contract.__table__, PaymentPlan.__table__, PaymentRecord.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] | None = None, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db, team_id=7, user_id=user_id, session_id=11, authorization="Bearer signed-token",
        permission_codes=permissions if permissions is not None else ALL,
        workflow_id="wf_evidence", deadline_at=time.monotonic() + 10,
    )


def _seed(db: Session, *, with_overdue: bool = True) -> None:
    """Two customers: October contracts 370k against 25k collected, November 500k against 100k."""

    db.add_all([
        Customer(id=1, public_id="cust_alpha", team_id=7, owner_id="42", creator_id="42", account_name="阿尔法科技",
                 industry="软件", city="上海"),
        Customer(id=2, public_id="cust_beta", team_id=7, owner_id="99", creator_id="99", account_name="贝塔制造",
                 industry="制造", city="深圳"),
    ])
    db.flush()
    common = {"team_id": 7, "status": ContractStatus.EFFECTIVE, "user_count": 10, "license_type": "standard",
              "standard_unit_price": Decimal("10000")}
    db.add_all([
        Contract(id=101, customer_id=1, opportunity_id=10, contract_number="HT-A1", contract_name="阿尔法一期",
                 total_amount=Decimal("300000"), total_paid_amount=Decimal("0"), signing_date=date(2026, 9, 10),
                 owner_id="42", creator_id="42", created_time=datetime(2026, 10, 5, 10), **common),
        Contract(id=102, customer_id=1, opportunity_id=11, contract_number="HT-A2", contract_name="阿尔法二期",
                 total_amount=Decimal("70000"), total_paid_amount=Decimal("0"), signing_date=date(2026, 10, 12),
                 owner_id="42", creator_id="42", created_time=datetime(2026, 10, 12, 10), **common),
        Contract(id=103, customer_id=2, opportunity_id=12, contract_number="HT-B1", contract_name="贝塔一期",
                 total_amount=Decimal("500000"), total_paid_amount=Decimal("0"), signing_date=date(2026, 11, 3),
                 owner_id="99", creator_id="99", created_time=datetime(2026, 11, 3, 10), **common),
    ])
    db.flush()
    db.add_all([
        PaymentPlan(id=11, team_id=7, contract_id=101, plan_number="PP-11", stage_name="首期",
                    planned_amount=Decimal("150000"), due_date=date(2026, 11, 4), status=PaymentPlanStatus.PARTIAL),
        PaymentPlan(id=12, team_id=7, contract_id=103, plan_number="PP-12", stage_name="首期",
                    planned_amount=Decimal("250000"), due_date=date(2026, 12, 4), status=PaymentPlanStatus.PENDING),
    ])
    db.flush()
    db.add_all([
        PaymentRecord(id=21, team_id=7, payment_plan_id=11, actual_amount=Decimal("25000"),
                      payment_date=date(2026, 10, 20), confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                      record_number="PR-21", creator_id="42", created_time=datetime(2026, 10, 20, 10)),
        PaymentRecord(id=22, team_id=7, payment_plan_id=12, actual_amount=Decimal("100000"),
                      payment_date=date(2026, 11, 15), confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                      record_number="PR-22", creator_id="99", created_time=datetime(2026, 11, 15, 10)),
    ])
    db.add_all([
        CustomerActivity(id=501, team_id=7, customer_id=1, creator_id="42", owner_id="42", activity_kind="FOLLOW_UP",
                         occurred_at=datetime(2026, 12, 12, 15), summary="已约下周回款", source_content="已约下周回款"),
        CustomerActivity(id=502, team_id=7, customer_id=2, creator_id="99", owner_id="99", activity_kind="FOLLOW_UP",
                         occurred_at=datetime(2026, 12, 8, 11), summary="待财务流程", source_content="待财务流程"),
    ])
    if with_overdue:
        last_year = date(business_today().year - 1, 6, 1)
        db.add_all([
            PaymentPlan(id=13, team_id=7, contract_id=101, plan_number="PP-13", stage_name="尾款",
                        planned_amount=Decimal("86000"), due_date=last_year, status=PaymentPlanStatus.OVERDUE),
            PaymentPlan(id=14, team_id=7, contract_id=102, plan_number="PP-14", stage_name="尾款",
                        planned_amount=Decimal("20000"), due_date=last_year, status=PaymentPlanStatus.OVERDUE),
            PaymentPlan(id=15, team_id=7, contract_id=103, plan_number="PP-15", stage_name="尾款",
                        planned_amount=Decimal("54500"), due_date=last_year, status=PaymentPlanStatus.OVERDUE),
        ])
    db.commit()


def _request(*, explicit_window: bool = True) -> BIRequest:
    """What a model plausibly extracts: a rate trend and a per-customer paid amount."""
    return BIRequest(
        purpose="attribution",
        targets=[
            BIRequestTarget(
                metric_keys=["payment_rate"], time_field="created_time", time_grain="month", compare_period="mom",
                filters=[CRMFilter(field="created_time", operator="between", value=["2026-10-01", "2026-11-30"])]
                if explicit_window else [],
            ),
            BIRequestTarget(metric_keys=["confirmed_payment_amount"], group_by=["customer"],
                            compare_period="previous_period"),
        ],
    )


class _Synthesizer:
    def __init__(self) -> None:
        self.calls = 0
        self.planner_calls = 0

    async def synthesize(self, db, **kwargs) -> str:
        self.calls += 1
        return "不应被调用。"


async def _run(db: Session, request: BIRequest, *, permissions: frozenset[str] | None = None, user_id: int = 42,
               emitted: list | None = None) -> tuple[BIOrchestrationResult, _Synthesizer]:
    class Planner:
        calls = 0

        async def extract_request(self, db, **kwargs) -> BIRequest:
            return request

        async def plan(self, db, **kwargs) -> BIPlannerOutput:
            Planner.calls += 1
            return BIPlannerOutput(mode="attribution", query_spec=CRMQuerySpec(
                resource="payment", metrics=[RATE], projection=["payment_rate"],
            ))

    async def on_step(steps) -> None:
        if emitted is not None:
            emitted.append([[step.key, step.status] for step in steps])

    synthesizer = _Synthesizer()
    orchestrator = BIAnalyticsOrchestrator(planner=Planner(), synthesizer=synthesizer)  # type: ignore[arg-type]
    result = await orchestrator.handle_question(
        text=QUESTION, tool_context=_ctx(db, permissions, user_id), conversation_id=287, on_step=on_step,
    )
    synthesizer.planner_calls = Planner.calls
    return result, synthesizer


def _serialized(result: BIOrchestrationResult) -> list[dict]:
    return [block.model_dump(mode="json") for block in AgentUIComposer().compose_bi_result(result).body.blocks]


def _blocks(result: BIOrchestrationResult, serialized: list[dict] | None = None) -> tuple[list[dict], tuple[str, ...]]:
    """The wire order the host saves: audited blocks, then the prioritized display order."""
    audited, notices = audit_bi_blocks(result, _serialized(result) if serialized is None else serialized)
    return prioritized_bi_blocks(audited, (*result.limitations, *notices)), notices


def _table(blocks: list[dict], block_id: str) -> dict:
    return next(block for block in blocks if block["type"] == "table" and block["id"] == block_id)


def _grid(table: dict) -> list[list[str | None]]:
    """Headers, then one row of display strings per table row (None for a withheld cell)."""
    labels = {column["key"]: column["label"] for column in table["columns"]}
    rows = [
        [next((cell["value"].get("display") for cell in row["cells"] if cell["column_key"] == key), None)
         for key in labels]
        for row in table["rows"]
    ]
    return [list(labels.values()), *rows]


def _notice_texts(blocks: list[dict]) -> str:
    return "\n".join(f"{block.get('title') or ''}{block['text']}" for block in blocks if block["type"] == "notice")


@pytest.mark.asyncio
async def test_rate_attribution_answers_with_trend_and_overdue_tables() -> None:
    db = _make_session()
    _seed(db)
    emitted: list = []
    result, synthesizer = await _run(db, _request(), emitted=emitted)

    assert isinstance(result.evidence, PaymentRateEvidence)
    assert synthesizer.calls == 0 and result.attribution_text is None
    # The pack needs no plan: the only model call of this turn is the extractor's.
    assert synthesizer.planner_calls == 0
    assert result.answer_status is not None and result.answer_status.evidence
    assert [(s["key"], s["status"]) for s in result.process_steps] == [
        ("route", "COMPLETED"), ("evidence_trend", "COMPLETED"),
        ("evidence_overdue", "COMPLETED"), ("attribution", "SKIPPED"),
    ]
    skipped = result.process_steps[-1]
    assert skipped["title"] == SKIPPED_STEP_TITLE and skipped["description"] == SKIPPED_STEP_DESCRIPTION
    assert emitted[0] == [["route", "COMPLETED"], ["evidence_trend", "PENDING"],
                          ["evidence_overdue", "PENDING"], ["attribution", "SKIPPED"]]
    trend_running = [batch for batch in emitted if ["evidence_trend", "RUNNING"] in batch]
    overdue_running = [batch for batch in emitted if ["evidence_overdue", "RUNNING"] in batch]
    assert trend_running and ["evidence_overdue", "PENDING"] in trend_running[0]
    # The second query only starts once the first has finished.
    assert overdue_running and ["evidence_trend", "COMPLETED"] in overdue_running[0]
    assert emitted[-1] == [[s["key"], s["status"]] for s in result.process_steps]

    blocks, notices = _blocks(result)
    assert [block["type"] for block in blocks] == ["analysis_context", "notice", "table", "table"]
    status = blocks[1]
    assert status["id"] == "b_notice_bi_status_1"
    assert (status["tone"], status["title"], status["text"]) == ("info", STATUS_TITLE, STATUS_TEXT)
    trend = _table(blocks, "b_table_1")
    assert trend["caption"] == TREND_CAPTION
    assert _grid(trend) == [
        ["月份", "本期回款率", "上期回款率", DELTA_COLUMN_LABEL],
        ["2026-10", "6.8%", None, None],
        ["2026-11", "20.0%", "6.8%", "+13.2pt"],
    ]
    assert trend["provenance"]["verify_route"] == {
        "name": "PaymentRecords",
        "query": {"scope": "team", "time_field": "created_time", "start": "2026-10-01", "end": "2026-11-30"},
    }
    overdue = _table(blocks, "b_table_1_supplement")
    assert overdue["caption"] == OVERDUE_CAPTION
    assert _grid(overdue) == [
        ["客户", "逾期金额", "逾期合同", "最近跟进"],
        ["阿尔法科技", "¥106,000.00", "2", "12-12·已约下周回款"],
        ["贝塔制造", "¥54,500.00", "1", "12-08·待财务流程"],
    ]
    assert [row["cells"][0]["entity_ref"]["public_id"] for row in overdue["rows"]] == ["cust_alpha", "cust_beta"]
    assert overdue["provenance"]["time_window"]["label"] == f"截至 {business_today().isoformat()}"
    assert overdue["provenance"]["verify_route"]["query"] == {"scope": "team", "status": "OVERDUE"}
    assert [action.label for action in result.suggested_actions] == ["按负责人看逾期", "看逾期合同前 10"]
    assert all(
        result.issued_refinements[action.action_id].base_context == result.analysis_context
        for action in result.suggested_actions
    )
    # A follow-up's own context chips name the joined dimension, never its dotted key.
    by_owner = result.issued_refinements[result.suggested_actions[0].action_id].target_spec
    by_contract = result.issued_refinements[result.suggested_actions[1].action_id].target_spec
    assert (by_owner.group_by, by_contract.group_by) == (["contract.owner_id"], ["contract"])
    dimension_labels = [
        item.display for item in build_analysis_context(by_owner, registry=DEFAULT_SEMANTIC_REGISTRY).items
        if item.target == "dimension"
    ]
    assert dimension_labels == ["负责人"]
    assert notices == () and "无法与对应查询结果核对" not in _notice_texts(blocks)
    text = _notice_texts(blocks)
    assert not any(word in text for word in ("因为", "由于", "导致"))


@pytest.mark.asyncio
async def test_default_window_is_the_last_sixty_days_and_partial_months_are_named() -> None:
    db = _make_session()
    _seed(db)
    today = business_today()
    start = today - timedelta(days=59)
    # Anchor a collection and its contract inside the default window.
    db.query(PaymentRecord).filter(PaymentRecord.id == 21).update(
        {"created_time": datetime.combine(today - timedelta(days=1), datetime.min.time())}
    )
    db.query(Contract).filter(Contract.id == 101).update(
        {"created_time": datetime.combine(today - timedelta(days=1), datetime.min.time())}
    )
    db.commit()
    result, _synthesizer = await _run(db, _request(explicit_window=False))

    trend = _table(_blocks(result)[0], "b_table_1")
    window = trend["provenance"]["time_window"]
    assert (window["start"], window["end"]) == (start.isoformat(), today.isoformat())
    labels = [row["cells"][0]["value"]["display"] for row in trend["rows"]]
    assert labels[0].startswith(start.strftime("%Y-%m")) and labels[-1].startswith(today.strftime("%Y-%m"))
    if start.day > 1:
        assert labels[0].endswith(f"（自{start.day}日起）")
    if today.day < calendar.monthrange(today.year, today.month)[1]:
        assert labels[-1].endswith(f"（至{today.day}日）")
    changes = [cell for row in trend["rows"] for cell in row["cells"] if cell["column_key"] == DELTA_COLUMN]
    assert changes and all(cell["value"]["display"].endswith("pt") for cell in changes)


@pytest.mark.asyncio
async def test_no_overdue_customers_shows_the_fixed_empty_sentence() -> None:
    db = _make_session()
    _seed(db, with_overdue=False)
    result, _synthesizer = await _run(db, _request())

    blocks, notices = _blocks(result)
    assert [block["type"] for block in blocks] == ["analysis_context", "notice", "table", "notice"]
    assert (blocks[3]["id"], blocks[3]["title"], blocks[3]["text"]) == (
        "b_notice_1_supplement", None, OVERDUE_EMPTY_TEXT,
    )
    assert notices == () and result.row_notes == {}


@pytest.mark.asyncio
async def test_without_payment_permission_no_number_is_shown() -> None:
    db = _make_session()
    _seed(db)
    result, _synthesizer = await _run(
        db, _request(), permissions=frozenset({"customer:view:all", "contract:view:all"}),
    )

    assert result.evidence is not None and result.analytics_result is None and result.supplemental_result is None
    assert result.answer_status is not None and not result.answer_status.evidence
    assert [(item.item.split("（", 1)[0], item.reason) for item in result.unanswered] == [
        ("回款率", "permission_denied"), ("逾期未回款金额、逾期合同数", "permission_denied"),
    ]
    blocks, _notices = _blocks(result)
    assert not any(block["type"] in {"table", "chart", "metric_group"} for block in blocks)
    texts = _notice_texts(blocks)
    assert "没有「回款率」的查看权限" in texts and "没有「逾期未回款金额、逾期合同数」的查看权限" in texts
    assert STATUS_TITLE not in texts
    assert [s["status"] for s in result.process_steps] == ["COMPLETED", "FAILED", "FAILED", "SKIPPED"]


@pytest.mark.asyncio
async def test_own_scope_is_disclosed_on_both_tables() -> None:
    db = _make_session()
    _seed(db)
    result, _synthesizer = await _run(
        db, _request(), permissions=frozenset({"customer:view:all", "contract:view:all", "payment:view:own"}),
    )

    assert result.analytics_result is not None and result.supplemental_result is not None
    for table in (result.analytics_result, result.supplemental_result):
        # Payments are clipped to the viewer's own while contracts stay team-wide: the label says both.
        assert table.provenance.scope_clipped and "本人" in table.provenance.scope_label
        assert "payment:view:all" in (table.provenance.scope_clip_reason or "")
    blocks, _notices = _blocks(result)
    assert all(block["provenance"]["scope_clipped"] for block in blocks if block["type"] == "table")
    # The clip is spelled out once per table, as the existing limitation disclosure does.
    clipped = [text for text in result.limitations if "已裁剪为本人" in text]
    assert len(clipped) == 2 and "回款率" in clipped[0] and "逾期未回款金额" in clipped[1]
    assert any(block["type"] == "notice" and block["title"] == "分析限制" for block in blocks)


@pytest.mark.asyncio
async def test_audit_drops_tampered_cells_and_foreign_captions() -> None:
    db = _make_session()
    _seed(db)
    result, _synthesizer = await _run(db, _request())
    serialized = _serialized(result)
    for block in serialized:
        if block["id"] == "b_table_1_supplement":
            next(cell for row in block["rows"] for cell in row["cells"]
                 if cell["column_key"] == LATEST_ACTIVITY_COLUMN)["value"]["display"] = "因为预算审批延迟"
            block["caption"] = "逾期客户贡献排名"
        if block["id"] == "b_table_1":
            next(cell for row in block["rows"] for cell in row["cells"]
                 if cell["column_key"] == DELTA_COLUMN)["value"]["display"] = "-100.0pt"
    audited, notices = audit_bi_blocks(result, serialized)

    overdue = _table(audited, "b_table_1_supplement")
    # Only the forged cell goes; the customer's other verifiable cells and rows stay.
    assert [[c["column_key"] for c in row["cells"]] for row in overdue["rows"]] == [
        ["dim", "overdue_amount", "overdue_contract_count"],
        ["dim", "overdue_amount", "overdue_contract_count", LATEST_ACTIVITY_COLUMN],
    ]
    assert overdue["caption"] is None
    trend = _table(audited, "b_table_1")
    assert all(cell["column_key"] != DELTA_COLUMN for row in trend["rows"] for cell in row["cells"])
    assert notices == ("部分展示数据无法与对应查询结果核对，已不予展示。",)


@pytest.mark.asyncio
async def test_distinct_count_metric_counts_contracts_and_cannot_be_bucketed() -> None:
    theme = DEFAULT_SEMANTIC_REGISTRY.get("payment_plan")
    metric = theme.metric("overdue_contract_count") if theme is not None else None
    assert metric is not None
    assert (metric.operator, metric.field, metric.base_rule) == ("count", "contract_id", "overdue_plan")
    db = _make_session()
    _seed(db)
    grouped = CRMQuerySpec(
        resource="payment_plan", metrics=[
            CRMMetric(key="overdue_amount", operator="sum", field="planned_amount"),
            CRMMetric(key="overdue_contract_count", operator="count", field="contract_id"),
        ],
        projection=[OVERDUE_CUSTOMER_GROUP, "overdue_amount", "overdue_contract_count"],
        group_by=[OVERDUE_CUSTOMER_GROUP], top_n=3,
    )
    result = await BIAnalyticsExecutor().execute(grouped, _ctx(db))
    counts = {
        bucket.entity_ref.public_id: bucket.value
        for series in result.series if series.metric_key == "overdue_contract_count" for bucket in series.buckets
    }
    assert counts == {"cust_alpha": Decimal(2), "cust_beta": Decimal(1)}
    over_time = grouped.model_copy(update={
        "group_by": [], "top_n": None, "time_grain": "month", "time_field": "created_time",
        "filters": [CRMFilter(field="created_time", operator="between", value=["2026-01-01", "2026-12-31"])],
    })
    with pytest.raises(QueryPolicyError) as rejected:
        _validate_exact_spec(over_time, DEFAULT_SEMANTIC_REGISTRY, _ctx(db))
    assert rejected.value.error.code == "QUERY_INVALID"
    assert "cannot be bucketed over time" in rejected.value.error.message


def test_registry_requires_a_field_only_for_value_aggregates() -> None:
    from app.services.agent.bi.semantic_registry import SemanticRegistry
    from app.services.agent.bi.themes.payment import PAYMENT_PLAN_THEME

    def registered(metric: MetricDefinition) -> MetricDefinition:
        registry = SemanticRegistry([ThemeDefinition(
            key="payment_plan", label="回款计划", model=PaymentPlan, adapter_key="bi_compiler",
            own_permission="payment:view:own", all_permission="payment:view:all", own_predicate="contract_owner",
            verify_route_name="PaymentPlans", query=PAYMENT_PLAN_THEME.query,
            dimensions=(), metrics=(metric,),
        )])
        metric_definition = registry.get("payment_plan").metric(metric.key)  # type: ignore[union-attr]
        assert metric_definition is not None
        return metric_definition

    with pytest.raises(SemanticRegistryError, match="value aggregates require a field"):
        registered(MetricDefinition("x_amount", "金额", "sum", "money", "合计"))
    assert registered(MetricDefinition("x_count", "数量", "count", "number", "条数")).field is None
    deduplicated = registered(MetricDefinition("x_contracts", "合同数", "count", "number", "去重", field="contract_id"))
    assert deduplicated.field == "contract_id"
