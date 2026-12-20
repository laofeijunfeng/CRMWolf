"""Unit tests for the `/` explicit action (schema, authoritative task kind, no model) and the follow-up rubric."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese user-facing copy.

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.assistant import AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.assistant_turn import AssistantTurn
from app.schemas.assistant_conversation import ConversationAttachmentRef, ConversationTextRequest
from app.services.assistant.conversation import ConversationService
from app.services.assistant.quality_gate import quality_system_prompt
from tests.unit.test_assistant_conversation import db, nominating, text  # noqa: F401 -- db fixture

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


class _FailIfCalledLoop:
    def __init__(self) -> None:
        self.calls: int = 0

    async def run(self, session, **kwargs):
        self.calls += 1
        raise AssertionError("The loop must not run when explicit_action is provided")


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
async def test_explicit_action_opens_the_exact_task_kind_without_a_model(db, action: str):  # noqa: F811
    loop = _FailIfCalledLoop()
    vision = _CountingVision()
    service = ConversationService(loop_runner=loop, vision_extractor=vision)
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

    assert loop.calls == 0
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
    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    first = await service.submit_text(db, team_id=1, user_id=2, request=text(initial, "今天和睿狐科技沟通了"))
    first_task = db.query(AssistantTask).one()

    service_explicit = ConversationService(loop_runner=_FailIfCalledLoop())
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
