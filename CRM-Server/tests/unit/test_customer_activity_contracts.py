"""Contract tests for the canonical customer-activity workflow vocabulary."""

from sqlalchemy import CheckConstraint

from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_post_commit_job import CustomerActivityPostCommitJob
from app.services.customer_activity_contracts import (
    CustomerActivityAIJobStatus,
    CustomerActivityEffectivenessStatus,
    CustomerActivityProcessingStatus,
    CustomerActivitySubmissionSource,
    CustomerActivitySuggestionJobStatus,
)


def test_agent_finalized_activity_contract_allows_score_free_submission() -> None:
    from app.schemas.customer_activity import CustomerActivityAgentFinalizedCreate

    payload = CustomerActivityAgentFinalizedCreate(
        activity_kind="PHONE_FOLLOW_UP",
        source_content="客户反馈下周安排技术评审",
    )

    assert payload.effectiveness_score is None
    assert payload.effectiveness_is_valid is None
    assert payload.effectiveness_reason is None

def test_activity_submission_sources_are_canonical_and_complete():
    assert {item.value for item in CustomerActivitySubmissionSource} == {
        "AGENT",
        "ASSISTANT_2",
        "FORM",
        "CUTOVER_MIGRATION",
    }


def test_activity_processing_and_effectiveness_statuses_are_canonical():
    assert {item.value for item in CustomerActivityProcessingStatus} == {
        "PENDING",
        "PROCESSING",
        "COMPLETED",
        "FAILED",
    }
    assert {item.value for item in CustomerActivityEffectivenessStatus} == {
        "PENDING",
        "GENERATING",
        "COMPLETED",
        "FAILED",
    }


def test_durable_activity_job_statuses_are_canonical():
    expected = {"QUEUED", "RUNNING", "RETRY_PENDING", "COMPLETED", "SKIPPED", "EXHAUSTED"}
    assert {item.value for item in CustomerActivityAIJobStatus} == expected
    assert {item.value for item in CustomerActivitySuggestionJobStatus} == expected


def test_activity_uses_canonical_revision_and_submission_contract():
    assert "activity_revision" in CustomerActivity.__table__.columns
    assert "post_commit_revision" not in CustomerActivity.__table__.columns
    assert CustomerActivity.__table__.columns.submission_source.default.arg == "FORM"
    assert CustomerActivity.__table__.columns.submission_id.nullable is True


def test_activity_and_job_tables_expose_status_constraints():
    activity_constraints = {
        constraint.sqltext.text
        for constraint in CustomerActivity.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }
    job_constraints = {
        constraint.sqltext.text
        for constraint in CustomerActivityPostCommitJob.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert any("processing_status" in text for text in activity_constraints)
    assert any("effectiveness_status" in text for text in activity_constraints)
    assert any("status" in text for text in job_constraints)
