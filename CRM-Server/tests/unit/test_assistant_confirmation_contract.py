"""Assistant 2.0 confirmation writes exactly the frozen, authorized activity."""
# ruff: noqa: RUF001

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_follow_up_projection_job import AssistantFollowUpProjectionJob
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_deletion import CustomerActivityDeletionTombstone
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.sales_commitment import FollowUpTask, FollowUpTaskEvent
from app.models.team import Team, UserTeam
from app.models.user import User
from app.services.assistant.activity_channel import kind_choice_candidates
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.coordinator import AssistantCoordinator, AssistantInput
from app.services.assistant.real_writer import RealActivityWriter
from app.services.assistant.task_state import load_draft


@compiles(BigInteger, "sqlite")
def _bigint_as_int(element, compiler, **kwargs):
    return "INTEGER"


class NoChooser:
    async def choose(self, task):
        raise AssertionError("an already scored draft must not call chooser")


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'assistant-confirmation.db'}")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_indexes(conn, cursor, statement, parameters, context, executemany):
        return ("SELECT 1", ()) if statement.startswith("CREATE INDEX") else (statement, parameters)

    Base.metadata.create_all(
        engine,
        tables=[
            Customer.__table__,
            CustomerProduct.__table__,
            CustomerMember.__table__,
            CustomerActivity.__table__,
            CustomerLegacySourceProgress.__table__,
            CustomerActivityDeletionTombstone.__table__,
            AssistantTask.__table__,
            AssistantConversation.__table__,
            AssistantConversationEntry.__table__,
            AssistantAction.__table__,
            AssistantRequest.__table__,
            AssistantTurn.__table__,
            AssistantTurnEvent.__table__,
            User.__table__,
            Team.__table__,
            UserTeam.__table__,
            FollowUpTask.__table__,
            AssistantFollowUpProjectionJob.__table__,
            FollowUpTaskEvent.__table__,
        ],
    )
    monkeypatch.setattr("app.services.deal_journey_service.deal_journey_service.infer_for_customer", lambda *args: None)
    monkeypatch.setattr("app.services.deal_journey_service.deal_journey_service.record_event", lambda *args, **kw: None)
    monkeypatch.setattr(
        "app.crud.operation_log.operation_log_crud.create", lambda db, obj_in, team_id=None, commit=True: None
    )
    monkeypatch.setattr(
        "app.services.customer_vector_document_service.customer_vector_document_service.upsert_customer_activity",
        lambda db, activity, commit=True: None,
    )
    permissions = [SimpleNamespace(code="customer:follow_up:own")]
    monkeypatch.setattr(
        "app.services.assistant.customer_resolution.permission_crud.get_user_permissions", lambda *args: permissions
    )
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        yield session, factory, permissions
    finally:
        session.close()
        engine.dispose()


def prepared(db):
    session, _, _ = db
    customer = Customer(
        team_id=1, account_name="睿狐科技", public_id="cus_confirmed", city="上海", creator_id="2", owner_id="2"
    )
    session.add(customer)
    source = "王总明确说POC通过，周五发验收报告"
    canonical = {
        "content": "POC已通过；王总周五发送验收报告",
        "customer_feedback": "王总确认POC通过",
        "current_progress": "POC完成",
        "risks": [],
        "next_action": "王总周五发送验收报告",
        "next_follow_time_text": "周五",
    }
    draft = TaskDraft(
        channel_kind="PHONE_FOLLOW_UP",
        channel_status="selected",
        channel_source="user",
        customer=DraftField(status="CANDIDATE", value="睿狐科技"),
        content=DraftField(status="CANDIDATE", value=canonical["content"]),
        next_action=DraftField(status="CANDIDATE", value=canonical["next_action"]),
        next_follow_time=DraftField(status="CANDIDATE", value="周五"),
        content_json=canonical,
        source_segments=[source],
        score_reason="事实与行动明确",
        score_detail={"rubric": "follow_up", "score": 85},
        quality_score=DraftField(status="CANDIDATE", value="85"),
    )
    task = AssistantTask(
        team_id=1,
        user_id=2,
        status=AssistantTaskStatus.ACTIVE,
        goal="记录跟进",
        activity_kind="FOLLOW_UP",
        draft_json=draft.model_dump(mode="json"),
        authority_json={},
        committed_json=[],
    )
    session.add(task)
    session.commit()
    return task, customer, draft


async def freeze(db):
    session, _, _ = db
    task, customer, draft = prepared(db)
    outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    return outcome, customer, draft


@pytest.mark.asyncio
async def test_confirmation_freezes_exact_canonical_payload_then_writes_one_committed_activity(db):
    session, factory, _ = db
    outcome, customer, draft = await freeze(db)
    waiting = outcome.reply.waiting
    assert waiting is not None and waiting.type == "CONFIRMATION"
    frozen = outcome.task.authority_json["frozen_activity_command"]
    assert frozen["customer_public_id"] == customer.public_id
    assert frozen["content_json"] == {**draft.content_json, "markdown_format_version": 4}
    assert frozen["source_content"] == draft.source_segments[0]
    assert frozen["score"] == 85
    assert frozen["submission_id"] and len(frozen["fingerprint"]) == 64
    assert waiting.fingerprint == frozen["fingerprint"]
    assert waiting.confirmation_payload.preview.content_json == {
        **draft.content_json,
        "markdown_format_version": 4,
    }
    session.commit()

    confirmed = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    assert confirmed.start_followup is True
    assert confirmed.task.waiting_type is None
    session.commit()
    with factory() as independent:
        activities = independent.query(CustomerActivity).all()
        assert len(activities) == 1
        activity = activities[0]
        assert activity.customer_id == customer.id
        assert activity.submission_source == "ASSISTANT_2"
        assert activity.submission_id == frozen["submission_id"]
        assert activity.submission_fingerprint == frozen["fingerprint"]
        assert json.loads(activity.content_json) == {**draft.content_json, "markdown_format_version": 4}
        assert activity.source_content == draft.source_segments[0]
        assert (activity.effectiveness_score, activity.effectiveness_reason) == (85, draft.score_reason)
        assert confirmed.task.committed_json == [
            {
                "kind": "customer_activity",
                "public_id": str(activity.id),
                "customer_id": customer.id,
                "customer_public_id": customer.public_id,
            }
        ]
        assert confirmed.task.draft_json["customer"] == {
            "status": "ACCEPTED",
            "value": customer.account_name,
        }


@pytest.mark.asyncio
async def test_confirmation_records_choice_and_receipt_once_for_the_same_request(db):
    session, _, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()
    coordinator = AssistantCoordinator(NoChooser(), writer=RealActivityWriter())
    first = await coordinator.handle_task(session, outcome.task, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    events = (
        session.query(AssistantAction)
        .filter(AssistantAction.event_type.is_not(None))
        .order_by(AssistantAction.id)
        .all()
    )
    visible = [(event.event_type, event.result_json.get("label")) for event in events]
    assert ("user_choice", "确认") in visible
    assert ("receipt", "活动已写入，跟进任务待生成") in visible
    assert first.reply.message == "活动已写入，跟进任务待生成"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "task_public_id", "expected_message"),
    [
        ("QUEUED", None, "活动已写入，跟进任务待生成"),
        ("COMPLETED", "fut_created", "活动已写入，跟进任务已生成"),
        ("COMPLETED", None, "活动已写入，无需生成跟进任务"),
        ("SKIPPED", None, "活动已写入，无需生成跟进任务"),
        ("FAILED", None, "活动已写入，跟进任务投影失败"),
        ("EXHAUSTED", None, "活动已写入，跟进任务投影失败"),
    ],
)
async def test_confirmation_receipt_preserves_activity_and_distinguishes_projection_outcome(
    db, status, task_public_id, expected_message
):
    from app.services.assistant.confirmation import FollowUpProjectionReceipt, WriteActivityResult, execute_confirmation

    session, _, _ = db
    outcome, customer, _ = await freeze(db)
    session.commit()

    class Writer:
        async def write_activity(self, db, *, task, command):
            return WriteActivityResult(
                success=True,
                activity_public_id="act_confirmed",
                error_code=None,
                customer_id=customer.id,
                follow_up_projection=FollowUpProjectionReceipt(
                    status=status,
                    job_public_id="afpj_confirmed",
                    projection_run_id=17 if status != "QUEUED" else None,
                    task_public_id=task_public_id,
                    skip_reason="NO_VALID_ACTION" if status == "SKIPPED" else None,
                    error_message="projection unavailable" if status in {"FAILED", "EXHAUSTED"} else None,
                ),
            )

    confirmed, message = await execute_confirmation(session, outcome.task, writer=Writer())
    assert message == expected_message
    assert confirmed.committed_json == [
        {
            "kind": "customer_activity",
            "public_id": "act_confirmed",
            "customer_id": customer.id,
            "customer_public_id": customer.public_id,
        }
    ]
    actions = session.query(AssistantAction).filter(AssistantAction.event_type.in_(["user_choice", "receipt"])).all()
    assert len(actions) == 2
    for action in actions:
        assert action.result_json["activity_public_id"] == "act_confirmed"
        assert action.result_json["follow_up_projection_status"] == status
        assert action.result_json["follow_up_projection_job_public_id"] == "afpj_confirmed"
        assert action.result_json["follow_up_projection_run_id"] == (17 if status != "QUEUED" else None)
        assert action.result_json["follow_up_projection_task_public_id"] == task_public_id
        if action.event_type == "receipt":
            assert action.result_json["label"] == expected_message


@pytest.mark.asyncio
async def test_confirmation_without_projection_result_does_not_claim_a_generated_task(db):
    from app.services.assistant.confirmation import WriteActivityResult, execute_confirmation

    session, _, _ = db
    outcome, _, _ = await freeze(db)

    class OldWriter:
        async def write_activity(self, db, *, task, command):
            return WriteActivityResult(True, "act_legacy", None)

    _, message = await execute_confirmation(session, outcome.task, writer=OldWriter())
    assert message == "活动已写入"
    receipt = session.query(AssistantAction).filter_by(event_type="receipt").one()
    assert receipt.result_json["activity_public_id"] == "act_legacy"
    assert receipt.result_json["label"] == message
    assert receipt.result_json["follow_up_projection_status"] is None


@pytest.mark.asyncio
async def test_real_writer_receipt_reports_persisted_projection_outcome_on_replay(db):
    from app.models.assistant_follow_up_projection_job import AssistantFollowUpProjectionJobStatus
    from app.services.assistant.confirmation import execute_confirmation

    session, _, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()
    command = outcome.task.authority_json["frozen_activity_command"]
    first = await RealActivityWriter().write_activity(session, task=outcome.task, command=command)
    session.commit()
    session.add(
        FollowUpTask(
            id=42,
            public_id="fut_receipt",
            team_id=1,
            customer_id=1,
            owner_id="2",
            creator_id="2",
            title="生成的跟进任务",
            due_at=datetime(2026, 8, 12, 10, 0, 0),
            source_type="CUSTOMER_ACTIVITY",
            source_key=f"activity:{first.activity_public_id}",
            confidence=1.0,
            task_hash="receipt-task-hash",
        )
    )
    session.commit()
    job = session.query(AssistantFollowUpProjectionJob).one()
    job.status = AssistantFollowUpProjectionJobStatus.COMPLETED
    job.result_json = {"projection_run_id": 19, "created_task_ids": [42]}
    session.commit()

    _, message = await execute_confirmation(session, outcome.task, writer=RealActivityWriter())
    assert first.follow_up_projection.status == "QUEUED"
    assert message == "活动已写入，跟进任务已生成"
    receipt = session.query(AssistantAction).filter_by(event_type="receipt").one()
    assert receipt.result_json["follow_up_projection_status"] == "COMPLETED"
    assert receipt.result_json["follow_up_projection_run_id"] == 19
    assert receipt.result_json["follow_up_projection_task_public_id"] == "fut_receipt"


@pytest.mark.asyncio
async def test_durable_confirmation_kicks_projection_only_after_activity_receipt_commit(db, monkeypatch):
    from app.services.assistant import turns
    from app.services.assistant.task_state import load_waiting
    from app.services.assistant_follow_up_projection_job_service import assistant_follow_up_projection_job_service

    session, factory, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()
    monkeypatch.setattr(
        "app.api.assistant._coordinator", AssistantCoordinator(NoChooser(), writer=RealActivityWriter())
    )
    monkeypatch.setattr(turns.DurableProgressReporter, "_record", lambda self, payload: None)
    monkeypatch.setattr(turns, "schedule_turn", lambda *args, **kwargs: None)
    observed = []

    def kick(request):
        with factory() as independent:
            assert independent.query(CustomerActivity).count() == 1
            assert independent.query(AssistantAction).filter_by(event_type="receipt").count() == 1
            job = independent.query(AssistantFollowUpProjectionJob).one()
            assert job.public_id == request.job_public_id
            assert job.team_id == request.team_id == 1
            observed.append(request.job_public_id)

    monkeypatch.setattr(assistant_follow_up_projection_job_service, "kick", kick)
    waiting = load_waiting(outcome.task)
    turn, accepted = turns.accept_submit(
        session, task=outcome.task, key="confirm-kick",
        input_data={"kind": "confirm", "text": None, "choice": "confirm"},
        action_id=waiting.action_id, expected_version=waiting.expected_version,
    )
    assert accepted
    await turns.execute_turn(turn.id, factory=factory)
    assert len(observed) == 1
    await turns.execute_turn(turn.id, factory=factory)
    assert len(observed) == 1


@pytest.mark.asyncio
async def test_failed_confirmation_never_kicks_uncommitted_projection(db, monkeypatch):
    from app.services.assistant import turns
    from app.services.assistant.task_state import load_waiting
    from app.services.assistant_follow_up_projection_job_service import assistant_follow_up_projection_job_service

    session, factory, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()
    monkeypatch.setattr(
        "app.api.assistant._coordinator", AssistantCoordinator(NoChooser(), writer=RealActivityWriter())
    )
    monkeypatch.setattr(turns.DurableProgressReporter, "_record", lambda self, payload: None)
    monkeypatch.setattr(
        assistant_follow_up_projection_job_service,
        "kick",
        lambda request: pytest.fail("kicked rollback"),
    )
    monkeypatch.setattr(
        "app.services.assistant.confirmation.apply_task_update",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("receipt failure")),
    )
    waiting = load_waiting(outcome.task)
    turn, accepted = turns.accept_submit(
        session, task=outcome.task, key="confirm-rollback",
        input_data={"kind": "confirm", "text": None, "choice": "confirm"},
        action_id=waiting.action_id, expected_version=waiting.expected_version,
    )
    assert accepted
    await turns.execute_turn(turn.id, factory=factory)
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0
        assert independent.query(AssistantFollowUpProjectionJob).count() == 0


@pytest.mark.asyncio
async def test_revoked_permission_retires_confirmation_without_business_write(db):
    session, factory, permissions = db
    outcome, _, _ = await freeze(db)
    session.commit()
    permissions.clear()
    confirmed = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    assert confirmed.start_followup is False
    assert confirmed.task.last_error_code == "PERMISSION_DENIED"
    assert confirmed.task.waiting_type is None
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_rollback_after_activity_write_cannot_leave_half_receipt(db, monkeypatch):
    session, factory, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()

    def fail_receipt(*args, **kwargs):
        raise RuntimeError("receipt write failed")

    monkeypatch.setattr("app.services.assistant.confirmation.apply_task_update", fail_receipt)
    with pytest.raises(RuntimeError, match="receipt write failed"):
        await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
            session, outcome.task, AssistantInput(kind="confirm", choice="confirm")
        )
    session.rollback()
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0
        task = independent.get(AssistantTask, outcome.task.id)
        assert task.waiting_type == "CONFIRMATION"
        assert task.committed_json == []


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_activity_and_receipt(db, monkeypatch):
    """C1: a same-command audit failure must abort the whole activity commit."""

    session, factory, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()

    def failing_audit_create(*args, **kwargs):
        raise ValueError("audit builder exploded")

    # Fail inside the real log() call chain so its exception swallowing is exercised.
    monkeypatch.setattr("app.crud.operation_log.operation_log_crud.create", failing_audit_create)
    with pytest.raises(ValueError, match="audit builder exploded"):
        await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
            session, outcome.task, AssistantInput(kind="confirm", choice="confirm")
        )
    session.rollback()
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0
        task = independent.get(AssistantTask, outcome.task.id)
        assert task.waiting_type == "CONFIRMATION"
        assert task.committed_json == []
        assert task.authority_json["frozen_activity_command"]["execution_status"] == "PENDING"


@pytest.mark.asyncio
async def test_evidence_failure_rolls_back_activity_and_receipt(db, monkeypatch):
    """C1: a same-command evidence failure must abort the whole activity commit."""
    session, factory, _ = db
    outcome, _, _ = await freeze(db)
    session.commit()

    def failing_upsert(*args, **kwargs):
        raise ValueError("evidence builder exploded")

    # Fail inside the real evidence helper so its exception swallowing is exercised.
    monkeypatch.setattr(
        "app.services.customer_vector_document_service.customer_vector_document_service.upsert_customer_activity",
        failing_upsert,
    )
    with pytest.raises(ValueError, match="evidence builder exploded"):
        await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
            session, outcome.task, AssistantInput(kind="confirm", choice="confirm")
        )
    session.rollback()
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0
        task = independent.get(AssistantTask, outcome.task.id)
        assert task.waiting_type == "CONFIRMATION"
        assert task.committed_json == []
        assert task.authority_json["frozen_activity_command"]["execution_status"] == "PENDING"


@pytest.mark.asyncio
async def test_legacy_source_still_tolerates_audit_failure(db, monkeypatch):
    """Old sources keep best-effort audit; only ASSISTANT_2 is strict."""

    session, factory, _ = db
    customer = Customer(
        team_id=1, account_name="旧来源客户", public_id="cus_legacy", city="上海", creator_id="2", owner_id="2"
    )
    session.add(customer)
    session.commit()

    def failing_audit_create(*args, **kwargs):
        raise ValueError("audit builder exploded")

    monkeypatch.setattr("app.crud.operation_log.operation_log_crud.create", failing_audit_create)
    from app.crud.customer_activity import customer_activity_crud
    from app.schemas.customer_activity import CustomerActivityCreate

    created = customer_activity_crud.create(
        db=session,
        obj_in=CustomerActivityCreate(
            activity_kind="FOLLOW_UP",
            title="旧活动",
            summary="旧活动",
            source_content="旧来源活动内容",
        ),
        customer_id=customer.id,
        creator_id="2",
        team_id=1,
    )
    assert created.id is not None
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 1


class RecordingStructurer:
    """Whole-source model: one pass re-organizes the original record plus the supplement."""

    def __init__(self):
        self.calls = []

    async def structure(self, db, *, team_id, kind, user_text):
        from app.services.assistant.llm_contracts import StructureDraftResult

        self.calls.append(user_text)
        return StructureDraftResult(
            kind_confirmed="FOLLOW_UP",
            content="POC已通过；交付延迟风险",
            content_json={
                "content": "POC已通过；交付延迟风险",
                "risks": ["交付延迟"],
            },
            structuring_model="qwen3-structurer",
        )


class RecordingGate:
    def __init__(self):
        self.calls = []

    async def evaluate(self, db, **kwargs):
        from app.services.assistant.quality_gate import QualityGateOutcome

        self.calls.append(kwargs)
        return QualityGateOutcome(
            True,
            78,
            "补充事实明确",
            None,
            None,
            {"facts": 78, "model_name": "qwen3-max", "structured_output": "json_object"},
        )


@pytest.mark.asyncio
async def test_field_supplement_reorganizes_full_source_and_freezes_rescored_result(db):
    from app.services.assistant.action_evidence import SourceSegment
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    task, customer, initial = prepared(db)
    stale = initial.model_copy(deep=True)
    stale.quality_score = DraftField(status="MISSING")
    stale.score_reason = None
    stale.source_records = [
        SourceSegment(segment_id="seg_initial", text=initial.source_segments[0], recorded_at=datetime(2026, 10, 8, 9))
    ]
    stale.score_detail = {}
    task = apply_task_update(
        session,
        task,
        TaskUpdate(
            draft=stale,
            waiting=TaskWaiting(type="FIELD", field="content", question_id="q_gap", prompt="补充事实"),
            action_actor="SYSTEM",
            action_name="ask_quality_gap",
        ),
    ).task
    structurer, gate = RecordingStructurer(), RecordingGate()
    outcome = await AssistantCoordinator(NoChooser(), structurer=structurer, quality_gate=gate).handle_task(
        session, task, AssistantInput(kind="submit_field", text="补充：交付组说接口集成有延期风险")
    )

    waiting = outcome.reply.waiting
    assert waiting is not None and waiting.type == "CONFIRMATION"
    frozen = outcome.task.authority_json["frozen_activity_command"]
    assert frozen["customer_public_id"] == customer.public_id
    assert frozen["source_segments"] == [initial.source_segments[0], "补充：交付组说接口集成有延期风险"]
    assert frozen["score"] == 78
    assert frozen["content_json"]["content"] == "POC已通过；交付延迟风险"
    assert frozen["content_json"]["risks"] == ["交付延迟"]
    assert gate.calls[0]["user_text"] == "\n".join(frozen["source_segments"])
    assert frozen["content_json"] == {**gate.calls[0]["content_json"], "markdown_format_version": 4}

    # TRD 4.4: the frozen command must carry scoring model metadata.
    assert frozen["model_metadata"] == {
        "model_name": "qwen3-max",
        "structured_output": "json_object",
        "structuring_model_name": "qwen3-structurer",
    }
    assert structurer.calls == ["\n".join(frozen["source_segments"])]


SCREENSHOT = (
    "客户：我们是私有化部署，页面发起的请求是走浏览器还是服务端？能接 Jenkins 吗？\n"
    "技术支持：普通请求经浏览器发出；大批量用例用 Runner 执行；Runner 与 Jenkins 均可集成。"
)
SCREENSHOT_CONTENT = "【客户问题】请求链路与 Jenkins 集成【已给方案】浏览器/Runner/Jenkins【待验证】连通性"


class ScreenshotStructurer:
    """Organizes the screenshot facts only when the screenshot is part of its input."""

    def __init__(self):
        self.calls: list[str] = []

    async def structure(self, db, *, team_id, kind, user_text):
        from app.services.assistant.llm_contracts import StructureDraftResult

        self.calls.append(user_text)
        content = SCREENSHOT_CONTENT if "Jenkins" in user_text else ""
        return StructureDraftResult(
            kind_confirmed="FOLLOW_UP",
            content=content,
            next_action="安排产品演示",
            content_json={"content": content, "next_action": "安排产品演示"},
        )


class ScreenshotGate:
    async def evaluate(self, db, **kwargs):
        from app.services.assistant.quality_gate import QualityGateOutcome

        if "Jenkins" in kwargs["content"]:
            return QualityGateOutcome(True, 86, "内容完整", None, None, {})
        return QualityGateOutcome(False, 30, "缺少技术问题", "content", "请补充沟通内容。", {})


def timed_out_screenshot(db, *, waiting):
    """Screenshot accepted, customer chosen, the first organize pass timed out."""
    from app.services.assistant.action_evidence import append_source
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    session.add(Customer(team_id=1, account_name="睿狐科技", public_id="cus_confirmed", city="上海",
                         creator_id="2", owner_id="2"))
    task = AssistantTask(
        team_id=1, user_id=2, status=AssistantTaskStatus.ACTIVE, goal=SCREENSHOT, activity_kind="FOLLOW_UP",
        draft_json=TaskDraft().model_dump(mode="json"), authority_json={}, committed_json=[],
    )
    session.add(task)
    session.commit()
    draft = TaskDraft.model_validate(task.draft_json)
    append_source(session, task, draft, SCREENSHOT)
    draft.channel_kind, draft.channel_status, draft.channel_source = "WECHAT_FOLLOW_UP", "selected", "user"
    draft.customer = DraftField(status="ACCEPTED", value="睿狐科技")
    draft.next_follow_time = DraftField(status="ACCEPTED", value="2026-10-09 10:30")
    return apply_task_update(
        session, task, TaskUpdate(draft=draft, waiting=waiting, action_actor="SYSTEM", action_name="seed")
    ).task


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["submit_field", "text"])
async def test_supplement_after_timeout_reorganizes_screenshot_and_keeps_user_values(db, kind):
    """CRM-207: a supplement after a timed-out pass must not lose the screenshot or ask for content."""
    from app.services.assistant.contracts import TaskWaiting

    session, _, _ = db
    waiting = TaskWaiting(type="FIELD", field="next_action", question_id="q_next", prompt="下一步？")
    task = timed_out_screenshot(db, waiting=waiting if kind == "submit_field" else None)
    supplement = "下周二找客户沟通产品试用的效果"
    structurer = ScreenshotStructurer()
    outcome = await AssistantCoordinator(NoChooser(), structurer=structurer, quality_gate=ScreenshotGate()).handle_task(
        session, task, AssistantInput(kind=kind, text=supplement)
    )

    assert structurer.calls[-1] == f"{SCREENSHOT}\n{supplement}"
    reply = outcome.reply.waiting
    assert reply is not None and reply.type == "CONFIRMATION"
    frozen = outcome.task.authority_json["frozen_activity_command"]
    assert frozen["content_json"]["content"] == SCREENSHOT_CONTENT
    assert frozen["next_follow_time_text"] == "2026-10-09 10:30"
    if kind == "submit_field":
        assert load_draft(outcome.task).next_action == DraftField(status="ACCEPTED", value=supplement)
        assert frozen["content_json"]["next_action"] == supplement



@pytest.mark.asyncio
async def test_kind_selection_prepares_frozen_confirmation_without_chooser(db):
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.llm_contracts import StructureDraftResult
    from app.services.assistant.quality_gate import QualityGateOutcome
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    task, customer, initial = prepared(db)
    initial.quality_score = DraftField(status="MISSING")
    initial.score_reason = None
    initial.score_detail = {}
    task = apply_task_update(
        session,
        task,
        TaskUpdate(
            draft=initial,
            waiting=TaskWaiting(
                type="ACTIVITY_KIND",
                field="activity_kind",
                question_id="q_kind",
                prompt="这次沟通属于哪种活动？",
                candidates=kind_choice_candidates(),
            ),
            action_actor="SYSTEM",
            action_name="ask_activity_kind",
        ),
    ).task

    structured: list[str] = []

    class Structurer:
        async def classify(self, db, *, team_id, user_text):
            raise AssertionError("a chosen kind must not be re-classified")

        async def structure(self, db, *, team_id, kind, user_text):
            structured.append(kind)
            return StructureDraftResult(
                kind_confirmed=kind,
                content=initial.content.value or "",
                content_json=initial.content_json,
                customer_name=customer.account_name,
            )

    class Gate:
        async def evaluate(self, db, **kwargs):
            return QualityGateOutcome(True, 83, "完整", None, None, {})

    outcome = await AssistantCoordinator(NoChooser(), structurer=Structurer(), quality_gate=Gate()).handle_task(
        session, task, AssistantInput(kind="submit_field", choice="WECHAT_FOLLOW_UP")
    )
    waiting = outcome.reply.waiting
    assert waiting is not None and waiting.type == "CONFIRMATION"
    # The concrete kind is frozen onto the task so no chooser can reappear.
    assert outcome.task.activity_kind == "FOLLOW_UP"
    assert load_draft(outcome.task).channel_kind == "WECHAT_FOLLOW_UP"
    preview = waiting.confirmation_payload.preview
    assert preview.activity_kind == "WECHAT_FOLLOW_UP"
    assert preview.channel_status_label == "已选择"
    assert preview.channel_source_text == "你选择：微信跟进"
    assert outcome.task.authority_json["frozen_activity_command"]["customer_public_id"] == customer.public_id
    assert structured == ["FOLLOW_UP"]
    assert waiting.confirmation_payload.preview.activity_kind == "WECHAT_FOLLOW_UP"


@pytest.mark.asyncio
async def test_explicit_absence_preserves_user_reason_without_inventing_next_action(db):
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    task, _, draft = prepared(db)
    draft.next_action = DraftField(status="MISSING")
    draft.content_json["next_action"] = ""
    draft.quality_score = DraftField(status="MISSING")
    task = apply_task_update(
        session,
        task,
        TaskUpdate(
            draft=draft,
            waiting=TaskWaiting(type="FIELD", field="next_action", question_id="q_none", prompt="下一步？"),
            action_actor="SYSTEM",
            action_name="ask_quality_gap",
        ),
    ).task

    class AbsenceStructurer(RecordingStructurer):
        async def structure(self, db, *, team_id, kind, user_text):
            from app.services.assistant.llm_contracts import StructureDraftResult

            return StructureDraftResult(kind_confirmed=kind, content="", content_json={"content": ""})

    result = await AssistantCoordinator(
        NoChooser(), structurer=AbsenceStructurer(), quality_gate=RecordingGate()
    ).handle_task(
        session,
        task,
        AssistantInput(kind="submit_field", choice="EXPLICITLY_NONE", text="等待客户内部审批，批准前不安排新动作"),
    )
    assert result.reply.waiting and result.reply.waiting.type == "CONFIRMATION"
    frozen = result.task.authority_json["frozen_activity_command"]
    assert frozen["content_json"]["next_action"] == ""
    assert frozen["content_json"]["next_action_absence_reason"] == "等待客户内部审批，批准前不安排新动作"
    assert frozen["next_action"] is None
    assert frozen["source_segments"][-1] == "等待客户内部审批，批准前不安排新动作"


@pytest.mark.asyncio
async def test_customer_permission_denial_is_not_relabelled_as_bad_name(db, monkeypatch):
    from app.services.assistant.customer_resolution import CustomerResolution

    session, factory, _ = db
    task, _, _ = prepared(db)
    monkeypatch.setattr(
        "app.services.assistant.coordinator.resolve_customer_candidates_for_assistant",
        lambda *args, **kwargs: CustomerResolution("PERMISSION_DENIED", None, []),
    )
    outcome = await AssistantCoordinator(NoChooser()).handle_task(session, task, AssistantInput(kind="text"))

    assert outcome.task.last_error_code == "PERMISSION_DENIED"
    assert outcome.task.waiting_type is None
    assert "权限" in outcome.reply.message
    assert "准确名称" not in outcome.reply.message
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_customer_not_found_requests_correction_without_write(db, monkeypatch):
    from app.services.assistant.customer_resolution import CustomerResolution

    session, _, _ = db
    task, _, _ = prepared(db)
    monkeypatch.setattr(
        "app.services.assistant.coordinator.resolve_customer_candidates_for_assistant",
        lambda *args, **kwargs: CustomerResolution("NOT_FOUND", None, []),
    )
    outcome = await AssistantCoordinator(NoChooser()).handle_task(session, task, AssistantInput(kind="text"))

    assert outcome.task.last_error_code == "NOT_FOUND"
    assert outcome.reply.waiting and outcome.reply.waiting.field == "customer"
    assert "未找到" in outcome.reply.message


@pytest.mark.asyncio
async def test_confirmation_freezes_parseable_user_time_and_writes_it(db):
    from datetime import datetime

    session, factory, _ = db
    task, _, draft = prepared(db)
    draft.next_follow_time = DraftField(status="ACCEPTED", value="2026-10-09 10:30")
    draft.content_json["next_follow_time_text"] = "2026-10-09 10:30"
    task.draft_json = draft.model_dump(mode="json")
    session.commit()

    frozen_outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session,
        task,
        AssistantInput(kind="text"),
    )
    frozen = frozen_outcome.task.authority_json["frozen_activity_command"]
    assert frozen["next_follow_time"] == "2026-10-09T10:30:00"
    assert frozen["next_follow_time_text"] == "2026-10-09 10:30"
    assert frozen_outcome.reply.waiting.confirmation_payload.preview.next_follow_time == frozen["next_follow_time"]
    session.commit()

    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session,
        frozen_outcome.task,
        AssistantInput(kind="confirm", choice="confirm"),
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        assert activity.next_follow_time == datetime(2026, 10, 9, 10, 30)
        assert activity.next_follow_time_source == "USER"

@pytest.mark.asyncio
async def test_confirmation_persists_user_edited_communication_time(db):
    from app.services.assistant.activity_edit import apply_activity_edits
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, factory, _ = db
    task, customer, draft = prepared(db)
    edited, changed = apply_activity_edits(draft, {"communication_time": "2026-11-20T14:00"})
    assert changed
    task = apply_task_update(
        session,
        task,
        TaskUpdate(draft=edited, action_actor="USER", action_name="edit_activity_draft"),
    ).task
    frozen_outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    frozen = frozen_outcome.task.authority_json["frozen_activity_command"]
    edited_time = frozen["content_json"]["activity_edit_times"]["communication_time"]
    assert edited_time["resolved_at"] == "2026-11-20T14:00:00"
    assert frozen_outcome.reply.waiting.confirmation_payload.preview.content_json == frozen["content_json"]
    session.commit()

    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, frozen_outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).filter_by(customer_id=customer.id).one()
        assert activity.occurred_at == datetime(2026, 11, 20, 14)


@pytest.mark.asyncio
async def test_confirmation_persists_date_granularity_for_communication_time(db):
    from app.services.assistant.activity_edit import apply_activity_edits
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, factory, _ = db
    task, customer, draft = prepared(db)
    edited, changed = apply_activity_edits(draft, {"communication_time": "2026-11-20"})
    assert changed
    task = apply_task_update(
        session,
        task,
        TaskUpdate(draft=edited, action_actor="USER", action_name="edit_activity_draft"),
    ).task
    frozen_outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    session.commit()
    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, frozen_outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).filter_by(customer_id=customer.id).one()
        assert activity.occurred_at == datetime(2026, 11, 20)


@pytest.mark.asyncio
async def test_confirmation_clear_communication_time_restores_temporal_evidence(db):
    from app.services.assistant.activity_edit import apply_activity_edits
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, factory, _ = db
    task, customer, draft = prepared(db)
    draft.content_json["temporal_evidence"] = {
        "version": "temporal-evidence-v1",
        "mentions": [
            {
                "mention_id": "tm_original",
                "raw_text": "上周",
                "source_segment_id": "seg_original",
                "quote_start": 0,
                "quote_end": 3,
                "kind": "RELATIVE_DAY",
                "role": "OTHER",
                "granularity": "DATE",
                "anchor_at": "2026-11-20T10:00:00",
                "resolution_status": "RESOLVED",
                "resolved_at": "2026-11-13T14:30:00",
                "communication_time": True,
            }
        ],
        "actions": [],
    }
    edited, changed = apply_activity_edits(draft, {"communication_time": "2026-11-20T14:00"})
    assert changed
    cleared, changed = apply_activity_edits(edited, {"communication_time": " "})
    assert changed
    task = apply_task_update(
        session,
        task,
        TaskUpdate(draft=cleared, action_actor="USER", action_name="clear_activity_draft_time"),
    ).task
    frozen_outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    session.commit()
    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, frozen_outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).filter_by(customer_id=customer.id).one()
        assert activity.occurred_at == datetime(2026, 11, 13)


@pytest.mark.asyncio
async def test_confirmation_clear_communication_time_with_malformed_evidence_uses_business_now(db, monkeypatch):
    from app.crud import customer_activity as customer_activity_module
    from app.services.assistant.confirmation import command_fingerprint

    fixed_now = datetime(2026, 11, 23, 18, 30)
    monkeypatch.setattr(customer_activity_module, "business_now", lambda: fixed_now)
    session, factory, _ = db
    frozen_outcome, customer, _ = await freeze(db)
    command = json.loads(json.dumps(frozen_outcome.task.authority_json["frozen_activity_command"]))
    content_json = command["content_json"]
    assert isinstance(content_json, dict)
    content_json["temporal_evidence"] = {
        "version": "temporal-evidence-v1",
        "mentions": [{"legacy": "payload"}],
        "actions": [],
    }
    content_json["activity_edit_times"] = {
        "communication_time": {"source": "USER", "resolved_at": None, "granularity": "UNKNOWN"},
    }
    command["content_json"] = content_json
    command.pop("fingerprint")
    command["fingerprint"] = command_fingerprint(command)
    result = await RealActivityWriter().write_activity(session, task=frozen_outcome.task, command=command)
    assert result.success
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).filter_by(customer_id=customer.id).one()
        assert activity.occurred_at == fixed_now

@pytest.mark.asyncio
async def test_confirmation_clear_communication_time_without_evidence_uses_business_now(db, monkeypatch):
    from app.crud import customer_activity as customer_activity_module
    from app.services.assistant.activity_edit import apply_activity_edits
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    fixed_now = datetime(2026, 11, 23, 18, 30)
    monkeypatch.setattr(customer_activity_module, "business_now", lambda: fixed_now)
    session, factory, _ = db
    task, customer, draft = prepared(db)
    edited, changed = apply_activity_edits(draft, {"communication_time": "2026-11-20T14:00"})
    assert changed
    cleared, changed = apply_activity_edits(edited, {"communication_time": " "})
    assert changed
    task = apply_task_update(
        session,
        task,
        TaskUpdate(draft=cleared, action_actor="USER", action_name="clear_activity_draft_time"),
    ).task
    frozen_outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    session.commit()
    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, frozen_outcome.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).filter_by(customer_id=customer.id).one()
        assert activity.occurred_at == fixed_now


@pytest.mark.asyncio
async def test_unparseable_time_asks_only_for_time_before_freezing(db):
    session, _, _ = db
    task, _, draft = prepared(db)
    draft.next_follow_time = DraftField(status="CANDIDATE", value="月底左右")
    draft.content_json["next_follow_time_text"] = "月底左右"
    task.draft_json = draft.model_dump(mode="json")
    session.commit()

    outcome = await AssistantCoordinator(NoChooser()).handle_task(session, task, AssistantInput(kind="text"))
    assert outcome.reply.waiting and outcome.reply.waiting.type == "FIELD"
    assert outcome.reply.waiting.field == "next_follow_time"
    assert outcome.task.authority_json.get("frozen_activity_command") is None


@pytest.mark.asyncio
async def test_relative_weekday_uses_creation_anchor_not_confirmation_clock(db):
    from datetime import datetime

    session, _, _ = db
    task, _, _ = prepared(db)
    task.created_time = datetime(2026, 9, 28, 14)
    session.commit()
    outcome = await AssistantCoordinator(NoChooser()).handle_task(session, task, AssistantInput(kind="text"))
    frozen = outcome.task.authority_json["frozen_activity_command"]
    assert frozen["next_follow_time_text"] == "周五"
    assert frozen["next_follow_time"] == "2026-10-02T09:00:00"


@pytest.mark.asyncio
async def test_corrected_time_is_rescored_before_new_confirmation(db):
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    task, _, draft = prepared(db)
    draft.next_follow_time = DraftField(status="CANDIDATE", value="月底左右")
    draft.content_json["next_follow_time_text"] = "月底左右"
    task = apply_task_update(
        session,
        task,
        TaskUpdate(
            draft=draft,
            action_actor="SYSTEM",
            action_name="prepare_time_gap",
        ),
    ).task
    gap = await AssistantCoordinator(NoChooser()).handle_task(session, task, AssistantInput(kind="text"))
    assert gap.reply.waiting and gap.reply.waiting.field == "next_follow_time"
    result = await AssistantCoordinator(
        NoChooser(), structurer=RecordingStructurer(), quality_gate=RecordingGate()
    ).handle_task(
        session,
        gap.task,
        AssistantInput(kind="submit_field", text="2026-10-09 10:30"),
    )
    assert result.reply.waiting and result.reply.waiting.type == "CONFIRMATION"
    frozen = result.task.authority_json["frozen_activity_command"]
    assert frozen["next_follow_time_text"] == "2026-10-09 10:30"
    assert frozen["next_follow_time"] == "2026-10-09T10:30:00"
    assert frozen["score"] == 78


@pytest.mark.asyncio
async def test_meeting_explicit_none_survives_rescore_freeze_and_real_activity_write(db):
    from datetime import datetime

    from app.services.assistant.action_evidence import SourceSegment, reconcile_action_evidence
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.llm_contracts import StructureDraftResult
    from app.services.assistant.proposals import offer_next_proposal
    from app.services.assistant.task_state import TaskUpdate, apply_task_update
    from app.services.assistant.turns import accept_submit

    session, factory, _ = db
    task, _, draft = prepared(db)
    original, reason = "我下周三发方案", "客户等待内部预算批准，批准前暂无下一步"
    task.activity_kind = "ONLINE_MEETING"
    draft.source_segments = [original]
    draft.source_records = [
        SourceSegment(segment_id="seg_initial", text=original, recorded_at=datetime(2026, 10, 8, 23, 59))
    ]
    draft.content_json = {
        "meeting_subject": "虚构采购评估",
        "key_minutes": ["预算仍待批准"],
        "next_step_summary": "我发方案",
        "action_items": [{"item_id": "act_initial", "owner": "我", "action": "发方案", "due_date": "下周三"}],
    }
    draft.next_action = DraftField(status="CANDIDATE", value="我发方案")
    draft.next_follow_time = DraftField(status="CANDIDATE", value="下周三")
    reconcile_action_evidence(draft, "ONLINE_MEETING")
    draft.quality_score = DraftField(status="MISSING")
    task = apply_task_update(
        session,
        task,
        TaskUpdate(
            draft=draft,
            waiting=TaskWaiting(type="FIELD", field="next_action", question_id="q_none_chain", prompt="下一步？"),
            action_actor="SYSTEM",
            action_name="ask_next_action",
        ),
    ).task
    session.commit()
    waiting = task.waiting_json
    turn, _ = accept_submit(
        session,
        task=task,
        key="none-chain-answer",
        input_data={"kind": "submit_field", "choice": "EXPLICITLY_NONE", "text": reason},
        action_id=waiting["action_id"],
        expected_version=task.version,
    )
    turn.created_time = datetime(2026, 10, 10, 8)
    session.commit()
    session.refresh(task)

    class StaleStructurer:
        calls = 0

        async def structure(self, db, *, team_id, kind, user_text):
            self.calls += 1
            return StructureDraftResult(
                kind_confirmed=kind,
                content="预算仍待批准",
                next_action="我发方案",
                next_follow_time_text="下周三",
                content_json=draft.content_json,
            )

    structurer, gate = StaleStructurer(), RecordingGate()
    coordinator = AssistantCoordinator(
        NoChooser(), structurer=structurer, quality_gate=gate, writer=RealActivityWriter()
    )
    frozen = await coordinator.handle_task(
        session, task, AssistantInput(kind="submit_field", choice="EXPLICITLY_NONE", text=reason)
    )
    command = frozen.task.authority_json["frozen_activity_command"]
    assert command["content_json"]["action_items"] == []
    assert command["content_json"]["next_action_absence_reason"] == reason
    assert command["next_action"] is None and command["next_follow_time"] is None
    assert command["source_segments"] == [original, reason]
    assert command["content_json"] == {**gate.calls[0]["content_json"], "markdown_format_version": 4}
    accepted = TaskDraft.model_validate(frozen.task.draft_json)
    assert len(accepted.source_records) == 2
    assert accepted.source_records[-1].turn_id == turn.public_id
    session.commit()
    written = await coordinator.handle_task(session, frozen.task, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    finished, _, offered = await offer_next_proposal(session, written.task)
    session.commit()
    assert not offered and finished.status == "COMPLETED"
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        content = json.loads(activity.content_json)
        assert content["action_items"] == [] and content["next_action_absence_reason"] == reason
        assert content["action_evidence"][0]["state"] == "EXPLICITLY_NONE"
        assert content["action_evidence"][0]["evidence_quote"] == original
        assert activity.next_follow_time is None
        assert activity.source_content == f"{original}\n{reason}"
        assert independent.query(FollowUpTask).count() == 0
        assert independent.query(FollowUpTaskEvent).count() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "deadline,expected,granularity",
    [
        ("下周三下午三点", "2026-10-14T15:00:00", "DATETIME"),
        ("下周三", "2026-10-14T23:59:59", "DATE"),
    ],
)
async def test_follow_up_accepted_date_survives_cross_night_supplement_and_real_task(
    db, monkeypatch, deadline, expected, granularity
):
    from datetime import datetime

    from app.services.assistant.crm_proposal_commands import RealCRMProposalExecutor
    from app.services.assistant.intake_flow import intake_step
    from app.services.assistant.llm_contracts import StructureDraftResult
    from app.services.assistant.opportunity_nominator import OpportunityNominator
    from app.services.assistant.proposals import offer_next_proposal
    from app.services.assistant.turns import accept_submit

    session, factory, permissions = db

    async def no_opportunity_signals(self, db, task, activity):
        return []

    monkeypatch.setattr(OpportunityNominator, "nominate", no_opportunity_signals)
    permissions.append(SimpleNamespace(code="customer:view:own"))
    session.add_all(
        [
            User(id=2, name="虚构销售", email="assistant-chain@example.invalid"),
            Team(id=1, name="隔离验收团队", code="ACPT01", owner_id=2),
            UserTeam(user_id=2, team_id=1),
        ]
    )
    task, customer, _ = prepared(db)
    task.draft_json = TaskDraft(
        channel_kind="PHONE_FOLLOW_UP",
        channel_status="selected",
        channel_source="user",
    ).model_dump(mode="json")
    session.commit()
    original, supplement = f"我{deadline}发方案", "补充：客户确认预算已批准"

    class Structurer:
        async def structure(self, db, *, team_id, kind, user_text):
            return StructureDraftResult(
                kind_confirmed=kind,
                content="虚构采购预算已批准",
                customer_name=customer.account_name,
                next_action="我发方案",
                next_follow_time_text=deadline,
                content_json={
                    "content": "虚构采购预算已批准",
                    "next_action": "我发方案",
                    "next_follow_time_text": deadline,
                },
            )

    structurer, gate = Structurer(), RecordingGate()
    first, _ = accept_submit(
        session,
        task=task,
        key="chain-source",
        input_data={"kind": "text", "text": original},
        action_id=None,
        expected_version=None,
    )
    first.created_time = datetime(2026, 10, 8, 23, 59)
    session.commit()
    session.refresh(task)
    task, _, _, failed = await intake_step(session, task, original, structurer, gate)
    assert not failed
    first.status, task.active_turn_id = "SUCCEEDED", None
    session.commit()
    second, _ = accept_submit(
        session,
        task=task,
        key="chain-supplement",
        input_data={"kind": "text", "text": supplement},
        action_id=None,
        expected_version=None,
    )
    second.created_time = datetime(2026, 10, 10, 8)
    session.commit()
    session.refresh(task)
    monkeypatch.setattr("app.utils.time.business_now", lambda: datetime(2026, 10, 10, 8))
    task, _, _, failed = await intake_step(session, task, supplement, structurer, gate)
    assert not failed
    second.status, task.active_turn_id = "SUCCEEDED", None
    session.commit()
    coordinator = AssistantCoordinator(
        NoChooser(), writer=RealActivityWriter(), proposal_executor=RealCRMProposalExecutor()
    )
    frozen = await coordinator.handle_task(session, task, AssistantInput(kind="text"))
    command = frozen.task.authority_json["frozen_activity_command"]
    assert command["source_segments"] == [original, supplement]
    assert command["score"] == 78
    preview = frozen.reply.waiting.confirmation_payload.preview.model_dump()
    assert preview["next_follow_time_granularity"] == granularity
    session.commit()
    written = await coordinator.handle_task(session, frozen.task, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    offered, _, active = await offer_next_proposal(session, written.task)
    assert active and offered.waiting_field == "proposal:follow_up_task_create"
    proposal = offered.waiting_json["payload"]["confirmation_payload"]["candidate"]
    assert proposal["due_date_granularity"] == granularity
    settled = await coordinator.handle_task(session, offered, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    assert settled.task.status == AssistantTaskStatus.COMPLETED and settled.task.waiting_type is None
    receipt = next(item for item in settled.task.committed_json if item["kind"] == "follow_up_task_create")
    assert len(gate.calls) == 2
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        task_row = independent.query(FollowUpTask).one()
        assert receipt["public_id"] == task_row.public_id
        assert independent.query(FollowUpTaskEvent).one().task_id == task_row.id
        assert task_row.title == "发方案" and task_row.due_at == datetime.fromisoformat(expected)
        assert (task_row.due_at_text, task_row.due_at_granularity, task_row.due_at_timezone) == (
            deadline,
            granularity,
            "Asia/Shanghai",
        )
        assert task_row.source_activity_id == activity.id
        assert task_row.evidence_json["anchor_at"] == "2026-10-08T23:59:00"
        assert task_row.evidence_json["evidence_quote"] == original
        assert task_row.evidence_json["parser_version"] == "assistant-date-v2"
        assert activity.source_content == f"{original}\n{supplement}"


@pytest.mark.asyncio
async def test_temporal_month_choice_does_not_use_the_generic_time_prompt(db):
    from datetime import datetime

    from app.services.assistant.temporal_evidence import attach_model_evidence, find_time_spans

    session, factory, _ = db
    task, _, _ = prepared(db)
    text = "叶老师反馈本月底会完成；等 30 号再联系叶老师"
    spans = find_time_spans(text)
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
    draft = TaskDraft.model_validate(task.draft_json)
    draft.content = DraftField(status="CANDIDATE", value=text)
    draft.content_json = {"content": text, "next_action": "", "next_follow_time_text": ""}
    draft.source_segments = [text]
    draft.channel_kind = "PHONE_FOLLOW_UP"
    draft.channel_status = "recognized"
    attach_model_evidence(
        draft,
        segment_id="seg_example",
        segment_text=text,
        anchor=datetime(2026, 10, 27, 15, 0),
        mentions=mentions,
        actions=actions,
    )
    task.draft_json = draft.model_dump(mode="json")
    session.commit()

    outcome = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="text")
    )
    assert outcome.reply.waiting is not None
    assert outcome.reply.waiting.field == "temporal_choice"
    assert outcome.reply.message == "下次跟进时间“30号”是指本月30号还是下月30号？"
    assert "具体日期和时间" not in outcome.reply.message
    assert outcome.task.authority_json.get("frozen_activity_command") is None
    with factory() as independent:
        assert independent.query(CustomerActivity).count() == 0

    choice = outcome.reply.waiting.candidates[0]["id"]
    chosen = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, outcome.task, AssistantInput(kind="submit_field", choice=choice)
    )
    frozen = chosen.task.authority_json["frozen_activity_command"]
    assert frozen["next_follow_time"] == "2026-10-30T09:00:00"
    assert frozen["next_follow_time_granularity"] == "DATE"
    assert "2026-10-31" not in (frozen["next_follow_time"] or "")
    assert frozen["content_json"]["customer_commitments"][0]["text"] == "叶老师预计本月底完成准备。"
    session.commit()
    await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, chosen.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        assert activity.next_follow_time == datetime(2026, 10, 30, 9, 0)
        assert json.loads(activity.content_json)["customer_commitments"][0]["resolved_on"] is None


async def test_relative_year_real_response_reaches_confirmation_without_writing_until_confirm(db, monkeypatch):
    from datetime import datetime
    from pathlib import Path

    from app.services.assistant.llm_contracts import StructuredActivity, StructureDraftResult
    from app.services.assistant.quality_gate import QualityGateOutcome

    session, factory, _ = db
    task, customer, _ = prepared(db)
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/assistant_relative_year_real_response.json").read_text()
    )
    raw = StructuredActivity.model_validate_json(fixture["response"])
    customer.account_name = raw.customer_name
    task.created_time = datetime(2026, 11, 2, 13, 20)
    monkeypatch.setattr("app.utils.time.business_now", lambda: datetime(2026, 11, 2, 13, 20))
    task.draft_json = TaskDraft(
        channel_kind="WECHAT_FOLLOW_UP",
        channel_status="selected",
        channel_source="user",
        customer=DraftField(status="ACCEPTED", value=customer.account_name),
    ).model_dump(mode="json")
    session.commit()

    class Structurer:
        async def structure(self, db, *, team_id, kind, user_text):
            assert user_text == fixture["source"]
            return StructureDraftResult(kind_confirmed="FOLLOW_UP", **raw.model_dump())

    class Gate:
        calls = 0

        async def evaluate(self, db, **kwargs):
            self.calls += 1
            assert "得明年再看看" in kwargs["content"]
            return QualityGateOutcome(True, 85, "事实及下一步完整", None, None, {})

    gate = Gate()
    coordinator = AssistantCoordinator(
        NoChooser(), structurer=Structurer(), quality_gate=gate, writer=RealActivityWriter()
    )
    outcome = await coordinator.handle_task(session, task, AssistantInput(kind="text", text=fixture["source"]))
    assert outcome.reply.waiting.type == "CONFIRMATION"
    command = outcome.task.authority_json["frozen_activity_command"]
    assert command["next_follow_time"] == "2027-01-15T09:00:00"
    assert command["next_follow_time_granularity"] == "DATE"
    assert command["customer_name"] == raw.customer_name
    assert session.query(CustomerActivity).count() == 0 and outcome.task.committed_json == []
    session.commit()
    await coordinator.handle_task(session, outcome.task, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        assert activity.next_follow_time == datetime(2027, 1, 15, 9, 0)
        assert activity.effectiveness_score == 85
    assert gate.calls == 1


async def test_vague_year_wait_is_single_and_date_reply_restructures_and_rescores_full_draft(db, monkeypatch):
    from datetime import datetime

    from app.services.assistant.llm_contracts import ModelDraftAction, ModelTemporalMention, StructureDraftResult
    from app.services.assistant.quality_gate import QualityGateOutcome

    session, _, _ = db
    task, customer, _ = prepared(db)
    task.draft_json = TaskDraft(customer=DraftField(status="ACCEPTED", value=customer.account_name)).model_dump(
        mode="json"
    )
    session.commit()
    original = "微信联系了睿狐科技，客户没有采购计划。大概明年联系杨老师"
    answer = "2027年1月15号"
    current = datetime(2026, 11, 2, 13)
    monkeypatch.setattr("app.utils.time.business_now", lambda: current)
    action_start = original.index("大概")
    year_start = original.index("明年")

    class Structurer:
        def __init__(self):
            self.calls = []

        async def structure(self, db, *, team_id, kind, user_text):
            self.calls.append(user_text)
            expected = original if len(self.calls) == 1 else original + "\n" + answer
            assert user_text == expected
            mentions = [
                ModelTemporalMention(
                    raw_text="明年",
                    quote_start=year_start,
                    quote_end=year_start + 2,
                    kind="UNKNOWN",
                    role="SALES_FOLLOW_UP",
                    action_ref="s",
                )
            ]
            if len(self.calls) == 2:
                mentions.append(
                    ModelTemporalMention(
                        raw_text=answer,
                        quote_start=len(original) + 1,
                        quote_end=len(expected),
                        kind="MONTH_DAY",
                        role="SALES_FOLLOW_UP",
                        action_ref="s",
                    )
                )
            return StructureDraftResult(
                kind_confirmed=kind,
                content=expected,
                customer_name="睿狐科技",
                next_action="联系杨老师",
                next_follow_time_text="明年" if len(self.calls) == 1 else answer,
                temporal_mentions=mentions,
                actions=[
                    ModelDraftAction(
                        action_ref="s",
                        owner_role="SALES",
                        action_text="联系杨老师",
                        action_status="PLANNED",
                        evidence_quote=original[action_start:],
                        quote_start=action_start,
                        quote_end=len(original),
                    )
                ],
            )

    class Gate:
        def __init__(self):
            self.inputs = []

        async def evaluate(self, db, **kwargs):
            self.inputs.append(kwargs)
            return QualityGateOutcome(True, 85, "事实及下一步完整", None, None, {})

    structurer, gate = Structurer(), Gate()
    coordinator = AssistantCoordinator(
        NoChooser(), structurer=structurer, quality_gate=gate, writer=RealActivityWriter()
    )
    waiting = await coordinator.handle_task(session, task, AssistantInput(kind="text", text=original))
    assert waiting.reply.waiting.type == "FIELD" and waiting.reply.waiting.field == "next_follow_time"
    assert not waiting.reply.waiting.candidates
    assert waiting.task.authority_json.get("frozen_activity_command") is None
    assert session.query(CustomerActivity).count() == 0
    # Cross-year execution must not reinterpret the already recorded original year.
    current = datetime(2027, 1, 2, 10)
    recovered = await coordinator.handle_task(session, waiting.task, AssistantInput(kind="submit_field", text=answer))
    assert recovered.task.public_id == task.public_id
    assert recovered.reply.waiting.type == "CONFIRMATION"
    command = recovered.task.authority_json["frozen_activity_command"]
    assert command["next_follow_time"] == "2027-01-15T09:00:00"
    assert command["next_action"] == "联系杨老师"
    assert command["customer_name"] == "睿狐科技"
    assert gate.inputs[-1]["user_text"] == original + "\n" + answer
    assert len(gate.inputs) == 2
    assert session.query(CustomerActivity).count() == 0 and recovered.task.committed_json == []


async def persisted_temporal_confirmation(db, monkeypatch, *, quality_gate=None, channel_options=()):
    from app.services.assistant import turns
    from app.services.assistant.llm_contracts import ModelDraftAction, ModelTemporalMention, StructureDraftResult
    from app.services.assistant.task_state import load_waiting

    session, factory, _ = db
    task, customer, _ = prepared(db)
    original = "微信联系睿狐科技，客户预算已批准。我2026年12月5日发方案"
    deadline = "2026年12月5日"
    action_quote = "我2026年12月5日发方案"
    task.draft_json = TaskDraft(
        channel_kind="WECHAT_FOLLOW_UP",
        channel_status="selected",
        channel_source="user",
        channel_options=list(channel_options),
        customer=DraftField(status="ACCEPTED", value=customer.account_name),
    ).model_dump(mode="json")
    session.commit()

    class Structurer:
        async def structure(self, db, *, team_id, kind, user_text):
            assert user_text == original
            return StructureDraftResult(
                kind_confirmed=kind,
                content="客户预算已批准",
                customer_name=customer.account_name,
                next_action="发方案",
                next_follow_time_text=deadline,
                temporal_mentions=[
                    ModelTemporalMention(
                        raw_text=deadline,
                        quote_start=original.index(deadline),
                        quote_end=original.index(deadline) + len(deadline),
                        kind="MONTH_DAY",
                        role="SALES_FOLLOW_UP",
                        action_ref="send-proposal",
                    )
                ],
                actions=[
                    ModelDraftAction(
                        action_ref="send-proposal",
                        owner_role="SALES",
                        owner_text="我",
                        action_text="发方案",
                        action_status="PLANNED",
                        evidence_quote=action_quote,
                        quote_start=original.index(action_quote),
                        quote_end=len(original),
                    )
                ],
            )

    gate = quality_gate if quality_gate is not None else RecordingGate()
    coordinator = AssistantCoordinator(
        NoChooser(), structurer=Structurer(), quality_gate=gate, writer=RealActivityWriter()
    )
    monkeypatch.setattr("app.api.assistant._coordinator", coordinator)
    # SQLite permits only one writer; progress telemetry is outside this authority regression.
    monkeypatch.setattr(turns.DurableProgressReporter, "_record", lambda self, payload: None)
    initial, accepted = turns.accept_submit(
        session,
        task=task,
        key="temporal-original",
        input_data={"kind": "text", "text": original, "choice": None},
        action_id=None,
        expected_version=None,
    )
    assert accepted
    await turns.execute_turn(initial.id, factory=factory)
    session.expire_all()
    assert session.get(AssistantTurn, initial.id).status == "SUCCEEDED"
    session.refresh(task)
    assert load_waiting(task).type == "CONFIRMATION"
    assert task.authority_json["frozen_activity_command"]["next_follow_time"] == "2026-12-05T09:00:00"
    return task, coordinator, gate, original


async def test_signed_confirmation_date_correction_replays_once_and_retires_old_authority(db, monkeypatch):
    from datetime import datetime

    from app.services.assistant import turns
    from app.services.assistant.task_state import load_waiting

    session, factory, _ = db
    task, coordinator, gate, original = await persisted_temporal_confirmation(db, monkeypatch)
    old_waiting = load_waiting(task)
    old_command = json.loads(json.dumps(task.authority_json["frozen_activity_command"]))
    original_records = [record.model_dump(mode="json") for record in load_draft(task).source_records]
    correction = "改为2026年12月6日"
    signed_input = {
        "task": task,
        "key": "signed-date-correction",
        "input_data": {"kind": "text", "text": correction, "choice": None},
        "action_id": old_waiting.action_id,
        "expected_version": old_waiting.expected_version,
    }
    turn, accepted = turns.accept_submit(session, **signed_input)
    assert accepted
    replay, accepted = turns.accept_submit(session, **signed_input)
    assert not accepted and replay.id == turn.id
    assert session.query(AssistantTurn).count() == 2
    assert session.query(AssistantRequest).count() == 2
    await turns.execute_turn(turn.id, factory=factory)
    session.expire_all()
    session.refresh(task)
    assert session.get(AssistantTurn, turn.id).status == "SUCCEEDED"
    current = load_waiting(task)
    command = task.authority_json["frozen_activity_command"]
    assert current.type == "CONFIRMATION"
    assert current.action_id != old_waiting.action_id
    assert current.expected_version > old_waiting.expected_version
    assert command["fingerprint"] != old_command["fingerprint"]
    assert command["next_follow_time"] == "2026-12-06T09:00:00"
    assert current.confirmation_payload.preview.next_follow_time == command["next_follow_time"]
    assert command["source_segments"] == [original, correction]
    assert [record.model_dump(mode="json") for record in load_draft(task).source_records][:1] == original_records
    assert len(gate.calls) == 2
    assert gate.calls[-1]["user_text"] == original + "\n" + correction
    assert session.query(CustomerActivity).count() == 0
    replay, accepted = turns.accept_submit(session, **signed_input)
    assert not accepted and replay.id == turn.id
    await turns.execute_turn(replay.id, factory=factory)
    assert len(gate.calls) == 2

    # The action and observed version are independently required, not interchangeable.
    for label, action_id, version in (
        ("old-action", old_waiting.action_id, current.expected_version),
        ("old-version", current.action_id, old_waiting.expected_version),
    ):
        with pytest.raises(turns.AssistantStateConflict):
            turns.accept_submit(
                session,
                task=task,
                key=label,
                input_data={"kind": "confirm", "text": None, "choice": "confirm"},
                action_id=action_id,
                expected_version=version,
            )
    assert session.query(AssistantTurn).count() == 2
    assert session.query(AssistantRequest).count() == 2
    session.refresh(task)
    assert task.authority_json["frozen_activity_command"] == command
    assert session.query(CustomerActivity).count() == 0

    await coordinator.handle_task(session, task, AssistantInput(kind="confirm", choice="confirm"))
    session.commit()
    with factory() as independent:
        activity = independent.query(CustomerActivity).one()
        assert activity.next_follow_time == datetime(2026, 12, 6, 9)
        assert activity.source_content == original + "\n" + correction
        assert activity.submission_fingerprint == command["fingerprint"]
        assert activity.effectiveness_score == 78


def test_activity_edit_changes_only_typed_business_fields(db):
    from app.services.assistant.activity_edit import (
        activity_edit_time,
        apply_activity_edits,
        editable_activity_fields,
    )

    _, _, draft = prepared(db)
    original = draft.model_dump(mode="json")
    contacts = {"internal": ["李经理"], "customer": ["王总"]}
    edited, changed = apply_activity_edits(
        draft,
        {
            "communication_time": "2026-11-20T14:00",
            "channel_kind": "WECHAT_FOLLOW_UP",
            "participants": contacts,
            "summary": "客户已确认通过验收",
            "next_action": "发送验收报告",
            "next_follow_time": "2026-12-01",
        },
    )
    assert changed
    assert draft.model_dump(mode="json") == original
    assert edited.customer == draft.customer
    assert edited.source_segments == draft.source_segments
    assert edited.source_records == draft.source_records
    assert edited.content_json["customer_feedback"] == draft.content_json["customer_feedback"]
    assert edited.quality_score == draft.quality_score
    assert edited.channel_source == "user"
    assert edited.content.status == edited.next_action.status == edited.next_follow_time.status == "ACCEPTED"
    assert activity_edit_time(edited.content_json, "communication_time") == (datetime(2026, 11, 20, 14), "DATETIME")
    assert activity_edit_time(edited.content_json, "next_follow_time") == (datetime(2026, 12, 1), "DATE")
    fields = editable_activity_fields(edited)
    assert fields["participants"] == contacts
    assert fields["summary"] == "客户已确认通过验收"
    assert fields["communication_time"] == "2026-11-20T14:00:00"
    contacts["customer"].append("另一个名字")
    assert editable_activity_fields(edited)["participants"]["customer"] == ["王总"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("customer", "其他客户"),
        ("quality_score", 100),
        ("execution_status", "COMMITTED"),
        ("next_follow_time", "2026-02-30"),
        ("communication_time", 20261120),
        ("participants", {"customer": [True]}),
        ("channel_kind", "ONLINE_MEETING"),
        ("summary", "x" * 4001),
    ],
)
def test_activity_edit_rejects_invalid_or_frozen_fields_atomically(db, field, value):
    from app.services.assistant.activity_edit import ActivityEditValidationError, apply_activity_edits

    _, _, draft = prepared(db)
    original = draft.model_dump(mode="json")
    with pytest.raises(ActivityEditValidationError) as caught:
        apply_activity_edits(draft, {"summary": "其他摘要", field: value})
    assert caught.value.field == field
    assert draft.model_dump(mode="json") == original


def test_activity_edit_ignores_unchanged_fields_in_a_material_submission(db):
    from app.services.assistant.activity_edit import apply_activity_edits, editable_activity_fields

    _, _, draft = prepared(db)
    values = {key: value for key, value in editable_activity_fields(draft).items() if value is not None}
    no_op, changed = apply_activity_edits(draft, values)
    assert not changed and no_op is draft

    edited, changed = apply_activity_edits(draft, {**values, "next_action": "发送更正的验收报告"})
    assert changed and edited.next_action.status == "ACCEPTED"
    assert edited.content == draft.content
    assert edited.next_follow_time == draft.next_follow_time
    assert edited.channel_status == draft.channel_status


def test_activity_edit_clears_an_existing_date_without_rewriting_evidence(db):
    from app.services.assistant.activity_edit import activity_edit_time, apply_activity_edits, editable_activity_fields

    _, _, draft = prepared(db)
    edited, changed = apply_activity_edits(draft, {"next_follow_time": "2026-11-23T00:00"})
    assert changed and activity_edit_time(edited.content_json, "next_follow_time") == (
        datetime(2026, 11, 23), "DATETIME"
    )
    same, changed = apply_activity_edits(edited, {"next_follow_time": "2026-11-23T00:00:00"})
    assert not changed and same is edited
    cleared, changed = apply_activity_edits(edited, {"next_follow_time": " "})
    assert changed
    assert activity_edit_time(cleared.content_json, "next_follow_time") == (None, "UNKNOWN")
    assert editable_activity_fields(cleared)["next_follow_time"] is None
    assert cleared.next_follow_time.status == "EXPLICITLY_NONE"
    assert cleared.source_segments == draft.source_segments


def test_activity_edit_meeting_summary_and_next_step_preserve_structured_minutes(db):
    from app.services.assistant.activity_edit import apply_activity_edits, editable_activity_fields

    _, _, draft = prepared(db)
    draft.channel_kind = "ONLINE_MEETING"
    draft.content_json = {
        "meeting_subject": "项目周会",
        "key_minutes": ["已完成验收", "预算仍待审批"],
        "next_step_summary": "发报告",
        "action_items": [{"owner": "销售", "action": "发报告"}],
    }
    edited, changed = apply_activity_edits(draft, {"summary": "验收完成，等待预算审批", "next_action": None})
    assert changed
    assert editable_activity_fields(edited)["summary"] == "验收完成，等待预算审批"
    assert editable_activity_fields(edited)["next_action"] is None
    assert edited.content_json["key_minutes"] == draft.content_json["key_minutes"]
    assert edited.content_json["action_items"] == draft.content_json["action_items"]


@pytest.mark.asyncio
async def test_restoring_frozen_activity_replaces_only_the_action_id(db):
    from app.models.assistant import AssistantWaitingType
    from app.services.assistant.confirmation import restore_activity_confirmation
    from app.services.assistant.task_state import TaskUpdate, apply_task_update

    session, _, _ = db
    outcome, _, _ = await freeze(db)
    task = outcome.task
    original = outcome.reply.waiting
    original_draft = json.loads(json.dumps(task.draft_json))
    original_authority = json.loads(json.dumps(task.authority_json))
    original_version = task.version
    seen_actions = {original.action_id}
    waiting = original
    for action_name in ("cancel_activity_edit", "no_change_activity_edit"):
        edit = apply_task_update(
            session,
            task,
            TaskUpdate(
                waiting=waiting.model_copy(update={
                    "type": AssistantWaitingType.CONFIRMATION_EDIT,
                    "confirmation_payload": None,
                    "action_id": None,
                    "fingerprint": None,
                    "form_revision": 1,
                }),
                preserve_version=True,
                action_actor="USER",
                action_name="request_activity_edit",
            ),
        ).task
        seen_actions.add(edit.waiting_json["action_id"])
        task, waiting = restore_activity_confirmation(session, edit, action_name=action_name)

        assert task.version == waiting.expected_version == original_version
        assert task.draft_json == original_draft
        assert task.authority_json == original_authority
        assert waiting.action_id not in seen_actions
        seen_actions.add(waiting.action_id)
        assert waiting.fingerprint == original.fingerprint
        assert waiting.confirmation_payload == original.confirmation_payload
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_restore_rejects_unbound_direct_confirmation(db):
    from app.services.assistant.confirmation import restore_activity_confirmation

    session, _, _ = db
    outcome, _, _ = await freeze(db)
    task = outcome.task
    original_waiting = task.waiting_json
    task.waiting_json = {
        **original_waiting,
        "payload": {key: value for key, value in original_waiting["payload"].items() if key != "fingerprint"},
    }
    with pytest.raises(ValueError, match="confirmation does not match the frozen activity"):
        restore_activity_confirmation(session, task, action_name="no_change_activity_edit")


@pytest.mark.asyncio
async def test_confirmation_promotes_candidate_customer_alias_to_canonical_frozen_name(db):
    """Raw-text candidate alias is promoted to ACCEPTED with canonical frozen customer_name on settle."""
    session, _, _ = db
    outcome, customer, _ = await freeze(db)
    task = outcome.task
    task.draft_json = {
        **task.draft_json,
        "customer": {"status": "CANDIDATE", "value": "睿狐"},
    }
    session.commit()

    confirmed = await AssistantCoordinator(NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()

    assert confirmed.task.draft_json["customer"] == {
        "status": "ACCEPTED",
        "value": customer.account_name,
    }
