"""Assistant readiness is certified only after all contracts pass for one saved config."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from copy import deepcopy

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.ai_config import AIConfig
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.llm_contracts import ActivityReading, StructuredActivity
from app.services.assistant.loop.contracts import LoopNominationRoot
from app.services.assistant.model_capabilities import (
    CAPABILITY_SAMPLE,
    AssistantModelCapabilities,
    assistant_verification_is_current,
)
from app.services.assistant.model_transport import AssistantLLMError
from app.services.assistant.quality_gate import AssistantQualityResponse
from app.services.customer_activity_ai.schemas import ActivityContent


@pytest.fixture
def configured_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[AIConfig.__table__])
    with Session(engine) as db:
        db.add(AIConfig(
            id=1, team_id=1, api_host="https://model.example/v1",
            api_key_encrypted=AIConfig.encrypt_api_key("sk-test"), model_name="assistant-model",
            temperature=0.1, max_tokens=1024, structured_output_mode="json_object",
        ))
        db.commit()
        yield db
    engine.dispose()


def _meeting() -> StructuredActivity:
    content = ActivityContent(
        content=CAPABILITY_SAMPLE,
        participants={"internal": ["李经理"], "customer": ["王经理"]},
        action_items=[],
        risks=[],
        next_action="李经理下下周三发送方案",
        next_follow_time_text="下下周三",
        next_action_absence_reason="",
    )
    return StructuredActivity(
        customer_name="示例客户", meeting_subject="产品评估", content=CAPABILITY_SAMPLE,
        participants="客户王经理、我方李经理", next_action="李经理下下周三发送方案",
        next_follow_time_text="下下周三", content_json=content,
    )


def _reading(
    *,
    week_offset: int | None = 2,
    weekday: int | None = 3,
    month: int | None = 11,
    follow_raw_text: str = "下下周三",
    promise_raw_text: str = "11月",
) -> ActivityReading:
    """What a capable model reads in the sample: the promise month and the next step's weekday, with fields."""

    return ActivityReading.model_validate(
        {
            "kind": "ONLINE_MEETING",
            "confidence": 0.95,
            "evidence_quote": "线上会议",
            "next_follow_time": {
                "raw_text": follow_raw_text,
                "action_text": "发送方案",
                "week_offset": week_offset,
                "weekday": weekday,
            },
            "customer_commitment_time": [
                {"raw_text": promise_raw_text, "action_text": "完成评估", "owner_text": "客户王经理", "month": month}
            ],
        }
    )


class CapabilityTransport:
    def __init__(
        self,
        *,
        quality=None,
        failure=None,
        fail_when=None,
        on_quality=None,
        nomination=None,
        meeting=None,
        reading=None,
    ):
        self.quality = quality or {
            "sufficient": True,
            "reason": "事实完整",
            "supplement_question": None,
        }
        self.failure = failure
        self.fail_when = fail_when
        self.on_quality = on_quality
        # What the model nominates for the sample in 3.5: call_tools with upsert_activity_draft.
        self.nomination = nomination if nomination is not None else {
            "action": "call_tools",
            "calls": [{"tool": "upsert_activity_draft", "source_text": CAPABILITY_SAMPLE}],
        }
        self.meeting = meeting
        self.reading = reading
        self.modes = []
        self.disable_thinking_calls = []

    async def ainvoke_structured(self, **kwargs):
        self.modes.append(kwargs["output_mode"])
        self.disable_thinking_calls.append(kwargs.get("disable_thinking", False))
        if self.fail_when is not None:
            err = self.fail_when(kwargs)
            if err is not None:
                raise err
        if self.failure is not None:
            failure, self.failure = self.failure, None
            raise failure
        if kwargs["response_model"] is LoopNominationRoot:
            return LoopNominationRoot.model_validate({**self.nomination, "suggestions": []})
        if kwargs["response_model"] is StructuredActivity:
            return self.meeting if self.meeting is not None else _meeting()
        if kwargs["response_model"] is ActivityReading:
            return self.reading if self.reading is not None else _reading()
        if self.on_quality:
            self.on_quality()
        return deepcopy(self.quality)


async def test_capable_model_certifies_disable_thinking_on_json_object(configured_db):
    transport = CapabilityTransport()
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert result.success
    assert result.stage == "COMPLETE"
    assert result.thinking_policy == "disable_thinking"
    assert "探测到当前模型支持关闭深度思考，已自动开启提速" in result.message
    assert transport.modes == ["json_object"] * 4
    assert transport.disable_thinking_calls == [True, True, True, True]
    assert saved.structured_output_mode == "json_object"
    assert saved.thinking_policy == "disable_thinking"
    assert assistant_verification_is_current(saved, "sk-test")


async def test_protocol_rejection_of_disable_thinking_falls_back_to_compatible_and_reruns_all_four_checks(
    configured_db,
):
    # Reject disable_thinking only at streaming meeting stage (Edge Case 3) with a generic 400 (no param name, Q2=A).
    def reject_on_stream(kwargs):
        if kwargs.get("disable_thinking") and kwargs.get("stream"):
            return AssistantLLMError("bad request", code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR)
        return None

    transport = CapabilityTransport(fail_when=reject_on_stream)
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert result.success
    assert result.stage == "COMPLETE"
    assert result.thinking_policy == "compatible"
    assert "当前模型不支持关闭深度思考，已自动保持兼容模式" in result.message
    assert transport.modes == ["json_object"] * 7
    assert transport.disable_thinking_calls == [True, True, True, False, False, False, False]
    assert saved.structured_output_mode == "json_object"
    assert saved.thinking_policy == "compatible"
    assert assistant_verification_is_current(saved, "sk-test")


async def test_compatible_mode_protocol_rejection_fails_closed(configured_db):
    transport = CapabilityTransport(
        fail_when=lambda _kwargs: AssistantLLMError("bad request", code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR),
    )
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert not result.success
    assert result.code == "REQUEST_PROTOCOL_ERROR"
    assert result.thinking_policy is None
    assert transport.disable_thinking_calls == [True, False]
    assert not assistant_verification_is_current(saved, "sk-test")


async def test_authentication_failure_never_falls_back_or_certifies_and_clears_stale_verified(configured_db):
    # First certify in disable_thinking mode to prove a subsequent auth failure clears the stale badge.
    ok = await AssistantModelCapabilities(CapabilityTransport()).verify(configured_db, team_id=1)
    assert ok.success and configured_db.get(AIConfig, 1).thinking_policy == "disable_thinking"

    transport = CapabilityTransport(failure=AssistantLLMError(
        "provider secret body", code=AssistantFailureCode.AUTHENTICATION_ERROR,
    ))
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert not result.success
    assert result.code == "AUTHENTICATION_ERROR"
    assert transport.modes == ["json_object"]
    assert transport.disable_thinking_calls == [True]
    assert "provider secret body" not in result.message
    assert saved.thinking_policy == "compatible"
    assert saved.assistant_verified_fingerprint is None
    assert not assistant_verification_is_current(saved, "sk-test")


async def test_empty_reasoning_effort_env_certifies_compatible_without_probing_disable_thinking(
    configured_db,
    monkeypatch,
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL_REASONING_EFFORT", "")
    transport = CapabilityTransport()
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert result.success
    assert result.thinking_policy == "compatible"
    assert transport.disable_thinking_calls == [False, False, False, False]
    assert saved.thinking_policy == "compatible"
    assert assistant_verification_is_current(saved, "sk-test")

@pytest.mark.parametrize(
    "nomination",
    [
        {"action": "answer", "text": "好的，已经记下了。"},
        {"action": "call_tools", "calls": [{"tool": "upsert_entity_draft", "entity_kind": "opportunity_create"}]},
    ],
    ids=["not-a-draft-tool-call", "wrong-draft-tool"],
)
async def test_anything_but_the_allowed_write_nomination_is_not_certified(configured_db, nomination):
    # The sample only records a communication; the loop's contract for it is one write the role may start.
    transport = CapabilityTransport(nomination=nomination)
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    assert not result.success
    assert result.stage == "LOOP_NOMINATION"
    assert result.code == "MODEL_OUTPUT_INVALID"
    assert not assistant_verification_is_current(configured_db.get(AIConfig, 1), "sk-test")


async def test_invalid_quality_prevents_false_readiness(configured_db):
    duplicate = {"name": "客户反馈", "score": 18, "max_score": 20, "comment": "清晰"}
    transport = CapabilityTransport(quality={
        "score": 82, "reason": "完整", "principle_scores": [duplicate, duplicate], "supplement_question": None,
    })
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    assert not result.success
    assert result.stage == "QUALITY_STREAM"
    assert result.code == "MODEL_OUTPUT_INVALID"
    assert configured_db.get(AIConfig, 1).assistant_verified_fingerprint is None



@pytest.mark.parametrize(
    ("week_offset", "weekday", "month"),
    [(None, None, 11), (1, 3, 11), (2, 4, 11), (2, 3, None)],
    ids=["no-weekday-fields", "wrong-week", "wrong-weekday", "promise-month-missing"],
)
async def test_a_reading_without_the_right_calendar_fields_is_not_certified(configured_db, week_offset, weekday, month):
    transport = CapabilityTransport(reading=_reading(week_offset=week_offset, weekday=weekday, month=month))
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    assert not result.success
    assert result.stage == "MEETING_STREAM"
    assert result.code == "MODEL_OUTPUT_INVALID"
    assert not assistant_verification_is_current(configured_db.get(AIConfig, 1), "sk-test")


async def test_verbatim_phrase_quotes_in_reading_are_certified_while_paraphrases_fail(configured_db):
    ok_reading = _reading(follow_raw_text="下下周三发送方案", promise_raw_text="11月完成评估")
    ok_result = await AssistantModelCapabilities(CapabilityTransport(reading=ok_reading)).verify(
        configured_db, team_id=1
    )
    assert ok_result.success
    assert ok_result.thinking_policy == "disable_thinking"

    bad_reading = _reading(follow_raw_text="两周后的星期三", promise_raw_text="十一月")
    bad_result = await AssistantModelCapabilities(CapabilityTransport(reading=bad_reading)).verify(
        configured_db, team_id=1
    )
    assert not bad_result.success
    assert bad_result.stage == "MEETING_STREAM"
    assert bad_result.code == "MODEL_OUTPUT_INVALID"

async def test_an_incomplete_meeting_structure_is_not_certified(configured_db):
    meeting = _meeting()
    transport = CapabilityTransport(meeting=meeting.model_copy(update={"content_json": None}))
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    assert not result.success
    assert result.stage == "MEETING_STREAM"
    assert result.code == "MODEL_OUTPUT_INVALID"


async def test_configuration_changed_during_probe_cannot_be_certified(configured_db):
    def change_model():
        config = configured_db.get(AIConfig, 1)
        config.model_name = "different-model"
        configured_db.commit()

    capabilities = AssistantModelCapabilities(CapabilityTransport(on_quality=change_model))
    result = await capabilities.verify(configured_db, team_id=1)
    assert not result.success
    assert result.code == "CONFIGURATION_CHANGED"
    saved = configured_db.get(AIConfig, 1)
    assert saved.model_name == "different-model"
    assert saved.assistant_verified_fingerprint is None


def test_quality_wire_response_normalizes_open_consumer_map():
    result = AssistantQualityResponse.model_validate({
        "sufficient": True,
        "reason": "事实完整",
        "supplement_question": None,
    })
    assert result.sufficient is True
    assert result.reason == "事实完整"


async def test_meeting_verification_allows_scheme_a_action_quote_normalization_and_drop(configured_db):
    from app.services.assistant.llm_contracts import ModelDraftAction

    meeting = _meeting().model_copy(
        update={
            "actions": [
                ModelDraftAction(
                    action_ref="a1",
                    owner_role="SALES",
                    action_text="发送方案",
                    action_status="PLANNED",
                    evidence_quote="我方 李经理 下下周三 发送方案",
                ),
                ModelDraftAction(
                    action_ref="a2",
                    owner_role="CUSTOMER",
                    action_text="评估产品",
                    action_status="COMMITTED",
                    evidence_quote="客户那边会完成评估",
                ),
            ]
        }
    )
    result = await AssistantModelCapabilities(CapabilityTransport(meeting=meeting)).verify(configured_db, team_id=1)
    assert result.success
    assert assistant_verification_is_current(configured_db.get(AIConfig, 1), "sk-test")
