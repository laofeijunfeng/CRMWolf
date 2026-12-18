"""CRM-295 at the public seam: every loop outcome is traced, and the trace reads back only for its owner."""
# ruff: noqa: RUF001 -- The tests use the exact Chinese UI copy.

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.crud import assistant_conversation as crud
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.schemas.assistant_conversation import ConversationClarificationRequest
from app.services.agent.data.contracts import (
    AggregateQuery,
    MeasureDefinition,
    MeasureResult,
    ThresholdCandidate,
    ThresholdSpec,
)
from app.services.agent.query.schemas import AggregateBucket, AggregateSeries, ProvenanceMetadata, VerifyRoute
from app.services.assistant.loop.composer import (
    compose_text_block,
    compose_threshold_clarification,
)
from app.services.assistant.loop.contracts import (
    IssuedLoopClarification,
    LoopResult,
    LoopTraceModelCall,
    LoopTraceStep,
    LoopTraceToolCall,
)
from app.services.assistant.loop.runner import reanswer_actions
from app.services.assistant.loop.trace import process_item_from_trace_step
from app.services.assistant.trace import build_entry_trace
from tests.unit.test_assistant_conversation import text
from tests.unit.test_assistant_multi_conversation import Loop, loop_service

# The shared in-memory database, its permission stub and the HTTP client fixture live next to the seam tests.
pytest_plugins = ("tests.unit.test_assistant_multi_conversation",)


def traced(kind: str, **extra) -> LoopResult:
    """One tool step exactly as the runner records it, with the process item projected from that record."""

    call = LoopTraceToolCall(
        tool="aggregate",
        call_index=0,
        attempt=1,
        arguments_summary='{"tool":"aggregate"}',
        source="回款",
        conditions=["范围：仅本人"],
        verify_route="Customers",
        status="COMPLETED",
        elapsed_ms=7,
        hits=12,
    )
    step = LoopTraceStep(
        step=1,
        title="聚合payment",
        status="COMPLETED",
        elapsed_ms=9,
        model_ms=2,
        tool_ms=7,
        calls=[call],
        model_calls=[LoopTraceModelCall(stage="judge", model="team-model", duration_ms=2, result="success")],
    )
    fields: dict[str, object] = {
        "kind": kind,
        "text": "本期回款如下。",
        "blocks": [compose_text_block("本期回款如下。")],
        "process_steps": [process_item_from_trace_step(step).model_dump(mode="json")],
        "trace": [step],
        "loop_actions": {"read_only": True},
        "read_only": kind == "answer",
        "suggested_actions": reanswer_actions("acm_trace"),
    }
    return LoopResult(**{**fields, **extra})


def entry_of(db, conversation_id: int) -> AssistantConversationEntry:
    return (
        db.query(AssistantConversationEntry)
        .filter_by(conversation_id=conversation_id)
        .order_by(AssistantConversationEntry.id.desc())
        .first()
    )


@pytest.mark.asyncio
async def test_the_process_block_and_the_trace_read_back_from_the_same_record(db, http):
    client, _user = http
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    reply = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-answer"))

    message = reply.conversation.messages[-1]
    entry_id = message.id.split(":")[0]
    assert message.ui is not None
    block = next(item for item in message.ui.blocks if item.type == "process")
    shown = block.items[0]
    assert (shown.elapsed_ms, shown.model_ms, shown.rejected) == (9, 2, False)
    assert [(call.tool, call.source, call.conditions, call.hits, call.status) for call in shown.calls] == [
        ("aggregate", "回款", ["范围：仅本人"], 12, "COMPLETED")
    ]

    response = client.get(
        f"/api/v1/assistant/conversation/entries/{entry_id}/trace", params={"conversation_id": state.public_id}
    )
    assert response.status_code == 200
    body = response.json()
    head = (body["entry_id"], body["outcome"], body["outcome_reason"], body["attempts"])
    assert head == (entry_id, "answer", None, 1)
    assert (body["elapsed_ms"], body["invalid_steps"], body["previous"]) == (9, 0, [])
    assert body["steps"][0]["calls"][0] == {
        "tool": "aggregate",
        "call_index": 0,
        "attempt": 1,
        "arguments_summary": '{"tool":"aggregate"}',
        "source": "回款",
        "conditions": ["范围：仅本人"],
        "verify_route": "Customers",
        "status": "COMPLETED",
        "elapsed_ms": 7,
        "hits": 12,
        "empty": False,
        "clipped": False,
        "scope_clipped": False,
        "scope_clip_reason": None,
        "error_code": None,
        "error_message": None,
    }
    assert body["model_calls"] == [
        {"step": 1, "stage": "judge", "model": "team-model", "duration_ms": 2, "result": "success", "code": None}
    ]


@pytest.mark.asyncio
async def test_the_trace_reads_back_only_for_its_owner(db, http):
    client, user = http
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    sent = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-owner"))
    entry_id = sent.conversation.messages[-1].id.split(":")[0]
    path = f"/api/v1/assistant/conversation/entries/{entry_id}/trace"

    assert client.get(path, params={"conversation_id": state.public_id}).status_code == 200
    user.id = 3
    assert client.get(path, params={"conversation_id": state.public_id}).status_code == 404
    user.id = 2
    assert client.get(path, params={"conversation_id": "asc_missing"}).status_code == 404
    missing_entry = client.get(
        "/api/v1/assistant/conversation/entries/acm_missing/trace",
        params={"conversation_id": state.public_id},
    )
    assert missing_entry.status_code == 404


@pytest.mark.asyncio
async def test_handoff_and_wait_answers_keep_their_loop_trace(db):
    handoff = LoopResult(
        kind="handoff_write",
        trace=[
            LoopTraceStep(
                step=1,
                title="转交写入流程",
                status="COMPLETED",
                elapsed_ms=3,
                model_ms=3,
                model_calls=[LoopTraceModelCall(stage="judge", model="team-model", duration_ms=3, result="success")],
            )
        ],
        read_only=False,
    )
    service = loop_service(Loop(handoff))
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "帮我记一条今天的沟通", "trace-handoff"))

    stored = entry_of(db, crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id).id)
    view = build_entry_trace(stored)
    assert view.outcome == "handoff_write" and view.attempts == 1
    assert [(step.title, step.model_calls[0].model) for step in view.steps] == [("转交写入流程", "team-model")]
    # A write handoff keeps the write flow's own stage card; the loop steps are not added as a second block.
    assert stored.command_json.get("process_steps") is None


@pytest.mark.asyncio
async def test_old_and_malformed_stored_traces_stay_readable(db, http):
    client, _user = http
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-old"))
    stored = entry_of(db, crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id).id)
    # The shape stored before CRM-295: two records for one step, dict model calls without a model, no new fields.
    stored.command_json = {
        **stored.command_json,
        "loop_trace": [
            {
                "step": 1,
                "title": "模型提名",
                "status": "COMPLETED",
                "description": None,
                "model_ms": 0,
                "tool_ms": 0,
                "rejected": False,
                "calls": [],
                "model_calls": [{"stage": "judge", "duration_ms": 12, "result": "success", "code": None}],
            },
            {
                "step": 1,
                "title": "并行查询 2 项数据",
                "status": "COMPLETED",
                "description": "来源：aggregate",
                "model_ms": 0,
                "tool_ms": 30,
                "rejected": False,
                "calls": [
                    {
                        "tool": "aggregate",
                        "arguments_summary": "{}",
                        "status": "FAILED",
                        "elapsed_ms": 3,
                        "hits": None,
                        "clipped": False,
                        "error_code": "INTERNAL_ERROR",
                        "error_message": "x" * 900,
                    }
                ],
                "model_calls": [],
            },
            {"step": "not-a-number"},
            "junk",
        ],
        "loop_outcome": {"kind": "no_such_kind", "reason": "no_such_reason"},
    }
    db.commit()

    body = client.get(
        f"/api/v1/assistant/conversation/entries/{stored.public_id}/trace",
        params={"conversation_id": state.public_id},
    ).json()

    assert (body["outcome"], body["outcome_reason"], body["invalid_steps"]) == (None, None, 2)
    assert [(step["step"], step["title"], step["elapsed_ms"]) for step in body["steps"]] == [
        (1, "模型提名", 0),
        (1, "并行查询 2 项数据", 30),
    ]
    assert body["model_calls"] == [
        {"step": 1, "stage": "judge", "model": "", "duration_ms": 12, "result": "success", "code": None}
    ]
    assert body["steps"][1]["calls"][0]["error_message"] == "x" * 300


@pytest.mark.asyncio
async def test_a_same_entry_retry_keeps_the_finished_trace_in_the_history(db):
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-retry"))
    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)
    stored = entry_of(db, conversation.id)
    finished = list(stored.command_json["loop_trace"])
    # The entry failed on the root path after the loop ran, which is what makes a same-entry retry eligible.
    stored.error_code, stored.error_retryable = "UPSTREAM_TIMEOUT", True
    db.commit()

    crud.claim_root_retry(db, conversation, stored, expected_version=conversation.version)

    reopened = build_entry_trace(stored)
    assert (reopened.steps, reopened.outcome, reopened.attempts) == ([], None, 2)
    assert [(attempt.outcome, attempt.steps[0].title) for attempt in reopened.previous] == [("answer", "聚合payment")]
    assert stored.command_json["loop_trace_history"][0]["steps"] == finished

    stored.command_json = {
        **stored.command_json,
        "loop_trace": [step.model_dump(mode="json") for step in traced("error").trace],
        "loop_outcome": {"kind": "error", "reason": None},
    }
    db.commit()
    again = build_entry_trace(stored)
    assert (again.outcome, again.attempts, len(again.previous)) == ("error", 2, 1)
    assert again.previous[0].outcome == "answer"


@pytest.mark.asyncio
async def test_only_the_two_uncovered_reasons_are_recorded_and_counted_per_week(db, http, monkeypatch):
    client, _user = http

    def cannot(reason: str, detail: str) -> LoopResult:
        uncovered = reason in {"not_in_crm", "unsupported_combination"}
        return traced(
            "cannot_answer",
            outcome_reason=reason,
            outcome_detail=detail,
            loop_actions={"uncovered_question": uncovered},
            suggested_actions=[],
        )

    service = loop_service(
        Loop(
            cannot("unsupported_combination", "没有按行业看回款的口径"),
            cannot("out_of_scope", "天气不在 CRM 里"),
            cannot("not_in_crm", "没有客户的行业字段"),
        )
    )
    state = service.open(db, team_id=1, user_id=2)
    for key, question in (
        ("uncovered-combo", "按行业看回款"),
        ("uncovered-scope", "明天天气怎么样"),
        ("uncovered-missing", "各行业的客户数"),
    ):
        view = service.read(db, team_id=1, user_id=2, conversation_id=state.public_id)
        await service.submit_text(db, team_id=1, user_id=2, request=text(view, question, key))

    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)
    rows = db.query(AssistantUncoveredQuestion).order_by(AssistantUncoveredQuestion.id).all()
    # 「不在 CRM 范围」is an honest unknown, not a gap in what the data layer can express.
    assert [(row.reason, row.detail, row.conversation_id) for row in rows] == [
        ("unsupported_combination", "没有按行业看回款的口径", conversation.id),
        ("not_in_crm", "没有客户的行业字段", conversation.id),
    ]

    path = "/api/v1/assistant/uncovered-questions/weekly"
    # The fixture's member holds customer permissions only.
    assert client.get(path).status_code == 403
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code="ai:manage")],
    )
    body = client.get(path, params={"weeks": 4}).json()
    assert [week["total"] for week in body["weeks"]] == [0, 0, 0, 2]
    assert body["weeks"][-1]["by_reason"] == {"not_in_crm": 1, "unsupported_combination": 1}
    assert body["total"] == 2
    assert [example["reason"] for example in body["examples"]] == ["not_in_crm", "unsupported_combination"]
    assert client.get(path, params={"weeks": 53}).status_code == 422


def _threshold_ask(conversation_id: int) -> LoopResult:
    candidates = [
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
    ]
    record = IssuedLoopClarification(
        submit_action_id="loopclar_trace",
        prompt="「大合同」的门槛是多少？",
        query_template=AggregateQuery(
            resource="contract",
            ratios=[
                {
                    "key": "big_ratio",
                    "label": "大合同占比",
                    "numerator": {"key": "big", "operator": "count", "field": "id"},
                    "denominator": {"key": "all", "operator": "count", "field": "id"},
                }
            ],
        ),
        threshold_field="total_amount",
        options=candidates,
        expires_at=(datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
        conversation_id=conversation_id,
        team_id=1,
        user_id=2,
    )
    return LoopResult(
        kind="ask",
        text=record.prompt,
        blocks=[
            compose_threshold_clarification(
                prompt=record.prompt, candidates=record.options, submit_action_id=record.submit_action_id
            )
        ],
        clarification=record.model_dump(mode="json"),
        trace=[LoopTraceStep(step=1, title="生成门槛候选", status="COMPLETED")],
        read_only=True,
    )


class _Measures:
    """The data layer's answer to the chosen threshold: one ratio series with its provenance."""

    def execute_sync(self, tool_name, query, context):
        assert (tool_name, query.threshold) == (
            "aggregate",
            ThresholdSpec(field="total_amount", gte=Decimal("1000000")),
        )
        return MeasureResult(
            query_id="qry_threshold",
            resource="contract",
            status="SUCCESS",
            series=[
                AggregateSeries(
                    key="big_ratio",
                    label="大合同占比",
                    metric_key="big_ratio",
                    value_format="ratio",
                    role="primary",
                    buckets=[AggregateBucket(key="all", label="全部", value=Decimal("0.25"), display="25%")],
                )
            ],
            definitions=[MeasureDefinition(key="big_ratio", label="大合同占比", definition="大合同占比")],
            provenance=ProvenanceMetadata(
                metric_definition="大合同占比",
                time_window=None,
                scope_label="仅本人",
                scope_clipped=False,
                verify_route=VerifyRoute(name="Contracts"),
            ),
        )


@pytest.mark.asyncio
async def test_a_threshold_selection_is_traced_and_re_answerable_like_any_other_turn(db, monkeypatch):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    service = loop_service(Loop(_threshold_ask(conversation.id)))
    monkeypatch.setattr("app.services.agent.data.tools.DataReadTools", _Measures)
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "大合同金额占比是多少", "threshold-ask"))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    reply = await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id="loopclar_trace",
            value="0",
            expected_version=view.version,
            client_request_id="threshold-select",
        ),
    )

    message = reply.conversation.messages[-1]
    assert "口径由你确认。" in message.text
    assert message.ui is not None
    assert [action.type for action in message.ui.suggested_actions] == [
        "reanswer",
        "reanswer",
        "reanswer",
        "request_metric_registration",
    ]
    stored = entry_of(db, conversation.id)
    assert stored.command_json["operation"] == "loop_clarification"
    trace = build_entry_trace(stored)
    assert (trace.outcome, trace.outcome_reason) == ("answer", None)
    assert [(step.title, step.status) for step in trace.steps] == [("按所选门槛计算", "COMPLETED")]
    call = trace.steps[0].calls[0]
    assert call.tool == "aggregate" and call.source and call.hits == 1
    assert any(line.startswith("门槛：") for line in call.conditions)
    # The process block of that answer shows the same call as the record.
    block = next(item for item in message.ui.blocks if item.type == "process")
    assert [(shown.tool, shown.hits) for shown in block.items[0].calls] == [("aggregate", 1)]


@pytest.mark.asyncio
async def test_a_failed_threshold_selection_keeps_a_failed_step_without_the_exception(db, monkeypatch):
    class _Broken:
        def execute_sync(self, tool_name, query, context):
            raise RuntimeError("secret-token [SQL: SELECT …] [parameters: (1, 'private')]")

    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    service = loop_service(Loop(_threshold_ask(conversation.id)))
    monkeypatch.setattr("app.services.agent.data.tools.DataReadTools", _Broken)
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "大合同金额占比是多少", "threshold-ask"))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    reply = await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id="loopclar_trace",
            value="0",
            expected_version=view.version,
            client_request_id="threshold-select-fails",
        ),
    )

    message = reply.conversation.messages[-1]
    assert message.ui is not None
    assert [action.type for action in message.ui.suggested_actions] == ["reanswer"] * 3
    shown = json.dumps(message.model_dump(mode="json"), ensure_ascii=False)
    assert "secret-token" not in shown and "查询执行出错" in shown
    trace = build_entry_trace(entry_of(db, conversation.id))
    assert (trace.outcome, trace.steps[0].status) == ("cannot_answer", "FAILED")
    assert trace.steps[0].calls[0].error_message == "查询执行出错，请稍后重试"
