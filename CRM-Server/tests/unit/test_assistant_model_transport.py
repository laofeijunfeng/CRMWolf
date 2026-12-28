"""Production assistant model calls fail closed and use activity-specific rubrics."""

import json
import logging
from contextvars import Context
from datetime import datetime, timedelta

import httpx
import pytest

from app.services.assistant import failure_contract, model_transport
from app.services.assistant.llm import AssistantLLM
from app.services.assistant.llm_contracts import ActivityReading, KindDecision
from app.services.assistant.model_transport import AssistantLLMError, AssistantModelTransport
from app.services.assistant.quality_gate import QualityGate


class Config:
    api_host = "https://ai.example/v1"
    model_name = "model"


def _team_config(monkeypatch):
    monkeypatch.setattr(model_transport.ai_config_crud, "get_config", lambda db, team_id: Config())
    monkeypatch.setattr(model_transport.ai_config_crud, "get_decrypted_api_key", lambda db, team_id: "sk-test")


@pytest.mark.parametrize("content", ["", "not json", "{}", '{"kind":"INVALID"}', '{"kind":"FOLLOW_UP","unknown":1}'])
async def test_reading_rejects_empty_or_invalid_model_output(monkeypatch, content):
    _team_config(monkeypatch)
    original_client = httpx.AsyncClient

    def respond(request):
        assert request.url == "https://ai.example/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(AssistantLLMError):
        await AssistantLLM().read_activity(object(), team_id=3, user_text="客户电话沟通")


async def test_quality_technical_failure_is_not_a_content_gap(monkeypatch):
    _team_config(monkeypatch)

    class Unavailable:
        async def ainvoke_structured(self, **kwargs):
            raise TimeoutError("timeout")

    with pytest.raises(AssistantLLMError):
        await QualityGate(evaluator=Unavailable()).evaluate(
            object(), team_id=1, user_text="客户反馈预算未定", content="客户反馈预算未定", next_action="约周三复盘"
        )


async def test_meeting_quality_uses_meeting_rubric_and_preserves_score_detail(monkeypatch):
    _team_config(monkeypatch)

    class ScoreMeeting:
        async def ainvoke_structured(self, **kwargs):
            assert "会议主题与背景原则" in kwargs["system_prompt"]
            assert "客户反馈原则" not in kwargs["system_prompt"]
            assert '"activity_kind": "ONLINE_MEETING"' in kwargs["user_prompt"]
            assert '"content": "讨论预算"' in kwargs["user_prompt"]
            return {
                "score": 52,
                "reason": "参会角色不清楚",
                "principle_scores": [{"name": "会议主题与背景", "score": 11, "max_score": 15, "comment": "主题明确"}],
                "supplement_question": "请问客户方是谁参会？",
            }

    result = await QualityGate(evaluator=ScoreMeeting()).evaluate(
        object(), team_id=1, user_text="开了Q4评审会", content="讨论预算", next_action="周三补方案",
        kind="ONLINE_MEETING", content_json={"meeting_subject": "Q4评审", "key_minutes": ["讨论预算"]},
    )
    assert not result.passed
    assert result.score == 52
    assert result.question == "请问客户方是谁参会？"
    assert result.detail["principle_scores"]["会议主题与背景"]["max_score"] == 15




async def test_http_timeout_is_typed_model_failure(monkeypatch):
    original_client = httpx.AsyncClient

    def fail(request):
        raise httpx.ReadTimeout("timed out", request=request)

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(fail), **kwargs),
    )
    with pytest.raises(AssistantLLMError):
        await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="classify", user_prompt="text", response_model=KindDecision,
            error_prefix="分类",
        )


@pytest.mark.parametrize(
    ("turn_remaining", "call_timeout", "expected"),
    [(None, 30, 30), (5, 30, 5), (175, None, 175), (None, None, 120)],
)
async def test_transport_uses_tighter_explicit_or_turn_bound(monkeypatch, turn_remaining, call_timeout, expected):
    now = datetime(2026, 1, 1, 9)
    monkeypatch.setattr(failure_contract, "business_now", lambda: now)
    monkeypatch.setattr(model_transport, "monotonic", lambda: 0.0)
    seen = {}

    def fake_client(**kwargs):
        seen.update(kwargs)
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(model_transport.httpx, "AsyncClient", fake_client)
    deadline = None if turn_remaining is None else now + timedelta(seconds=turn_remaining)
    token = failure_contract.bind_absolute_attempt_deadline(deadline)
    try:
        with pytest.raises(AssistantLLMError) as caught:
            await AssistantModelTransport().ainvoke_structured(
                api_host="https://ai.example/v1", api_key="sk-test", model="fast-classifier", temperature=0,
                system_prompt="classify", user_prompt="text", response_model=KindDecision,
                error_prefix="活动类型判断", timeout_seconds=call_timeout,
            )
        assert caught.value.code is failure_contract.AssistantFailureCode.UPSTREAM_TIMEOUT
    finally:
        failure_contract.reset_attempt_deadline(token)
    assert seen["timeout"] == expected


def test_absolute_deadline_handoff_does_not_restart_turn_budget(monkeypatch):
    started_at = datetime(2026, 1, 1, 9)
    now = started_at
    monkeypatch.setattr(failure_contract, "business_now", lambda: now)
    token = failure_contract.bind_attempt_deadline(started_at)
    try:
        inherited = failure_contract.capture_attempt_deadline()
    finally:
        failure_contract.reset_attempt_deadline(token)

    def execute_in_new_context():
        assert failure_contract.capture_attempt_deadline() is None
        token = failure_contract.bind_absolute_attempt_deadline(inherited)
        try:
            assert failure_contract.attempt_budget_remaining() == 10
        finally:
            failure_contract.reset_attempt_deadline(token)
        assert failure_contract.capture_attempt_deadline() is None

    now += timedelta(seconds=170)
    Context().run(execute_in_new_context)


async def test_follow_up_structuring_uses_extended_budget(monkeypatch):
    _team_config(monkeypatch)
    seen = {}

    class Runtime:
        async def ainvoke_structured(self, **kwargs):
            seen.update(kwargs)
            return {
                "customer_name": "中电高研",
                "content": "已交付三份 Apifox CLI 材料",
                "next_action": "下周五回访",
                "content_json": {
                    "content": "已交付三份 Apifox CLI 材料",
                    "participants": {"internal": [], "customer": []},
                    "action_items": [],
                    "risks": [],
                    "next_action": "下周五回访",
                    "next_follow_time_text": "下周五",
                    "next_action_absence_reason": "",
                },
                "actions": [],
            }
    result = await AssistantLLM(runtime=Runtime()).structure_draft(
        object(), team_id=1, kind="FOLLOW_UP", user_text="客户已确认接收三份材料并约下周五回访"
    )
    assert result.customer_name == "中电高研"
    assert seen["timeout_seconds"] == 150
    assert seen["retry_timeouts"] is True

async def test_meeting_structuring_preserves_all_canonical_action_items(monkeypatch):
    _team_config(monkeypatch)

    class Meeting:
        async def ainvoke_structured(self, **kwargs):
            assert "action_items" in kwargs["system_prompt"]
            return {
                "meeting_subject": "Q4评审",
                "content": "",
                "participants": "客户王总、我方李经理",
                "next_action": "",
                "content_json": {
                    "content": "讨论预算与POC",
                    "participants": {"internal": ["李经理"], "customer": ["王总"]},
                    "action_items": [
                        {"owner": "李经理", "action": "发方案", "due_date": "周三"},
                        {"owner": "王总", "action": "审预算", "due_date": "周五"},
                    ],
                    "risks": ["延期"],
                    "next_action": "周三发方案",
                    "next_follow_time_text": "周三",
                    "next_action_absence_reason": "",
                },
            }
    result = await AssistantLLM(runtime=Meeting()).structure_draft(
        object(), team_id=1, kind="OFFLINE_MEETING", user_text="评审预算、POC及后续两件事"
    )
    assert [item["action"] for item in result.content_json["action_items"]] == ["发方案", "审预算"]


async def test_meeting_rejects_incomplete_canonical_content(monkeypatch):
    _team_config(monkeypatch)

    class Incomplete:
        async def ainvoke_structured(self, **kwargs):
            return {"content": "有两项行动", "content_json": {"meeting_subject": "Q4评审"}}

    with pytest.raises(AssistantLLMError):
        await AssistantLLM(runtime=Incomplete()).structure_draft(
            object(), team_id=1, kind="ONLINE_MEETING", user_text="评审两件事"
        )


async def test_quality_rejects_model_score_omission(monkeypatch):
    _team_config(monkeypatch)

    class MissingScore:
        async def ainvoke_structured(self, **kwargs):
            return {"reason": "信息不足", "principle_scores": {"事实": {"score": 3, "max_score": 20}}}

    with pytest.raises(AssistantLLMError):
        await QualityGate(evaluator=MissingScore()).evaluate(
            object(), team_id=1, user_text="客户反馈", content="客户反馈", next_action="约下周沟通"
        )


async def test_meeting_rejects_absent_canonical_content(monkeypatch):
    _team_config(monkeypatch)

    class FlatOnly:
        async def ainvoke_structured(self, **kwargs):
            return {"content": "讨论项目", "meeting_subject": "项目评审"}

    with pytest.raises(AssistantLLMError):
        await AssistantLLM(runtime=FlatOnly()).structure_draft(
            object(), team_id=1, kind="ONLINE_MEETING", user_text="项目评审"
        )


async def test_http_transport_validates_the_reading_and_tells_the_model_todays_date(monkeypatch):
    _team_config(monkeypatch)
    original_client = httpx.AsyncClient

    def respond(request):
        data = request.read().decode()
        assert '"response_format": {"type": "json_object"}' in data
        content = json.dumps(
            {
                "kind": "WECHAT_FOLLOW_UP",
                "reason": "微信沟通",
                "confidence": 0.9,
                "evidence_quote": "微信沟通",
                "channels": ["WECHAT_FOLLOW_UP"],
                "noise_spans": [],
                "communication_time": {"raw_text": "昨天", "day_offset": -1},
                "next_follow_time": {"raw_text": "下周三", "week_offset": 1, "weekday": 3, "action_text": "再发报价"},
                "customer_commitment_time": [],
            },
            ensure_ascii=False,
        )
        seen.append(json.loads(request.read()))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    seen: list[dict] = []
    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    reading = await AssistantLLM().read_activity(object(), team_id=3, user_text="昨天微信沟通，下周三再发报价")
    assert reading.kind == "WECHAT_FOLLOW_UP"
    assert reading.reason == "微信沟通"
    assert reading.communication_time.day_offset == -1
    assert reading.next_follow_time.raw_text == "下周三"
    assert reading.customer_commitment_time == []
    # Today's date is the one fact the model cannot know; every read carries it.
    assert "今天是" in json.dumps(seen[0], ensure_ascii=False)


async def test_follow_up_structuring_preserves_unified_content_and_derives_participants(monkeypatch):
    _team_config(monkeypatch)

    class FollowUp:
        async def ainvoke_structured(self, **kwargs):
            return {
                "customer_name": "睿狐科技",
                "content": "",
                "next_action": "",
                "next_follow_time_text": "",
                "content_json": {
                    "content": "客户预算待批，POC顺利，实施有延期风险。",
                    "participants": {"internal": ["李经理"], "customer": ["王总"]},
                    "action_items": [],
                    "risks": ["实施延期"],
                    "next_action": "周三联系王总",
                    "next_follow_time_text": "周三",
                    "next_action_absence_reason": "",
                },
            }

    result = await AssistantLLM(runtime=FollowUp()).structure_draft(
        object(), team_id=1, kind="FOLLOW_UP", user_text="睿狐预算未批，POC顺利但延期"
    )
    assert result.content_json["risks"] == ["实施延期"]
    assert result.participants == "李经理、王总"
    assert result.next_action == "周三联系王总"


async def test_follow_up_uses_canonical_facts_when_flat_fields_diverge(monkeypatch):
    _team_config(monkeypatch)

    class Conflicting:
        async def ainvoke_structured(self, **kwargs):
            return {
                "content": "客户已批准预算",
                "next_action": "周三签约",
                "content_json": {
                    "content": "客户尚未批准预算",
                    "participants": {"internal": [], "customer": []},
                    "action_items": [],
                    "risks": ["预算"],
                    "next_action": "周三复核预算",
                    "next_follow_time_text": "周三",
                    "next_action_absence_reason": "",
                },
            }

    result = await AssistantLLM(runtime=Conflicting()).structure_draft(
        object(), team_id=1, kind="FOLLOW_UP", user_text="客户预算待批"
    )
    assert result.content == "客户尚未批准预算"
    assert result.next_action == "周三复核预算"



def _mock_completion(monkeypatch, payload: dict) -> None:
    _team_config(monkeypatch)
    original = httpx.AsyncClient

    def respond(request):
        assert request.url == "https://ai.example/v1/chat/completions"
        body = json.dumps(payload, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": body}}]})

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (401, "AUTHENTICATION_ERROR"),
        (403, "AUTHENTICATION_ERROR"),
        (404, "CONFIGURATION_ERROR"),
        (422, "REQUEST_PROTOCOL_ERROR"),
        (408, "UPSTREAM_TIMEOUT"),
        (429, "UPSTREAM_UNAVAILABLE"),
        (500, "UPSTREAM_UNAVAILABLE"),
        (503, "UPSTREAM_UNAVAILABLE"),
    ],
)
async def test_transport_classifies_http_status_without_leaking_provider_text(monkeypatch, status_code, expected):
    from app.services.assistant.failure_contract import AssistantFailureCode

    original_client = httpx.AsyncClient

    def respond(request):
        return httpx.Response(status_code, json={"error": {"message": "provider said https://secret.example sk-live"}})

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(AssistantLLMError) as caught:
        await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="classify", user_prompt="text", response_model=KindDecision, error_prefix="分类",
        )
    assert caught.value.code is AssistantFailureCode(expected)
    assert caught.value.retryable is (expected in {"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE", "MODEL_OUTPUT_INVALID"})
    assert "secret.example" not in str(caught.value)
    assert "sk-live" not in str(caught.value)
    assert "ai.example" not in str(caught.value)


async def test_transport_classifies_timeout_and_invalid_output(monkeypatch):
    from app.services.assistant.failure_contract import AssistantFailureCode

    original_client = httpx.AsyncClient

    def timeout(request):
        raise httpx.ReadTimeout("timed out at https://ai.example/v1", request=request)

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(timeout), **kwargs),
    )
    with pytest.raises(AssistantLLMError) as timed:
        await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="classify", user_prompt="text", response_model=KindDecision, error_prefix="分类",
        )
    assert timed.value.code is AssistantFailureCode.UPSTREAM_TIMEOUT
    assert timed.value.retryable is True
    assert "ai.example" not in str(timed.value)

    def invalid(request):
        return httpx.Response(200, content=b"not-json")

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(invalid), **kwargs),
    )
    with pytest.raises(AssistantLLMError) as parsed:
        await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="classify", user_prompt="text", response_model=KindDecision, error_prefix="分类",
        )
    assert parsed.value.code is AssistantFailureCode.MODEL_OUTPUT_INVALID
    assert "not-json" not in str(parsed.value)


def test_missing_and_undecryptable_credentials_are_configuration_errors(monkeypatch):
    from cryptography.fernet import InvalidToken

    from app.services.assistant.failure_contract import AssistantFailureCode

    monkeypatch.setattr(model_transport.ai_config_crud, "get_config", lambda db, team_id: None)
    with pytest.raises(AssistantLLMError) as missing:
        model_transport.team_model_credentials(object(), 1)
    assert missing.value.code is AssistantFailureCode.CONFIGURATION_ERROR
    assert missing.value.retryable is False

    monkeypatch.setattr(model_transport.ai_config_crud, "get_config", lambda db, team_id: Config())

    def explode(db, team_id):
        raise InvalidToken("secret-token")

    monkeypatch.setattr(model_transport.ai_config_crud, "get_decrypted_api_key", explode)
    with pytest.raises(AssistantLLMError) as invalid:
        model_transport.team_model_credentials(object(), 1)
    assert invalid.value.code is AssistantFailureCode.CONFIGURATION_ERROR
    assert "secret-token" not in str(invalid.value)


def test_legacy_assistant_error_constructor_stays_internal():
    from app.services.assistant.failure_contract import AssistantFailureCode

    error = AssistantLLMError("下游原句")
    assert error.code is AssistantFailureCode.INTERNAL_ERROR
    assert error.retryable is False
    assert str(error) == "下游原句"


def _sse(payload: dict) -> bytes:
    body = json.dumps(payload, ensure_ascii=False)
    frame = json.dumps({"choices": [{"delta": {"content": body}}]}, ensure_ascii=False)
    return f"data: {frame}\n\ndata: [DONE]\n".encode()


@pytest.mark.parametrize("first_elapsed", [1.0, 2.0])
async def test_streaming_timeout_retries_only_with_remaining_budget(monkeypatch, caplog, first_elapsed):
    now = datetime(2026, 1, 1, 9)
    elapsed = 0.0
    timeouts = []
    monkeypatch.setattr(failure_contract, "business_now", lambda: now + timedelta(seconds=elapsed))
    monkeypatch.setattr(model_transport, "monotonic", lambda: elapsed)
    caplog.set_level(logging.INFO, logger=model_transport.logger.name)
    original_client = httpx.AsyncClient

    def respond(request):
        nonlocal elapsed
        http_timeouts = request.extensions["timeout"]
        timeouts.append(http_timeouts)
        assert json.loads(request.content)["stream"] is True
        if len(timeouts) == 1:
            elapsed += first_elapsed
            raise httpx.ReadTimeout("idle", request=request)
        elapsed += 0.5
        return httpx.Response(
            200,
            content=_sse({"kind": "ONLINE_MEETING", "reason": "会议", "confidence": 1, "evidence_quote": "会议"}),
        )

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    async def call():
        return await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="整理", user_prompt="长纪要", response_model=KindDecision, error_prefix="会议纪要整理",
            stream=True, retry_timeouts=True,
        )

    token = failure_contract.bind_absolute_attempt_deadline(now + timedelta(seconds=2))
    try:
        if first_elapsed < 2:
            assert (await call()).kind == "ONLINE_MEETING"
        else:
            with pytest.raises(AssistantLLMError) as caught:
                await call()
            assert caught.value.code is failure_contract.AssistantFailureCode.UPSTREAM_TIMEOUT
    finally:
        failure_contract.reset_attempt_deadline(token)
    attempts = [record.extra_fields for record in caplog.records if record.msg.startswith("assistant_model_call ")]
    if first_elapsed == 2:
        assert [max(http_timeouts.values()) for http_timeouts in timeouts] == [2]
        assert [(e["attempt"], e["result"]) for e in attempts] == [(1, "UPSTREAM_TIMEOUT")]
        return

    assert [max(http_timeouts.values()) for http_timeouts in timeouts] == [2, 1]
    assert [(e["stage"], e["duration_ms"], e["attempt"], e["result"]) for e in attempts] == [
        ("structure", 1000, 1, "UPSTREAM_TIMEOUT"),
        ("structure", 500, 2, "success"),
    ]


@pytest.mark.parametrize("stream", [False, True])
async def test_transport_does_not_call_provider_when_attempt_budget_is_gone(monkeypatch, stream):
    from app.services.assistant.failure_contract import (
        AssistantFailureCode,
        bind_attempt_deadline,
        reset_attempt_deadline,
    )
    from app.utils.time import business_now

    def forbidden(**kwargs):
        raise AssertionError("expired turn must not start inference")

    monkeypatch.setattr(model_transport.httpx, "AsyncClient", forbidden)
    token = bind_attempt_deadline(business_now() - timedelta(seconds=181))
    try:
        with pytest.raises(AssistantLLMError) as caught:
            await AssistantModelTransport().ainvoke_structured(
                api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
                system_prompt="整理", user_prompt="长纪要", response_model=KindDecision, error_prefix="会议纪要整理",
                stream=stream, retry_timeouts=True,
            )
        assert caught.value.code is AssistantFailureCode.UPSTREAM_TIMEOUT
    finally:
        reset_attempt_deadline(token)


async def test_streaming_invalid_output_is_not_retried(monkeypatch):
    calls = {"n": 0}
    original_client = httpx.AsyncClient

    def respond(request):
        calls["n"] += 1
        frame = json.dumps({"choices": [{"delta": {"content": "not-json"}}]})
        return httpx.Response(200, content=f"data: {frame}\n\n".encode())

    monkeypatch.setattr(
        model_transport.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    with pytest.raises(AssistantLLMError):
        await AssistantModelTransport().ainvoke_structured(
            api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
            system_prompt="整理", user_prompt="长纪要", response_model=KindDecision, error_prefix="会议纪要整理",
            stream=True, retry_timeouts=True,
        )
    assert calls["n"] == 1


async def _invoke_transport_content(monkeypatch, content, *, stream, response_model=KindDecision, expected_calls=1):
    original_client = httpx.AsyncClient
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        assert json.loads(request.content).get("stream", False) is stream
        if not stream:
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        # Split fence markers, JSON strings, and closing markers across SSE deltas.
        frames = "".join(
            "data: " + json.dumps({"choices": [{"delta": {"content": content[index:index + 2]}}]}) + "\n\n"
            for index in range(0, len(content), 2)
        )
        return httpx.Response(200, content=(frames + "data: [DONE]\n\n").encode())

    with monkeypatch.context() as patch:
        patch.setattr(
            model_transport.httpx,
            "AsyncClient",
            lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
        )
        try:
            return await AssistantModelTransport().ainvoke_structured(
                api_host="https://ai.example/v1", api_key="sk-test", model="model", temperature=0,
                system_prompt="整理", user_prompt="客户沟通", response_model=response_model, error_prefix="整理",
                stream=stream, retry_timeouts=True,
            )
        finally:
            assert calls == expected_calls


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("newline", "outer"),
    [("\n", ""), ("\r\n", " \t\r\n")],
    ids=["lf", "crlf-outer-whitespace"],
)
async def test_transport_fences_preserve_typed_response(monkeypatch, stream, newline, outer):
    payload = {
        "kind": "FOLLOW_UP",
        "reason": "保留 `字段`、```json 和 ```\n换行与字面量 \\n 均不改变",
        "confidence": 0.75,
        "evidence_quote": "客户电话沟通",
        "channels": ["PHONE_FOLLOW_UP"],
    }
    body = json.dumps(payload, ensure_ascii=False)
    expected = KindDecision(**payload)
    results = []
    for marker in (None, "json", ""):
        content = body if marker is None else f"```{marker}{newline}{body}{newline}```"
        results.append(await _invoke_transport_content(monkeypatch, outer + content + outer, stream=stream))
    assert results == [expected, expected, expected]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "template",
    [
        pytest.param("说明\n```json\n{body}\n```", id="leading-prose"),
        pytest.param("```json\n{body}\n```\n说明", id="trailing-prose"),
        pytest.param("```json\n{body}\n```\n```\n{body}\n```", id="multiple-blocks"),
        pytest.param("```json\n```json\n{body}\n```\n```", id="nested-blocks"),
        pytest.param("```json\n{body}", id="unclosed"),
        pytest.param("```python\n{body}\n```", id="wrong-language"),
        pytest.param("```JSON\n{body}\n```", id="uppercase-language"),
        pytest.param("````json\n{body}\n````", id="four-ticks"),
        pytest.param("~~~json\n{body}\n~~~", id="wrong-marker"),
        pytest.param("```json{body}\n```", id="same-line-json-opener"),
        pytest.param("```\n{body}```", id="same-line-json-closer"),
        pytest.param("```json\n{body}\n  ```", id="indented-closing"),
    ],
)
async def test_transport_rejects_non_exact_fences_without_retry(monkeypatch, stream, template):
    from pydantic import ValidationError

    from app.services.assistant.failure_contract import AssistantFailureCode

    body = json.dumps({"kind": "FOLLOW_UP", "reason": "客户电话沟通"}, ensure_ascii=False)
    with pytest.raises(AssistantLLMError) as caught:
        await _invoke_transport_content(monkeypatch, template.format(body=body), stream=stream)
    assert caught.value.code is AssistantFailureCode.MODEL_OUTPUT_INVALID
    assert isinstance(caught.value.cause, ValidationError)
    assert caught.value.retryable is True


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("failure", "error_type", "location"),
    [
        ("invalid-json", "json_invalid", ()),
        ("extra", "extra_forbidden", ("unexpected",)),
        ("length", "string_too_long", ("next_follow_time", "raw_text")),
    ],
)
async def test_transport_fences_keep_json_and_schema_validation(monkeypatch, stream, failure, error_type, location):
    from pydantic import ValidationError

    from app.services.assistant.failure_contract import AssistantFailureCode

    payload = {
        "kind": "PHONE_FOLLOW_UP",
        "confidence": 0.9,
        "evidence_quote": "电话联系",
        "next_follow_time": {"raw_text": "周五", "week_offset": 0, "weekday": 5, "action_text": "发方案"},
    }
    if failure == "extra":
        payload["unexpected"] = "value"
    elif failure == "length":
        payload["next_follow_time"]["raw_text"] = "长" * 81
    body = '{"kind":' if failure == "invalid-json" else json.dumps(payload, ensure_ascii=False)
    with pytest.raises(AssistantLLMError) as caught:
        await _invoke_transport_content(
            monkeypatch, f"```json\n{body}\n```", stream=stream, response_model=ActivityReading,
            expected_calls=1 if failure == "invalid-json" else 2,
        )
    assert caught.value.code is AssistantFailureCode.MODEL_OUTPUT_INVALID
    assert isinstance(caught.value.cause, ValidationError)
    assert caught.value.retryable is True
    assert [(error["type"], error["loc"]) for error in caught.value.cause.errors()] == [(error_type, location)]


@pytest.mark.parametrize(
    ("configured", "disable_thinking", "expected"),
    [
        ("none", False, None),
        ("none", True, "none"),
        ("  ", True, None),
        (None, True, None),
        ("low", False, None),
        ("low", True, "low"),
    ],
)
def test_request_payload_only_carries_reasoning_effort_when_disable_thinking_enabled(
    monkeypatch, configured, disable_thinking, expected,
) -> None:
    from app.core.config import get_settings
    from app.services.assistant.model_transport import _request_payload

    monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL_REASONING_EFFORT", configured)
    payload = _request_payload(
        model="deepseek-v4.1-flash",
        temperature=0,
        system_prompt="s",
        user_prompt="u",
        response_model=ActivityReading,
        stream=False,
        disable_thinking=disable_thinking,
    )
    assert payload.get("reasoning_effort") == expected
    assert ("reasoning_effort" in payload) is (expected is not None)


def test_team_disable_thinking_requires_verified_matching_credentials_and_env(monkeypatch) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.core.database import Base
    from app.models.ai_config import AIConfig
    from app.services.assistant.model_transport import team_disable_thinking, team_output_mode

    monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL_REASONING_EFFORT", "none")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[AIConfig.__table__])
    with Session(engine) as db:
        cfg = AIConfig(
            id=1,
            team_id=1,
            api_host="https://model.example/v1",
            api_key_encrypted=AIConfig.encrypt_api_key("sk-test-12345678"),
            model_name="deepseek-chat",
            temperature=0.1,
            max_tokens=1024,
            structured_output_mode="json_schema",
            thinking_policy="compatible",
        )
        db.add(cfg)
        db.commit()

        # Legacy json_schema row is safely coerced to json_object at runtime.
        assert team_output_mode(db, 1) == "json_object"
        assert team_disable_thinking(db, 1) is False

        # Setting thinking_policy without matching verification fingerprint still stays False.
        cfg.thinking_policy = "disable_thinking"
        db.commit()
        assert team_disable_thinking(db, 1) is False

        # Matching verified fingerprint enables disable_thinking.
        cfg.assistant_verified_at = datetime(2026, 12, 28, 10, 0)
        cfg.assistant_verified_fingerprint = AIConfig.capability_fingerprint(
            "https://model.example/v1", "sk-test-12345678", "deepseek-chat", "json_object", "disable_thinking",
        )
        db.commit()
        assert team_disable_thinking(db, 1) is True

        # Changing model name immediately invalidates disable_thinking.
        cfg.model_name = "gpt-4o"
        db.commit()
        assert team_disable_thinking(db, 1) is False

        # Clearing env disables thinking override globally.
        cfg.model_name = "deepseek-chat"
        db.commit()
        monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL_REASONING_EFFORT", "")
        assert team_disable_thinking(db, 1) is False
    engine.dispose()
