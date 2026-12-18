from __future__ import annotations

import json
from decimal import Decimal
from time import monotonic

import pytest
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
    ThresholdCandidate,
    ThresholdCandidatesResult,
    ThresholdSpec,
)
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    ProvenanceMetadata,
    VerifyRoute,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.contracts import (
    AggregateCall,
    IssuedLoopClarification,
    LookupKnowledgeCall,
    LoopNominationRoot,
    LoopRecordContext,
    LoopTeamConventions,
    LoopUserPreferences,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT, build_user_prompt
from app.services.assistant.loop.tools import LoopToolExecutor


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
        definitions=[
            MeasureDefinition(key="amount", label="回款金额", definition="测试口径")
        ],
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
                {"action":"call_tools","calls":[AggregateCall(tool="aggregate", query=query)]},
                {"action":"answer","text":"本期回款情况如下。"},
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
                {"action":"call_tools","calls":[AggregateCall(tool="aggregate", query=query)]},
                {"action":"answer","text":"不应出现"},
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
        prompt="“大合同”的门槛是多少？",  # noqa: RUF001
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
    assert sorted(bare) == ["catalog", "mode", "mode_instruction", "observations", "question", "tools", "wait"]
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
