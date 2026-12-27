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


def _reading(*, week_offset: int | None = 2, weekday: int | None = 3, month: int | None = 11) -> ActivityReading:
    """What a capable model reads in the sample: the promise month and the next step's weekday, with fields."""

    return ActivityReading.model_validate(
        {
            "kind": "ONLINE_MEETING",
            "confidence": 0.95,
            "evidence_quote": "线上会议",
            "next_follow_time": {
                "raw_text": "下下周三", "action_text": "发送方案", "week_offset": week_offset, "weekday": weekday,
            },
            "customer_commitment_time": [{"raw_text": "11月", "action_text": "完成评估", "owner_text": "客户王经理", "month": month}],
        }
    )


class CapabilityTransport:
    def __init__(self, *, quality=None, failure=None, on_quality=None, nomination=None, meeting=None, reading=None):
        self.quality = quality or {
            "score": 82, "reason": "事实完整",
            "principle_scores": [{"name": "客户反馈", "score": 18, "max_score": 20, "comment": "清晰"}],
            "supplement_question": None,
        }
        self.failure = failure
        self.on_quality = on_quality
        # What the model nominates for the sample in 3.5: call_tools with upsert_activity_draft.
        self.nomination = nomination if nomination is not None else {
            "action": "call_tools",
            "calls": [{"tool": "upsert_activity_draft", "source_text": CAPABILITY_SAMPLE}],
        }
        self.meeting = meeting
        self.reading = reading
        self.modes = []

    async def ainvoke_structured(self, **kwargs):
        self.modes.append(kwargs["output_mode"])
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


async def test_schema_fallback_is_explicit_and_certifies_the_actual_protocol(configured_db):
    transport = CapabilityTransport(failure=AssistantLLMError(
        "unsupported", code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR, schema_protocol_rejected=True,
    ))
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    saved = configured_db.get(AIConfig, 1)
    assert result.success
    assert result.stage == "COMPLETE"
    assert result.message == "销售助手能力验证通过：问答提名、时间读取、完整会议流式结构化与质量评估均已通过校验。未写入 CRM。"
    assert transport.modes == ["json_schema", "json_object", "json_object", "json_object", "json_object"]
    assert saved.structured_output_mode == "json_object"
    assert assistant_verification_is_current(saved, "sk-test")


def test_a_contract_with_an_open_map_authorizes_the_json_object_fallback():
    """The loop nomination carries an open attribute map: no provider can take it as a strict schema, so the
    capability check must be allowed to certify the JSON object protocol instead of failing every team."""
    from app.services.assistant.model_transport import _strict_json_schema

    with pytest.raises(AssistantLLMError) as rejected:
        _strict_json_schema(LoopNominationRoot.model_json_schema())
    assert rejected.value.code == AssistantFailureCode.REQUEST_PROTOCOL_ERROR
    assert rejected.value.schema_protocol_rejected is True


async def test_authentication_failure_never_falls_back_or_certifies(configured_db):
    transport = CapabilityTransport(failure=AssistantLLMError(
        "provider secret body", code=AssistantFailureCode.AUTHENTICATION_ERROR,
    ))
    result = await AssistantModelCapabilities(transport).verify(configured_db, team_id=1)
    assert not result.success
    assert result.code == "AUTHENTICATION_ERROR"
    assert transport.modes == ["json_schema"]
    assert "provider secret body" not in result.message
    assert not assistant_verification_is_current(configured_db.get(AIConfig, 1), "sk-test")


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
        "score": 82, "reason": "事实完整",
        "principle_scores": [{"name": "客户反馈", "score": 18, "max_score": 20, "comment": "清晰"}],
        "supplement_question": None,
    }).to_activity_score()
    assert result.principle_scores["客户反馈"].max_score == 20
