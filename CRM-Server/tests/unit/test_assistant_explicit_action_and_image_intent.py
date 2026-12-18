"""Unit tests for 1A (low-confidence image clarification), 2A (tech-support rubric), and / explicit_action."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese user-facing copy.

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.models.assistant import AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.assistant_turn import AssistantTurn
from app.schemas.assistant_conversation import ConversationAttachmentRef, ConversationTextRequest
from app.services.assistant.conversation import ConversationService
from app.services.assistant.coordinator import AssistantCoordinator, AssistantInput
from app.services.assistant.intent import judge_intent
from app.services.assistant.quality_gate import quality_system_prompt
from app.services.assistant.task_state import load_waiting
from tests.unit.test_assistant_conversation import Classifier, db, decision, text  # noqa: F401 -- db fixture

SAMPLE_ATTACHMENT = ConversationAttachmentRef(
    file_url="/uploads/assistant-attachments/1/2/chat.png",
    file_name="chat.png",
    mime_type="image/png",
    size_bytes=12345,
)
# Schema-only checks never reach the store, so any well-formed conversation id will do.
UNOPENED_CONVERSATION_ID = "asc_schema_only_1"


class _CountingVision:
    def __init__(
        self,
        extracted: str = "王志强：Apifox CLI 运行一小时内存溢出；林俊锋：建议改用 overview 模式；王志强：行，我试试。",
    ) -> None:
        self.extracted = extracted
        self.calls: int = 0

    async def extract(self, session, *, team_id: int, user_id: int, attachments, user_text: str) -> str:
        self.calls += 1
        return self.extracted


class _FailIfCalledClassifier:
    def __init__(self) -> None:
        self.calls: int = 0

    async def classify(self, session, **kwargs):
        self.calls += 1
        raise AssertionError("Root classifier should not be called when explicit_action is provided")

# ---------------------------------------------------------------------------
# 1A: Low-confidence image upload asks one quick-option question instead of hard refusal
# ---------------------------------------------------------------------------


def test_judge_intent_low_confidence_with_attachment_asks_activity_or_cancel():
    low = decision(speech="UNKNOWN", obj="UNKNOWN", operation="UNKNOWN").model_copy(update={"confidence": 0.4})
    verdict = judge_intent(low.semantic_plan, low.confidence, has_attachments=True)
    assert verdict.route == "intent_question"
    assert verdict.task_kind == "customer_activity"


def test_judge_intent_low_confidence_without_attachment_still_refuses():
    low = decision(speech="UNKNOWN", obj="UNKNOWN", operation="UNKNOWN").model_copy(update={"confidence": 0.4})
    verdict = judge_intent(low.semantic_plan, low.confidence, has_attachments=False)
    assert verdict.route == "refuse"
    assert verdict.message.endswith("这次没有写入。")


async def test_low_confidence_image_upload_offers_activity_or_cancel_and_cancel_writes_nothing(db):  # noqa: F811
    low = decision(speech="UNKNOWN", obj="UNKNOWN", operation="UNKNOWN").model_copy(update={"confidence": 0.4})
    vision = _CountingVision()
    service = ConversationService(classifier=Classifier(low), vision_extractor=vision)
    initial = service.open(db, team_id=1, user_id=2)

    req = ConversationTextRequest(
        conversation_id=initial.public_id,
        text="",
        client_request_id="req-img-low-conf-1",
        expected_version=initial.version,
        attachments=[SAMPLE_ATTACHMENT],
    )
    response = await service.submit_text(db, team_id=1, user_id=2, request=req)

    assert vision.calls == 1
    assert response.submission is None
    task = db.query(AssistantTask).one()
    assert task.task_kind == "customer_activity"
    waiting = load_waiting(task)
    assert waiting is not None
    assert (waiting.type, waiting.field) == ("OBJECT_SELECTION", "intent")
    assert waiting.candidates == [
        {"id": "activity", "label": "记一条跟进"},
        {"id": "cancel", "label": "这次不记录"},
    ]

    coordinator = AssistantCoordinator(next_action_chooser=SimpleNamespace())
    outcome = await coordinator.handle_task(
        db, task, AssistantInput(kind="select_object", choice="cancel"),
    )
    assert outcome.task.status == AssistantTaskStatus.CANCELLED
    assert outcome.reply.message.endswith("这次没有写入。")
    assert load_waiting(outcome.task) is None


async def test_low_confidence_image_upload_select_activity_executes_durable_turn(db, monkeypatch):  # noqa: F811
    from sqlalchemy.orm import sessionmaker

    import app.api.assistant as api_mod
    import app.services.assistant.llm as llm_mod
    from app.services.assistant.follow_up_context import RealFollowUpContext
    from app.services.assistant.intake import RealKindStructurer
    from app.services.assistant.llm import AssistantLLM
    from app.services.assistant.llm_contracts import CustomerMention, KindDecision
    from app.services.assistant.quality_gate import QualityGate
    from app.services.assistant.task_state import load_draft
    from app.services.assistant.turns import accept_submit, execute_turn

    class _FakeTransport:
        async def ainvoke_structured(self, *, response_model, **kwargs):
            if response_model is KindDecision:
                return KindDecision(kind="WECHAT_FOLLOW_UP", confidence=0.95, reason="chat screenshot")
            if response_model is CustomerMention:
                return CustomerMention(customer_name="")
            raise AssertionError(f"unexpected model: {response_model}")

    low = decision(speech="UNKNOWN", obj="UNKNOWN", operation="UNKNOWN").model_copy(update={"confidence": 0.4})
    vision = _CountingVision()
    service = ConversationService(classifier=Classifier(low), vision_extractor=vision)
    initial = service.open(db, team_id=1, user_id=2)

    req = ConversationTextRequest(
        conversation_id=initial.public_id,
        text="",
        client_request_id="req-img-low-conf-activity-1",
        expected_version=initial.version,
        attachments=[SAMPLE_ATTACHMENT],
    )
    await service.submit_text(db, team_id=1, user_id=2, request=req)
    task = db.query(AssistantTask).one()
    waiting = load_waiting(task)
    assert waiting is not None

    turn, _ = accept_submit(
        db,
        task=task,
        key="req-img-low-conf-activity-2",
        input_data={"kind": "submit_field", "choice": "activity"},
        action_id=waiting.action_id,
        expected_version=task.version,
    )
    db.commit()
    turn_id = turn.id
    task_id = task.id

    llm = AssistantLLM(runtime=_FakeTransport())
    monkeypatch.setattr(llm_mod, "team_model_credentials", lambda _db, _tid: ("http://fake", "k", "m"))
    monkeypatch.setattr(llm_mod, "team_output_mode", lambda _db, _tid: "json_object")
    monkeypatch.setattr(
        api_mod,
        "_coordinator",
        AssistantCoordinator(
            next_action_chooser=SimpleNamespace(),
            structurer=RealKindStructurer(llm=llm),
            quality_gate=QualityGate(),
            follow_up=RealFollowUpContext(llm=llm),
        ),
    )

    factory = sessionmaker(bind=db.get_bind(), autoflush=False)
    await execute_turn(turn_id, factory=factory)

    db.expire_all()
    finished_turn = db.get(AssistantTurn, turn_id)
    updated_task = db.get(AssistantTask, task_id)
    assert finished_turn is not None
    assert finished_turn.status == "SUCCEEDED"
    assert finished_turn.last_error_code is None
    assert updated_task is not None
    draft = load_draft(updated_task)
    assert len(draft.source_records) == 1
    assert draft.source_records[0].turn_id == finished_turn.public_id
    assert "Apifox CLI" in draft.source_records[0].text
    next_waiting = load_waiting(updated_task)
    assert next_waiting is not None
    assert next_waiting.field == "customer"


async def test_select_activity_retry_after_waiting_cleared_reprocesses_goal(db, monkeypatch):  # noqa: F811
    from sqlalchemy.orm import sessionmaker

    import app.api.assistant as api_mod
    import app.services.assistant.llm as llm_mod
    from app.services.assistant.follow_up_context import RealFollowUpContext
    from app.services.assistant.intake import RealKindStructurer
    from app.services.assistant.llm import AssistantLLM
    from app.services.assistant.llm_contracts import CustomerMention, KindDecision
    from app.services.assistant.quality_gate import QualityGate
    from app.services.assistant.task_state import TaskUpdate, apply_task_update, load_draft
    from app.services.assistant.turns import accept_submit, execute_turn

    class _FakeTransport:
        async def ainvoke_structured(self, *, response_model, **kwargs):
            if response_model is KindDecision:
                return KindDecision(kind="WECHAT_FOLLOW_UP", confidence=0.95, reason="chat screenshot")
            if response_model is CustomerMention:
                return CustomerMention(customer_name="")
            raise AssertionError(f"unexpected model: {response_model}")

    low = decision(speech="UNKNOWN", obj="UNKNOWN", operation="UNKNOWN").model_copy(update={"confidence": 0.4})
    service = ConversationService(classifier=Classifier(low), vision_extractor=_CountingVision())
    initial = service.open(db, team_id=1, user_id=2)
    await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=initial.public_id,
            text="",
            client_request_id="req-img-retry-1",
            expected_version=initial.version,
            attachments=[SAMPLE_ATTACHMENT],
        ),
    )
    task = db.query(AssistantTask).one()
    waiting = load_waiting(task)
    assert waiting is not None
    turn, _ = accept_submit(
        db,
        task=task,
        key="req-img-retry-2",
        input_data={"kind": "submit_field", "choice": "activity"},
        action_id=waiting.action_id,
        expected_version=task.version,
    )
    # Simulate a retry after _answer_intent already committed clear_waiting=True on attempt 1.
    apply_task_update(
        db,
        task,
        TaskUpdate(
            clear_waiting=True,
            task_kind="customer_activity",
            action_actor="USER",
            action_name="select_intent",
            action_result={"choice": "activity"},
        ),
    )
    db.commit()
    turn_id = turn.id
    task_id = task.id

    llm = AssistantLLM(runtime=_FakeTransport())
    monkeypatch.setattr(llm_mod, "team_model_credentials", lambda _db, _tid: ("http://fake", "k", "m"))
    monkeypatch.setattr(llm_mod, "team_output_mode", lambda _db, _tid: "json_object")
    monkeypatch.setattr(
        api_mod,
        "_coordinator",
        AssistantCoordinator(
            next_action_chooser=SimpleNamespace(),
            structurer=RealKindStructurer(llm=llm),
            quality_gate=QualityGate(),
            follow_up=RealFollowUpContext(llm=llm),
        ),
    )

    factory = sessionmaker(bind=db.get_bind(), autoflush=False)
    await execute_turn(turn_id, factory=factory)

    db.expire_all()
    finished_turn = db.get(AssistantTurn, turn_id)
    updated_task = db.get(AssistantTask, task_id)
    assert finished_turn is not None
    assert finished_turn.status == "SUCCEEDED"
    assert updated_task is not None
    assert len(load_draft(updated_task).source_records) == 1
    next_waiting = load_waiting(updated_task)
    assert next_waiting is not None
    assert next_waiting.field == "customer"


# ---------------------------------------------------------------------------
# /: explicit_action schema validation & authoritative routing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [
        "contact_create",
        "contact_supplement",
        "invoice_title_create",
        "deployment_create",
        "opportunity_create",
        "customer_create",
    ],
)
def test_explicit_entity_action_allows_empty_text_and_attachments(action: str):
    req = ConversationTextRequest(
        conversation_id=UNOPENED_CONVERSATION_ID,
        text="",
        client_request_id="req-empty-entity-1",
        expected_version=0,
        explicit_action=action,
    )
    assert req.explicit_action == action


def test_explicit_activity_action_requires_text_or_attachments():
    with pytest.raises(ValidationError):
        ConversationTextRequest(
            conversation_id=UNOPENED_CONVERSATION_ID,
            text="   ",
            client_request_id="req-empty-activity-1",
            expected_version=0,
            explicit_action="customer_activity",
        )


def test_explicit_action_rejects_unknown_value():
    with pytest.raises(ValidationError):
        ConversationTextRequest(
            conversation_id=UNOPENED_CONVERSATION_ID,
            text="新建合同",
            client_request_id="req-bad-action-1",
            expected_version=0,
            explicit_action="contract_create",  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "action",
    [
        "customer_activity",
        "contact_create",
        "contact_supplement",
        "invoice_title_create",
        "deployment_create",
        "opportunity_create",
        "customer_create",
    ],
)
async def test_explicit_action_bypasses_root_classifier_and_opens_exact_task_kind(db, action: str):  # noqa: F811
    classifier = _FailIfCalledClassifier()
    vision = _CountingVision()
    service = ConversationService(classifier=classifier, vision_extractor=vision)
    initial = service.open(db, team_id=1, user_id=2)

    req = ConversationTextRequest(
        conversation_id=initial.public_id,
        text="",
        client_request_id=f"req-explicit-{action}",
        expected_version=initial.version,
        explicit_action=action,
        attachments=[SAMPLE_ATTACHMENT] if action == "customer_activity" else [],
    )
    response = await service.submit_text(db, team_id=1, user_id=2, request=req)

    assert classifier.calls == 0
    assert response.submission is not None
    task = db.query(AssistantTask).one()
    assert task.task_kind == action
    assert response.submission.task_public_id == task.public_id
    assert db.query(AssistantTurn).count() == 1
    entry = db.query(AssistantConversationEntry).one()
    assert entry.command_json.get("explicit_action") == action
    if action == "customer_activity":
        assert vision.calls == 1
        assert "Apifox CLI" in task.goal
    else:
        assert vision.calls == 0


async def test_explicit_action_starts_new_task_without_cancelling_existing_active_task(db):  # noqa: F811
    service = ConversationService(classifier=Classifier(decision()))
    initial = service.open(db, team_id=1, user_id=2)
    first = await service.submit_text(db, team_id=1, user_id=2, request=text(initial, "今天和睿狐科技沟通了"))
    first_task = db.query(AssistantTask).one()

    service_explicit = ConversationService(classifier=_FailIfCalledClassifier())
    second = await service_explicit.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=initial.public_id,
            text="",
            client_request_id="req-explicit-second-1",
            expected_version=first.conversation.version,
            explicit_action="contact_create",
        ),
    )

    assert second.submission is not None
    tasks = db.query(AssistantTask).order_by(AssistantTask.id.asc()).all()
    assert len(tasks) == 2
    assert tasks[0].public_id == first_task.public_id
    assert tasks[0].status == AssistantTaskStatus.ACTIVE
    assert tasks[1].task_kind == "contact_create"
    assert second.submission.task_public_id == tasks[1].public_id


# ---------------------------------------------------------------------------
# 2A: Follow-up quality rubric covers technical support / troubleshooting progress
# ---------------------------------------------------------------------------


def test_follow_up_quality_prompt_recognizes_technical_support_progress_and_verification():
    prompt = quality_system_prompt("FOLLOW_UP")
    assert "技术排查" in prompt or "排障" in prompt
    assert "验证" in prompt
