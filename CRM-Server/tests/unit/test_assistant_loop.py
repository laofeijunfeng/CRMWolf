# ruff: noqa: RUF001 -- The exact Chinese UI copy is under test.

from __future__ import annotations

import json
import time
from decimal import Decimal
from time import monotonic

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.config import get_settings
from app.core.database import Base
from app.models.assistant_settings import AssistantTeamConvention
from app.services.agent.data.contracts import (
    AggregateQuery,
    MeasureDefinition,
    MeasureResult,
    MeasureSpec,
    RuleInfo,
    RuleQuery,
    ThresholdCandidate,
    ThresholdCandidatesResult,
    ThresholdSpec,
    TimelineQuery,
    TimelineResult,
)
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    EntityRef,
    ProvenanceMetadata,
    QueryWarning,
    VerifyRoute,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.composer import compose_today_focus_table
from app.services.assistant.loop.contracts import (
    AggregateCall,
    GetRulesCall,
    GetTimelineCall,
    IssuedLoopClarification,
    LookupKnowledgeCall,
    LoopNominationFlat,
    LoopNominationRoot,
    LoopRecordContext,
    LoopTeamConventions,
    LoopUserPreferences,
    nomination_from_flat,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT, build_user_prompt
from app.services.assistant.loop.today_focus import TodayFocusResult
from app.services.assistant.loop.tools import LoopToolError, LoopToolExecutor
from app.services.assistant.model_transport import AssistantLLMError


def _measure_result() -> MeasureResult:
    bucket = AggregateBucket(
        key="2026-12",
        label="2026-12",
        value=Decimal("123"),
        display="¥123",
    )
    series = AggregateSeries(
        key="amount",
        label="回款金额",
        metric_key="amount",
        value_format="money",
        role="primary",
        buckets=[bucket],
    )
    return MeasureResult(
        query_id="qry_test",
        resource="payment",
        status="SUCCESS",
        series=[series],
        definitions=[MeasureDefinition(key="amount", label="回款金额", definition="测试口径")],
        provenance=ProvenanceMetadata(
            metric_definition="测试口径",
            time_window=None,
            scope_label="仅本人",
            scope_clipped=False,
            verify_route=VerifyRoute(name="Customers"),
        ),
    )


class _FakeTools:
    def __init__(self) -> None:
        self.measure = _measure_result()

    def execute_sync(self, tool_name, query, context):
        if tool_name == "aggregate":
            return self.measure
        if tool_name == "suggest_thresholds":
            return ThresholdCandidatesResult(
                resource=query.resource,
                field=query.field,
                field_label="合同金额",
                candidates=[
                    ThresholdCandidate(
                        label="≥ ¥100 万",
                        description="只统计合同金额不低于 ¥100 万的记录",
                        threshold=ThresholdSpec(field="total_amount", gte=Decimal("1000000")),
                    ),
                    ThresholdCandidate(
                        label="≥ ¥50 万",
                        description="只统计合同金额不低于 ¥50 万的记录",
                        threshold=ThresholdSpec(field="total_amount", gte=Decimal("500000")),
                    ),
                ],
            )
        raise AssertionError(tool_name)


class _FakeTransport:
    def __init__(self, nominations: list[object]) -> None:
        self.nominations = list(nominations)

    async def ainvoke_structured(self, **kwargs):
        return LoopNominationRoot.model_validate(self.nominations.pop(0))


@pytest.fixture
def fake_db() -> Session:
    engine = create_engine("sqlite://")
    return Session(bind=engine)


@pytest.fixture(autouse=True)
def _model_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda db, team_id: ("host", "key", "model"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda db, team_id: "json_object")


@pytest.mark.asyncio
async def test_loop_executes_tools_and_composes_answer(fake_db: Session) -> None:
    query = AggregateQuery(
        resource="payment",
        measures=[MeasureSpec(key="amount", operator="sum", field="actual_amount")],
    )
    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [
                {"action": "call_tools", "calls": [AggregateCall(tool="aggregate", query=query)]},
                {"action": "answer", "text": "本期回款情况如下。"},
            ]
        ),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_test",
    )
    assert result.kind == "answer"
    assert any(block.type == "metric_group" for block in result.blocks)
    assert result.process_steps
    assert next(step for step in result.trace if step.calls).calls[0].tool == "aggregate"
    assert result.read_only is True


@pytest.mark.asyncio
async def test_loop_threshold_ask_issues_server_card(fake_db: Session) -> None:
    query = AggregateQuery(
        resource="contract",
        ratios=[
            {
                "key": "big_ratio",
                "label": "大合同占比",
                "numerator": {"key": "big", "operator": "count", "field": "id"},
                "denominator": {"key": "all", "operator": "count", "field": "id"},
            }
        ],
    )
    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [
                {
                    "action": "ask",
                    "ask_kind": "threshold",
                    "query": query,
                    "threshold_field": "total_amount",
                    "prompt": "“大合同”的门槛是多少?",
                }
            ]
        ),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="大合同金额占比是多少",
        permission_codes=frozenset({"contract:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_test",
    )
    assert result.kind == "ask"
    assert result.clarification is not None
    assert len(result.clarification["options"]) == 2
    assert result.blocks[0].type == "interaction"
    # The candidates were produced: the step is settled, not left running while the card waits.
    assert [(step.title, step.status) for step in result.trace] == [("生成门槛候选", "COMPLETED")]
    assert result.process_steps[0]["status"] == "COMPLETED"
    assert result.process_steps[0]["calls"][0]["conditions"][-1].startswith("候选：")


@pytest.mark.asyncio
async def test_loop_stop_keeps_partial_steps_without_conclusion(fake_db: Session) -> None:
    query = AggregateQuery(
        resource="payment",
        measures=[MeasureSpec(key="amount", operator="sum", field="actual_amount")],
    )
    checks = {"count": 0}

    def stop_check() -> bool:
        checks["count"] += 1
        return checks["count"] > 1

    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [
                {"action": "call_tools", "calls": [AggregateCall(tool="aggregate", query=query)]},
                {"action": "answer", "text": "不应出现"},
            ]
        ),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_test",
        stop_check=stop_check,
    )
    assert result.kind == "stopped"
    assert "已停止" in result.text
    assert result.process_steps[0]["status"] == "COMPLETED"


def test_issued_clarification_round_trips_json_decimals() -> None:
    record = IssuedLoopClarification(
        submit_action_id="loopclar_test",
        prompt="“大合同”的门槛是多少？",
        query_template=AggregateQuery(
            resource="contract",
            measures=[MeasureSpec(key="amount", operator="sum", field="total_amount")],
        ),
        threshold_field="total_amount",
        options=[
            ThresholdCandidate(
                label="≥ ¥100 万",
                description="只统计合同金额不低于 ¥100 万的记录",
                threshold=ThresholdSpec(field="total_amount", gte=Decimal("1000000")),
            ),
            ThresholdCandidate(
                label="≥ ¥50 万",
                description="只统计合同金额不低于 ¥50 万的记录",
                threshold=ThresholdSpec(field="total_amount", gte=Decimal("500000")),
            ),
        ],
        expires_at="2026-12-17T23:59:59+00:00",
        conversation_id=1,
        team_id=1,
        user_id=1,
    )
    raw = json.loads(record.model_dump_json())
    restored = IssuedLoopClarification.model_validate(raw, strict=False)
    assert restored.options[0].threshold.gte == Decimal("1000000")


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kw):
    return "INTEGER"


class _RecordingTransport(_FakeTransport):
    """Fake transport that also keeps every user prompt for payload assertions."""

    def __init__(self, nominations: list[object]) -> None:
        super().__init__(nominations)
        self.prompts: list[str] = []

    async def ainvoke_structured(self, **kwargs):
        self.prompts.append(kwargs["user_prompt"])
        return await super().ainvoke_structured(**kwargs)


async def _run_answer(db: Session, transport: _RecordingTransport, **context) -> object:
    return await runner_module.QueryLoopRunner(transport=transport).run(
        db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_test",
        **context,
    )


@pytest.mark.asyncio
async def test_answer_suggestions_become_ask_question_actions_before_reanswer(fake_db: Session) -> None:
    result = await _run_answer(
        fake_db,
        _RecordingTransport(
            [
                {
                    "action": "answer",
                    "text": "回款情况如下。",
                    "suggestions": [
                        {"label": "看看回款明细"},
                        {"label": "记一条今天的沟通", "write": True},
                        {"label": "对比上月", "write": False},
                    ],
                }
            ]
        ),
    )

    asked = [action for action in result.suggested_actions if action.type == "ask_question"]
    assert [(action.label, action.model_dump(mode="json")["write"]) for action in asked] == [
        ("看看回款明细", False),
        ("记一条今天的沟通", True),
        ("对比上月", False),
    ]
    assert all(action.action_id.startswith("ask_") for action in asked)
    # Quick questions come first; the existing re-answer actions keep their place.
    assert [action.type for action in result.suggested_actions] == ["ask_question"] * 3 + ["reanswer"] * 3
    assert [(item.label, item.write) for item in result.suggestions] == [
        ("看看回款明细", False),
        ("记一条今天的沟通", True),
        ("对比上月", False),
    ]


@pytest.mark.asyncio
async def test_answer_drops_blank_and_repeated_suggestions(fake_db: Session) -> None:
    result = await _run_answer(
        fake_db,
        _RecordingTransport(
            [
                {
                    "action": "answer",
                    "text": "回款情况如下。",
                    "suggestions": [
                        {"label": "   ", "write": True},
                        {"label": "记一条今天的沟通", "write": True},
                        {"label": " 记一条今天的沟通 "},
                    ],
                }
            ]
        ),
    )

    assert [(action.label, action.model_dump()["write"]) for action in result.suggested_actions[:1]] == [
        ("记一条今天的沟通", True)
    ]
    assert [action.type for action in result.suggested_actions[1:]] == ["reanswer"] * 3
    assert [(item.label, item.write) for item in result.suggestions] == [("记一条今天的沟通", True)]


@pytest.mark.asyncio
async def test_answer_without_suggestions_keeps_only_the_reanswer_actions(fake_db: Session) -> None:
    result = await _run_answer(fake_db, _RecordingTransport([{"action": "answer", "text": "回款情况如下。"}]))

    assert [action.type for action in result.suggested_actions] == ["reanswer"] * 3
    assert result.suggestions == []


@pytest.mark.asyncio
async def test_loop_prompt_carries_records_preferences_and_conventions(fake_db: Session) -> None:
    transport = _RecordingTransport([{"action": "answer", "text": "好的。"}])

    await _run_answer(
        fake_db,
        transport,
        records=[LoopRecordContext(kind="customer", id="cus_1", name="云杉科技")],
        preferences=LoopUserPreferences(
            role_text="华东销售",
            answer_style_text="先给结论",
            default_meanings={"performance": "won_opportunity_amount"},
        ),
        conventions=LoopTeamConventions(
            guidance=[{"title": "称呼", "text": "称呼客户为「您」"}], knowledge=["报价流程"]
        ),
    )

    payload = json.loads(transport.prompts[0])
    assert payload["records"] == [{"kind": "customer", "id": "cus_1", "name": "云杉科技"}]
    assert payload["user_preferences"] == {"role": "华东销售", "answer_style": "先给结论"}
    assert payload["team_guidance"] == [{"title": "称呼", "text": "称呼客户为「您」"}]
    assert payload["knowledge_index"] == ["报价流程"]
    # Default meanings are resolved by the server; the model never sees one.
    assert "won_opportunity_amount" not in transport.prompts[0]
    assert {"lookup_knowledge", "aggregate"} <= {tool["name"] for tool in payload["tools"]}


def test_build_user_prompt_adds_the_context_keys_only_when_present() -> None:
    def payload(**context) -> dict[str, object]:
        return json.loads(
            build_user_prompt(
                question="本月回款多少",
                permission_codes=frozenset({"payment:view:own"}),
                wait=None,
                observations=[],
                mode="answer",
                **context,
            )
        )

    bare = payload()
    # The write catalogue and page targets are always present: an empty list is the model's evidence
    # that this role may not nominate any write, and never-null keeps the prompt shape stable.
    assert sorted(bare) == [
        "catalog", "mode", "mode_instruction", "observations", "page_targets", "question", "tools",
        "wait", "write_capabilities",
    ]
    assert {"activity", "contact_create"} <= {item["key"] for item in bare["write_capabilities"]}
    assert len(bare["page_targets"]) > 0
    assert "records" not in payload(records=[])
    assert "user_preferences" not in payload(preferences=LoopUserPreferences())
    only_role = payload(preferences=LoopUserPreferences(role_text="销售"))
    assert only_role["user_preferences"] == {"role": "销售", "answer_style": ""}
    assert "team_guidance" not in payload(conventions=LoopTeamConventions())
    assert "knowledge_index" not in payload(conventions=LoopTeamConventions())

    loaded = payload(
        records=[LoopRecordContext(kind="contract", id="42", name="年度框架合同")],
        conventions=LoopTeamConventions(
            guidance=[{"title": "称呼", "text": "称呼客户为「您」"}], knowledge=["报价流程", "审批流程"]
        ),
    )

    assert loaded["records"] == [{"kind": "contract", "id": "42", "name": "年度框架合同"}]
    assert loaded["team_guidance"] == [{"title": "称呼", "text": "称呼客户为「您」"}]
    assert loaded["knowledge_index"] == ["报价流程", "审批流程"]


def test_system_prompt_keeps_preferences_and_conventions_below_the_rules() -> None:
    assert "它们与以上规则冲突时以上规则为准" in SYSTEM_PROMPT
    assert "不得据此扩大可查范围、改变口径或跳过确认" in SYSTEM_PROMPT
    assert "需要时用 lookup_knowledge 取正文" in SYSTEM_PROMPT
    assert "会触发记录或修改的标 write=true" in SYSTEM_PROMPT


@pytest.fixture
def knowledge_db() -> Session:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[AssistantTeamConvention.__table__])
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def _knowledge(
    db: Session, *, team_id: int, title: str, body: str, published: bool = True, enabled: bool = True
) -> None:
    db.add(
        AssistantTeamConvention(
            team_id=team_id,
            kind="knowledge",
            title=title,
            draft_body=body,
            published_body=body if published else None,
            enabled=enabled,
            created_by=1,
        )
    )
    db.commit()


def _context(db: Session, *, team_id: int) -> AgentToolContext:
    return AgentToolContext(db=db, team_id=team_id, user_id=1, session_id=1, authorization="")


async def _lookup(db: Session, *, team_id: int, title: str, executor: LoopToolExecutor | None = None) -> object:
    return await (executor or LoopToolExecutor()).execute(
        LookupKnowledgeCall(tool="lookup_knowledge", title=title),
        _context(db, team_id=team_id),
        deadline_at=monotonic() + 5,
    )


@pytest.mark.asyncio
async def test_lookup_knowledge_returns_only_this_teams_published_enabled_body(knowledge_db: Session) -> None:
    _knowledge(knowledge_db, team_id=1, title="报价流程", body="报价先走审批后再出正式报价。")
    _knowledge(knowledge_db, team_id=2, title="报价流程", body="别的团队的报价正文。")
    _knowledge(knowledge_db, team_id=1, title="草稿知识", body="还没发布的正文。", published=False)
    _knowledge(knowledge_db, team_id=1, title="已关闭知识", body="已经关闭的正文。", enabled=False)

    found = await _lookup(knowledge_db, team_id=1, title="报价流程")

    assert (found.ok, found.result) == (True, {"title": "报价流程", "text": "报价先走审批后再出正式报价。"})
    for title in ("审批流程", "草稿知识", "已关闭知识", " 报价流程 "):
        missing = await _lookup(knowledge_db, team_id=1, title=title)
        assert (missing.ok, missing.error_code, missing.error_message, missing.result) == (
            False,
            "NOT_FOUND",
            "没有这份团队知识",
            None,
        ), title


@pytest.mark.asyncio
async def test_lookup_knowledge_uses_the_injected_loader_and_clips_to_the_limit(
    knowledge_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, str]] = []

    def loader(db: Session, *, team_id: int, title: str) -> str | None:
        calls.append((team_id, title))
        return "注入的知识正文很长很长。"

    monkeypatch.setattr(get_settings(), "ASSISTANT_KNOWLEDGE_MAX_CHARS", 4)
    found = await _lookup(knowledge_db, team_id=7, title="任意标题", executor=LoopToolExecutor(knowledge_loader=loader))
    missing = await _lookup(
        knowledge_db, team_id=7, title="不存在", executor=LoopToolExecutor(knowledge_loader=lambda db, **kwargs: None)
    )

    assert (found.ok, found.result) == (True, {"title": "任意标题", "text": "注入的知"})
    assert calls == [(7, "任意标题")]
    assert (missing.ok, missing.error_code) == (False, "NOT_FOUND")


@pytest.mark.asyncio
async def test_loop_lookup_knowledge_step_reads_this_teams_knowledge(knowledge_db: Session) -> None:
    _knowledge(knowledge_db, team_id=1, title="报价流程", body="报价先走审批后再出正式报价。")
    _knowledge(knowledge_db, team_id=2, title="报价流程", body="别的团队的报价正文。")
    transport = _RecordingTransport(
        [
            {"action": "call_tools", "calls": [{"tool": "lookup_knowledge", "title": "报价流程"}]},
            {"action": "answer", "text": "报价先走审批后再出正式报价。"},
        ]
    )

    result = await _run_answer(knowledge_db, transport, conventions=LoopTeamConventions(knowledge=["报价流程"]))

    assert result.kind == "answer"
    step = next(step for step in result.trace if step.calls)
    assert (step.title, step.status) == ("查团队知识", "COMPLETED")
    assert (step.calls[0].tool, step.calls[0].status) == ("lookup_knowledge", "COMPLETED")
    follow_up = json.loads(transport.prompts[1])
    assert follow_up["knowledge_index"] == ["报价流程"]
    assert follow_up["observations"][0]["result"] == {"title": "报价流程", "text": "报价先走审批后再出正式报价。"}


# ----------------------------------------------------------------- trace (CRM-295)


class _FlakyTools(_FakeTools):
    """`aggregate` fails once with a typed failure, then succeeds: the shape of a retried read."""

    def __init__(self) -> None:
        super().__init__()
        self.failed_once = False

    def execute_sync(self, tool_name, query, context):
        if tool_name == "aggregate" and not self.failed_once:
            self.failed_once = True
            raise LoopToolError("UPSTREAM_UNAVAILABLE", "上游暂时不可用")
        return super().execute_sync(tool_name, query, context)


class _FailingTransport(_FakeTransport):
    async def ainvoke_structured(self, **kwargs):
        raise AssistantLLMError("问答循环提名：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)


def _aggregate_call() -> AggregateCall:
    return AggregateCall(
        tool="aggregate",
        query=AggregateQuery(
            resource="payment", measures=[MeasureSpec(key="amount", operator="sum", field="actual_amount")]
        ),
    )


@pytest.mark.asyncio
async def test_trace_keeps_one_record_per_step_with_its_model_call(fake_db: Session) -> None:
    runner = runner_module.QueryLoopRunner(
        transport=_RecordingTransport(
            [
                {"action": "call_tools", "calls": [_aggregate_call()]},
                {"action": "answer", "text": "本期回款情况如下。"},
            ]
        ),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_trace",
    )
    assert isinstance(result, runner_module.LoopResult)
    first, last = result.trace
    # One record per step; the model call hangs on the step it nominated, with the model that was asked.
    assert [(step.step, step.title, step.status) for step in result.trace] == [
        (1, "聚合回款", "COMPLETED"),
        (2, "整理回答", "COMPLETED"),
    ]
    assert [call.model for step in result.trace for call in step.model_calls] == ["model", "model"]
    assert all(step.model_calls[0].result == "success" for step in result.trace)
    assert first.elapsed_ms >= first.tool_ms and last.tool_ms == 0 and last.elapsed_ms >= last.model_ms
    call = first.calls[0]
    assert (call.tool, call.call_index, call.attempt, call.status, call.hits) == ("aggregate", 0, 1, "COMPLETED", 1)
    # Source, conditions and the check route are the server's words for the validated call, never the model's.
    assert call.source and call.source != "payment"
    assert call.conditions == ["范围：仅本人"]
    assert call.verify_route == "Customers"
    assert (call.empty, call.clipped, call.scope_clipped) == (False, False, False)


@pytest.mark.asyncio
async def test_a_retry_keeps_the_first_failure_and_the_step_still_completes(fake_db: Session) -> None:
    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [{"action": "call_tools", "calls": [_aggregate_call()]}, {"action": "answer", "text": "回款如下。"}]
        ),
        data_tools=_FlakyTools(),  # type: ignore[arg-type]
    )
    snapshots: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        snapshots.append([step.to_dict() for step in steps])

    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_retry",
        on_step=on_step,
    )
    assert isinstance(result, runner_module.LoopResult)
    step = result.trace[0]
    assert step.status == "COMPLETED"
    assert [(call.attempt, call.call_index, call.status) for call in step.calls] == [
        (1, 0, "FAILED"),
        (2, 0, "COMPLETED"),
    ]
    assert (step.calls[0].error_code, step.calls[0].error_message) == ("UPSTREAM_UNAVAILABLE", "上游暂时不可用")
    shown = result.process_steps[0]["calls"]
    assert isinstance(shown, list) and len(shown) == 1
    # The block shows the last attempt only, flagged as retried.
    assert {key: shown[0].get(key) for key in ("status", "retried", "attempt")} == {
        "status": "COMPLETED",
        "retried": True,
        "attempt": None,
    }
    # What was streamed live is exactly what is persisted: the last frame equals the stored steps.
    assert snapshots[-1] == result.process_steps


@pytest.mark.asyncio
async def test_a_failed_call_in_a_completed_step_is_shown_and_never_leaks_the_exception(
    fake_db: Session,
) -> None:
    del fake_db  # Parallel calls need a thread-safe engine; see below.
    # No conventions table exists in this database: the knowledge lookup fails inside the data layer.
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    parallel_db = Session(bind=engine)
    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [
                {
                    "action": "call_tools",
                    "calls": [_aggregate_call(), LookupKnowledgeCall(tool="lookup_knowledge", title="报价流程")],
                },
                {"action": "answer", "text": "回款如下。"},
            ]
        ),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        parallel_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_partial",
    )
    engine.dispose()
    assert isinstance(result, runner_module.LoopResult)
    step = result.trace[0]
    assert step.status == "COMPLETED"
    failed = step.calls[-1]
    assert (failed.tool, failed.status, failed.error_code) == ("lookup_knowledge", "FAILED", "INTERNAL_ERROR")
    assert failed.error_message == "查询执行出错，请稍后重试"
    stored = json.dumps([item.model_dump(mode="json") for item in result.trace], ensure_ascii=False)
    assert "OperationalError" not in stored and "[SQL:" not in stored
    shown = json.dumps(result.process_steps, ensure_ascii=False)
    assert "OperationalError" not in shown and "查询执行出错" in shown


@pytest.mark.asyncio
async def test_a_model_failure_is_its_own_outcome_instead_of_a_spent_budget(fake_db: Session) -> None:
    snapshots: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        snapshots.append([step.to_dict() for step in steps])

    result = await runner_module.QueryLoopRunner(transport=_FailingTransport([])).run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_model_failure",
        on_step=on_step,
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "error"
    assert result.text == "模型这次没有回应，没查完。已查到的部分保留。"
    assert result.loop_actions == {"read_only": True, "model_failure": "UPSTREAM_TIMEOUT"}
    step = result.trace[0]
    assert (step.step, step.title, step.status) == (1, "模型提名", "FAILED")
    assert step.description == "模型提名失败：模型服务响应超时（UPSTREAM_TIMEOUT）"
    assert step.model_calls[0].model_dump() == {
        "stage": "judge",
        "model": "model",
        "duration_ms": step.model_calls[0].duration_ms,
        "result": "error",
        "code": "UPSTREAM_TIMEOUT",
    }
    # The failed step is part of what the user watched and what reloads.
    assert result.process_steps == snapshots[-1]
    assert result.process_steps[0]["status"] == "FAILED"
    assert [action.type for action in result.suggested_actions] == ["reanswer"] * 3


@pytest.mark.asyncio
async def test_cannot_answer_keeps_its_reason_and_can_be_re_answered(fake_db: Session) -> None:
    result = await _run_answer(
        fake_db,
        _FakeTransport(
            [
                {
                    "action": "cannot_answer",
                    "reason": "unsupported_combination",
                    "missing": "没有按行业分组再看回款的口径",
                    "alternatives": ["看看本月回款明细", "按客户看回款"],
                }
            ]
        ),
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "cannot_answer"
    assert (result.outcome_reason, result.outcome_detail) == ("unsupported_combination", "没有按行业分组再看回款的口径")
    assert result.loop_actions == {"uncovered_question": True}
    assert [action.type for action in result.suggested_actions] == ["ask_question"] * 2 + ["reanswer"] * 3
    assert [(step.title, step.status) for step in result.trace] == [("理解问题", "COMPLETED")]


@pytest.mark.asyncio
async def test_a_spent_budget_can_be_re_answered_too(fake_db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "ASSISTANT_LOOP_MAX_STEPS", 1)
    result = await _run_answer(
        fake_db,
        _RecordingTransport(
            [{"action": "call_tools", "calls": [_aggregate_call()]}, {"action": "answer", "text": "不该到达。"}]
        ),
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "budget_exhausted"
    assert [action.type for action in result.suggested_actions] == ["reanswer"] * 3
    assert [step.title for step in result.trace] == ["聚合回款"]


@pytest.mark.asyncio
async def test_permission_clipping_truncation_and_empty_results_are_three_different_facts(fake_db: Session) -> None:
    clipped = _measure_result().model_copy(
        update={
            "provenance": ProvenanceMetadata(
                metric_definition="测试口径",
                time_window=None,
                scope_label="仅本人",
                scope_clipped=True,
                scope_clip_reason="你只有本人范围的权限",
                verify_route=VerifyRoute(name="Customers"),
            ),
            "warnings": [QueryWarning(code="RESULT_TRUNCATED", message="结果过多，只保留前 100 条")],
        }
    )
    tools = _FakeTools()
    tools.measure = clipped
    runner = runner_module.QueryLoopRunner(transport=_FakeTransport([]), data_tools=tools)  # type: ignore[arg-type]
    executed = await runner._execute_call(_aggregate_call(), _tool_context(fake_db), deadline_at=monotonic() + 5)
    assert (executed.scope_clipped, executed.scope_clip_reason, executed.clipped, executed.empty) == (
        True,
        "你只有本人范围的权限",
        True,
        False,
    )
    tools.measure = clipped.model_copy(update={"status": "EMPTY", "series": [], "warnings": []})
    executed = await runner._execute_call(_aggregate_call(), _tool_context(fake_db), deadline_at=monotonic() + 5)
    assert (executed.ok, executed.empty, executed.hits) == (True, True, 0)


@pytest.mark.asyncio
async def test_today_focus_is_recorded_as_one_report_call(fake_db: Session) -> None:
    class _Focus:
        async def build(self, db, **kwargs):
            table = compose_today_focus_table(
                [{"urgency": "已逾期", "item": "逾期未回款", "customer_name": "", "due": "", "next": ""}] * 3
            )
            return TodayFocusResult(text="今天有 3 项需要关注。", blocks=[table])

    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport([{"action": "today_focus"}]),
        today_focus=_Focus(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="今天我该关注什么",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_focus",
    )
    assert isinstance(result, runner_module.LoopResult)
    step = result.trace[0]
    assert (step.title, len(step.calls)) == ("生成今日关注", 1)
    assert (step.calls[0].tool, step.calls[0].hits, step.calls[0].source) == (
        "today_focus",
        3,
        "逾期回款、停滞商机、承诺到期、待处理卡片",
    )
    assert [action.type for action in result.suggested_actions][:3] == ["reanswer"] * 3


def _tool_context(db: Session) -> AgentToolContext:
    return AgentToolContext(db=db, team_id=1, user_id=1, session_id=1, authorization="")


class _TimelineTools(_FakeTools):
    def execute_sync(self, tool_name, query, context):
        if tool_name == "get_timeline":
            return TimelineResult(
                query_id="qry_timeline",
                subject=query.subject,
                entries=[],
                scope_label="你有权查看的范围",
                scope_clipped=False,
            )
        if tool_name == "lookup_knowledge":
            raise LoopToolError("NOT_FOUND", "没有这份团队知识")
        if tool_name == "suggest_thresholds":
            raise LoopToolError("UPSTREAM_UNAVAILABLE", "上游暂时不可用")
        return super().execute_sync(tool_name, query, context)


async def _run_calls(db: Session, calls: list, transport: _FakeTransport | None = None) -> object:
    runner = runner_module.QueryLoopRunner(
        transport=transport
        or _FakeTransport([{"action": "call_tools", "calls": calls}, {"action": "answer", "text": "情况如下。"}]),
        data_tools=_TimelineTools(),  # type: ignore[arg-type]
    )
    return await runner.run(
        db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="这家上周聊到哪",
        permission_codes=frozenset({"customer:view:all", "payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_edges",
    )


@pytest.mark.asyncio
async def test_a_threshold_card_whose_candidates_fail_can_be_re_answered(fake_db: Session) -> None:
    query = AggregateQuery(
        resource="contract",
        ratios=[
            {
                "key": "big_ratio",
                "label": "大合同占比",
                "numerator": {"key": "big", "operator": "count", "field": "id"},
                "denominator": {"key": "all", "operator": "count", "field": "id"},
            }
        ],
    )
    result = await _run_calls(
        fake_db,
        [],
        transport=_FakeTransport(
            [{"action": "ask", "ask_kind": "threshold", "query": query, "threshold_field": "total_amount"}]
        ),
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "cannot_answer"
    # An honest unknown always leaves a way out: the server's default questions, then re-answer.
    assert [action.type for action in result.suggested_actions] == ["ask_question"] * 2 + ["reanswer"] * 3
    assert (result.trace[0].title, result.trace[0].status) == ("生成门槛候选", "FAILED")
    assert "门槛候选生成失败" in (result.trace[0].description or "")


@pytest.mark.asyncio
async def test_a_threshold_is_offered_only_when_the_query_contract_accepts_it(fake_db: Session) -> None:
    # A threshold applies to ratios only: a card for a plain measure could never be computed.
    measures_only = AggregateQuery(
        resource="contract",
        measures=[MeasureSpec(key="big_count", operator="count", field="id", rule="valid_contract")],
    )
    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [{"action": "ask", "ask_kind": "threshold", "query": measures_only, "threshold_field": "total_amount"}]
        ),
        data_tools=_FakeTools(),
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="大合同数量占比是多少",
        permission_codes=frozenset({"contract:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_threshold_contract",
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "cannot_answer" and result.clarification is None
    assert [action.type for action in result.suggested_actions] == ["ask_question"] * 2 + ["reanswer"] * 3
    assert (result.trace[0].status, result.trace[0].description) == (
        "FAILED",
        "门槛候选不能用于这个指标，未执行计算。",
    )
    # What does not fit this metric will not fit later either: the way out is to state the threshold.
    assert result.text == "门槛候选不能用于这个指标，没有执行计算。"
    assert "稍后再试" not in result.blocks[0].model_dump(mode="json")["text"]


@pytest.mark.asyncio
async def test_an_unregistered_caliber_word_can_be_re_answered(fake_db: Session) -> None:
    result = await _run_answer(
        fake_db, _FakeTransport([{"action": "ask", "ask_kind": "registered_ambiguity", "ambiguity_key": "nope"}])
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "cannot_answer"
    assert [action.type for action in result.suggested_actions] == ["ask_question"] * 2 + ["reanswer"] * 3
    assert (result.trace[0].status) == "FAILED"


@pytest.mark.asyncio
async def test_model_written_names_never_enter_the_record_and_long_ones_cannot_break_it() -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    # The knowledge table exists and is empty, so the lookup is a typed NOT_FOUND rather than a crash.
    Base.metadata.create_all(engine, tables=[AssistantTeamConvention.__table__])
    db = Session(bind=engine)
    long_name = "很长的客户名" * 26  # 130 characters, past every limit the record keeps.
    long_title = "很长的知识标题" * 12  # 96 characters: the longest title a nomination may carry.
    subject = EntityRef(
        ref_id="eref_customer_cus_long", resource="customer", public_id="cus_long", display_name=long_name
    )
    result = await _run_calls(
        db,
        [
            GetTimelineCall(tool="get_timeline", query=TimelineQuery(subject=subject)),
            LookupKnowledgeCall(tool="lookup_knowledge", title=long_title),
        ],
    )
    engine.dispose()
    assert isinstance(result, runner_module.LoopResult)
    step = result.trace[0]
    assert step.status == "COMPLETED"
    timeline = step.calls[0]
    # The record names the kind of record, never the name the model wrote (it may echo the user's sentence).
    assert timeline.conditions[0] == "对象：客户记录"
    # A title the data layer did not match is model text too: it is left out (the lookup was retried once).
    knowledge = step.calls[-1]
    assert (knowledge.status, knowledge.conditions, knowledge.error_code) == ("FAILED", [], "NOT_FOUND")
    assert [call.attempt for call in step.calls[1:]] == [1, 2]
    # The parameter summary keeps the nomination's own JSON by design; source and conditions never do.
    server_words = json.dumps([[call.source, call.conditions] for call in step.calls], ensure_ascii=False)
    assert "很长的客户名" not in server_words and "很长的知识标题" not in server_words
    assert "很长的客户名" in timeline.arguments_summary
    assert all(len(line) <= 120 for line in timeline.conditions)


class _FaultAfterFirstTransport(_RecordingTransport):
    """The first nomination arrives; the second call dies with an unexpected fault, not a typed model failure."""

    def __init__(self, first: object) -> None:
        super().__init__([first])
        self.calls = 0

    async def ainvoke_structured(self, **kwargs):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("unexpected fault inside the loop")
        return await super().ainvoke_structured(**kwargs)


@pytest.mark.asyncio
async def test_an_unexpected_fault_inside_the_loop_ends_the_turn_with_the_steps_done_so_far(
    fake_db: Session,
) -> None:
    frames: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        frames.append([step.to_dict() for step in steps])

    runner = runner_module.QueryLoopRunner(
        transport=_FaultAfterFirstTransport({"action": "call_tools", "calls": [_aggregate_call()]}),
        data_tools=_FakeTools(),  # type: ignore[arg-type]
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_crash",
        on_step=on_step,
    )
    assert isinstance(result, runner_module.LoopResult)
    # The owner gets the read-only closing, never the write flow's「没有写入客户活动」copy, and can re-answer.
    assert result.kind == "error"
    assert result.text == "这次没查完（助手内部出错）。可以重新回答。"
    assert result.loop_actions == {"read_only": True, "model_failure": "INTERNAL_ERROR"}
    assert [action.type for action in result.suggested_actions] == ["reanswer"] * 3
    # The step that was done stays on record; the fault is its own failed step with a plain sentence.
    assert [(step.step, step.title, step.status) for step in result.trace] == [
        (1, "聚合回款", "COMPLETED"),
        (2, "这一步出错", "FAILED"),
    ]
    assert result.trace[1].description == "助手内部出错，这一步没有查完。"
    assert frames[-1] == result.process_steps
    assert result.process_steps[-1]["status"] == "FAILED"


@pytest.mark.asyncio
async def test_over_long_or_blank_alternatives_from_the_model_do_not_crash_the_turn(fake_db: Session) -> None:
    result = await _run_answer(
        fake_db,
        _FakeTransport(
            [
                {
                    "action": "cannot_answer",
                    "reason": "not_in_crm",
                    "missing": "没有客户的行业字段",
                    "alternatives": ["   ", "很" * 300, "看看本月回款明细"],
                }
            ]
        ),
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "cannot_answer"
    asked = [action.label for action in result.suggested_actions if action.type == "ask_question"]
    assert asked == ["很" * 200, "看看本月回款明细"]


@pytest.mark.asyncio
async def test_a_tool_that_returns_a_list_of_rules_feeds_the_next_nomination(fake_db: Session) -> None:
    class _RulesTools(_FakeTools):
        def execute_sync(self, tool_name, query, context):
            if tool_name == "get_rules":
                return [
                    RuleInfo(
                        key="valid_contract", label="有效合同", definition="已签署且未作废", applies_to=["contract"]
                    )
                ]
            return super().execute_sync(tool_name, query, context)

    transport = _RecordingTransport(
        [
            {"action": "call_tools", "calls": [GetRulesCall(tool="get_rules", query=RuleQuery())]},
            {"action": "answer", "text": "有效合同指已签署且未作废的合同。"},
        ]
    )
    runner = runner_module.QueryLoopRunner(transport=transport, data_tools=_RulesTools())  # type: ignore[arg-type]
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="有效合同是什么意思",
        permission_codes=frozenset({"contract:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_rules",
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "answer"
    # The second nomination saw the rule list as JSON; before the fix this turn died with a TypeError.
    follow_up = json.loads(transport.prompts[1])
    assert follow_up["observations"][0]["result"][0]["key"] == "valid_contract"


@pytest.mark.asyncio
async def test_a_team_without_a_usable_model_is_the_nominations_typed_failure_not_a_loop_fault(
    fake_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(db, team_id):
        raise AssistantLLMError("AI 配置不完整", code=AssistantFailureCode.CONFIGURATION_ERROR)

    monkeypatch.setattr(runner_module, "team_model_credentials", unconfigured)
    result = await _run_answer(fake_db, _FakeTransport([{"action": "answer", "text": "不该到达。"}]))
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "error"
    assert result.loop_actions == {"read_only": True, "model_failure": "CONFIGURATION_ERROR"}
    assert result.text == "模型这次没有回应，没查完。已查到的部分保留。"
    step = result.trace[0]
    assert (step.title, step.status) == ("模型提名", "FAILED")
    assert step.description == "模型提名失败：模型配置不可用（CONFIGURATION_ERROR）"
    assert [(call.result, call.code) for call in step.model_calls] == [("error", "CONFIGURATION_ERROR")]


def test_an_ask_the_strict_contract_cannot_build_is_rejected_on_the_wire() -> None:
    query = AggregateQuery(resource="contract", measures=[MeasureSpec(key="count", operator="count", field="id")])
    with pytest.raises(ValidationError, match="threshold_field"):
        LoopNominationFlat.model_validate(
            {"action": "ask", "ask_kind": "threshold", "query": query, "threshold_field": None}
        )
    with pytest.raises(ValidationError, match="ambiguity_key"):
        LoopNominationFlat.model_validate({"action": "ask", "ask_kind": "registered_ambiguity"})
    # A long phrase is cut to what the card's fallback can hold instead of failing the conversion.
    long_phrase = LoopNominationFlat.model_validate(
        {"action": "ask", "ask_kind": "registered_ambiguity", "ambiguity_key": "performance", "prompt": "很" * 300}
    )
    assert len(nomination_from_flat(long_phrase).ask.phrase) == 200  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_a_caliber_card_shows_its_own_waiting_step_in_the_process_block(fake_db: Session) -> None:
    frames: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        frames.append([step.to_dict() for step in steps])

    runner = runner_module.QueryLoopRunner(
        transport=_FakeTransport(
            [{"action": "ask", "ask_kind": "registered_ambiguity", "ambiguity_key": "performance"}]
        )
    )
    result = await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月业绩多少",
        permission_codes=frozenset({"contract:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_card",
        on_step=on_step,
    )
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "ask"
    # The block is the trace's projection: the waiting step, never a made-up「理解问题 · 已完成」.
    assert [(step.title, step.status) for step in result.trace] == [("确认统计口径", "WAITING")]
    assert [(item["title"], item["status"]) for item in result.process_steps] == [("确认统计口径", "WAITING")]
    assert frames[-1] == result.process_steps


@pytest.mark.asyncio
async def test_a_fault_while_closing_keeps_one_record_for_the_step(
    fake_db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_answer(self, nomination, **kwargs):
        raise RuntimeError("fault while composing the answer")

    monkeypatch.setattr(runner_module.QueryLoopRunner, "_answer", broken_answer)
    result = await _run_answer(fake_db, _FakeTransport([{"action": "answer", "text": "不该到达。"}]))
    assert isinstance(result, runner_module.LoopResult)
    assert result.kind == "error"
    # The closing step is settled as failed under its own name; no second record shares its number.
    assert [(step.step, step.title, step.status) for step in result.trace] == [(1, "整理回答", "FAILED")]
    assert result.process_steps == [{"key": "loop_1", **result.process_steps[0]}]


@pytest.mark.asyncio
async def test_the_record_name_lookup_can_neither_fail_nor_delay_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    db = Session(bind=engine)
    subject = EntityRef(ref_id="eref_c", resource="customer", public_id="cus_c", display_name="云杉科技")
    call = GetTimelineCall(tool="get_timeline", query=TimelineQuery(subject=subject))
    executor = LoopToolExecutor(_TimelineTools())  # type: ignore[arg-type]
    context = AgentToolContext(db=db, team_id=1, user_id=1, session_id=1, authorization="")

    def broken_resolver(*args, **kwargs):
        raise RuntimeError("resolver blew up")

    monkeypatch.setattr("app.services.assistant.context_records.resolve_records", broken_resolver)
    executed = await executor.execute(call, context, deadline_at=monotonic() + 5)
    assert executed.ok and executed.conditions[0] == "对象：客户记录"

    def slow_resolver(*args, **kwargs):
        time.sleep(0.3)
        return []

    monkeypatch.setattr("app.services.assistant.context_records.resolve_records", slow_resolver)
    started = monotonic()
    executed = await executor.execute(call, context, deadline_at=started + 0.1)
    assert executed.ok and executed.conditions[0] == "对象：客户记录"
    # The lookup waited for nothing: the call came back around its own deadline, long before the 0.3 s lookup.
    assert monotonic() - started < 0.28
    engine.dispose()
