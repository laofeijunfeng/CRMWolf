"""Conversation public seam: the explicit-action entry, ownership, immutable tasks and replay."""
# ruff: noqa: RUF001 -- Tests use the exact Chinese UI copy.

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.crud import assistant_conversation as crud
from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_metric_request import AssistantMetricRequest
from app.models.assistant_settings import (
    AssistantEntryFeedback,
    AssistantTeamConvention,
    AssistantUserPreference,
)
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity
from app.models.sales_commitment import FollowUpTask
from app.schemas.assistant_conversation import (
    ConversationRecordRef,
    ConversationTextRequest,
)
from app.services.assistant import conversation as module
from app.services.assistant import failure_contract
from app.services.assistant.contracts import TaskDraft
from app.services.assistant.conversation import ConversationService
from app.services.assistant.loop.contracts import LoopResult


@compiles(BigInteger, "sqlite")
def sqlite_integer(element, compiler, **kw):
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
            AssistantMetricRequest,
            Customer,
            CustomerMember,
            CustomerProduct,
            AssistantEntryFeedback,
            AssistantTeamConvention,
            AssistantUserPreference,
            AssistantUncoveredQuestion,
            CustomerActivity,
            FollowUpTask,
            Opportunity,
            Contract,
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
    monkeypatch.setattr(module, "schedule_turn", lambda turn_id: None)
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


class Loop:
    """Fake query loop: records every call and answers with the queued results in order."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    async def run(self, db, **kwargs):
        self.calls.append(kwargs)
        return self.results.pop(0)


def nominated(capability="activity"):
    """The loop nominates one write capability; the server, not the model, decides what opens."""
    return LoopResult(kind="nominate_write", write_nomination={"capability": capability}, read_only=False)


def nominating():
    """The vehicle for a sentence that only records one communication."""
    return Loop(nominated())


def supplement_result(task_public_id):
    """The loop's nomination of a sentence as a supplement to that task's current wait."""
    return LoopResult(
        kind="answer_wait",
        wait_answer={"target_wait_id": task_public_id, "answer_kind": "supplement"},
        read_only=False,
    )


def supplementing(task_public_id):
    return Loop(supplement_result(task_public_id))


class FieldAnswerLoop:
    """Answers the task's current wait with the sentence itself, the way the loop does: a field wait takes it
    as the field's value (``next_follow_time``), a confirmation card takes it as a correction of that field."""

    def __init__(self, task_public_id, field="next_follow_time"):
        self.task_public_id = task_public_id
        self.field = field
        self.calls = []

    async def run(self, db, **kwargs):
        self.calls.append(kwargs)
        text = kwargs["question"]
        waiting = getattr(kwargs.get("wait"), "waiting", None)
        if getattr(waiting, "type", None) == "FIELD":
            answer = {"answer_kind": "field_value", "value": text}
        else:
            answer = {"answer_kind": "correction", "field": self.field, "value": text, "quote": text}
        return LoopResult(
            kind="answer_wait",
            wait_answer={"target_wait_id": self.task_public_id, **answer},
            read_only=False,
        )


def text(conversation, content="今天和睿狐科技电话沟通了部署", key="request-001"):
    return ConversationTextRequest(
        conversation_id=conversation.public_id,
        text=content,
        client_request_id=key,
        expected_version=conversation.version,
    )


def owner_conversation(db, team_id=1, user_id=2):
    """The owner's conversation row: every test here gives an owner at most one conversation."""

    return crud.latest_conversation(db, team_id=team_id, user_id=user_id)


def cid(db, team_id=1, user_id=2):
    """The owner's conversation id: every conversation request names its conversation now."""

    return owner_conversation(db, team_id, user_id).public_id


def task(db, **changes):
    data = {
        "team_id": 1,
        "user_id": 2,
        "goal": "旧的客户沟通",
        "status": "ACTIVE",
        "draft_json": TaskDraft().model_dump(mode="json"),
        "authority_json": {},
        "committed_json": [],
    }
    data.update(changes)
    # A task created once its owner has a conversation belongs to it; earlier rows are adopted by the first open.
    conversation = (
        db.query(AssistantConversation)
        .filter_by(team_id=data["team_id"], user_id=data["user_id"])
        .order_by(AssistantConversation.id.desc())
        .first()
    )
    if conversation is not None and "conversation_id" not in data:
        data["conversation_id"] = conversation.id
    result = AssistantTask(**data)
    db.add(result)
    db.commit()
    db.refresh(result)
    return result


QUERY_MODEL_CONFIG = object()


class _NoopVisionExtractor:
    async def extract(self, db, *, team_id, user_id, attachments, user_text):
        return ""


def test_open_is_shared_by_owner_but_isolated_by_team_and_user(db):
    service = ConversationService(loop_runner=nominating())
    one = service.open(db, team_id=1, user_id=2)
    assert service.open(db, team_id=1, user_id=2).public_id == one.public_id
    assert service.open(db, team_id=2, user_id=2).public_id != one.public_id
    assert service.open(db, team_id=1, user_id=3).public_id != one.public_id


async def test_new_turn_is_durable_and_retry_does_not_create_twice(db):
    classifier = nominating()
    service = ConversationService(loop_runner=classifier)
    initial = service.open(db, team_id=1, user_id=2)
    req = text(initial)
    first = await service.submit_text(db, team_id=1, user_id=2, request=req)
    second = await service.submit_text(db, team_id=1, user_id=2, request=req)
    assert first.submission.turn_id == second.submission.turn_id
    assert db.query(AssistantTask).count() == db.query(AssistantTurn).count() == 1
    assert len(classifier.calls) == 1
    assert service.read(db, team_id=1, user_id=2, conversation_id=cid(db)).messages[0].text == req.text


async def test_completed_task_does_not_swallow_next_communication(db):
    old = task(db, status="COMPLETED", committed_json=[{"kind": "customer_activity", "public_id": "act_old"}])
    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    result = await service.submit_text(db, team_id=1, user_id=2, request=text(initial))
    assert result.submission.task_public_id != old.public_id
    db.refresh(old)
    assert old.status == "COMPLETED" and old.committed_json[0]["public_id"] == "act_old"


async def test_field_reply_uses_current_signed_wait_but_new_event_keeps_old_draft(db):
    old = task(
        db,
        waiting_type="FIELD",
        waiting_field="customer",
        waiting_json={"action_id": "signed-customer", "payload": {"question_id": "q_customer", "prompt": "客户名称？"}},
        version=3,
    )
    classifier = FieldAnswerLoop(old.public_id)
    service = ConversationService(loop_runner=classifier)
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, "睿狐科技", "field-reply")
    )
    assert response.submission.input.kind == "submit_field"
    assert response.submission.input.action_id == "signed-customer"
    assert response.submission.input.expected_version == 3
    service = ConversationService(loop_runner=nominating())
    next_one = await service.submit_text(
        db, team_id=1, user_id=2, request=text(response.conversation, "今天与另一客户讨论采购", "another-event")
    )
    assert next_one.submission.task_public_id != old.public_id
    db.refresh(old)
    assert old.status == "ACTIVE" and old.waiting_field == "customer"


async def test_stale_window_and_changed_retry_are_rejected_without_duplicate_turn(db):
    from app.crud.assistant_conversation import ConversationConflict

    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    with pytest.raises(ConversationConflict):
        await service.submit_text(db, team_id=1, user_id=2, request=text(state, "另一件", "stale-window"))
    with pytest.raises(ConversationConflict):
        await service.submit_text(db, team_id=1, user_id=2, request=text(state, "换掉内容"))
    assert db.query(AssistantTurn).count() == 1


async def test_model_error_fails_closed_and_releases_conversation(db):
    from app.services.assistant.failure_contract import AssistantFailureCode
    from app.services.assistant.model_transport import AssistantLLMError

    class Broken:
        async def run(self, db, **kwargs):
            raise AssistantLLMError("model down", code=AssistantFailureCode.UPSTREAM_TIMEOUT)

    service = ConversationService(loop_runner=Broken())
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    assert response.submission is None
    assert db.query(AssistantTask).count() == 0
    assert db.query(AssistantTurn).count() == 0
    assert response.conversation.pending_choice is None
    assert response.conversation.has_pending_request is False
    message = response.conversation.messages[-1]
    assert message.text == "模型服务响应超时，本次没有写入客户活动。"
    assert message.ui is not None
    error = message.ui.blocks[0]
    assert error.type == "error"
    assert error.code == "UPSTREAM_TIMEOUT"
    assert error.title == "模型服务响应超时"
    assert error.retryable is True
    assert error.trace_id is not None
    assert message.ui.suggested_actions[0].action_id == f"retry:{error.trace_id}"
    entry = db.query(AssistantConversationEntry).one()
    assert entry.public_id == error.trace_id
    assert entry.error_code == "UPSTREAM_TIMEOUT"
    assert bool(entry.error_retryable) is True
    assert entry.state == "READY"
    assert entry.decision_json == {}
    refreshed = service.read(db, team_id=1, user_id=2, conversation_id=cid(db))
    again = refreshed.messages[-1]
    assert again.ui is not None and again.ui.blocks[0].trace_id == entry.public_id
    assert "model down" not in again.text


def test_history_paginates_more_than_fifty_entries_without_cross_owner_data(db):

    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    for i in range(65):
        db.add(
            AssistantConversationEntry(
                conversation_id=conv.id,
                team_id=1,
                user_id=2,
                client_request_id=f"history-{i}",
                input_fingerprint="x",
                user_text=f"记录{i}",
                state="READY",
            )
        )
    db.add(
        AssistantConversationEntry(
            conversation_id=conv.id,
            team_id=9,
            user_id=2,
            client_request_id="foreign-owner",
            input_fingerprint="x",
            user_text="不能泄露",
            state="READY",
        )
    )
    db.commit()
    all_messages = []
    cursor = None
    while True:
        page = service.read(db, team_id=1, user_id=2, conversation_id=cid(db), before=cursor)
        all_messages = page.messages + all_messages
        cursor = page.older_cursor
        if cursor is None:
            break
    assert [m.text for m in all_messages] == [f"记录{i}" for i in range(65)]


async def test_reopen_recovers_persisted_text_after_process_crash(db):
    from datetime import timedelta

    from app.crud import assistant_conversation as crud
    from app.utils.time import business_now

    classifier = nominating()
    service = ConversationService(loop_runner=classifier)
    state = service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    crud.claim(
        db,
        conv,
        key="crashed-text",
        payload={"operation": "text", "text": "原句"},
        text="原句",
        expected_version=state.version,
    )
    assert service.open(db, team_id=1, user_id=2).has_pending_request
    conv.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()
    response = await service.resume(db, team_id=1, user_id=2, conversation_id=cid(db))
    assert response.submission is not None
    assert not response.conversation.has_pending_request
    assert response.submission.input.text == "原句"
    assert db.query(AssistantTask).count() == 1
    assert not service.open(db, team_id=1, user_id=3).has_pending_request


async def test_command_recovers_after_acceptance_before_link_without_replaying_write(db, monkeypatch):
    from datetime import timedelta

    from app.schemas.assistant import SubmitInputRequest
    from app.schemas.assistant_conversation import ConversationCommandRequest
    from app.utils.time import business_now

    old = task(db)
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    original = module.accept_submit

    def accept_then_crash(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("simulated process exit after commit")

    monkeypatch.setattr(module, "accept_submit", accept_then_crash)
    req = ConversationCommandRequest(
        task_public_id=old.public_id,
        conversation_id=state.public_id,
        expected_version=state.version,
        input=SubmitInputRequest(kind="cancel", client_request_id="cancel-crash"),
    )
    with pytest.raises(RuntimeError):
        await service.command(db, team_id=1, user_id=2, request=req)
    monkeypatch.setattr(module, "accept_submit", original)
    conv = owner_conversation(db)
    conv.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()
    response = await service.resume(db, team_id=1, user_id=2, conversation_id=cid(db))
    assert response.submission.turn_id == db.query(AssistantTurn).one().public_id
    assert db.query(AssistantTurn).count() == 1
    assert not response.conversation.has_pending_request


def test_kind_change_is_versioned_durable_and_idempotent(db):
    from app.schemas.assistant_conversation import ConversationKindRequest

    old = task(db, version=3)
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    req = ConversationKindRequest(
        task_public_id=old.public_id,
        kind="ONLINE_MEETING",
        task_version=3,
        conversation_id=state.public_id,
        expected_version=state.version,
        client_request_id="kind-001",
    )
    result = service.change_kind(db, team_id=1, user_id=2, request=req)
    replay = service.change_kind(db, team_id=1, user_id=2, request=req)
    assert result.conversation.messages == replay.conversation.messages
    assert result.conversation.focused_task.activity_kind == "ONLINE_MEETING"
    assert any(m.text == "改为线上会议" for m in result.conversation.messages)
    assert "已切换为线上会议" in service.open(db, team_id=1, user_id=2).messages[-1].text
    assert db.query(AssistantAction).filter_by(action="change_kind").count() == 1


def test_stale_kind_change_releases_lease_without_changing_draft(db):
    from app.schemas.assistant_conversation import ConversationKindRequest

    old = task(db, version=3)
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    req = ConversationKindRequest(
        task_public_id=old.public_id,
        kind="ONLINE_MEETING",
        task_version=2,
        conversation_id=state.public_id,
        expected_version=state.version,
        client_request_id="kind-stale",
    )
    response = service.change_kind(db, team_id=1, user_id=2, request=req)
    assert not response.conversation.has_pending_request
    db.refresh(old)
    assert old.activity_kind is None and old.version == 3


def test_legacy_cards_require_real_frozen_payload_and_receipts_require_evidence(db):
    old = task(db)
    frozen = {
        "type": "CONFIRMATION",
        "field": "activity_write",
        "question_id": "q_frozen",
        "prompt": "确认旧稿？",
        "confirmation_payload": {
            "kind": "activity_write",
            "preview": {
                "customer_name": "旧客户",
                "activity_kind": "ONLINE_MEETING",
                "title": "原会议标题",
                "summary": "原整理稿",
                "content_json": {},
                "source_content": "原文",
                "score": 85,
                "score_reason": "完整",
            },
        },
    }
    actions = [
        {
            "actor": "USER",
            "action": "select_activity_kind",
            "input_json": {"kind": "ONLINE_MEETING"},
            "result_json": {},
        },
        {
            "actor": "USER",
            "action": "submit_field",
            "input_json": {"field": "customer", "text": "旧客户"},
            "result_json": {},
        },
        {
            "actor": "SYSTEM",
            "action": "freeze_activity",
            "event_type": "meeting_card",
            "result_json": {"confirmation": frozen},
        },
        {
            "actor": "SYSTEM",
            "action": "show_write_receipt",
            "event_type": "receipt",
            "result_json": {"label": "已记录这条客户活动。", "activity_public_id": "act_old"},
        },
        {"actor": "SYSTEM", "action": "missing_card", "event_type": "meeting_card", "result_json": {}},
    ]
    for data in actions:
        db.add(AssistantAction(team_id=1, task_id=old.id, **data))
    db.commit()
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    assert any(m.text == "线上会议" for m in state.messages)
    assert any(m.text == "客户名称：旧客户" for m in state.messages)
    cards = [m.task for m in state.messages if m.task is not None and m.task.waiting is not None]
    assert len(cards) == 1
    assert cards[0].waiting.confirmation_payload.preview.title == "原会议标题"
    assert any(m.outcome == "activity_written" for m in state.messages)
    legacy = [m for m in state.messages if ":legacy:" in m.id and m.role == "assistant"]
    assert [m.outcome for m in legacy if m.task is None] == ["activity_written", None]


async def test_command_labels_never_expose_customer_or_kind_ids(db):
    from app.schemas.assistant import SubmitInputRequest
    from app.schemas.assistant_conversation import ConversationCommandRequest

    old = task(
        db,
        waiting_type="OBJECT_SELECTION",
        waiting_field="customer",
        version=2,
        waiting_json={
            "action_id": "choose-customer",
            "payload": {
                "question_id": "q_choose",
                "prompt": "选择客户",
                "candidates": [{"id": "cus_opaque", "account_name": "可读客户"}],
            },
        },
    )
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    request = ConversationCommandRequest(
        task_public_id=old.public_id,
        conversation_id=state.public_id,
        expected_version=state.version,
        input=SubmitInputRequest(
            kind="submit_field",
            choice="cus_opaque",
            action_id="choose-customer",
            expected_version=2,
            client_request_id="choose-customer-key",
        ),
    )
    response = await service.command(db, team_id=1, user_id=2, request=request)
    assert any(m.text == "可读客户" for m in response.conversation.messages)
    assert not any(m.text == "cus_opaque" for m in response.conversation.messages)


@pytest.mark.parametrize(
    "wait_type,field_name",
    [("FIELD", "next_action"), ("ACTIVITY_KIND", "activity_kind"), ("OBJECT_SELECTION", "customer")],
)
async def test_general_supplement_is_not_forced_into_a_waiting_field(db, wait_type, field_name):
    old = task(
        db,
        version=3,
        waiting_type=wait_type,
        waiting_field=field_name,
        waiting_json={"action_id": "old-question", "payload": {"question_id": "q_old", "prompt": "原问题"}},
    )
    service = ConversationService(loop_runner=supplementing(old.public_id))
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, "补充一个背景：客户完成安全测评", "supplement-facts")
    )
    assert response.submission.task_public_id == old.public_id
    assert response.submission.input.kind == "text"
    assert response.submission.input.action_id is None
    db.refresh(old)
    assert old.waiting_type is None
    assert old.draft_json["next_action"]["status"] == "MISSING"



def test_bootstrapped_live_frozen_card_is_not_rendered_twice(db):
    preview = {
        "customer_name": "客户",
        "activity_kind": "ONLINE_MEETING",
        "title": "冻结标题",
        "summary": "冻结整理稿",
        "content_json": {},
        "source_content": "原文",
        "score": 85,
        "score_reason": "完整",
    }
    frozen = {
        "type": "CONFIRMATION",
        "field": "activity_write",
        "question_id": "q_live",
        "prompt": "确认？",
        "confirmation_payload": {"kind": "activity_write", "preview": preview},
    }
    old = task(
        db,
        version=3,
        waiting_type="CONFIRMATION",
        waiting_field="activity_write",
        waiting_json={"action_id": "live-card", "payload": frozen},
    )
    db.add(
        AssistantAction(
            team_id=1,
            task_id=old.id,
            actor="SYSTEM",
            action="freeze_activity",
            event_type="meeting_card",
            result_json={"confirmation": frozen},
        )
    )
    db.commit()
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    cards = [m for m in state.messages if m.task and m.task.waiting]
    assert len(cards) == 1
    assert cards[0].task.waiting.action_id == "live-card"


def test_proposal_confirmation_does_not_forge_another_activity_written_receipt(db):
    from app.services.assistant.presentation import task_view

    old = task(db, committed_json=[{"kind": "customer_activity", "public_id": "act_already"}])
    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    for i, field_name in enumerate(["activity_write", "proposal:follow_up_task_create"]):
        request = AssistantRequest(
            team_id=1, user_id=2, client_request_id=f"event-req-{i}", input_fingerprint="x", task_id=old.id
        )
        db.add(request)
        db.flush()
        turn = AssistantTurn(
            team_id=1,
            user_id=2,
            task_id=old.id,
            request_id=request.id,
            input_json={"kind": "confirm", "choice": "confirm"},
            status="SUCCEEDED",
        )
        db.add(turn)
        db.flush()
        entry = AssistantConversationEntry(
            conversation_id=conv.id,
            team_id=1,
            user_id=2,
            client_request_id=f"event-entry-{i}",
            input_fingerprint="x",
            user_text="确认",
            state="READY",
            command_json={"waiting_field": field_name},
            task_public_id=old.public_id,
            turn_public_id=turn.public_id,
        )
        db.add(entry)
        db.add(
            AssistantTurnEvent(
                turn_id=turn.id,
                seq=1,
                event="waiting",
                data_json={
                    "task": task_view(old, db).model_dump(mode="json"),
                    "message": f"结果{i}",
                    "reply_category": "saved",
                },
            )
        )
    db.commit()
    messages = service.read(db, team_id=1, user_id=2, conversation_id=cid(db)).messages
    assert next(m for m in messages if m.text == "结果0").outcome == "activity_written"
    assert next(m for m in messages if m.text == "结果1").outcome is None


def test_post_write_proposal_warning_is_not_normal_completion(db):
    from app.services.assistant.presentation import task_view

    receipt = {"kind": "customer_activity", "public_id": "1"}
    row = task(db, committed_json=[receipt])
    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    snapshot = task_view(row, db).model_dump(mode="json")
    previous = None
    for i, (kind, event_snapshot, message) in enumerate([
        ("confirm", snapshot, "活动已记录"),
        ("continue_proposals", {**snapshot, "status": "COMPLETED", "proposal_outcome": "proposal_failed"},
         "活动已记录。本次没能生成后续建议，可在客户页手动处理。"),
    ]):
        request = AssistantRequest(
            team_id=1, user_id=2, client_request_id=f"proposal-req-{i}", input_fingerprint="x", task_id=row.id
        )
        db.add(request)
        db.flush()
        turn = AssistantTurn(
            team_id=1, user_id=2, task_id=row.id, request_id=request.id,
            input_json={"kind": kind, "choice": "confirm" if kind == "confirm" else None}, status="SUCCEEDED",
        )
        db.add(turn)
        db.flush()
        if previous is None:
            db.add(AssistantConversationEntry(
                conversation_id=conv.id, team_id=1, user_id=2, client_request_id="proposal-entry",
                input_fingerprint="x",
                user_text="确认",
                state="READY",
                command_json={"waiting_field": "activity_write"},
                task_public_id=row.public_id, turn_public_id=turn.public_id,
            ))
        else:
            previous.data_json = {**previous.data_json, "next_turn_id": turn.public_id}
        previous = AssistantTurnEvent(
            turn_id=turn.id, seq=1, event="waiting", data_json={"task": event_snapshot, "message": message},
        )
        db.add(previous)
    db.commit()

    messages = service.read(db, team_id=1, user_id=2, conversation_id=cid(db)).messages
    assert any(m.outcome == "activity_written" for m in messages)
    assert not any(m.outcome in {"task_completed", "failure"} for m in messages)
    warning = next(m for m in messages if m.outcome == "proposal_unavailable")
    assert warning.task.committed[0].public_id == "1"
    assert warning.ui is not None and warning.ui.state == "final"
    assert len(warning.ui.blocks) == 1
    notice = warning.ui.blocks[0]
    assert notice.type == "notice" and notice.tone == "warning" and notice.code == "PROPOSAL_UNAVAILABLE"


def test_structured_disposition_event_preserves_batch_projection_and_activity_receipt(db):
    from app.services.assistant.presentation import task_view

    old = task(
        db,
        version=4,
        authority_json={
            "open_follow_up_batch": {
                "disposition_batch_id": "afb_stable",
                "status": "DONE",
                "activity_id": "act_source",
                "items": [
                    {"item_id": "i1", "task_public_id": "fut_one", "disposition": "complete"},
                    {"item_id": "i2", "task_public_id": "fut_two", "disposition": "hold"},
                ],
            },
            "activity_public_id": "act_source",
        },
        committed_json=[{"kind": "customer_activity", "public_id": "act_source"}],
    )
    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    request = AssistantRequest(
        team_id=1, user_id=2, client_request_id="projection-event", input_fingerprint="x", task_id=old.id
    )
    db.add(request)
    db.flush()
    turn = AssistantTurn(
        team_id=1, user_id=2, task_id=old.id, request_id=request.id,
        input_json={"kind": "confirm", "choice": "confirm"}, status="SUCCEEDED",
    )
    db.add(turn)
    db.flush()
    db.add(
        AssistantConversationEntry(
            conversation_id=conv.id, team_id=1, user_id=2,
            client_request_id="projection-entry", input_fingerprint="x",
            user_text="确认", state="READY", command_json={"waiting_field": "follow_up_disposition"},
            task_public_id=old.public_id, turn_public_id=turn.public_id,
        )
    )
    db.add(
        AssistantTurnEvent(
            turn_id=turn.id, seq=1, event="waiting",
            data_json={
                "task": task_view(old, db).model_dump(mode="json"),
                "message": "跟进结果",
                "card": "follow_up_disposition",
            },
        )
    )
    db.commit()

    history = service.read(db, team_id=1, user_id=2, conversation_id=cid(db)).messages
    message = next(m for m in history if m.text == "跟进结果")
    assert message.projection is not None
    assert message.projection.activity_public_id is None
    assert message.projection.disposition is not None
    assert message.projection.disposition.task_public_id == old.public_id
    assert message.projection.disposition.batch_id == "afb_stable"
    assert message.projection.disposition.item_ids == ["i1", "i2"]
    assert message.projection.disposition.card_role == "FINAL"
    assert message.projection.disposition.version == 4


async def test_expired_root_reclaim_does_not_restart_the_model(db):
    from app.utils.time import business_now

    class InterruptedLoop:
        async def run(self, db, **kwargs):
            raise asyncio.CancelledError

    service = ConversationService(loop_runner=InterruptedLoop())
    state = service.open(db, team_id=1, user_id=2)
    with pytest.raises(asyncio.CancelledError):
        await service.submit_text(db, team_id=1, user_id=2, request=text(state))

    conv = owner_conversation(db)
    entry = db.query(AssistantConversationEntry).one()
    expired = (business_now() - timedelta(seconds=6)).isoformat()
    entry.command_json = {**entry.command_json, "root_deadline": expired}
    conv.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()

    classifier = nominating()
    result = await ConversationService(loop_runner=classifier).resume(db, team_id=1, user_id=2, conversation_id=cid(db))
    assert classifier.calls == []
    assert result.submission is None
    assert result.conversation.messages[-1].error_code == "UPSTREAM_TIMEOUT"
    db.refresh(entry)
    assert entry.command_json["root_deadline"] == expired
    assert not result.conversation.has_pending_request
    assert db.query(AssistantTask).count() == 0


def older_customer_draft(db, customer="睿狐科技"):
    from app.services.assistant.contracts import DraftField

    old = task(
        db,
        goal=f"{customer}最早的沟通",
        draft_json=TaskDraft(customer=DraftField(status="ACCEPTED", value=customer)).model_dump(mode="json"),
    )
    for i in range(21):
        task(db, goal=f"其他客户{i}的沟通")
    return old


def test_first_open_does_not_import_another_windows_accepted_input_twice(db, monkeypatch):
    import asyncio

    from app.crud import assistant_conversation as crud

    old = task(db, goal="原有旧稿")
    service = ConversationService(loop_runner=nominating())
    bootstrap = crud.bootstrap_active
    content = "另一个窗口已经接受的新沟通"
    accepted_id = None

    def submit_from_second_window(session, conversation):
        nonlocal accepted_id
        with sessionmaker(bind=db.get_bind())() as second:
            opened = service.read(second, team_id=1, user_id=2, conversation_id=cid(db))
            accepted = asyncio.run(
                service.submit_text(second, team_id=1, user_id=2, request=text(opened, content))
            )
            accepted_id = accepted.submission.task_public_id
        bootstrap(session, conversation)

    monkeypatch.setattr(crud, "bootstrap_active", submit_from_second_window)
    result = service.open(db, team_id=1, user_id=2)
    assert [m.text for m in result.messages if m.role == "user"].count(content) == 1
    assert result.focused_task.public_id == accepted_id
    assert db.query(AssistantConversationEntry).count() == 1
    assert db.query(AssistantTurn).count() == 1
    db.refresh(old)
    assert old.status == "ACTIVE"


def test_single_broken_history_projection_keeps_other_entries_readable(db, monkeypatch):

    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    db.add_all(
        [
            AssistantConversationEntry(
                conversation_id=conv.id,
                team_id=1,
                user_id=2,
                client_request_id="history-good",
                input_fingerprint="x",
                user_text="正常历史",
                state="READY",
            ),
            AssistantConversationEntry(
                conversation_id=conv.id,
                team_id=1,
                user_id=2,
                client_request_id="history-broken",
                input_fingerprint="x",
                user_text="无法投影的原句",
                state="READY",
            ),
        ]
    )
    db.commit()
    original = ConversationService._messages

    def project(self, session, conversation, row):
        if row.user_text == "无法投影的原句":
            raise ValueError("malformed historical projection")
        return original(self, session, conversation, row)

    monkeypatch.setattr(ConversationService, "_messages", project)
    page = service.read(db, team_id=1, user_id=2, conversation_id=cid(db))
    assert [message.text for message in page.messages][:2] == ["正常历史", "无法投影的原句"]
    assert len(page.messages) == 3
    assert page.messages[1].role == "user"
    assert page.messages[2].outcome == "failure"


def test_schema_mismatch_is_not_downgraded_to_a_broken_history_entry(db, monkeypatch):
    from sqlalchemy.exc import OperationalError


    service = ConversationService(loop_runner=nominating())
    service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    db.add(
        AssistantConversationEntry(
            conversation_id=conv.id,
            team_id=1,
            user_id=2,
            client_request_id="history-schema-error",
            input_fingerprint="x",
            user_text="结构错误不能伪装成坏历史",
            state="READY",
        )
    )
    db.commit()
    schema_error = OperationalError(
        "SELECT crm_assistant_conversations.version",
        {},
        RuntimeError(1054, "Unknown column 'crm_assistant_conversations.version'"),
    )
    monkeypatch.setattr(ConversationService, "_messages", lambda *args: (_ for _ in ()).throw(schema_error))
    with pytest.raises(OperationalError):
        service.read(db, team_id=1, user_id=2, conversation_id=cid(db))


MONTH_TEXT = "叶老师反馈本月底会完成；等 30 号再联系叶老师"


def month_ambiguity(db):
    from datetime import datetime

    from app.services.assistant.contracts import DraftField
    from app.services.assistant.temporal_evidence import attach_model_evidence, find_time_spans, temporal_waiting

    spans = find_time_spans(MONTH_TEXT)
    mentions = []
    actions = []
    for index, span in enumerate(spans):
        mentions.append(
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": span.kind,
                "role": "OTHER",
                "owner": "",
                "action_ref": f"a{index}",
                "confidence": 0.9,
            }
        )
        actions.append(
            {
                "action_ref": f"a{index}",
                "owner_role": "SALES",
                "owner_text": "我",
                "action_text": "完成准备" if span.kind == "MONTH_SEGMENT" else "联系叶老师",
                "action_status": "PLANNED",
                "evidence_quote": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
            }
        )
    draft = TaskDraft(
        content=DraftField(status="CANDIDATE", value=MONTH_TEXT),
        content_json={"content": MONTH_TEXT},
        source_segments=[MONTH_TEXT],
        quality_score=DraftField(status="CANDIDATE", value="80"),
    )
    attach_model_evidence(
        draft,
        segment_id="seg_month",
        segment_text=MONTH_TEXT,
        anchor=datetime(2026, 10, 27, 15, 0),
        mentions=mentions,
        actions=actions,
    )
    spec = temporal_waiting(draft)
    assert spec is not None
    row = task(
        db,
        goal=MONTH_TEXT,
        version=3,
        activity_kind="FOLLOW_UP",
        draft_json=draft.model_dump(mode="json"),
        waiting_type="FIELD",
        waiting_field="temporal_choice",
        waiting_json={
            "action_id": "awa_month",
            "payload": {
                "question_id": "q_month",
                "prompt": spec["prompt"],
                "candidates": spec["candidates"],
                "temporal_target": {
                    "mention_id": spec["mention_id"],
                    "business_action_id": spec["business_action_id"],
                    "reason": spec["reason"],
                },
            },
        },
    )
    return row, spec


def temporal_command(
    conversation, public_id, key, *, choice=None, text_value=None, action_id="awa_month", task_version=3
):
    from app.schemas.assistant import SubmitInputRequest
    from app.schemas.assistant_conversation import ConversationCommandRequest

    return ConversationCommandRequest(
        conversation_id=conversation.public_id,
        task_public_id=public_id,
        expected_version=conversation.version,
        input=SubmitInputRequest(
            kind="submit_field",
            choice=choice,
            text=text_value,
            action_id=action_id,
            expected_version=task_version,
            client_request_id=key,
        ),
    )


async def execute_accepted_turn(db, monkeypatch, turn_public_id):
    from sqlalchemy.orm import sessionmaker

    from app.services.assistant.coordinator import AssistantCoordinator
    from app.services.assistant.turns import execute_turn

    class NoChooser:
        async def choose(self, current):
            raise AssertionError(f"time choice must not replan task {current.public_id}")

    monkeypatch.setattr("app.api.assistant._coordinator", AssistantCoordinator(NoChooser()))
    turn = db.query(AssistantTurn).filter_by(public_id=turn_public_id).one()
    await execute_turn(turn.id, factory=sessionmaker(bind=db.get_bind()))
    db.expire_all()


def assert_october_follow_up(row):
    from datetime import datetime

    from app.services.assistant.task_state import load_draft, load_waiting
    from app.services.assistant.temporal_evidence import resolved_sales_follow_up, temporal_waiting

    draft = load_draft(row)
    assert temporal_waiting(draft) is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 10, 30), "DATE")
    waiting = load_waiting(row)
    assert waiting is not None and waiting.field == "customer"


@pytest.mark.parametrize("answer", ["本月 30 号", "本月30号"])
async def test_temporal_month_text_maps_through_the_message_entry(db, monkeypatch, answer):
    row, _spec = month_ambiguity(db)
    service = ConversationService(
        loop_runner=FieldAnswerLoop(row.public_id)
    )
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, answer, f"month-text-{answer}")
    )
    assert response.submission is not None
    assert response.submission.input.kind == "submit_field"
    assert response.submission.input.choice is None
    assert response.submission.input.text == answer
    assert any(message.text == answer for message in response.conversation.messages)
    await execute_accepted_turn(db, monkeypatch, response.submission.turn_id)
    db.refresh(row)
    assert_october_follow_up(row)
    assert db.query(AssistantTurn).filter_by(public_id=response.submission.turn_id).one().status == "SUCCEEDED"


async def test_independent_action_supplement_does_not_answer_pending_date(db):
    row, _spec = month_ambiguity(db)
    original_draft = dict(row.draft_json)
    service = ConversationService(loop_runner=supplementing(row.public_id))
    opened = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=text(opened, "另外客户12月6号付款", "independent-customer-action"),
    )
    assert response.submission is not None
    assert response.submission.input.kind == "text"
    assert response.submission.input.action_id is None
    db.refresh(row)
    assert row.waiting_type is None
    assert row.draft_json == original_draft


async def test_temporal_month_button_enters_a_durable_turn_and_keeps_the_label(db, monkeypatch):
    row, spec = month_ambiguity(db)
    choice_id = spec["candidates"][0]["id"]
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    request = temporal_command(state, row.public_id, "month-button", choice=choice_id)
    response = await service.command(db, team_id=1, user_id=2, request=request)
    replay = await service.command(db, team_id=1, user_id=2, request=request)
    assert response.submission is not None and replay.submission is not None
    assert response.submission.turn_id == replay.submission.turn_id
    assert response.submission.input.choice == choice_id
    assert db.query(AssistantTurn).count() == 1
    assert any(message.text == "本月30号" for message in response.conversation.messages)
    assert not any(message.text == choice_id for message in response.conversation.messages)
    await execute_accepted_turn(db, monkeypatch, response.submission.turn_id)
    db.refresh(row)
    assert_october_follow_up(row)
    assert row.waiting_field != "temporal_choice"


async def test_temporal_choice_failures_do_not_write_a_date(db, monkeypatch):
    from app.services.assistant.task_state import load_draft
    from app.services.assistant.temporal_evidence import resolved_sales_follow_up

    row, spec = month_ambiguity(db)
    choice_id = spec["candidates"][0]["id"]
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    rejected = [
        ("month-unknown", {"choice": "tm_missing:0"}),
        ("month-stale-action", {"choice": choice_id, "action_id": "awa_old"}),
        ("month-stale-version", {"choice": choice_id, "task_version": 2}),
        ("month-both", {"choice": choice_id, "text_value": "本月30号"}),
    ]
    for key, options in rejected:
        response = await service.command(
            db,
            team_id=1,
            user_id=2,
            request=temporal_command(state, row.public_id, key, **options),
        )
        assert response.submission is None
        assert any("这张卡片状态已变化" in message.text for message in response.conversation.messages)
        state = response.conversation
    assert db.query(AssistantTurn).count() == 0
    db.refresh(row)
    assert row.waiting_field == "temporal_choice" and row.version == 3
    resolved, granularity = resolved_sales_follow_up(load_draft(row))
    assert (resolved, granularity) == (None, "UNKNOWN")

    classifier = FieldAnswerLoop(row.public_id)
    service = ConversationService(loop_runner=classifier)
    opened = service.open(db, team_id=1, user_id=2)
    unmapped = await service.submit_text(
        db, team_id=1, user_id=2, request=text(opened, "2026-10-30", "month-unmapped")
    )
    assert unmapped.submission is not None
    await execute_accepted_turn(db, monkeypatch, unmapped.submission.turn_id)
    db.refresh(row)
    assert_october_follow_up(row)


async def test_duplicate_temporal_labels_do_not_guess(db, monkeypatch):
    row = task(
        db,
        version=2,
        waiting_type="FIELD",
        waiting_field="temporal_choice",
        waiting_json={
            "action_id": "awa_dup",
            "payload": {
                "question_id": "q_dup",
                "prompt": "请选择时间",
                "candidates": [
                    {"id": "tm_one:0", "label": "本月30号"},
                    {"id": "tm_two:0", "label": "本月 30 号"},
                ],
            },
        },
    )
    service = ConversationService(
        loop_runner=FieldAnswerLoop(row.public_id)
    )
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "本月30号", "month-dup"))
    assert response.submission is not None
    await execute_accepted_turn(db, monkeypatch, response.submission.turn_id)
    db.refresh(row)
    assert row.waiting_field == "content"
    assert row.waiting_json["action_id"] != "awa_dup"
    assert row.committed_json == []
    assert row.draft_json["next_follow_time"]["status"] == "MISSING"


async def test_other_waiting_inputs_keep_their_existing_constraints(db):
    content = task(
        db,
        version=2,
        waiting_type="FIELD",
        waiting_field="content",
        waiting_json={"action_id": "awa_content", "payload": {"question_id": "q_content", "prompt": "补充内容"}},
    )
    service = ConversationService(loop_runner=nominating())
    state = service.open(db, team_id=1, user_id=2)
    rejected = await service.command(
        db,
        team_id=1,
        user_id=2,
        request=temporal_command(
            state,
            content.public_id,
            "content-choice",
            choice="本月30号",
            action_id="awa_content",
            task_version=2,
        ),
    )
    assert rejected.submission is None
    assert db.query(AssistantTurn).count() == 0

    kind = task(
        db,
        version=2,
        waiting_type="ACTIVITY_KIND",
        waiting_field="activity_kind",
        waiting_json={"action_id": "awa_kind", "payload": {"question_id": "q_kind", "prompt": "选择类型"}},
    )
    # The first open already focused the content task. Point the session at this card.

    conversation = owner_conversation(db)
    conversation.focused_task_public_id = kind.public_id
    db.commit()
    state = service.open(db, team_id=1, user_id=2)
    rejected_kind = await service.command(
        db,
        team_id=1,
        user_id=2,
        request=temporal_command(
            state,
            kind.public_id,
            "kind-with-text",
            choice="FOLLOW_UP",
            text_value="普通跟进",
            action_id="awa_kind",
            task_version=2,
        ),
    )
    assert rejected_kind.submission is None

    action = task(
        db,
        version=2,
        waiting_type="FIELD",
        waiting_field="next_action",
        waiting_json={"action_id": "awa_action", "payload": {"question_id": "q_action", "prompt": "下一步"}},
    )
    conversation.focused_task_public_id = action.public_id
    db.commit()
    state = service.read(db, team_id=1, user_id=2, conversation_id=cid(db))
    accepted = await service.command(
        db,
        team_id=1,
        user_id=2,
        request=temporal_command(
            state,
            action.public_id,
            "explicit-none",
            choice="EXPLICITLY_NONE",
            text_value="客户决定这次先不安排",
            action_id="awa_action",
            task_version=2,
        ),
    )
    assert accepted.submission is not None
    assert accepted.submission.input.choice == "EXPLICITLY_NONE"
    assert db.query(AssistantTurn).count() == 1


async def test_root_configuration_failure_has_no_retry_and_hides_provider_text(db, caplog):
    from app.services.assistant.failure_contract import AssistantFailureCode
    from app.services.assistant.model_transport import AssistantLLMError

    class Broken:
        async def run(self, db, **kwargs):
            raise AssistantLLMError(
                "AI 配置无效",
                code=AssistantFailureCode.CONFIGURATION_ERROR,
                cause=RuntimeError("https://secret.example sk-live"),
            )

    service = ConversationService(loop_runner=Broken())
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    message = response.conversation.messages[-1]
    assert message.text == "模型配置暂不可用，本次没有写入客户活动，请联系管理员。"
    assert message.ui is not None
    assert message.ui.blocks[0].retryable is False
    assert message.ui.suggested_actions == []
    assert "secret.example" not in message.text
    assert "sk-live" not in caplog.text
    assert db.query(AssistantTask).count() == 0


@pytest.mark.parametrize("code", ["REQUEST_PROTOCOL_ERROR", "AUTHENTICATION_ERROR"])
async def test_root_provider_rejection_keeps_code_and_denies_retry(db, code):
    from app.crud.assistant_conversation import ConversationConflict
    from app.services.assistant.failure_contract import AssistantFailureCode
    from app.services.assistant.model_transport import AssistantLLMError

    class Broken:
        async def run(self, db, **kwargs):
            raise AssistantLLMError("https://secret.example sk-live", code=AssistantFailureCode(code))

    service = ConversationService(loop_runner=Broken())
    state = service.open(db, team_id=1, user_id=2)
    response = await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    message = response.conversation.messages[-1]
    entry = db.query(AssistantConversationEntry).one()
    assert entry.error_code == message.error_code == code
    assert message.ui is not None
    error = message.ui.blocks[0]
    assert error.type == "error" and error.code == code and error.retryable is False
    assert message.ui.suggested_actions == []
    assert "secret.example" not in message.text and "sk-live" not in message.text
    with pytest.raises(ConversationConflict):
        await service.retry_entry(
            db,
            team_id=1,
            user_id=2,
            conversation_id=cid(db),
            entry_id=entry.public_id,
            expected_version=response.conversation.version,
        )
    assert db.query(AssistantTask).count() == 0


async def test_root_retry_reuses_the_same_entry_and_rejects_a_second_claim(db):
    from datetime import timedelta

    from app.crud.assistant_conversation import ConversationConflict
    from app.services.assistant.failure_contract import AssistantFailureCode
    from app.services.assistant.model_transport import AssistantLLMError

    class Once:
        def __init__(self):
            self.calls = 0
            self.leases = []
            self.deadlines = []

        async def run(self, db, **kwargs):
            self.calls += 1
            conversation = owner_conversation(db)
            self.leases.append(conversation.lease_expires_at)
            self.deadlines.append(failure_contract.capture_attempt_deadline())
            if self.calls == 1:
                raise AssistantLLMError("down", code=AssistantFailureCode.UPSTREAM_UNAVAILABLE)
            return nominated()

    classifier = Once()
    service = ConversationService(loop_runner=classifier)
    state = service.open(db, team_id=1, user_id=2)
    failed = await service.submit_text(db, team_id=1, user_id=2, request=text(state, key="same-key"))
    entry = db.query(AssistantConversationEntry).one()
    original = (
        entry.public_id,
        entry.client_request_id,
        entry.input_fingerprint,
        entry.user_text,
        dict(entry.command_json),
    )
    assert failed.conversation.messages[-1].ui.suggested_actions[0].label == "重试"
    retried = await service.retry_entry(
        db,
        team_id=1,
        user_id=2,
        conversation_id=cid(db),
        entry_id=entry.public_id,
        expected_version=failed.conversation.version,
    )
    db.refresh(entry)
    assert db.query(AssistantConversationEntry).count() == 1
    assert (entry.public_id, entry.client_request_id, entry.input_fingerprint, entry.user_text) == original[:4]
    assert entry.command_json["operation"] == "text"
    assert entry.command_json["text"] == original[4]["text"]
    assert entry.error_code is None
    assert retried.submission is not None
    assert classifier.calls == 2
    first, retry = classifier.deadlines
    assert first is not None and retry is not None and retry > first
    assert classifier.leases == [deadline + timedelta(seconds=5) for deadline in (first, retry)]
    with pytest.raises(ConversationConflict):
        await service.retry_entry(
            db,
            team_id=1,
            user_id=2,
            conversation_id=cid(db),
            entry_id=entry.public_id,
            expected_version=retried.conversation.version,
        )


async def test_root_retry_failure_updates_the_original_entry(db):
    from app.services.assistant.failure_contract import AssistantFailureCode
    from app.services.assistant.model_transport import AssistantLLMError

    class Always:
        async def run(self, db, **kwargs):
            raise AssistantLLMError("bad json", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)

    service = ConversationService(loop_runner=Always())
    state = service.open(db, team_id=1, user_id=2)
    failed = await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    entry = db.query(AssistantConversationEntry).one()
    again = await service.retry_entry(
        db,
        team_id=1,
        user_id=2,
        conversation_id=cid(db),
        entry_id=entry.public_id,
        expected_version=failed.conversation.version,
    )
    db.refresh(entry)
    assert db.query(AssistantConversationEntry).count() == 1
    assert entry.error_code == "MODEL_OUTPUT_INVALID"
    assert entry.state == "READY"
    assert again.conversation.has_pending_request is False
    assert again.conversation.messages[-1].text == "模型返回结果格式异常，本次没有写入客户活动。"
    assert db.query(AssistantTask).count() == 0


async def test_lost_root_lease_is_not_stored_as_model_failure(db):
    from datetime import timedelta

    from app.crud import assistant_conversation as crud
    from app.utils.time import business_now

    class Slow:
        async def run(self, db, **kwargs):
            return nominated()

    service = ConversationService(loop_runner=Slow())
    state = service.open(db, team_id=1, user_id=2)
    conversation = owner_conversation(db)

    real_save = crud.save

    def expire(db, conversation, entry, **kwargs):
        conversation.lease_expires_at = business_now() - timedelta(seconds=1)
        db.commit()
        return real_save(db, conversation, entry, **kwargs)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(crud, "save", expire)
    try:
        with pytest.raises(crud.ConversationConflict):
            await service.submit_text(db, team_id=1, user_id=2, request=text(state))
    finally:
        monkeypatch.undo()
    entry = db.query(AssistantConversationEntry).one()
    assert entry.error_code is None
    assert entry.state == "ROUTING"
    assert conversation.busy_entry_id == entry.public_id


async def test_request_status_answers_lost_response_without_writing(db):
    """CRM-167: after a lost response the client asks; the answer never resends or advances anything."""
    from app.crud import assistant_conversation as crud
    from app.utils.time import business_now

    classifier = nominating()
    service = ConversationService(loop_runner=classifier)
    initial = service.open(db, team_id=1, user_id=2)
    req = text(initial, key="request-lost")

    unknown = service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-lost"
    )
    assert unknown.state == "none"
    assert unknown.conversation.version == initial.version

    conv = owner_conversation(db)
    crud.claim(
        db,
        conv,
        key=req.client_request_id,
        payload={"operation": "text", "text": req.text},
        text=req.text,
        expected_version=req.expected_version,
    )
    running = service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-lost"
    )
    assert running.state == "running"
    assert running.conversation.has_pending_request

    conv.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()
    stalled = service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-lost"
    )
    assert stalled.state == "not_saved"
    assert stalled.conversation.version == running.conversation.version
    assert classifier.calls == []
    assert db.query(AssistantTurn).count() == 0

    # Resending the same key resumes the stalled entry instead of creating another one.
    resumed = await service.submit_text(db, team_id=1, user_id=2, request=req)
    assert resumed.submission is not None
    assert db.query(AssistantConversationEntry).count() == 1
    turn = db.query(AssistantTurn).one()
    assert turn.status == "PENDING"
    assert service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-lost"
    ).state == "running"

    turn.status = "SUCCEEDED"
    db.commit()
    saved = service.request_status(db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-lost")
    assert saved.state == "saved"
    assert saved.conversation.messages[0].text == req.text
    assert len(classifier.calls) == 1


async def test_request_status_never_offers_a_resend_the_server_would_refuse(db):
    """A stored entry is only not_saved when crud.claim would resume that same key."""
    from app.crud import assistant_conversation as crud
    from app.utils.time import business_now

    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    conv = owner_conversation(db)
    entry, _, _ = crud.claim(
        db,
        conv,
        key="request-orphan",
        payload={"operation": "text", "text": "今天和睿狐科技电话沟通了部署"},
        text="今天和睿狐科技电话沟通了部署",
        expected_version=initial.version,
    )
    conv.lease_expires_at = None
    db.commit()
    assert service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-orphan"
    ).state == "running"

    conv.busy_entry_id = None
    conv.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()
    assert entry.state == "ROUTING"
    assert service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-orphan"
    ).state == "running"


async def test_request_status_is_owner_scoped(db):
    from app.crud.assistant_conversation import ConversationConflict

    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(initial, key="request-mine"))
    foreign = service.open(db, team_id=1, user_id=3)
    other_team = service.open(db, team_id=2, user_id=2)
    for team_id, user_id, own in ((1, 3, foreign), (2, 2, other_team)):
        # Another owner's conversation is not addressable at all, and the same key never existed in their own.
        with pytest.raises(ConversationConflict):
            service.request_status(
                db,
                team_id=team_id,
                user_id=user_id,
                conversation_id=initial.public_id,
                client_request_id="request-mine",
            )
        state = service.request_status(
            db, team_id=team_id, user_id=user_id, conversation_id=own.public_id, client_request_id="request-mine"
        )
        assert state.state == "none"
    with pytest.raises(ConversationConflict):
        service.request_status(
            db, team_id=9, user_id=9, conversation_id=initial.public_id, client_request_id="request-mine"
        )


async def test_stale_second_request_is_rejected_and_reports_none(db):
    """Two tabs sending from the same version: the stale one stores nothing, so it may be resent."""
    from app.crud.assistant_conversation import ConversationConflict

    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    await service.submit_text(db, team_id=1, user_id=2, request=text(initial, key="request-first"))
    with pytest.raises(ConversationConflict):
        await service.submit_text(
            db, team_id=1, user_id=2, request=text(initial, "另一件事", key="request-stale")
        )
    db.rollback()
    assert db.query(AssistantConversationEntry).count() == 1
    assert service.request_status(
        db, team_id=1, user_id=2, conversation_id=cid(db), client_request_id="request-stale"
    ).state == "none"


async def test_double_click_with_same_key_saves_once(db):
    classifier = nominating()
    service = ConversationService(loop_runner=classifier)
    initial = service.open(db, team_id=1, user_id=2)
    req = text(initial, key="request-double")
    results = await asyncio.gather(
        service.submit_text(db, team_id=1, user_id=2, request=req),
        service.submit_text(db, team_id=1, user_id=2, request=req),
        return_exceptions=True,
    )
    failures = [item for item in results if isinstance(item, BaseException)]
    assert len(failures) < len(results)
    assert all("仍在处理中" in str(item) for item in failures)
    assert db.query(AssistantConversationEntry).count() == 1
    assert db.query(AssistantTurn).count() == 1
    assert len(classifier.calls) == 1


def _flat_blocks(ui):
    """Composite display slots are layout only; assertions read their parts."""
    return [part for block in ui.blocks for part in (block.blocks if block.type == "composite" else [block])]


class QueryEngineDown(RuntimeError):
    pass


def unconfigured_query_model(_db, *, team_id):
    from fastapi import HTTPException

    raise HTTPException(status_code=503, detail="AI 模型未配置")


def engine_down(_request):
    raise QueryEngineDown("upstream unavailable")


async def test_workflow_mention_of_unviewable_customer_rejects_the_send(db, monkeypatch):
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code="customer:view:own")],
    )
    db.add(
        Customer(
            public_id="cus_wf_hidden",
            team_id=1,
            account_name="不可写客户",
            city="北京",
            status=0,
            creator_id="3",
            owner_id="3",
        )
    )
    db.commit()

    service = ConversationService(loop_runner=nominating())
    initial = service.open(db, team_id=1, user_id=2)
    # The write intake rejects a customer the caller may not even read: nothing is claimed, so nothing is created.
    from app.crud.assistant_conversation import ConversationConflict

    with pytest.raises(ConversationConflict):
        await service.submit_text(
            db,
            team_id=1,
            user_id=2,
            request=ConversationTextRequest(
                text="今天电话沟通了方案",
                conversation_id=initial.public_id,
                expected_version=initial.version,
                client_request_id="perm-wf-mention-001",
                records=[ConversationRecordRef(kind="customer", id="cus_wf_hidden", source="mention")],
            ),
        )
    assert db.query(AssistantTask).count() == 0
    assert db.query(AssistantConversationEntry).count() == 0


@pytest.mark.asyncio
async def test_loop_result_projects_process_and_reanswer_actions(db):
    from app.crud import assistant_conversation as conversation_crud
    from app.services.agent.ui.schemas import ReanswerAction, TextBlock
    from app.services.assistant.loop.contracts import LoopResult

    conversation, _ = conversation_crud.open_conversation(db, team_id=1, user_id=2)

    class LoopStub:
        async def run(self, *args, **kwargs):
            return LoopResult(
                kind="answer",
                text="本月回款情况如下。",
                blocks=[TextBlock(id="b_text_1", type="text", format="plain", text="本月回款情况如下。")],
                process_steps=[
                    {"key": "loop_1", "title": "查询回款", "status": "COMPLETED", "elapsed_ms": 12}
                ],
                suggested_actions=[
                    ReanswerAction(type="reanswer", action_id="reanswer_again_x", label="再答一次", mode="again")
                ],
                read_only=True,
            )

    service = ConversationService(loop_runner=LoopStub())
    reply = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            text="本月回款多少",
            conversation_id=conversation.public_id,
            expected_version=conversation.version,
            client_request_id="loop-projection-001",
        ),
    )
    message = reply.conversation.messages[-1]
    assert message.ui is not None
    assert any(block.type == "process" for block in message.ui.blocks)
    assert any(block.type == "text" for block in message.ui.blocks)
    assert any(action.type == "reanswer" for action in message.ui.suggested_actions)
