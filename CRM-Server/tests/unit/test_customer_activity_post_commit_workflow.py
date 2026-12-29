from datetime import datetime

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.crud.sales_commitment import follow_up_task_crud
from app.models.customer import Customer, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_deletion import CustomerActivityDeletionTombstone
from app.models.customer_vector_document import CustomerVectorDocument
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTask,
    FollowUpTaskConfirmationCase,
    FollowUpTaskConfirmationPromptDelivery,
    FollowUpTaskEvent,
    FollowUpTaskProjectionRun,
    FollowUpTaskProjectionStatus,
    FollowUpTaskReconciliationRun,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
    SalesCommitment,
)
from app.schemas.sales_commitment import FollowUpTaskInternalCreate
from app.services.customer_activity_post_commit_workflow import CustomerActivityPostCommitWorkflow
from app.services.follow_up_task_projection_service import (
    FollowUpTaskProjectionResult,
    follow_up_task_projection_service,
)
from app.services.follow_up_task_reconciliation_evaluation_service import (
    FollowUpTaskReconciliationDecision,
    FollowUpTaskReconciliationTaskDecision,
)
from app.services.task_reconciliation_semantic_matcher import TaskReconciliationSemanticMatchResult
from app.services.task_reconciliation_service import (
    TaskReconciliationCandidate,
    TaskReconciliationCandidateSet,
)
from tests.unit.support.reconciliation_decisions import (
    empty_reconciliation_decision,
    single_task_reconciliation_decision,
)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    Base.metadata.create_all(
        engine,
        tables=[
            Customer.__table__,
            CustomerProduct.__table__,
            CustomerActivity.__table__,
            CustomerActivityDeletionTombstone.__table__,
            CustomerVectorDocument.__table__,
            SalesCommitment.__table__,
            FollowUpTask.__table__,
            FollowUpTaskEvent.__table__,
            FollowUpTaskProjectionRun.__table__,
            FollowUpTaskConfirmationCase.__table__,
            FollowUpTaskConfirmationPromptDelivery.__table__,
            FollowUpTaskReconciliationRun.__table__,
        ],
    )
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr("app.services.customer_activity_post_commit_workflow.SessionLocal", Session)
    from app.services.follow_up_confirmation_delivery_workflow import follow_up_confirmation_delivery_workflow

    monkeypatch.setattr(follow_up_confirmation_delivery_workflow.projection, "_session_factory", Session)
    session = Session()
    _seed_customer_and_activities(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_customer_and_activities(db_session) -> None:
    db_session.add_all(
        [
            Customer(
                id=1,
                public_id="cus_11111111111111111111111111111111",
                team_id=1,
                account_name="测试客户",
                city="上海",
                owner_id="9",
                creator_id="9",
            ),
            CustomerActivity(
                id=77,
                team_id=1,
                customer_id=1,
                activity_kind="PHONE_FOLLOW_UP",
                source_content="客户说本周确认付款流程。",
                summary="客户本周确认付款流程。",
                next_action="跟进付款流程的进度",
                occurred_at=datetime(2026, 8, 1, 10, 0, 0),
                owner_id="2",
                creator_id="2",
            ),
            CustomerActivity(
                id=190,
                team_id=1,
                customer_id=1,
                activity_kind="PHONE_FOLLOW_UP",
                source_content="已与客户采购埋铭老师完成回款确认。",
                summary="已完成回款确认。",
                occurred_at=datetime(2026, 8, 6, 10, 0, 0),
                owner_id="2",
                creator_id="2",
            ),
        ]
    )


def _create_open_task(
    db_session,
    *,
    title: str = "跟进付款流程的进度",
    task_hash: str = "payment-flow-task",
) -> FollowUpTask:
    return follow_up_task_crud.create(
        db_session,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=1,
            owner_id="2",
            creator_id="2",
            title=title,
            description="客户说本周确认付款流程。",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 8, 5, 10, 0, 0),
            due_at_text="本周三",
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_activity_id=77,
            confidence=0.91,
            evidence_json={"quote": "客户说本周确认付款流程"},
            task_hash=task_hash,
        ),
    )


def _candidate(task: FollowUpTask) -> TaskReconciliationCandidate:
    return TaskReconciliationCandidate(
        public_id=task.public_id,
        owner_id=task.owner_id,
        title=task.title,
        description=task.description,
        due_at=task.due_at.isoformat(),
        due_at_text=task.due_at_text,
        due_at_granularity=task.due_at_granularity,
        due_at_timezone=task.due_at_timezone,
        source_type=task.source_type,
        source_public_id=task.source_public_id,
        confidence=task.confidence,
        candidate_reasons=("same_customer", "open_task", "due_window", "same_owner"),
        auto_transition_eligible=True,
        confirmation_required_reason=None,
    )


def _candidate_set(*tasks: FollowUpTask) -> TaskReconciliationCandidateSet:
    first = tasks[0]
    return TaskReconciliationCandidateSet(
        items=[_candidate(task) for task in tasks],
        total=len(tasks),
        filters={"activity_owner_id": first.owner_id},
        usage_policy={
            "state_source": "mysql.crm_follow_up_tasks",
            "mutation": "forbidden",
            "cross_owner": "confirmation_only",
        },
    )


def _empty_candidate_set() -> TaskReconciliationCandidateSet:
    return TaskReconciliationCandidateSet(
        items=[],
        total=0,
        filters={"activity_owner_id": "2"},
        usage_policy={
            "state_source": "mysql.crm_follow_up_tasks",
            "mutation": "forbidden",
            "cross_owner": "confirmation_only",
        },
    )


def _no_match_result() -> TaskReconciliationSemanticMatchResult:
    return TaskReconciliationSemanticMatchResult(
        decision=empty_reconciliation_decision(reason="NO_OPEN_CANDIDATES"),
        candidate_set=_empty_candidate_set(),
        source="unit_test_no_candidates",
    )


def _match_result(task: FollowUpTask, *, confidence: float = 0.94) -> TaskReconciliationSemanticMatchResult:
    return TaskReconciliationSemanticMatchResult(
        decision=single_task_reconciliation_decision(
            decision="COMPLETE",
            task_public_id=task.public_id,
            confidence=confidence,
            needs_confirmation=confidence < 0.85,
            forbid_auto_reasons=("LOW_CONFIDENCE",) if confidence < 0.85 else (),
            evidence_terms=("完成回款确认", "付款流程"),
        ),
        candidate_set=_candidate_set(task),
        source="unit_test_matcher",
    )


def _batch_match_result(
    *tasks: FollowUpTask,
    decisions: tuple[FollowUpTaskReconciliationTaskDecision, ...],
) -> TaskReconciliationSemanticMatchResult:
    return TaskReconciliationSemanticMatchResult(
        decision=FollowUpTaskReconciliationDecision(
            candidate_public_ids=tuple(task.public_id for task in tasks),
            task_decisions=decisions,
        ),
        candidate_set=_candidate_set(*tasks),
        source="unit_test_batch_matcher",
    )


class FakeProjectionService:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def run_activity_projection(
        self,
        db,
        *,
        activity_id,
        team_id,
        trigger_type,
        actor_id=None,
        activity_snapshot=None,
        commit=True,
    ):
        self.calls.append(
            {
                "activity_id": activity_id,
                "team_id": team_id,
                "trigger_type": trigger_type,
                "actor_id": actor_id,
                "activity_snapshot": activity_snapshot,
                "commit": commit,
            }
        )
        return FollowUpTaskProjectionResult(
            trigger_type=trigger_type,
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key=f"activity:{activity_id}",
            input_snapshot_hash="input-hash",
            projection_hash="projection-hash",
            projection_run_id=1,
            projection_run_status=FollowUpTaskProjectionStatus.SKIPPED,
            skip_reason="NO_NEXT_STEP",
        )


class FakeMatcher:
    def __init__(self, result: TaskReconciliationSemanticMatchResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    async def match_activity(self, db, *, team_id, activity_id, include_cross_owner=False):
        self.calls.append(
            {
                "team_id": team_id,
                "activity_id": activity_id,
                "include_cross_owner": include_cross_owner,
            }
        )
        return self.result


def _workflow(
    *,
    projection_service: FakeProjectionService,
    matcher: FakeMatcher,
    execution_service=None,
    confirmation_service=None,
) -> CustomerActivityPostCommitWorkflow:
    kwargs = {}
    if execution_service is not None:
        kwargs["execution_service"] = execution_service
    if confirmation_service is not None:
        kwargs["confirmation_service"] = confirmation_service
    return CustomerActivityPostCommitWorkflow(
        projection_service=projection_service,
        matcher=matcher,
        checkpointer=None,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_post_commit_workflow_projects_next_step_and_skips_retired_ai_reconciliation(db_session):
    historical_task = _create_open_task(db_session)
    projection_service = FakeProjectionService()
    matcher = FakeMatcher(_match_result(historical_task))
    workflow = _workflow(
        projection_service=projection_service,
        matcher=matcher,
    )

    state = await workflow.run(
        activity_id=190,
        team_id=1,
        expected_activity_revision=1,
        trigger_type="ACTIVITY_CREATED_DETERMINISTIC",
        actor_id="2",
    )

    db_session.refresh(historical_task)
    assert projection_service.calls[0]["activity_id"] == 190
    # CRM-332 retired background AI guess-fulfillment reconciliation & confirmation cases.
    assert matcher.calls == []
    assert historical_task.status == FollowUpTaskStatus.OPEN
    assert state["post_commit"]["automatic_task_transitions"] == []
    assert state["post_commit"]["confirmation_cases"] == []
    assert state["post_commit"]["confirmation_case_public_ids"] == []
    assert state["post_commit"]["needs_user_confirmation"] is False
    assert db_session.query(FollowUpTaskConfirmationCase).count() == 0
    assert db_session.query(FollowUpTaskConfirmationPromptDelivery).count() == 0
    event_names = [event["event"] for event in state["events"]]
    assert event_names[:2] == ["post_commit_workflow_started", "activity_loaded"]
    assert "next_step_projected" in event_names
    assert event_names[-1] == "post_commit_outcome_built"


@pytest.mark.asyncio
async def test_post_commit_workflow_projects_new_task_without_mutating_historical_tasks(db_session):
    activity = db_session.query(CustomerActivity).filter_by(id=190, team_id=1).one()
    activity.source_content = "今天已微信联系客户, 客户反馈项目正在走立项流程。"
    activity.summary = "已联系客户并取得立项流程进展。"
    activity.next_action = "下周三继续跟进立项流程"
    activity.next_follow_time = datetime(2026, 9, 2, 9, 0, 0)
    activity.occurred_at = datetime(2026, 8, 25, 10, 0, 0)
    historical_task = _create_open_task(
        db_session,
        title="继续跟进立项流程",
        task_hash="historical-project-approval-task",
    )
    db_session.commit()
    matcher = FakeMatcher(_no_match_result())
    workflow = _workflow(
        projection_service=follow_up_task_projection_service,
        matcher=matcher,
    )

    state = await workflow.run(
        activity_id=190,
        team_id=1,
        expected_activity_revision=1,
        trigger_type="ACTIVITY_CREATED_DETERMINISTIC",
        actor_id="2",
    )

    db_session.expire_all()
    projected_tasks = (
        db_session.query(FollowUpTask)
        .filter(
            FollowUpTask.team_id == 1,
            FollowUpTask.source_activity_id == 190,
        )
        .order_by(FollowUpTask.id.asc())
        .all()
    )
    assert len(projected_tasks) == 1
    assert projected_tasks[0].status == FollowUpTaskStatus.OPEN
    assert projected_tasks[0].title == "下周三继续跟进立项流程"
    assert db_session.get(FollowUpTask, historical_task.id).status == FollowUpTaskStatus.OPEN
    assert state["post_commit"]["automatic_task_transitions"] == []
    assert state["post_commit"]["needs_user_confirmation"] is False


@pytest.mark.asyncio
async def test_post_commit_workflow_fences_stale_revision_before_projection(db_session):
    projection_service = FakeProjectionService()
    workflow = _workflow(
        projection_service=projection_service,
        matcher=FakeMatcher(_no_match_result()),
    )
    activity = db_session.query(CustomerActivity).filter_by(id=190, team_id=1).one()
    activity.activity_revision = 2
    db_session.commit()

    state = await workflow.run(
        activity_id=190,
        team_id=1,
        expected_activity_revision=1,
        trigger_type="ACTIVITY_CREATED_DETERMINISTIC",
        actor_id="2",
    )

    assert projection_service.calls == []
    assert state["skip_reason"] == "SUPERSEDED_ACTIVITY_REVISION"
    assert any(event["event"] == "activity_revision_fenced" for event in state["events"])


@pytest.mark.asyncio
async def test_post_commit_workflow_preserves_activity_not_found_fence_reason(db_session):
    projection_service = FakeProjectionService()
    workflow = _workflow(
        projection_service=projection_service,
        matcher=FakeMatcher(_no_match_result()),
    )

    state = await workflow.run(
        activity_id=999999,
        team_id=1,
        expected_activity_revision=1,
        trigger_type="ACTIVITY_CREATED_DETERMINISTIC",
        actor_id="2",
    )

    assert projection_service.calls == []
    assert state["skip_reason"] == "ACTIVITY_NOT_FOUND"
    assert state["post_commit"]["needs_user_confirmation"] is False
