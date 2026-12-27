"""G6 kind-hint behavior: change-kind directs the next classify round."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus
from app.services.assistant.contracts import TaskDraft
from app.services.assistant.intake_flow import intake_step
from app.services.assistant.llm_contracts import ActivityReading, StructureDraftResult

# ruff: noqa: RUF001


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


class RecordingStructurer:
    """The reading would mislead on the kind; structure records the kind it got."""

    def __init__(self) -> None:
        self.read_calls = 0
        self.read_texts: list[str] = []
        self.structured_kinds: list[str] = []

    async def read(self, db, *, team_id, user_text, question=None):
        self.read_calls += 1
        self.read_texts.append(user_text)
        return ActivityReading(kind="FOLLOW_UP", reason="the reading would mislead")

    async def structure(self, db, *, team_id, kind, user_text):
        self.structured_kinds.append(kind)
        return StructureDraftResult(
            kind_confirmed=kind,
            content="客户确认 POC 可行。",
            customer_name="广州睿狐科技有限公司",
            next_action="下周三确认批复",
        )


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[AssistantTask.__table__, AssistantAction.__table__])
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _task(session, **overrides):
    values = {
        "team_id": 1,
        "user_id": 2,
        "status": AssistantTaskStatus.ACTIVE,
        "goal": "记录会议",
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


async def test_a_stored_kind_wins_over_the_reading(db_session):
    """A kind set by change-kind wins over what the reading says on the next text turn."""

    task = _task(db_session, activity_kind="OFFLINE_MEETING")
    structurer = RecordingStructurer()

    updated, _message, waiting, _failed = await intake_step(
        db_session, task, "今天下午和客户开了个会", structurer
    )

    # The text is still read once, for its times; the stored kind is the one structured.
    assert structurer.read_calls == 1
    assert structurer.structured_kinds == ["OFFLINE_MEETING"]
    assert updated.activity_kind == "OFFLINE_MEETING"
    assert waiting is None


async def test_without_a_stored_kind_the_reading_decides(db_session):
    """Without a stored kind the reading's kind is the one structured."""

    task = _task(db_session)
    structurer = RecordingStructurer()

    updated, _, _, _ = await intake_step(db_session, task, "今天聊了两句", structurer)

    assert structurer.read_calls == 1
    assert updated.activity_kind == "FOLLOW_UP"


async def test_pending_kind_wait_does_not_suppress_the_reading(db_session):
    """A stored kind is the only thing that outranks the reading; a stale wait is not."""

    task = _task(
        db_session,
        activity_kind=None,
        waiting_type="ACTIVITY_KIND",
        waiting_field="activity_kind",
        waiting_json={"payload": {"question_id": "q1", "prompt": "哪种活动？"}},
    )
    structurer = RecordingStructurer()

    _updated, _message, _waiting, _failed = await intake_step(
        db_session, task, "今天聊了两句", structurer
    )

    # With no stored kind, the text is read even if a stray kind wait remains;
    # the structuring proceeds on the read kind.
    assert structurer.read_calls == 1
    assert structurer.structured_kinds == ["FOLLOW_UP"]
