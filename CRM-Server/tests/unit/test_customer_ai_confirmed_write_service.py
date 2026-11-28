"""Confirmed AI-assisted CRM write service tests."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.models.ai_write_idempotency import AgentIdempotencyStatus
from app.services import customer_ai_confirmed_write_service as write_module
from app.services.customer_activity_post_commit_job_service import CustomerActivityPostCommitJobRequest
from app.services.customer_activity_write_service import CustomerActivityWriteResult
from app.services.customer_ai_confirmed_write_service import CustomerAIConfirmedWriteService


class _FakeIdempotencyCRUD:
    def __init__(self, record=None) -> None:
        self.record = record or SimpleNamespace(status=AgentIdempotencyStatus.PENDING, result_json=None)
        self.created = []
        self.updated = []

    def get_or_create(self, db, obj_in, *, commit=True):  # noqa: ANN001
        self.created.append({"obj_in": obj_in, "commit": commit})
        return self.record

    def get_by_action_key(self, db, team_id, user_id, action_key):  # noqa: ANN001
        return self.record

    def update(self, db, db_obj, obj_in, *, commit=True):  # noqa: ANN001
        self.updated.append({"obj_in": obj_in, "commit": commit})
        if obj_in.status is not None:
            db_obj.status = obj_in.status
        if obj_in.result_json is not None:
            db_obj.result_json = obj_in.result_json
        if obj_in.error_message is not None:
            db_obj.error_message = obj_in.error_message
        return db_obj


class _FakeActivityCRUD:
    def __init__(self) -> None:
        self.by_id = {}

    def get_by_id(self, db, activity_id, team_id=None):  # noqa: ANN001, ANN201
        return self.by_id.get(activity_id)


class _FakeActivityWriteService:
    def __init__(self, *, activity=None) -> None:
        self.activity = activity or SimpleNamespace(
            id=9001,
            customer_id=144,
            post_commit_revision=2,
            activity_kind="WECHAT_FOLLOW_UP",
            next_follow_time=None,
            next_action=None,
        )
        self.create_calls = []
        self.kick_calls = []

    def create_pending_from_form(self, db, *, before_commit=None, **kwargs):  # noqa: ANN001, ANN003
        self.create_calls.append(kwargs)
        result = CustomerActivityWriteResult(
            activity=self.activity,
            activity_revision=2,
            post_commit_job=CustomerActivityPostCommitJobRequest(job_public_id="pcj_exact", team_id=1),
        )
        if before_commit is not None:
            before_commit(result)
        return result

    def kick(self, result):  # noqa: ANN001
        self.kick_calls.append(result)


@pytest.mark.asyncio
async def test_confirmed_ai_write_uses_transactional_write_seam_and_persists_full_durable_snapshot(monkeypatch):
    fake_idempotency = _FakeIdempotencyCRUD()
    fake_write = _FakeActivityWriteService()
    monkeypatch.setattr(write_module, "business_now", lambda: datetime(2026, 8, 10, 0, 45, 25))

    result = await CustomerAIConfirmedWriteService(
        idempotency_crud=fake_idempotency,
        activity_write_service=fake_write,
    ).create_customer_activity(
        db=SimpleNamespace(),
        customer_id=144,
        customer_public_id="cus_144",
        team_id=1,
        user_id=1,
        content="等 2 个月后再找客户确认 CLI+Skill 使用情况",
        method="微信",
        next_action="确认 CLI+Skill 使用情况",
        next_follow_time_text="2 个月后",
        operator_name="Eddie",
    )

    assert result.activity.id == 9001
    assert result.next_follow_time_iso == "2026-10-10T09:00:00"
    created_payload = fake_write.create_calls[0]["obj_in"]
    assert created_payload.next_follow_time == datetime(2026, 10, 10, 9, 0, 0)
    assert created_payload.next_follow_time_source == "AI_EXTRACTED"
    assert fake_write.kick_calls == [result.durable_work]
    assert fake_idempotency.created[0]["commit"] is False
    update = fake_idempotency.updated[0]
    assert update["commit"] is False
    assert update["obj_in"].status == AgentIdempotencyStatus.SUCCESS
    snapshot = update["obj_in"].result_json
    assert snapshot["activity_revision"] == 2
    assert snapshot["post_commit_job_public_id"] == "pcj_exact"


@pytest.mark.asyncio
async def test_confirmed_ai_write_replays_exact_durable_metadata_without_recreating_or_kicking(monkeypatch):
    existing_activity = SimpleNamespace(
        id=9001,
        customer_id=144,
        post_commit_revision=2,
        activity_kind="WECHAT_FOLLOW_UP",
    )
    fake_record = SimpleNamespace(
        status=AgentIdempotencyStatus.SUCCESS,
        result_json={
            "activity_id": 9001,
            "activity_revision": 2,
            "post_commit_job_public_id": "pcj_exact",
            "next_follow_time": "2026-10-10T09:00:00",
        },
    )
    fake_idempotency = _FakeIdempotencyCRUD(fake_record)
    fake_activity = _FakeActivityCRUD()
    fake_activity.by_id[9001] = existing_activity
    fake_write = _FakeActivityWriteService(activity=existing_activity)
    monkeypatch.setattr(write_module, "business_now", lambda: datetime(2026, 8, 10, 0, 45, 25))

    result = await CustomerAIConfirmedWriteService(
        idempotency_crud=fake_idempotency,
        activity_crud=fake_activity,
        activity_write_service=fake_write,
    ).create_customer_activity(
        db=SimpleNamespace(),
        customer_id=144,
        customer_public_id="cus_144",
        team_id=1,
        user_id=1,
        content="等 2 个月后再找客户确认 CLI+Skill 使用情况",
        method="微信",
        next_action="确认 CLI+Skill 使用情况",
        next_follow_time_text="2 个月后",
    )

    assert result.activity is existing_activity
    assert result.idempotent_replay is True
    assert result.durable_work is not None
    assert result.durable_work.activity_revision == 2
    assert result.durable_work.post_commit_job.job_public_id == "pcj_exact"
    assert fake_write.create_calls == []
    assert fake_write.kick_calls == []
