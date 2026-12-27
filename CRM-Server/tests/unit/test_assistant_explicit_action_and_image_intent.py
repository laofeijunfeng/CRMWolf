"""Unit tests for the `/` explicit action (schema, authoritative task kind, no model) and the follow-up rubric."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese user-facing copy.

from __future__ import annotations

import pytest
from pydantic import ValidationError

from types import SimpleNamespace
from app.core.database import Base
from app.models.acquisition_source import AcquisitionSource
from app.models.assistant import AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.procurement import ProcurementMethod
from app.models.product import Product
from app.schemas.assistant_conversation import ConversationAttachmentRef, ConversationTextRequest
from app.services.assistant.conversation import ConversationService
from app.services.assistant.loop.contracts import LoopResult
from app.services.assistant.quality_gate import quality_system_prompt
from tests.unit.test_assistant_conversation import db, task  # noqa: F401 -- db fixture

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
        raise AssertionError("The loop must not run for an empty entity explicit_action shortcut")


class _RecordingLoop:
    def __init__(self, reply: str = "已整理跟进草稿") -> None:
        self.calls: list[dict[str, object]] = []
        self.reply = reply

    async def run(self, session, **kwargs):
        self.calls.append(kwargs)
        return LoopResult(kind="answer", text=self.reply, read_only=True)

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
        "contact_create",
        "contact_supplement",
        "invoice_title_create",
        "deployment_create",
        "opportunity_create",
        "customer_create",
    ],
)
async def test_empty_explicit_entity_action_opens_draft_without_calling_loop(db, monkeypatch, action: str):  # noqa: F811
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [
            SimpleNamespace(code="customer:view:all"),
            SimpleNamespace(code="customer:follow_up:own"),
            SimpleNamespace(code="customer:create"),
            SimpleNamespace(code="invoice:title:create"),
            SimpleNamespace(code="opportunity:create"),
        ],
    )
    Base.metadata.create_all(
        db.get_bind(),
        tables=[AcquisitionSource.__table__, ProcurementMethod.__table__, Product.__table__],
    )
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
    )
    response = await service.submit_text(db, team_id=1, user_id=2, request=req)

    assert loop.calls == 0
    assert vision.calls == 0
    assert response.submission is None
    draft_task = db.query(AssistantTask).one()
    assert draft_task.task_kind == action
    assert draft_task.status == AssistantTaskStatus.ACTIVE
    assert response.conversation.focused_task is not None
    entry = db.query(AssistantConversationEntry).one()
    assert response.conversation.focused_task.public_id == draft_task.public_id
    assert entry.command_json.get("explicit_action") == action
    assert entry.task_public_id == draft_task.public_id


async def test_explicit_activity_action_with_image_runs_vision_and_forwards_to_single_loop(db):  # noqa: F811
    loop = _RecordingLoop()
    vision = _CountingVision()
    service = ConversationService(loop_runner=loop, vision_extractor=vision)
    initial = service.open(db, team_id=1, user_id=2)

    req = ConversationTextRequest(
        conversation_id=initial.public_id,
        text="",
        client_request_id="req-explicit-customer_activity",
        expected_version=initial.version,
        explicit_action="customer_activity",
        attachments=[SAMPLE_ATTACHMENT],
    )
    response = await service.submit_text(db, team_id=1, user_id=2, request=req)

    assert vision.calls == 1
    assert len(loop.calls) == 1
    assert loop.calls[0]["explicit_action"] == "customer_activity"
    assert "Apifox CLI" in str(loop.calls[0]["question"])
    assert response.submission is None
    entry = db.query(AssistantConversationEntry).one()
    assert entry.command_json.get("explicit_action") == "customer_activity"


async def test_explicit_action_starts_new_task_without_cancelling_existing_active_task(db):  # noqa: F811
    service = ConversationService(loop_runner=_FailIfCalledLoop())
    initial = service.open(db, team_id=1, user_id=2)
    first_task = task(db, goal="今天和睿狐科技沟通了")

    second = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=initial.public_id,
            text="",
            client_request_id="req-explicit-second-1",
            expected_version=initial.version,
            explicit_action="contact_create",
        ),
    )

    assert second.submission is None
    tasks = db.query(AssistantTask).order_by(AssistantTask.id.asc()).all()
    assert len(tasks) == 2
    assert tasks[0].public_id == first_task.public_id
    assert tasks[0].status == AssistantTaskStatus.ACTIVE
    assert tasks[1].task_kind == "contact_create"
    assert tasks[1].status == AssistantTaskStatus.ACTIVE
    assert second.conversation.focused_task is not None
    assert second.conversation.focused_task.public_id == tasks[1].public_id

# ---------------------------------------------------------------------------
# 2A: Follow-up quality rubric covers technical support / troubleshooting progress
# ---------------------------------------------------------------------------


def test_follow_up_quality_prompt_recognizes_technical_support_progress_and_verification():
    prompt = quality_system_prompt("FOLLOW_UP")
    assert "技术排查" in prompt or "排障" in prompt
    assert "验证" in prompt
