from __future__ import annotations

from contextlib import nullcontext
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest

from app.services.customer_activity_ai_job_service import CustomerActivityAIJobRequest
from app.services.customer_enrichment_contracts import CustomerEnrichmentJobRequest
from app.services.customer_lifecycle_post_commit_coordinator import (
    CustomerLifecyclePostCommitCoordinator,
    CustomerLifecyclePostCommitWork,
)


class FakeDb:
    def __init__(self) -> None:
        self.savepoints = 0
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def begin_nested(self):
        self.savepoints += 1
        return nullcontext()

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class FakeJobService:
    def __init__(self, *, ensure_error=None, kick_error=None) -> None:
        self.ensure_error = ensure_error
        self.kick_error = kick_error
        self.ensure_calls: list[dict[str, object]] = []
        self.kick_calls: list[str] = []
        self.job = SimpleNamespace(public_id="cej_1")

    def ensure(self, db, **kwargs):
        self.ensure_calls.append(kwargs)
        if self.ensure_error is not None:
            raise self.ensure_error
        return self.job

    def kick(self, request) -> None:
        self.kick_calls.append(request.job_public_id)
        if self.kick_error is not None:
            raise self.kick_error


class FakeActivityAIJobService:
    def __init__(self, *, requests=(), enqueue_error=None, kick_error=None) -> None:
        self.requests = tuple(requests)
        self.enqueue_error = enqueue_error
        self.kick_error = kick_error
        self.enqueue_calls: list[dict[str, int]] = []
        self.kick_calls: list[str] = []

    def enqueue_pending_migrated_for_customer(self, db, *, team_id: int, customer_id: int):
        self.enqueue_calls.append({"team_id": team_id, "customer_id": customer_id})
        if self.enqueue_error is not None:
            raise self.enqueue_error
        return self.requests

    def kick(self, request) -> None:
        self.kick_calls.append(request.job_public_id)
        if self.kick_error is not None:
            raise self.kick_error


def _customer(*, industry):
    return SimpleNamespace(id=101, team_id=2, industry=industry, version=1)


def _coordinator(
    *,
    job_error=None,
    enrichment_kick_error=None,
    migrated_ai_requests=(),
    migrated_ai_enqueue_error=None,
    migrated_ai_kick_error=None,
    session_factory=None,
):
    job_service = FakeJobService(ensure_error=job_error, kick_error=enrichment_kick_error)
    activity_ai_job_service = FakeActivityAIJobService(
        requests=migrated_ai_requests,
        enqueue_error=migrated_ai_enqueue_error,
        kick_error=migrated_ai_kick_error,
    )
    coordinator = CustomerLifecyclePostCommitCoordinator(
        job_service=job_service,
        activity_ai_job_service=activity_ai_job_service,
        session_factory=session_factory or FakeDb,
        settle_seconds=5,
        profile_gate_max_seconds=30,
        max_attempts=3,
    )
    return coordinator, SimpleNamespace(
        job_service=job_service,
        activity_ai_job_service=activity_ai_job_service,
    )


def _work_with_both_requests() -> CustomerLifecyclePostCommitWork:
    return CustomerLifecyclePostCommitWork(
        enrichment_request=CustomerEnrichmentJobRequest(team_id=2, job_public_id="cej_1"),
        migrated_activity_ai_jobs=(CustomerActivityAIJobRequest(job_public_id="aaj_1", team_id=2),),
        warnings=(),
    )


def test_work_is_frozen():
    work = _work_with_both_requests()

    with pytest.raises(FrozenInstanceError):
        work.warnings = ("changed",)


def test_prepare_registers_enrichment_for_null_industry():
    coordinator, fakes = _coordinator()
    work = coordinator.prepare_in_transaction(
        FakeDb(),
        customer=_customer(industry=None),
        actor_id="9",
        trigger_type="customer_created",
    )

    assert work.enrichment_request.job_public_id == "cej_1"
    assert fakes.job_service.ensure_calls[0]["purpose"] == "INITIAL_CREATION"


@pytest.mark.parametrize("industry", ["", "   \t"])
def test_prepare_registers_enrichment_for_blank_industry(industry):
    coordinator, fakes = _coordinator()

    work = coordinator.prepare_in_transaction(
        FakeDb(),
        customer=_customer(industry=industry),
        actor_id="9",
        trigger_type="customer_created",
    )

    assert work.enrichment_request.job_public_id == "cej_1"
    assert len(fakes.job_service.ensure_calls) == 1

@pytest.mark.parametrize("industry", ["", "   \t"])
def test_enqueue_after_commit_registers_enrichment_for_blank_industry(industry):
    sessions: list[FakeDb] = []

    def session_factory():
        session = FakeDb()
        sessions.append(session)
        return session

    coordinator, fakes = _coordinator(session_factory=session_factory)

    work = coordinator.enqueue_after_commit(
        customer=_customer(industry=industry),
        actor_id="9",
        trigger_type="customer_created",
    )

    assert work.enrichment_request.job_public_id == "cej_1"
    assert len(fakes.job_service.ensure_calls) == 1
    assert sessions[0].commits == 1

def test_prepare_skips_enrichment_when_industry_already_filled():
    coordinator, fakes = _coordinator()
    work = coordinator.prepare_in_transaction(
        FakeDb(), customer=_customer(industry="finance"), actor_id="9", trigger_type="customer_created"
    )

    assert work.enrichment_request is None
    assert fakes.job_service.ensure_calls == []


def test_prepare_isolates_job_registration_failure():
    coordinator, _ = _coordinator(job_error=RuntimeError("job store down"))
    db = FakeDb()
    work = coordinator.prepare_in_transaction(
        db, customer=_customer(industry=None), actor_id="9", trigger_type="customer_created"
    )

    assert work.enrichment_request is None
    assert "job store down" in work.warnings[0]
    assert db.savepoints == 1


def test_repeated_prepare_reuses_same_job():
    coordinator, fakes = _coordinator()
    first = coordinator.prepare_in_transaction(
        FakeDb(), customer=_customer(industry=None), actor_id="9", trigger_type="customer_created"
    )
    second = coordinator.prepare_in_transaction(
        FakeDb(), customer=_customer(industry=None), actor_id="9", trigger_type="customer_created"
    )

    assert first.enrichment_request.job_public_id == second.enrichment_request.job_public_id
    assert len(fakes.job_service.ensure_calls) == 2


def test_enqueue_after_commit_uses_short_session_for_enrichment_receipt():
    sessions: list[FakeDb] = []

    def session_factory():
        session = FakeDb()
        sessions.append(session)
        return session

    coordinator, fakes = _coordinator(session_factory=session_factory)
    work = coordinator.enqueue_after_commit(
        customer=_customer(industry=None),
        actor_id="9",
        trigger_type="customer_converted_from_lead",
        source_lead_id=44,
    )

    assert work.enrichment_request.job_public_id == "cej_1"
    assert sessions[0].commits == 1
    assert sessions[0].closed is True


def test_enqueue_after_commit_converts_session_factory_failure_to_warning():
    def fail_session_factory():
        raise RuntimeError("session unavailable")

    coordinator, _ = _coordinator(session_factory=fail_session_factory)

    work = coordinator.enqueue_after_commit(
        customer=_customer(industry=None),
        actor_id="9",
        trigger_type="customer_created",
    )

    assert work.enrichment_request is None
    assert any("session unavailable" in warning for warning in work.warnings)


def test_kick_attempts_both_workers_and_returns_warnings():
    coordinator, fakes = _coordinator(enrichment_kick_error=RuntimeError("enrichment down"))

    warnings = coordinator.kick(_work_with_both_requests())

    assert fakes.job_service.kick_calls == ["cej_1"]
    assert fakes.activity_ai_job_service.kick_calls == ["aaj_1"]
    assert any("enrichment down" in item for item in warnings)


def test_kick_never_raises_when_both_workers_fail():
    coordinator, _ = _coordinator(
        enrichment_kick_error=RuntimeError("enrichment down"),
        migrated_ai_kick_error=RuntimeError("activity ai down"),
    )

    warnings = coordinator.kick(_work_with_both_requests())

    assert any("enrichment down" in item for item in warnings)
    assert any("activity ai down" in item for item in warnings)


def test_prepare_and_kick_enqueues_migrated_activity_ai_jobs_for_lead_conversion():
    from app.services.customer_activity_ai_job_service import CustomerActivityAIJobRequest

    ai_req = CustomerActivityAIJobRequest(job_public_id="aaj_1", team_id=2)
    coordinator, fakes = _coordinator(migrated_ai_requests=(ai_req,))

    work = coordinator.prepare_in_transaction(
        FakeDb(),
        customer=_customer(industry="finance"),
        actor_id="9",
        trigger_type="customer_converted_from_lead",
        source_lead_id=44,
    )

    assert work.migrated_activity_ai_jobs == (ai_req,)
    assert fakes.activity_ai_job_service.enqueue_calls == [{"team_id": 2, "customer_id": 101}]

    warnings = coordinator.kick(work)
    assert warnings == ()
    assert fakes.activity_ai_job_service.kick_calls == ["aaj_1"]
