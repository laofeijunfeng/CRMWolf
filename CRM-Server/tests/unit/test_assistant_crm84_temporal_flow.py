"""CRM-84: an answered time is persisted with its action and question; an answer never becomes an unbound scalar."""

from datetime import datetime

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask
from app.services.assistant.action_evidence import SourceSegment, append_source
from app.services.assistant.activity_draft import prepare_activity_confirmation
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ActivityReading, TimeSlotReading
from app.services.assistant.task_state import TaskUpdate, apply_task_update, load_draft, load_waiting
from app.services.assistant.temporal_evidence import resolved_sales_follow_up
from app.services.assistant.time_reading import attach_reading_evidence, read_time_answer
# ruff: noqa: RUF001


@compiles(BigInteger, "sqlite")
def _bigint_sqlite(element, compiler, **kwargs):
    return "INTEGER"


@pytest.fixture
def factory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'crm84.sqlite'}")
    Base.metadata.create_all(engine, tables=[AssistantTask.__table__, AssistantAction.__table__])
    monkeypatch.setattr("app.utils.time.business_now", lambda: datetime(2026, 11, 5, 10))
    yield sessionmaker(bind=engine)
    engine.dispose()


def _draft(text):
    draft = TaskDraft(
        content=DraftField(status="CANDIDATE", value=text),
        content_json={"content": text},
        source_segments=[text],
        source_records=[SourceSegment(segment_id="original", text=text, recorded_at=datetime(2026, 11, 5, 9))],
        quality_score=DraftField(status="CANDIDATE", value="85"),
    )
    attach_reading_evidence(
        draft,
        ActivityReading(kind="FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="明年", action_text="联系客户", vague=True)),
        source_text=text,
    )
    return draft


async def _start(factory, text):
    with factory() as db:
        draft = _draft(text)
        task = AssistantTask(
            team_id=1,
            user_id=2,
            status="ACTIVE",
            goal="记录沟通",
            activity_kind="FOLLOW_UP",
            draft_json=draft.model_dump(mode="json"),
            authority_json={},
            committed_json=[],
        )
        db.add(task)
        db.commit()
        output = await prepare_activity_confirmation(db, task)
        db.commit()
        return task.id, output.waiting


async def test_date_answer_survives_reload_and_retires_old_question(factory):
    task_id, waiting = await _start(factory, "我大概明年联系客户")
    assert waiting.temporal_target.business_action_id
    old_action = waiting.action_id
    with factory() as db:
        task = db.get(AssistantTask, task_id)
        draft = load_draft(task)
        append_source(db, task, draft, "2026-12-05")
        # A date typed as ISO is taken as typed: no model call is needed to read it.
        gap, _ = await read_time_answer(
            db,
            None,
            draft,
            team_id=task.team_id,
            target_id=waiting.temporal_target.mention_id,
            question=waiting.prompt,
            text="2026-12-05",
        )
        assert gap is None
        task = apply_task_update(
            db,
            task,
            TaskUpdate(draft=draft, clear_waiting=True, action_actor="USER", action_name="answer_time"),
        ).task
        await prepare_activity_confirmation(db, task)
        db.commit()
    with factory() as db:
        task = db.get(AssistantTask, task_id)
        draft = load_draft(task)
        assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")
        assert load_waiting(task).field == "customer"
        assert load_waiting(task).action_id != old_action
        assert draft.source_records[-1].text == "2026-12-05"
        assert draft.customer.status == "MISSING"
        assert task.committed_json == []


async def test_legacy_wait_without_target_reissues_with_target_on_gate(factory):
    task_id, _ = await _start(factory, "我大概明年联系客户")
    with factory() as db:
        task = db.get(AssistantTask, task_id)
        legacy = dict(task.waiting_json)
        legacy["payload"] = {key: value for key, value in legacy["payload"].items() if key != "temporal_target"}
        task.waiting_json = legacy
        db.commit()
    with factory() as db:
        task = db.get(AssistantTask, task_id)
        await prepare_activity_confirmation(db, task)
        db.commit()
    with factory() as db:
        task = db.get(AssistantTask, task_id)
        assert load_waiting(task).temporal_target.reason == "DATE"
        assert resolved_sales_follow_up(load_draft(task)) == (None, "UNKNOWN")
        assert [record.text for record in load_draft(task).source_records] == ["我大概明年联系客户"]
