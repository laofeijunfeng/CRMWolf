from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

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
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.contracts import (
    AggregateCall,
    IssuedLoopClarification,
    LoopNominationRoot,
)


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
