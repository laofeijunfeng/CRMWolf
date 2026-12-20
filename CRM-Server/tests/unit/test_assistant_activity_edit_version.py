"""A2/A3: one authorized activity edit advances task authority by exactly one version."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import json

import pytest

from app.models.assistant_turn import AssistantTurn
from app.models.customer_activity import CustomerActivity
from app.services.assistant import turns
from app.services.assistant.task_state import load_authority, load_waiting

from tests.unit.test_assistant_confirmation_contract import (  # noqa: F401 -- shared fixture
    db as confirmation_db,
)
from tests.unit.test_assistant_confirmation_contract import persisted_temporal_confirmation

NEW_DATE = "2026-12-07"
NEW_WAIT = "2026-12-07T09:00:00"


async def _submit(session, factory, *, task, key, input_data):
    """Submit one persisted turn with the signed waiting action bound."""
    waiting = load_waiting(task)
    assert waiting is not None
    turn, accepted = turns.accept_submit(
        session,
        task=task,
        key=key,
        input_data=input_data,
        action_id=waiting.action_id,
        expected_version=waiting.expected_version,
    )
    if accepted:
        await turns.execute_turn(turn.id, factory=factory)
        session.expire_all()
        session.refresh(task)
    return turn, accepted


@pytest.mark.asyncio
async def test_request_edit_does_not_bump_version(confirmation_db, monkeypatch):
    """A2 part 1: opening the edit form only replaces the signed waiting action."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    before = task.version
    assert load_waiting(task).type == "CONFIRMATION"

    await _submit(
        session, factory, task=task, key="a2-open-edit",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )

    edit_waiting = load_waiting(task)
    assert edit_waiting.type == "CONFIRMATION_EDIT"
    assert edit_waiting.form_revision == 1
    assert task.version == before


@pytest.mark.asyncio
async def test_one_form_edit_advances_authority_version_by_exactly_one(confirmation_db, monkeypatch):
    """A2 part 2 / A3: one authorized form edit is exactly one authority advance."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)

    await _submit(
        session, factory, task=task, key="a3-open-edit",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    assert form.type == "CONFIRMATION_EDIT"
    version_before_edit = task.version
    old_fingerprint = load_authority(task).frozen_activity_command["fingerprint"]

    await _submit(
        session, factory, task=task, key="a3-submit-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": NEW_DATE}, "form_revision": form.form_revision,
        },
    )

    current = load_waiting(task)
    command = load_authority(task).frozen_activity_command
    assert current.type == "CONFIRMATION"
    assert command["next_follow_time"] == NEW_WAIT
    assert task.version == version_before_edit + 1, (
        f"one edit advanced {version_before_edit} -> {task.version} "
        f"(delta {task.version - version_before_edit}); expected +1"
    )
    assert current.expected_version == task.version
    assert command["fingerprint"] != old_fingerprint
    assert command["source_segments"][0] == original
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_stale_signed_card_after_edit_is_rejected(confirmation_db, monkeypatch):
    """A3: the pre-edit action id and version are no longer accepted."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    stale = load_waiting(task)

    await _submit(
        session, factory, task=task, key="a3-stale-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    await _submit(
        session, factory, task=task, key="a3-stale-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": NEW_DATE}, "form_revision": form.form_revision,
        },
    )

    with pytest.raises(turns.AssistantStateConflict):
        turns.accept_submit(
            session,
            task=task, key="a3-stale-confirm",
            input_data={"kind": "confirm", "text": None, "choice": "confirm"},
            action_id=stale.action_id,
            expected_version=stale.expected_version,
        )


@pytest.mark.asyncio
async def test_replayed_edit_request_neither_rescores_nor_advances_again(confirmation_db, monkeypatch):
    """A3: replaying one request key is idempotent and does not re-run the gate."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)

    await _submit(
        session, factory, task=task, key="a3-replay-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    turn, accepted = turns.accept_submit(
        session,
        task=task, key="a3-replay-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": NEW_DATE}, "form_revision": form.form_revision,
        },
        action_id=form.action_id,
        expected_version=form.expected_version,
    )
    assert accepted
    await turns.execute_turn(turn.id, factory=factory)
    session.expire_all()
    session.refresh(task)
    settled_version = task.version
    gate_calls = len(gate.calls)
    turn_count = session.query(AssistantTurn).filter_by(task_id=task.id).count()

    replay, accepted = turns.accept_submit(
        session,
        task=task, key="a3-replay-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": NEW_DATE}, "form_revision": form.form_revision,
        },
        action_id=form.action_id,
        expected_version=form.expected_version,
    )
    assert not accepted and replay.id == turn.id
    await turns.execute_turn(replay.id, factory=factory)
    session.expire_all()
    session.refresh(task)

    assert task.version == settled_version
    assert len(gate.calls) == gate_calls
    assert session.query(AssistantTurn).filter_by(task_id=task.id).count() == turn_count
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_no_op_edit_keeps_version_and_restores_read_only_card(confirmation_db, monkeypatch):
    """An edit that changes nothing must not advance the authority."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)

    await _submit(
        session, factory, task=task, key="a3-noop-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    version_before = task.version
    fingerprint_before = load_authority(task).frozen_activity_command["fingerprint"]
    unchanged = load_authority(task).frozen_activity_command["next_follow_time"][:10]

    await _submit(
        session, factory, task=task, key="a3-noop-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": unchanged}, "form_revision": form.form_revision,
        },
    )

    restored = load_waiting(task)
    assert restored.type == "CONFIRMATION"
    assert task.version == version_before
    assert load_authority(task).frozen_activity_command["fingerprint"] == fingerprint_before


@pytest.mark.asyncio
async def test_superseded_command_cannot_commit_or_write(confirmation_db, monkeypatch):
    """The old frozen command is replaced, and no CRM row appears from the edit."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    stale = load_waiting(task)
    stale_command = json.loads(json.dumps(load_authority(task).frozen_activity_command))

    await _submit(
        session, factory, task=task, key="a3-supersede-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    await _submit(
        session, factory, task=task, key="a3-supersede-edit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": NEW_DATE}, "form_revision": form.form_revision,
        },
    )

    assert stale_command["fingerprint"] != load_authority(task).frozen_activity_command["fingerprint"]
    with pytest.raises(turns.AssistantStateConflict):
        turns.accept_submit(
            session,
            task=task, key="a3-supersede-confirm",
            input_data={"kind": "confirm", "text": None, "choice": "confirm"},
            action_id=stale.action_id,
            expected_version=stale.expected_version,
        )
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_cancelled_activity_edit_keeps_the_version(confirmation_db, monkeypatch):
    """Cancelling the edit form returns the original card without advancing authority."""
    session, factory, _permissions = confirmation_db
    task, coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    fingerprint = load_authority(task).frozen_activity_command["fingerprint"]
    version_before = task.version

    await _submit(
        session, factory, task=task, key="a2-cancel-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    await _submit(
        session, factory, task=task, key="a2-cancel-submit",
        input_data={
            "kind": "submit_form", "choice": "cancel", "text": None, "form_revision": form.form_revision,
        },
    )
    assert coordinator is not None

    restored = load_waiting(task)
    assert restored.type == "CONFIRMATION" and restored.field == "activity_write"
    assert task.version == version_before
    assert load_authority(task).frozen_activity_command["fingerprint"] == fingerprint
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_reject_reason_is_recorded_in_the_action_log(confirmation_db, monkeypatch):
    """W1-3: the optional closed reject reason is feedback for the quality gate."""
    from app.models.assistant import AssistantAction

    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)

    await _submit(
        session, factory, task=task, key="reject-with-reason",
        input_data={"kind": "confirm", "text": None, "choice": "reject", "reason": "wrong_content"},
    )

    action = session.query(AssistantAction).filter_by(action="reject_confirmation").one()
    assert action.result_json == {"reason": "wrong_content"}
    assert load_waiting(task) is None
    assert load_authority(task).frozen_activity_command is None
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_invalid_edit_form_keeps_the_typed_values_and_names_the_field(confirmation_db, monkeypatch):
    """A rejected edit re-opens the form with what the user typed, labelled in Chinese."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)

    await _submit(
        session, factory, task=task, key="a2-invalid-open",
        input_data={"kind": "request_edit", "text": None, "choice": None},
    )
    form = load_waiting(task)
    version_before = task.version
    invalid = "不是日期"

    await _submit(
        session, factory, task=task, key="a2-invalid-submit",
        input_data={
            "kind": "submit_form", "text": None, "choice": None,
            "values": {"next_follow_time": invalid}, "form_revision": form.form_revision,
        },
    )

    reopened = load_waiting(task)
    assert reopened.type == "CONFIRMATION_EDIT" and reopened.form_revision == form.form_revision + 1
    assert task.version == version_before
    fields = {field["key"]: field for field in reopened.form_fields}
    assert fields["next_follow_time"]["default_value"] == invalid
    assert fields["next_follow_time"]["error_message"] == "下次跟进时间：请输入有效的日期或日期时间。"
    assert fields["summary"]["error_message"] is None
    assert session.query(CustomerActivity).count() == 0


def _all_kinds():
    from app.services.assistant.activity_channel import FOLLOW_UP_KINDS, MEETING_KINDS

    return (*FOLLOW_UP_KINDS, *MEETING_KINDS)


def _metadata_input(choice, form_revision):
    return {"kind": "revise_confirmation_metadata", "text": None, "choice": choice, "form_revision": form_revision}


@pytest.mark.asyncio
async def test_inline_kind_edit_keeps_content_and_re_signs_without_the_model(confirmation_db, monkeypatch):
    """Same-family metadata edit swaps only the kind: no structuring, no re-score, new signature."""
    from app.models.assistant import AssistantAction
    from app.services.assistant.activity_channel import MEETING_KINDS

    session, factory, _permissions = confirmation_db
    task, coordinator, gate, _original = await persisted_temporal_confirmation(
        confirmation_db, monkeypatch, channel_options=_all_kinds()
    )

    async def no_model(*_args, **_kwargs):
        raise AssertionError("metadata edit must not call the model")

    monkeypatch.setattr(coordinator._structurer, "structure", no_model)
    waiting = load_waiting(task)
    before = json.loads(json.dumps(load_authority(task).frozen_activity_command))
    choice = next(
        kind for kind in before["channel_options"]
        if kind != before["activity_kind"] and kind not in MEETING_KINDS
    )
    gate_calls = len(gate.calls)

    await _submit(
        session, factory, task=task, key="meta-kind", input_data=_metadata_input(choice, waiting.form_revision)
    )

    after = load_authority(task).frozen_activity_command
    current = load_waiting(task)
    assert after["activity_kind"] == choice
    kept = ("summary", "score", "next_action", "next_follow_time", "source_segments")
    assert {key: after[key] for key in kept} == {key: before[key] for key in kept}
    assert after["fingerprint"] != before["fingerprint"]
    assert len(gate.calls) == gate_calls
    assert current.type == "CONFIRMATION"
    assert current.form_revision not in (None, waiting.form_revision)
    assert current.expected_version == task.version
    action = session.query(AssistantAction).filter_by(action="revise_confirmation_metadata").one()
    assert action.result_json["metadata_only"] is True
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_inline_kind_edit_against_a_stale_card_is_refused(confirmation_db, monkeypatch):
    session, _factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(
        confirmation_db, monkeypatch, channel_options=_all_kinds()
    )
    waiting = load_waiting(task)
    command = load_authority(task).frozen_activity_command
    choice = next(kind for kind in command["channel_options"] if kind != command["activity_kind"])

    with pytest.raises(turns.AssistantStateConflict, match="确认卡已变化"):
        turns.accept_submit(
            session, task=task, key="meta-stale", input_data=_metadata_input(choice, waiting.form_revision - 1),
            action_id=waiting.action_id, expected_version=waiting.expected_version,
        )


@pytest.mark.asyncio
async def test_inline_kind_edit_cannot_cross_into_meetings(confirmation_db, monkeypatch):
    """Meeting and follow-up content differ; crossing the family is a content edit, refused at both layers."""
    from app.services.assistant.activity_channel import MEETING_KINDS
    from app.services.assistant.confirmation import revise_frozen_activity_kind

    session, _factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(
        confirmation_db, monkeypatch, channel_options=_all_kinds()
    )
    waiting = load_waiting(task)
    command = load_authority(task).frozen_activity_command
    meeting = next(kind for kind in command["channel_options"] if kind in MEETING_KINDS)

    # 「修改内容」 is retired: the way to cross the family is to say the change in a sentence.
    with pytest.raises(turns.AssistantStateConflict, match="取消后重新说一次"):
        turns.accept_submit(
            session, task=task, key="meta-cross", input_data=_metadata_input(meeting, waiting.form_revision),
            action_id=waiting.action_id, expected_version=waiting.expected_version,
        )
    with pytest.raises(ValueError, match="family"):
        revise_frozen_activity_kind(session, task, meeting, metadata_only=True)
    assert load_authority(task).frozen_activity_command["activity_kind"] == command["activity_kind"]


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "revise_confirmation_metadata", "choice": "PHONE_FOLLOW_UP"},
        {"kind": "revise_confirmation_metadata", "form_revision": 3},
        {"kind": "revise_confirmation_metadata", "choice": "PHONE_FOLLOW_UP", "form_revision": 3, "text": "电话"},
        {"kind": "revise_activity_kind", "choice": "PHONE_FOLLOW_UP", "form_revision": 3},
    ],
)
def test_inline_kind_edit_request_carries_exactly_a_kind_and_the_card_revision(fields):
    from pydantic import ValidationError

    from app.schemas.assistant import SubmitInputRequest

    SubmitInputRequest(
        kind="revise_confirmation_metadata", choice="PHONE_FOLLOW_UP", form_revision=3, client_request_id="meta-ok-1"
    )
    with pytest.raises(ValidationError):
        SubmitInputRequest(client_request_id="meta-bad-1", **fields)


async def test_only_form_and_confirmation_waits_carry_a_form_revision(confirmation_db, monkeypatch):
    from pydantic import ValidationError

    from app.services.assistant.contracts import FORM_WAITING_TYPES, TaskWaiting

    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    confirmation = load_waiting(task).model_dump(mode="json")
    # Snapshots issued before the confirmation CAS existed stay readable; issued ones round-trip.
    assert TaskWaiting.model_validate({**confirmation, "form_revision": None}).form_revision is None
    assert TaskWaiting.model_validate({**confirmation, "form_revision": 3}).form_revision == 3

    base = {"field": "entity:customer_create", "question_id": "q1", "prompt": "填写"}
    for waiting_type in FORM_WAITING_TYPES:
        assert TaskWaiting(type=waiting_type, form_revision=0, **base).form_revision == 0
        with pytest.raises(ValidationError, match="form_revision is required"):
            TaskWaiting(type=waiting_type, **base)
    for waiting_type in ("FIELD", "ACTIVITY_KIND", "OBJECT_SELECTION"):
        with pytest.raises(ValidationError, match="only valid on form and confirmation"):
            TaskWaiting(type=waiting_type, form_revision=0, **base)
