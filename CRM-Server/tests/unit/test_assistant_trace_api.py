"""CRM-295 at the public seam: every loop outcome is traced, and the trace reads back only for its owner."""
# ruff: noqa: RUF001 -- The tests use the exact Chinese UI copy.

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.crud import assistant_conversation as crud
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.schemas.assistant_conversation import (
    ConversationClarificationRequest,
    ConversationMessage,
    ConversationReanswerRequest,
)
from app.services.agent.bi.orchestrator import BIOrchestrationResult
from app.services.agent.data.contracts import (
    AggregateQuery,
    MeasureDefinition,
    MeasureResult,
    MeasureSpec,
    ThresholdCandidate,
    ThresholdSpec,
    TimelineQuery,
    TimelineResult,
)
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    EntityRef,
    ProvenanceMetadata,
    VerifyRoute,
)
from app.services.assistant.conversation import ConversationService
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.composer import (
    compose_text_block,
    compose_threshold_clarification,
)
from app.services.assistant.loop.contracts import (
    GetTimelineCall,
    IssuedLoopClarification,
    LoopResult,
    LoopTraceModelCall,
    LoopTraceStep,
    LoopTraceToolCall,
)
from app.services.assistant.loop.runner import reanswer_actions
from app.services.assistant.loop.trace import process_item_from_trace_step
from app.services.assistant.trace import build_entry_trace
from app.services.assistant.ui_projection import _process_block
from tests.unit.test_assistant_conversation import text
from tests.unit.test_assistant_loop import (
    _aggregate_call,
    _FailingTransport,
    _FakeTools,
    _RecordingTransport,
)
from tests.unit.test_assistant_multi_conversation import (
    FakeBI,
    Loop,
    answered,
    customer,
    loop_service,
    registered_ask,
)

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
    # Model calls stay on their step; the view does not duplicate them at the top level.
    assert "model_calls" not in body
    assert body["steps"][0]["model_calls"] == [
        {"stage": "judge", "model": "team-model", "duration_ms": 2, "result": "success", "code": None}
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
async def test_draft_turn_keeps_its_loop_trace(db):
    from tests.unit.test_assistant_conversation import task

    service = loop_service(Loop())
    state = service.open(db, team_id=1, user_id=2)
    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)
    draft = task(db, conversation_id=conversation.id, goal="帮我记一条今天的沟通")
    result = LoopResult(
        kind="answer",
        text="已整理好跟进草稿，请核对。",
        draft_task_public_id=draft.public_id,
        read_only=False,
        trace=[
            LoopTraceStep(
                step=1,
                title="创建跟进草稿",
                status="COMPLETED",
                elapsed_ms=3,
                model_ms=3,
                model_calls=[LoopTraceModelCall(stage="judge", model="team-model", duration_ms=3, result="success")],
            )
        ],
    )
    service = loop_service(Loop(result))
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "帮我记一条今天的沟通", "trace-write"))

    stored = entry_of(db, conversation.id)
    view = build_entry_trace(stored)
    assert view.outcome == "answer" and view.attempts == 1
    assert [(step.title, step.model_calls[0].model) for step in view.steps] == [("创建跟进草稿", "team-model")]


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
            {
                "step": 2,
                "title": "整理回答",
                "status": "COMPLETED",
                "calls": [{"tool": "aggregate", "status": "COMPLETED", "elapsed_ms": 3}, "junk-call"],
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

    # Two unreadable steps and one call that was not a record are left out and counted, never rebuilt.
    assert (body["outcome"], body["outcome_reason"], body["invalid_steps"]) == (None, None, 3)
    assert [(step["step"], step["title"], step["elapsed_ms"]) for step in body["steps"]] == [
        (1, "模型提名", 0),
        (1, "并行查询 2 项数据", 30),
        (2, "整理回答", 0),
    ]
    assert [(call["call_index"], call["tool"]) for call in body["steps"][2]["calls"]] == [(0, "aggregate")]
    assert body["steps"][0]["model_calls"] == [
        {"stage": "judge", "model": "", "duration_ms": 12, "result": "success", "code": None}
    ]
    assert body["steps"][1]["calls"][0]["error_message"] == "x" * 300


@pytest.mark.asyncio
async def test_a_parallel_step_stored_before_call_index_keeps_every_call(db, http):
    client, _user = http
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-legacy-calls"))
    stored = entry_of(db, crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id).id)
    # Before CRM-295 a step listed its parallel calls side by side, with no call_index and no attempt.
    stored.command_json = {
        **stored.command_json,
        "loop_trace": [
            {
                "step": 1,
                "title": "并行查询 2 项数据",
                "status": "COMPLETED",
                "tool_ms": 30,
                "calls": [
                    {"tool": "query_records", "status": "FAILED", "elapsed_ms": 3, "error_code": "UPSTREAM_TIMEOUT"},
                    {"tool": "aggregate", "status": "COMPLETED", "elapsed_ms": 27, "hits": 12},
                ],
            }
        ],
    }
    db.commit()

    steps = client.get(
        f"/api/v1/assistant/conversation/entries/{stored.public_id}/trace",
        params={"conversation_id": state.public_id},
    ).json()["steps"]

    # Two calls of one step, not one call with a fabricated first attempt.
    assert [(call["call_index"], call["attempt"], call["tool"], call["status"]) for call in steps[0]["calls"]] == [
        (0, 1, "query_records", "FAILED"),
        (1, 1, "aggregate", "COMPLETED"),
    ]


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
    # CRM-307: all five cannot_answer reasons are recorded so admins can triage and dismiss or resolve them.
    assert [(row.reason, row.detail, row.conversation_id) for row in rows] == [
        ("unsupported_combination", "没有按行业看回款的口径", conversation.id),
        ("out_of_scope", "天气不在 CRM 里", conversation.id),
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
    assert [week["total"] for week in body["weeks"]] == [0, 0, 0, 3]
    assert body["weeks"][-1]["by_reason"] == {
        "not_in_crm": 1,
        "unsupported_combination": 1,
        "permission_denied": 0,
        "not_found": 0,
        "out_of_scope": 1,
    }
    assert body["total"] == 3
    assert [example["reason"] for example in body["examples"]] == [
        "not_in_crm",
        "out_of_scope",
        "unsupported_combination",
    ]
    assert client.get(path, params={"weeks": 53}).status_code == 422


def _threshold_ask(conversation_id: int, template: AggregateQuery | None = None) -> LoopResult:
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
        query_template=template
        or AggregateQuery(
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
    assert message.text == "按「≥ ¥100 万」计算（门槛由你确认）。"
    # The pick's bubble shows the threshold chosen;「编辑重问」gets the question behind the card.
    picked = reply.conversation.messages[-2]
    assert (picked.role, picked.reask_text) == ("user", "大合同金额占比是多少")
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
async def test_a_card_whose_threshold_query_is_rejected_fails_closed_instead_of_crashing(db, monkeypatch):
    # Plain-measure thresholds are now supported; a template rejected by query validation must still fail closed.
    from app.services.agent.query.executor import CRMQueryExecutionError
    from app.services.agent.query.schemas import QueryError

    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    bad_template = AggregateQuery(
        resource="contract",
        measures=[MeasureSpec(key="big_count", operator="count", field="id")],
        top_n=5,
    )

    class _RejectingTools:
        def execute_sync(self, tool_name, query, context):
            raise CRMQueryExecutionError(
                QueryError(code="QUERY_INVALID", message="top_n 需要同时指定 group_by", retryable=False)
            )
    monkeypatch.setattr("app.services.agent.data.tools.DataReadTools", _RejectingTools)
    service = loop_service(Loop(_threshold_ask(conversation.id, template=bad_template)))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "大合同数量占比是多少", "legacy-card"))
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
            client_request_id="legacy-card-select",
        ),
    )

    message = reply.conversation.messages[-1]
    assert message.ui is not None
    assert [block.type for block in message.ui.blocks] == ["process", "error"]
    assert "top_n 需要同时指定 group_by" in message.ui.blocks[1].message
    trace = build_entry_trace(entry_of(db, conversation.id))
    assert (trace.outcome, trace.steps[0].status) == ("cannot_answer", "FAILED")
    assert trace.steps[0].calls[0].error_code == "QUERY_INVALID"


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


def _timeline_runner(transport) -> runner_module.QueryLoopRunner:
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
                raise LookupError("没有这份团队知识")
            return super().execute_sync(tool_name, query, context)

    return runner_module.QueryLoopRunner(transport=transport, data_tools=_TimelineTools())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_reloaded_process_block_is_the_last_live_frame(db, monkeypatch):
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda db, team_id: ("host", "key", "model"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr(runner_module, "team_disable_thinking", lambda db, team_id: False)
    frames: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        frames.append([step.to_dict() for step in steps])

    subject = EntityRef(ref_id="eref_c", resource="customer", public_id="cus_c", display_name="云杉科技")
    runner = _timeline_runner(
        _RecordingTransport(
            [
                {
                    "action": "call_tools",
                    "calls": [
                        _aggregate_call(),
                        GetTimelineCall(tool="get_timeline", query=TimelineQuery(subject=subject)),
                    ],
                },
                {"action": "answer", "text": "回款情况如下。"},
            ]
        )
    )
    result = await runner.run(
        db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="这家上周聊到哪",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        entry_public_id="acm_same",
        on_step=on_step,
    )
    message = ConversationMessage(
        id="acm_same:reply",
        role="assistant",
        text=result.text,
        at="2026-12-19T00:00:00",
        process_steps=result.process_steps,
        process_title="查了什么",
    )
    # What the page streamed last is what it gets back after a reload, field for field.
    assert [item.model_dump(mode="json") for item in _process_block(message).items] == frames[-1]
    assert _process_block(message).items[0].calls[0].conditions == ["范围：仅本人"]
    assert _process_block(message).items[0].calls[1].conditions[0] == "对象：客户记录"


@pytest.mark.asyncio
async def test_a_failure_code_keeps_its_underscores_after_reload(db, monkeypatch):
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda db, team_id: ("host", "key", "model"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr(runner_module, "team_disable_thinking", lambda db, team_id: False)
    frames: list[list[dict[str, object]]] = []

    async def on_step(steps) -> None:
        frames.append([step.to_dict() for step in steps])

    result = await runner_module.QueryLoopRunner(transport=_FailingTransport([])).run(
        db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="本月回款多少",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        entry_public_id="acm_underscore",
        on_step=on_step,
    )
    message = ConversationMessage(
        id="acm_underscore:reply",
        role="assistant",
        text=result.text,
        at="2026-12-19T00:00:00",
        process_steps=result.process_steps,
        process_title="查了什么",
    )
    item = _process_block(message).items[0]
    assert item.description == "分析失败：助手响应超时"
    assert result.trace[0].model_calls[0].code == "UPSTREAM_TIMEOUT"
    assert item.model_dump(mode="json") == frames[-1][0]


def test_a_second_loop_run_on_the_same_entry_keeps_the_first_trace_in_the_history():
    entry = AssistantConversationEntry(public_id="acm_twice", command_json={}, created_time=datetime.now(UTC))

    def record(index: int) -> None:
        ConversationService._record_loop_outcome(
            entry,
            LoopResult(kind="answer", trace=[LoopTraceStep(step=1, title=f"第 {index} 次循环")]),
        )

    record(1)
    # The same result is recorded again where it is finished: that is not a second run.
    record(1)
    assert entry.command_json.get("loop_trace_history", []) == []
    record(2)
    assert [step["title"] for step in entry.command_json["loop_trace_history"][0]["steps"]] == ["第 1 次循环"]
    assert [step["title"] for step in entry.command_json["loop_trace"]] == ["第 2 次循环"]
    # Only the last three earlier runs are kept.
    for index in range(3, 8):
        record(index)
    assert len(entry.command_json["loop_trace_history"]) == 3
    assert build_entry_trace(entry).attempts == 4


@pytest.mark.asyncio
async def test_answering_a_caliber_card_settles_the_step_that_asked(db):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    record, ask = registered_ask(conversation.id)
    ask.trace = [LoopTraceStep(step=1, title="确认统计口径", status="WAITING")]
    # The runner emits the waiting step, so the block carries it from the start.
    ask.process_steps = [process_item_from_trace_step(ask.trace[0]).model_dump(mode="json")]
    bi = FakeBI()
    service = loop_service(Loop(ask, answered("重新回答的结果。")), bi_orchestrator=bi)
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "card-ask"))
    asking = entry_of(db, conversation.id)
    assert [(step.title, step.status) for step in build_entry_trace(asking).steps] == [("确认统计口径", "WAITING")]
    assert [(item["title"], item["status"]) for item in asking.command_json["process_steps"]] == [
        ("确认统计口径", "WAITING")
    ]

    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    reply = await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=record.submit_action_id,
            value=record.options[0].value,
            expected_version=view.version,
            client_request_id="card-answer",
        ),
    )

    settled = build_entry_trace(asking).steps[0]
    assert (settled.status, settled.description) == ("COMPLETED", f"已选：{record.options[0].label}")
    # The process block of the asking turn is settled the same way; it is the trace's projection.
    shown = asking.command_json["process_steps"][0]
    assert (shown["title"], shown["status"], shown["description"]) == (
        "确认统计口径",
        "COMPLETED",
        f"已选：{record.options[0].label}",
    )
    # The card's answer is a read-only answer like any other (ADR 0013 §4): its action row appears with it,
    # and re-answering it re-asks the question the card asked, never the option's label.
    answer = db.query(AssistantConversationEntry).order_by(AssistantConversationEntry.id.desc()).first()
    actions = answer.command_json["loop_actions"]
    assert actions["read_only"] is True
    assert [action["type"] for action in actions["suggested_actions"]] == ["reanswer"] * 3
    shown_actions = [action.type for action in reply.conversation.messages[-1].ui.suggested_actions]
    assert shown_actions.count("reanswer") == 3
    assert answer.command_json["effective_text"] == "本月业绩多少"
    # The bubble shows what the owner picked;「编辑重问」gets the question behind the card.
    picked = reply.conversation.messages[-2]
    assert (picked.role, picked.text, picked.reask_text) == ("user", record.options[0].label, "本月业绩多少")

    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.reanswer(
        db,
        team_id=1,
        user_id=2,
        request=ConversationReanswerRequest(
            conversation_id=conversation.public_id,
            entry_id=answer.public_id,
            mode="again",
            expected_version=view.version,
            client_request_id="card-answer-reanswer",
        ),
    )
    again = db.query(AssistantConversationEntry).order_by(AssistantConversationEntry.id.desc()).first()
    assert (again.command_json["reanswer_source"], again.command_json["effective_text"]) == (
        answer.public_id,
        "本月业绩多少",
    )


@pytest.mark.asyncio
async def test_bare_confirmation_reshow_keeps_its_loop_trace(db):
    from tests.unit.test_assistant_multi_conversation import confirmation_task

    waiting = confirmation_task(db)
    service = loop_service(Loop())
    state = service.open(db, team_id=1, user_id=2)
    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)
    conversation.focused_task_public_id = waiting.public_id
    waiting.conversation_id = conversation.id
    db.commit()

    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "确认", "answer-wait"))

    view = build_entry_trace(entry_of(db, conversation.id))
    assert view.outcome == "answer"
    assert [(step.title, step.status) for step in view.steps] == [("提醒点击卡片确认", "COMPLETED")]


@pytest.mark.asyncio
async def test_a_record_condition_carries_the_name_the_server_resolved(db, monkeypatch):
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda db, team_id: ("host", "key", "model"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr(runner_module, "team_disable_thinking", lambda db, team_id: False)
    customer(db, "cus_tl", "云杉科技有限公司")
    db.commit()
    # The nomination may carry any text as the record's name; only the server's own name is recorded.
    subject = EntityRef(ref_id="eref_c", resource="customer", public_id="cus_tl", display_name="模型随手写的名字")
    result = await _timeline_runner(
        _RecordingTransport(
            [
                {
                    "action": "call_tools",
                    "calls": [GetTimelineCall(tool="get_timeline", query=TimelineQuery(subject=subject))],
                },
                {"action": "answer", "text": "最近一次沟通在上周。"},
            ]
        )
    ).run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=1,
        question="这家上周聊到哪",
        permission_codes=frozenset({"customer:view:all"}),
        authorization=None,
        entry_public_id="acm_named",
    )
    call = result.trace[0].calls[0]
    assert call.conditions[0] == "对象：云杉科技有限公司"
    server_words = json.dumps([call.source, call.conditions], ensure_ascii=False)
    assert "模型随手写的名字" not in server_words


class _StepsBI(FakeBI):
    """The pipeline behind a caliber card, leaving the two process steps the real one leaves."""

    async def execute_spec(self, **kwargs):
        return replace(
            await super().execute_spec(**kwargs),
            process_steps=[
                {"key": "route", "title": "理解查询意图", "status": "COMPLETED", "elapsed_ms": 4, "clipped": False},
                {"key": "query", "title": "查询 CRM 数据", "status": "COMPLETED", "elapsed_ms": 9, "clipped": False},
            ],
        )


@pytest.mark.asyncio
async def test_a_card_answer_turn_is_on_record_like_any_other_turn(db):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    record, ask = registered_ask(conversation.id)
    service = loop_service(Loop(ask), bi_orchestrator=_StepsBI())
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "card-ask-steps"))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=record.submit_action_id,
            value=record.options[0].value,
            expected_version=view.version,
            client_request_id="card-answer-steps",
        ),
    )

    answer = db.query(AssistantConversationEntry).order_by(AssistantConversationEntry.id.desc()).first()
    trace = build_entry_trace(answer)
    # The pipeline's steps are the record of that turn, the same ones its process block shows.
    assert (trace.outcome, trace.outcome_reason) == ("answer", None)
    assert [(step.step, step.title, step.status) for step in trace.steps] == [
        (1, "理解查询意图", "COMPLETED"),
        (2, "查询 CRM 数据", "COMPLETED"),
    ]
    assert [(item["title"], item["status"]) for item in answer.command_json["process_steps"]] == [
        ("理解查询意图", "COMPLETED"),
        ("查询 CRM 数据", "COMPLETED"),
    ]


@pytest.mark.asyncio
async def test_a_card_settled_by_preference_shows_the_skipped_wait_and_the_preference_step(db):
    from tests.unit.test_assistant_multi_conversation import save_default_meaning

    save_default_meaning(db)
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    _record, ask = registered_ask(conversation.id)
    ask.trace = [LoopTraceStep(step=1, title="确认统计口径", status="WAITING")]
    ask.process_steps = [process_item_from_trace_step(ask.trace[0]).model_dump(mode="json")]
    service = loop_service(Loop(ask), bi_orchestrator=FakeBI())
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "preference-trace"))

    stored = entry_of(db, conversation.id)
    shown = [(item["title"], item["status"]) for item in stored.command_json["process_steps"]]
    recorded = [(step.title, step.status) for step in build_entry_trace(stored).steps]
    assert shown == recorded == [("确认统计口径", "SKIPPED"), ("按你的偏好取口径", "COMPLETED")]
    assert stored.command_json["process_steps"][-1]["elapsed_ms"] >= 0


@pytest.mark.asyncio
async def test_an_unreadable_step_counts_once_whatever_it_contained(db, http):
    client, _user = http
    service = loop_service(Loop(traced("answer")))
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月回款多少", "trace-unreadable"))
    stored = entry_of(db, crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id).id)
    stored.command_json = {
        **stored.command_json,
        "loop_trace": [{"step": 1, "status": "BOGUS", "calls": ["junk", {"tool": "aggregate"}]}],
    }
    db.commit()

    body = client.get(
        f"/api/v1/assistant/conversation/entries/{stored.public_id}/trace",
        params={"conversation_id": state.public_id},
    ).json()

    assert (body["steps"], body["invalid_steps"]) == ([], 1)


def test_only_a_card_choice_message_carries_the_question_to_put_back():
    from app.services.assistant.conversation import _inherit_question, _reask_text

    image_turn = AssistantConversationEntry(
        public_id="acm_img",
        user_text="本月回款多少",
        command_json={
            "operation": "text",
            "effective_text": "本月回款多少\n\n[图片内容]\n图1：张总确认周五演示。",
        },
    )
    # A question with an image puts back what the owner typed, never what the server read off the image.
    assert _reask_text(image_turn) is None
    card = AssistantConversationEntry(
        public_id="acm_card", user_text="有效合同签约额", command_json={"operation": "bi_clarification"}
    )
    # A card answer stored before card answers kept their question has nothing to put back but the option.
    assert _reask_text(card) is None
    _inherit_question(card, image_turn)
    assert card.command_json["effective_text"].startswith("本月回款多少\n\n[图片内容]")
    assert _reask_text(card) == "本月回款多少"


@pytest.mark.asyncio
async def test_a_card_issued_after_a_reanswer_still_puts_back_the_original_question(db):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    record, ask = registered_ask(conversation.id)
    service = loop_service(Loop(answered("先答一次。"), ask), bi_orchestrator=FakeBI())
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "card-after-reanswer"))
    answered_entry = entry_of(db, conversation.id)
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    # The re-answer turn has no text of its own; the card it issues still knows the question behind it.
    await service.reanswer(
        db,
        team_id=1,
        user_id=2,
        request=ConversationReanswerRequest(
            conversation_id=conversation.public_id,
            entry_id=answered_entry.public_id,
            mode="again",
            expected_version=view.version,
            client_request_id="reanswer-then-card",
        ),
    )
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    reply = await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=record.submit_action_id,
            value=record.options[0].value,
            expected_version=view.version,
            client_request_id="card-after-reanswer-pick",
        ),
    )

    picked = reply.conversation.messages[-2]
    assert (picked.role, picked.text, picked.reask_text) == ("user", record.options[0].label, "本月业绩多少")


class _UnansweredBI(FakeBI):
    """The pipeline stopping before any step ran: no permission for the chosen caliber."""

    async def execute_spec(self, **kwargs):
        from app.services.agent.bi.orchestrator import UnansweredItem

        return BIOrchestrationResult(
            kind="analytics",
            unanswered=(UnansweredItem(item="有效合同签约额", reason="permission_denied"),),
        )


@pytest.mark.asyncio
async def test_a_card_answer_that_did_not_answer_is_still_on_record(db):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    record, ask = registered_ask(conversation.id)
    service = loop_service(Loop(ask), bi_orchestrator=_UnansweredBI())
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)
    await service.submit_text(db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "card-ask-unanswered"))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=record.submit_action_id,
            value=record.options[0].value,
            expected_version=view.version,
            client_request_id="card-answer-unanswered",
        ),
    )

    answer = db.query(AssistantConversationEntry).order_by(AssistantConversationEntry.id.desc()).first()
    trace = build_entry_trace(answer)
    # The turn is on record as not answered, with the step that stopped it and the reason the owner was given.
    assert (trace.outcome, trace.outcome_reason) == ("cannot_answer", None)
    assert [(step.step, step.title, step.status) for step in trace.steps] == [(1, "查询 CRM 数据", "FAILED")]
    assert trace.steps[0].description and "有效合同签约额" in trace.steps[0].description
