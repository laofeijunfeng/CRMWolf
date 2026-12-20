"""Tests for unified assistant business reply cards and the anti-plain-text fallback guard."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese UI copy.

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity
from app.models.sales_commitment import FollowUpTask
from app.schemas.assistant import AssistantTaskView
from app.schemas.assistant_conversation import (
    ConversationMessage,
    ConversationTextRequest,
)
from app.services.assistant import conversation as conversation_module
from app.services.assistant.contracts import (
    DraftField,
    TaskDraft,
    TaskWaiting,
)
from app.services.assistant.conversation import ConversationService
from app.services.assistant.loop.contracts import LoopResult, LoopTeamConventions, LoopUserPreferences
from app.services.assistant.reply_cards import (
    FALLBACK_REPLY_CARD_SPEC,
    REPLY_CARD_SPECS,
    UnmappedBusinessReplyError,
    dedupe_reply_text,
    is_strict_reply_guard_enabled,
    override_strict_reply_guard,
    parse_reply_category,
)
from app.services.assistant.ui_projection import finalize_assistant_ui, project_assistant_message


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    tables = [
        model.__table__
        for model in (
            AssistantTask,
            AssistantAction,
            AssistantRequest,
            AssistantTurn,
            AssistantTurnEvent,
            AssistantConversation,
            AssistantConversationEntry,
            Customer,
            CustomerMember,
            CustomerProduct,
            CustomerActivity,
            FollowUpTask,
            Opportunity,
        )
    ]
    renamed_indexes = []
    for table in tables:
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name
    monkeypatch.setattr(conversation_module, "schedule_turn", lambda turn_id: None)
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [
            SimpleNamespace(code="customer:view:all"),
            SimpleNamespace(code="customer:follow_up:own"),
        ],
    )
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()
def _task(**overrides: object) -> AssistantTaskView:
    payload: dict[str, object] = {
        "public_id": "ast_reply_cards_1",
        "version": 1,
        "status": "ACTIVE",
        "goal": "记录客户活动",
        "activity_kind": "FOLLOW_UP",
        "draft": TaskDraft(),
        "waiting": None,
        "budget_steps": 0,
        "budget_max_steps": 8,
        "committed": [],
    }
    payload.update(overrides)
    return AssistantTaskView.model_validate(payload)


def _message(
    message_id: str,
    text: str,
    task: AssistantTaskView | None = None,
    **overrides: object,
) -> ConversationMessage:
    payload: dict[str, object] = {
        "id": message_id,
        "role": "assistant",
        "text": text,
        "at": "2026-11-30T10:00:00",
        "task": task,
        "boundary": None,
        "outcome": None,
    }
    payload.update(overrides)
    return ConversationMessage.model_validate(payload)


@pytest.mark.parametrize(
    ("category", "expected_title", "expected_tone", "sample_text"),
    [
        ("cancelled", "已取消", "info", "已取消新建联系人。"),
        ("unclear_intent", "没太明白要做什么", "info", "可以告诉我客户和跟进内容。"),
        ("needs_info", "需要补充信息", "info", "请补充客户名称后再继续。"),
        ("query_refusal", "销售助手不做查询", "warning", "请到客户列表页面查看。"),
        ("cannot_handle", "无法处理", "warning", "当前暂不支持合同状态变更。"),
        ("saved", "已保存", "success", "联系人王敏已保存。"),
    ],
)
def test_all_business_reply_categories_project_to_titled_notice_cards(
    category: str,
    expected_title: str,
    expected_tone: str,
    sample_text: str,
) -> None:
    msg = _message(f"msg_{category}", sample_text, reply_category=category)
    envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    assert envelope.metadata.route == "WORKFLOW"
    assert [block.type for block in envelope.blocks] == ["notice"]
    block = envelope.blocks[0]
    assert block.id == "b_notice_reply_1"
    assert block.title == expected_title
    assert block.tone == expected_tone
    assert block.text == sample_text


@pytest.mark.parametrize(
    ("category", "raw_text", "expected_body"),
    [
        ("unclear_intent", "没太明白要做什么。可以发一段客户跟进内容。", "可以发一段客户跟进内容。"),
        ("unclear_intent", "没太明白要做什么，请补充客户和事项。", "请补充客户和事项。"),
        ("unclear_intent", "没太明白要做什么。", "没太明白要做什么。"),
        ("query_refusal", "销售助手不做查询，请直接到客户列表检索。", "请直接到客户列表检索。"),
        ("query_refusal", "销售助手不做查询。请使用列表筛选。", "请使用列表筛选。"),
        ("query_refusal", "销售助手不做查询，", "销售助手不做查询，"),
        ("cannot_handle", "无法处理，保持原文不截断。", "无法处理，保持原文不截断。"),
    ],
)
def test_prefix_deduplication_strips_only_when_remainder_is_non_empty(
    category: str,
    raw_text: str,
    expected_body: str,
) -> None:
    spec = REPLY_CARD_SPECS[category]
    assert dedupe_reply_text(spec, raw_text) == expected_body
    msg = _message("dedupe", raw_text, reply_category=category)
    envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    assert envelope.blocks[0].text == expected_body


def test_explicit_chitchat_category_projects_as_plain_text_block() -> None:
    msg = _message("chat_1", "你好，有什么可以帮你的？", reply_category="chitchat")
    envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    assert envelope.metadata.route == "CHITCHAT"
    assert [block.type for block in envelope.blocks] == ["text"]
    assert envelope.blocks[0].format == "plain"
    assert envelope.blocks[0].text == "你好，有什么可以帮你的？"


def test_waiting_attached_prose_projects_notice_without_id_collision() -> None:
    waiting = TaskWaiting(
        type="FIELD",
        field="customer",
        question_id="q1",
        prompt="请补充客户名称",
        action_id="act_1",
        expected_version=1,
    )
    task = _task(
        draft=TaskDraft(content=DraftField(status="ACCEPTED", value="已发送方案")),
        waiting=waiting,
    )
    msg = _message("wait_prose", "刚才的补充未识别到客户，请继续补充。", task, reply_category="needs_info")
    envelope = project_assistant_message(msg, active_waiting=True, active_boundary=False)
    assert envelope is not None
    block_types = [block.type for block in envelope.blocks]
    assert "text" not in block_types
    assert block_types == ["notice", "interaction"]
    assert envelope.blocks[0].id == "b_notice_reply_1"
    assert envelope.blocks[0].title == "需要补充信息"
    # Accepted facts ride on the interaction hint so the message keeps one display block.
    assert envelope.blocks[1].hint == "已确认：正文：已整理"


def test_strict_guard_raises_on_unmapped_standalone_and_waiting_replies() -> None:
    assert is_strict_reply_guard_enabled() is True
    standalone = _message("unmapped_1", "没有声明分类的业务回复")
    with pytest.raises(UnmappedBusinessReplyError):
        project_assistant_message(standalone, active_waiting=False, active_boundary=False)
    with pytest.raises(UnmappedBusinessReplyError):
        finalize_assistant_ui([standalone], focused_task=None, pending_choice=None)

    waiting = TaskWaiting(
        type="FIELD",
        field="customer",
        question_id="q2",
        prompt="请补充客户名称",
        action_id="act_2",
        expected_version=1,
    )
    attached = _message("unmapped_wait", "与 waiting.prompt 不同的未分类提示", _task(waiting=waiting))
    with pytest.raises(UnmappedBusinessReplyError):
        project_assistant_message(attached, active_waiting=True, active_boundary=False)


def test_production_fallback_logs_warning_and_renders_info_notice_card(caplog) -> None:
    msg = _message("legacy_unmapped", "历史遗留未分类提示")
    with override_strict_reply_guard(False), caplog.at_level(logging.WARNING):
        envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    assert [block.type for block in envelope.blocks] == ["notice"]
    block = envelope.blocks[0]
    assert block.id == "b_notice_reply_1"
    assert block.tone == FALLBACK_REPLY_CARD_SPEC.tone == "info"
    assert block.title == FALLBACK_REPLY_CARD_SPEC.title == "需要补充信息"
    assert block.text == "历史遗留未分类提示"
    assert any("assistant_unmapped_business_reply_fallback" in record.getMessage() for record in caplog.records)


def test_parse_reply_category_rejects_unknown_values() -> None:
    assert parse_reply_category("saved") == "saved"
    assert parse_reply_category("chitchat") == "chitchat"
    assert parse_reply_category("unknown_category") is None
    assert parse_reply_category(None) is None
    assert parse_reply_category(123) is None
class _StrayWaitAnswer:
    """A wait answer that names no waiting task: the server answers on the card's state, category `cannot_handle`."""

    async def run(self, db, **kwargs):
        return LoopResult(
            kind="answer_wait",
            wait_answer={"target_wait_id": "ast_none", "answer_kind": "supplement"},
            read_only=False,
        )


@pytest.mark.asyncio
async def test_persisted_reply_category_matches_between_live_submit_and_reload(db, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.assistant.loop_context.build_loop_user_preferences",
        lambda *_args, **_kwargs: LoopUserPreferences(),
    )
    monkeypatch.setattr(
        "app.services.assistant.loop_context.build_loop_team_conventions",
        lambda *_args, **_kwargs: LoopTeamConventions(),
    )
    service = ConversationService(loop_runner=_StrayWaitAnswer())
    opened = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=opened.public_id,
            client_request_id="req-cannot-handle-1",
            expected_version=opened.version,
            text="把时间改成下午三点",
        ),
    )

    live_reply = response.conversation.messages[-1]
    assert live_reply.ui is not None
    assert [block.type for block in live_reply.ui.blocks] == ["notice"]
    live_card = live_reply.ui.blocks[0]
    assert live_card.title == "无法处理"
    assert live_card.tone == "warning"
    assert not live_card.text.startswith("无法处理")

    entry = db.query(AssistantConversationEntry).filter_by(client_request_id="req-cannot-handle-1").one()
    assert entry.command_json["reply_category"] == "cannot_handle"

    reloaded = service.read(db, team_id=1, user_id=2, conversation_id=opened.public_id)
    reloaded_reply = reloaded.messages[-1]
    assert reloaded_reply.ui is not None
    assert [block.type for block in reloaded_reply.ui.blocks] == ["notice"]
    reloaded_card = reloaded_reply.ui.blocks[0]
    assert (reloaded_card.id, reloaded_card.title, reloaded_card.tone, reloaded_card.text) == (
        live_card.id,
        live_card.title,
        live_card.tone,
        live_card.text,
    )
    # reply_category is excluded from public JSON serialization.
    assert "reply_category" not in live_reply.model_dump(mode="json")
