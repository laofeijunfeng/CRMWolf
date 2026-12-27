"""Waiting-state routing and cancel contracts for the assistant coordinator."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant import (
    AssistantAction,
    AssistantTask,
    AssistantTaskStatus,
    AssistantWaitingType,
)
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.coordinator import (
    AssistantCoordinator,
    AssistantInput,
)
from app.services.assistant.task_state import InvalidTaskTransitionError, TaskUpdate, apply_task_update

# ruff: noqa: RUF001


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(
        engine,
        tables=[AssistantTask.__table__, AssistantAction.__table__],
    )
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _make_task(session, **overrides):
    values = {
        "team_id": 1,
        "user_id": 2,
        "status": AssistantTaskStatus.ACTIVE,
        "goal": "记录睿狐科技的会议",
        "draft_json": TaskDraft().model_dump(mode="json"),
        "authority_json": {},
        "committed_json": [],
        "version": 0,
    }
    values.update(overrides)
    task = AssistantTask(**values)
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


async def test_cancel_closes_task_and_clears_waiting(db_session):
    task = _make_task(
        db_session,
        waiting_type=AssistantWaitingType.FIELD,
        waiting_field="next_action",
    )
    coordinator = AssistantCoordinator()

    outcome = await coordinator.handle_task(db_session, task, AssistantInput(kind="cancel"))

    assert outcome.task.status == AssistantTaskStatus.CANCELLED
    assert outcome.task.waiting_type is None
    action = (
        db_session.query(AssistantAction)
        .filter_by(task_id=outcome.task.id, action="cancel_task")
        .one()
    )
    assert action.actor == "USER"
    assert action.input_json == {"source": "explicit_user_cancel", "input_kind": "cancel"}

async def test_activity_kind_accepts_only_closed_enum(db_session):
    task = _make_task(
        db_session,
        waiting_type=AssistantWaitingType.ACTIVITY_KIND,
    )
    coordinator = AssistantCoordinator()

    outcome = await coordinator.handle_task(
        db_session,
        task,
        AssistantInput(kind="submit_field", choice="VIDEO_CALL"),
    )
    assert outcome.task.activity_kind is None  # rejected, still waiting
    assert outcome.reply.waiting is not None
    assert outcome.reply.waiting.type == AssistantWaitingType.ACTIVITY_KIND
    # The coarse family is not selectable any more.
    assert outcome.reply.waiting.candidates

    outcome = await coordinator.handle_task(
        db_session,
        outcome.task,
        AssistantInput(kind="submit_field", choice="FOLLOW_UP"),
    )
    assert outcome.task.activity_kind is None
    assert outcome.reply.waiting is not None
    assert [candidate["id"] for candidate in outcome.reply.waiting.candidates] == [
        "ONLINE_MEETING",
        "OFFLINE_MEETING",
        "PHONE_FOLLOW_UP",
        "WECHAT_FOLLOW_UP",
        "EMAIL_FOLLOW_UP",
        "VISIT_FOLLOW_UP",
        "OTHER_FOLLOW_UP",
    ]

    outcome = await coordinator.handle_task(
        db_session,
        outcome.task,
        AssistantInput(kind="submit_field", choice="ONLINE_MEETING"),
    )
    assert outcome.task.activity_kind == "ONLINE_MEETING"


async def test_terminal_task_rejects_further_transitions(db_session):
    task = _make_task(db_session, status=AssistantTaskStatus.COMPLETED)
    coordinator = AssistantCoordinator()

    with pytest.raises(InvalidTaskTransitionError, match="terminal"):
        await coordinator.handle_task(db_session, task, AssistantInput(kind="cancel"))


async def test_unknown_commit_task_rejects_further_transitions(db_session):
    task = _make_task(db_session, last_error_code="UNKNOWN_COMMIT_RESULT")
    coordinator = AssistantCoordinator()

    with pytest.raises(InvalidTaskTransitionError):
        await coordinator.handle_task(db_session, task, AssistantInput(kind="cancel"))


async def test_text_without_waiting_card_is_rejected_by_button_coordinator(db_session):
    task = _make_task(db_session)
    apply_task_update(
        db_session,
        task,
        TaskUpdate(
            draft=TaskDraft(customer=DraftField(status="ACCEPTED", value="睿狐科技")),
            action_actor="SYSTEM",
            action_name="bind_customer",
        ),
    )
    coordinator = AssistantCoordinator()

    with pytest.raises(InvalidTaskTransitionError):
        await coordinator.handle_task(db_session, task, AssistantInput(kind="text", text="继续"))

    draft = TaskDraft.model_validate(task.draft_json)
    assert draft.customer.value == "睿狐科技"
    assert draft.customer.status == "ACCEPTED"
