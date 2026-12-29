"""Quality intake scores the draft and requests missing facts without writing."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus, AssistantWaitingType
from app.services.assistant.contracts import TaskDraft
from app.services.assistant.intake_flow import intake_step
from app.services.assistant.llm_contracts import ActivityReading, KindDecision, StructureDraftResult
from app.services.assistant.quality_gate import QualityGateOutcome
from tests.unit.assistant_fakes import as_reading

# ruff: noqa: RUF001


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


class PassGate:
    async def evaluate(self, db, *, team_id, user_text, content, next_action, kind="FOLLOW_UP", content_json=None):
        return QualityGateOutcome(passed=True, score=82, reason="ok", gap_field=None, question=None)


class FailGate:
    async def evaluate(self, db, *, team_id, user_text, content, next_action, kind="FOLLOW_UP", content_json=None):
        return QualityGateOutcome(
            passed=False, score=40, reason="缺关键信息", gap_field="content", question="客户具体反馈了什么？"
        )


class GoodStructurer:
    async def read(self, db, *, team_id, user_text, question=None):
        reading = getattr(self, "reading", None)
        return reading or as_reading(await self.classify(db, team_id=team_id, user_text=user_text))

    async def classify(self, db, *, team_id, user_text):
        return KindDecision(kind="FOLLOW_UP")

    async def structure(self, db, *, team_id, kind, user_text):
        return StructureDraftResult(
            kind_confirmed="FOLLOW_UP",
            content="客户反馈 POC 可行。",
            customer_name="睿狐科技",
            next_action="下周三确认批复",
        )


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine, tables=[AssistantTask.__table__, AssistantAction.__table__])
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
        "goal": "记录跟进",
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

async def test_failed_gate_asks_single_gap_not_confirmation(db_session):
    task = _make_task(db_session)

    updated, message, waiting, failed = await intake_step(
        db_session, task, "聊了一下", GoodStructurer(), FailGate()
    )

    assert failed is False
    assert waiting is not None and waiting.type == AssistantWaitingType.FIELD
    assert (waiting.field, waiting.gate_stage) == ("content", "quality")
    assert updated.waiting_type == AssistantWaitingType.FIELD
    assert TaskDraft.model_validate(updated.draft_json).quality_score.status == "MISSING"
    assert updated.authority_json.get("frozen_activity_command") is None
    assert updated.committed_json == []
    assert message == "客户具体反馈了什么？"


class NoActionStructurer(GoodStructurer):
    async def read(self, db, *, team_id, user_text, question=None):
        return getattr(self, "reading", None) or ActivityReading(kind="FOLLOW_UP")

    async def structure(self, db, *, team_id, kind, user_text):
        result = await super().structure(db, team_id=team_id, kind=kind, user_text=user_text)
        return result.model_copy(update={"next_action": ""})


async def test_low_score_asks_quality_before_missing_next_action(db_session):
    task = _make_task(db_session)

    _updated, _message, waiting, _failed = await intake_step(
        db_session, task, "聊了一下", NoActionStructurer(), FailGate()
    )

    assert waiting is not None
    assert (waiting.field, waiting.gate_stage) == ("content", "quality")


async def test_missing_next_action_does_not_block_after_quality_passes(db_session):
    task = _make_task(db_session)

    updated, _message, waiting, failed = await intake_step(
        db_session, task, "客户确认产品方案可行，预算进入审批阶段", NoActionStructurer(), PassGate()
    )

    assert failed is False
    assert waiting is None
    assert updated.waiting_type is None
    assert TaskDraft.model_validate(updated.draft_json).quality_score.value == "82"
    assert updated.authority_json.get("frozen_activity_command") is None


async def test_meeting_without_next_action_passes_when_quality_passes(db_session):
    class NoActionMeetingStructurer(NoActionStructurer):
        async def read(self, db, *, team_id, user_text, question=None):
            return ActivityReading(kind="ONLINE_MEETING")

        async def structure(self, db, *, team_id, kind, user_text):
            return StructureDraftResult(
                kind_confirmed="ONLINE_MEETING",
                content="双方围绕私有化部署方案与安全合规要求完成首轮评审。",
                customer_name="睿狐科技",
                next_action="",
            )

    task = _make_task(db_session)
    updated, _message, waiting, failed = await intake_step(
        db_session, task, "和睿狐科技开了线上方案评审会", NoActionMeetingStructurer(), PassGate()
    )

    assert failed is False
    assert waiting is None
    assert updated.activity_kind == "ONLINE_MEETING"
    assert TaskDraft.model_validate(updated.draft_json).quality_score.value == "82"


async def test_passed_gate_scores_draft_without_freezing_confirmation(db_session):
    task = _make_task(db_session)

    updated, _message, waiting, failed = await intake_step(
        db_session, task, "聊得很好", GoodStructurer(), PassGate()
    )

    draft = TaskDraft.model_validate(updated.draft_json)
    assert failed is False
    assert waiting is None
    assert updated.waiting_type is None
    assert updated.authority_json.get("frozen_activity_command") is None
    assert draft.content.value == "客户反馈 POC 可行。"
    assert draft.quality_score.value == "82"
    assert updated.committed_json == []




class CountingStructurer(GoodStructurer):
    def __init__(self):
        self.calls = 0

    async def read(self, db, *, team_id, user_text, question=None):
        return getattr(self, "reading", None) or ActivityReading(kind="FOLLOW_UP")

    async def structure(self, db, *, team_id, kind, user_text):
        self.calls += 1
        return await super().structure(db, team_id=team_id, kind=kind, user_text=user_text)


class CountingGate(PassGate):
    def __init__(self):
        self.calls = 0

    async def evaluate(self, db, *, team_id, user_text, content, next_action, kind="FOLLOW_UP", content_json=None):
        self.calls += 1
        if self.calls == 1:
            raise TimeoutError("score idle")
        return await super().evaluate(
            db, team_id=team_id, user_text=user_text, content=content, next_action=next_action,
            kind=kind, content_json=content_json,
        )


async def test_expired_attempt_budget_still_scores_a_saved_draft(db_session):
    """Score a saved draft after the 180s attempt clock has already expired."""
    from datetime import timedelta

    from app.services.assistant.failure_contract import bind_attempt_deadline, reset_attempt_deadline
    from app.utils.time import business_now

    class ExpireDuringStructure(GoodStructurer):
        def __init__(self):
            self.token = None

        async def read(self, db, *, team_id, user_text, question=None):
            return getattr(self, "reading", None) or ActivityReading(kind="FOLLOW_UP")

        async def structure(self, db, *, team_id, kind, user_text):
            self.token = bind_attempt_deadline(business_now() - timedelta(seconds=1))
            return await super().structure(db, team_id=team_id, kind=kind, user_text=user_text)

    structurer = ExpireDuringStructure()

    class Once(PassGate):
        def __init__(self):
            self.calls = 0

        async def evaluate(self, db, *, team_id, user_text, content, next_action, kind="FOLLOW_UP", content_json=None):
            self.calls += 1
            return await super().evaluate(
                db, team_id=team_id, user_text=user_text, content=content, next_action=next_action,
                kind=kind, content_json=content_json,
            )

    gate = Once()
    task = _make_task(db_session)
    try:
        updated, _message, waiting, failed = await intake_step(db_session, task, "聊得很好", structurer, gate)
    finally:
        if structurer.token is not None:
            reset_attempt_deadline(structurer.token)

    assert failed is False
    assert waiting is None
    assert gate.calls == 1
    assert TaskDraft.model_validate(updated.draft_json).quality_score.value == "82"


async def test_same_input_rescores_without_organizing_again(db_session):
    from app.services.assistant.failure_contract import AssistantStageFailure

    structurer = CountingStructurer()
    gate = CountingGate()
    task = _make_task(db_session)
    with pytest.raises(AssistantStageFailure) as caught:
        await intake_step(db_session, task, "聊得很好", structurer, gate)
    assert caught.value.stage == "quality_gate"
    assert structurer.calls == 1
    assert TaskDraft.model_validate(task.draft_json).content.status == "CANDIDATE"

    updated, _message, waiting, failed = await intake_step(db_session, task, "聊得很好", structurer, gate)

    assert failed is False
    assert waiting is None
    assert structurer.calls == 1
    assert gate.calls == 2
    assert TaskDraft.model_validate(updated.draft_json).quality_score.value == "82"
