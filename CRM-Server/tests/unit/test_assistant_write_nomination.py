
"""CRM-296 at the public seam: the model nominates one write capability; the server adjudicates and opens its task."""
# ruff: noqa: F811 -- the shared confirmation fixture is imported under its fixture name
# ruff: noqa: RUF001 -- The tests use the exact Chinese UI copy.


from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch

from app.crud import assistant_conversation as crud
from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_conversation import AssistantConversationEntry
from app.models.assistant_turn import AssistantTurn
from app.models.customer_activity import CustomerActivity
from app.schemas.assistant import SubmitInputRequest
from app.services.agent.ui.schemas import AgentUIEnvelope, InteractionBlock, ProcessBlock
from app.services.assistant import conversation as conversation_module
from app.services.assistant import turns
from app.services.assistant.activity_marks import edit_fields, marks_for_waiting
from app.services.assistant.contracts import TaskDraft, TaskWaiting
from app.services.assistant.coordinator import AssistantCoordinator, AssistantInput
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.composer import compose_text_block
from app.services.assistant.loop.contracts import (
    AnswerWaitCall,
    CannotAnswer,
    LoopAnswer,
    LoopNominationRoot,
    LoopResult,
    NominateWriteCall,
    nomination_from_flat,
)
from app.services.assistant.presentation import task_view
from app.services.assistant.real_writer import RealActivityWriter
from app.services.assistant.task_state import TaskUpdate, apply_task_update, load_authority, load_waiting
from app.services.assistant.ui_projection import project_assistant_message
from app.services.assistant.write_catalogue import capability_for, write_capabilities
from app.utils.time import business_now
from tests.unit.test_assistant_confirmation_contract import db as confirmation_db  # noqa: F401 -- shared fixture
from tests.unit.test_assistant_confirmation_contract import persisted_temporal_confirmation, prepared
from tests.unit.test_assistant_loop import _aggregate_call, _FakeTools, _RecordingTransport
from tests.unit.test_assistant_multi_conversation import (
    PROMPT,
    Loop,
    answered,
    loop_service,
    nominated,
    text,
)

# The shared in-memory database fixtures and their stubs live next to the conversation and loop seam tests.
pytest_plugins = ("tests.unit.test_assistant_conversation", "tests.unit.test_assistant_loop")

# ----------------------------------------------------------------- the contract


def _nomination(wire: dict[str, object]):
    """The wire object as the runner receives it: the flat shape, then the typed nomination."""

    return nomination_from_flat(LoopNominationRoot.model_validate(wire).root)


def test_the_nomination_contract_names_one_capability_and_no_longer_hands_off() -> None:
    nominated_write = _nomination({"action": "nominate_write", "capability": "activity"})
    assert isinstance(nominated_write, NominateWriteCall) and nominated_write.capability == "activity"
    answer = _nomination({"action": "answer", "text": "上周聊到 POC。", "capability": "activity"})
    assert isinstance(answer, LoopAnswer) and answer.capability == "activity"
    assert _nomination({"action": "answer", "text": "上周聊到 POC。"}).capability is None
    # The model names a capability and nothing else: no field values, no score, no object reference.
    for wire in (
        {"action": "nominate_write"},
        {"action": "nominate_write", "capability": "   "},
        {"action": "nominate_write", "capability": "activity", "fields": {"summary": "模型不该带的字段值"}},
        {"action": "handoff_write"},
    ):
        with pytest.raises(ValidationError):
            _nomination(wire)
    with pytest.raises(ValidationError):
        LoopResult.model_validate({"kind": "handoff_write"})


def test_one_sentence_correcting_several_fields_needs_a_quote_per_field() -> None:
    def wait_answer(**extra: object):
        return _nomination({"action": "answer_wait", "target_wait_id": "ast_x", **extra})

    both = wait_answer(answer_kind="correction", corrections=[
        {"field": "next_follow_time", "value": "12-07", "quote": "12月7日"},
        {"field": "next_action", "value": "发方案", "quote": "下周三前给方案"},
    ])
    assert isinstance(both, AnswerWaitCall) and [item.field for item in both.corrections] == [
        "next_follow_time", "next_action",
    ]
    assert isinstance(
        wait_answer(answer_kind="correction", field="summary", value="改后的摘要", quote="改后的摘要"),
        AnswerWaitCall,
    ), "the single-field shape an older client may still send stays valid"
    for broken in (
        {"answer_kind": "correction", "corrections": []},
        {"answer_kind": "correction", "quote": "12月7日"},
        {"answer_kind": "correction", "corrections": [{"field": " ", "value": "x", "quote": "12月7日"}]},
        {"answer_kind": "correction", "field": "next_action", "value": "x", "quote": "12月7日",
         "corrections": [{"field": "summary", "value": "y", "quote": "12月7日"}]},
        {"answer_kind": "correction", "corrections": [
            {"field": f"f{index}", "value": "x", "quote": "12月7日"} for index in range(7)
        ]},
    ):
        with pytest.raises(ValidationError):
            wait_answer(**broken)


def test_an_unopened_write_points_at_a_closed_list_of_pages() -> None:
    pointed = _nomination({"action": "cannot_answer", "reason": "unsupported_combination", "page": "contracts"})
    assert isinstance(pointed, CannotAnswer) and pointed.page == "contracts"
    with pytest.raises(ValidationError):
        _nomination({"action": "cannot_answer", "reason": "unsupported_combination", "page": "payroll"})


def test_the_write_catalogue_lists_only_what_the_role_may_start() -> None:
    keys = {item["key"] for item in write_capabilities(["customer:view:own"])}
    assert {"activity", "activity_from_image", "contact_create"} <= keys
    assert not {"customer_create", "opportunity_create", "invoice_title_create"} & keys
    assert capability_for("customer_activity") is None, "the old handoff kind is not a capability key"


# ----------------------------------------------------------------- the loop


async def _run(fake_db, nominations: list[object], **context) -> LoopResult:
    runner = runner_module.QueryLoopRunner(transport=_RecordingTransport(nominations), data_tools=_FakeTools())
    return await runner.run(
        fake_db,
        team_id=1,
        user_id=1,
        conversation_id=1,
        question="帮我记一条今天的沟通",
        permission_codes=frozenset({"payment:view:own"}),
        authorization=None,
        wait=None,
        entry_public_id="acm_nominate",
        **context,
    )


@pytest.mark.asyncio
async def test_a_pure_record_nomination_is_accepted_without_a_read_first(fake_db) -> None:
    result = await _run(fake_db, [{"action": "nominate_write", "capability": "activity"}])

    assert result.kind == "nominate_write" and result.read_only is False
    assert result.write_nomination == {"capability": "activity"}
    step = result.trace[0]
    assert step.title == "提名写入" and step.status == "COMPLETED"


@pytest.mark.asyncio
async def test_a_read_then_record_answer_carries_the_nomination_on_the_same_answer(fake_db) -> None:
    result = await _run(fake_db, [
        {"action": "call_tools", "calls": [_aggregate_call()]},
        {"action": "answer", "text": "本期回款如下。下面是整理好的沟通，确认后才会写入。", "capability": "activity"},
    ])

    assert result.kind == "answer" and result.write_nomination == {"capability": "activity"}
    assert any(block.type == "metric_group" for block in result.blocks)


@pytest.mark.asyncio
async def test_a_record_on_an_answer_needs_one_successful_read_first(fake_db) -> None:
    result = await _run(fake_db, [
        {"action": "answer", "text": "什么都没查就记录。", "capability": "activity"},
        {"action": "nominate_write", "capability": "activity"},
    ])

    assert result.kind == "nominate_write", "the rejected answer is not returned; the next step is judged afresh"
    rejected = result.trace[0]
    assert rejected.status == "FAILED" and rejected.rejected is True and "先查再写" in (rejected.description or "")
    assert len(result.process_steps) == 2, "a rejected nomination is one spent step"


@pytest.mark.parametrize(
    ("capability", "code", "reason"),
    [
        ("activity", "READ_ONLY_TURN", "这一轮只开放只读回答"),
        ("opportunity_create", "ROLE_DENIED", "不在当前账号可用的写入能力目录里"),
        ("not_a_capability", "UNKNOWN_CAPABILITY", "不在当前账号可用的写入能力目录里"),
    ],
)
@pytest.mark.asyncio
async def test_a_nomination_outside_what_the_server_allows_is_rejected_and_counted(
    fake_db, capability, code, reason
) -> None:
    context = {"allow_write": False} if capability == "activity" else {}
    result = await _run(fake_db, [{"action": "nominate_write", "capability": capability}], **context)

    assert result.write_nomination is None
    rejected = result.trace[0]
    # The record keeps why (one fixed category per cause) as well as the sentence the model reads.
    assert rejected.rejected is True and rejected.rejection_code == code
    assert reason in (rejected.description or "")
    assert rejected.model_dump(mode="json")["rejection_code"] == code


@pytest.mark.asyncio
async def test_an_unopened_write_points_at_its_page_with_the_servers_copy(fake_db) -> None:
    result = await _run(fake_db, [
        {"action": "cannot_answer", "reason": "unsupported_combination", "missing": "修改合同", "page": "contracts"},
    ])

    assert result.page_target == "contracts" and result.links[0]["page"] == "contracts"
    assert result.blocks[0].title == "请到对应页面处理"
    # The page and what cannot be done here, nothing else: no list of what the assistant can do (ADR 0011 §1).
    assert result.text == "这件事这里不能直接完成：新建合同请到合同管理。"


@pytest.mark.asyncio
async def test_an_edit_of_an_existing_opportunity_points_at_the_opportunities_page(fake_db) -> None:
    result = await _run(fake_db, [
        {
            "action": "cannot_answer", "reason": "unsupported_combination", "missing": "修改商机",
            "page": "opportunities",
        },
    ])

    assert result.page_target == "opportunities" and result.links[0] == {"page": "opportunities", "label": "商机管理"}
    assert result.text == "这件事这里不能直接完成：修改或推进商机请到商机管理。"


# --------------------------------------------------------- the conversation


@pytest.mark.parametrize(
    ("key", "kind", "permission"),
    [
        ("activity", "customer_activity", None),
        ("contact_create", "contact_create", None),
        ("contact_supplement", "contact_supplement", None),
        ("invoice_title_create", "invoice_title_create", "invoice:title:create"),
        ("deployment_create", "deployment_create", None),
        ("customer_create", "customer_create", "customer:create"),
        ("opportunity_create", "opportunity_create", "opportunity:create"),
    ],
)
@pytest.mark.asyncio
async def test_each_nominated_capability_opens_exactly_one_task_of_its_kind(db, monkeypatch, key, kind, permission):
    # The role catalogue is the server's, not the model's: a capability the role may not start opens nothing.
    granted = [SimpleNamespace(code="customer:view:all"), SimpleNamespace(code="customer:follow_up:own")]
    if permission is not None:
        granted.append(SimpleNamespace(code=permission))
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions", lambda *_args, **_kwargs: list(granted)
    )
    service = loop_service(Loop(nominated(key)))
    state = service.open(db, team_id=1, user_id=2)

    reply = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "存一下这条资料", f"open-{key}"))

    assert reply.submission is not None
    task = db.query(AssistantTask).filter_by(public_id=reply.submission.task_public_id).one()
    assert (task.task_kind, task.status) == (kind, "ACTIVE")
    assert db.query(AssistantTask).count() == 1 and db.query(AssistantTurn).count() == 1


@pytest.mark.asyncio
async def test_a_capability_the_role_may_not_start_opens_nothing_even_if_the_loop_let_it_through(db):
    service = loop_service(Loop(nominated("opportunity_create")))
    state = service.open(db, team_id=1, user_id=2)

    reply = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, "给睿狐科技建个商机", "no-create-permission")
    )

    assert reply.submission is None and db.query(AssistantTask).count() == 0
    refused = reply.conversation.messages[-1].text
    # The refusal names the capability, says nothing was written and says who to ask.
    assert "商机" in refused and "的权限；这次没有开任务，也没有写入" in refused
    assert "请联系管理员开通" in refused


@pytest.mark.asyncio
async def test_a_screenshot_nomination_asks_record_or_profile_on_its_own_task(db):
    service = loop_service(Loop(nominated("activity_from_image")))
    state = service.open(db, team_id=1, user_id=2)

    reply = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "帮我看看这张截图", "open-image"))

    assert reply.submission is None
    task = db.query(AssistantTask).one()
    waiting = load_waiting(task)
    assert waiting is not None and task.task_kind == "customer_activity"
    card = next(b for b in reply.conversation.messages[-1].ui.blocks if isinstance(b, InteractionBlock))
    assert card.state == "ACTIVE" and reply.conversation.messages[-1].task.public_id == task.public_id


@pytest.mark.asyncio
async def test_the_task_flow_budget_starts_when_the_nomination_is_accepted(db, monkeypatch):
    """ADR 0011 §2: 180 s from the acceptance, so the loop's own seconds are never spent on organizing."""

    from app.services.assistant import conversation as conversation_module
    from app.services.assistant.failure_contract import ATTEMPT_DEADLINE_SECONDS

    # The nomination is accepted a minute after the sentence arrived.
    accepted_at = business_now() + timedelta(seconds=60)
    monkeypatch.setattr(conversation_module, "business_now", lambda: accepted_at)
    service = loop_service(Loop(nominated()))
    state = service.open(db, team_id=1, user_id=2)

    reply = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "记一条沟通", "budget-start"))

    entry = db.query(AssistantConversationEntry).one()
    turn = db.query(AssistantTurn).filter_by(public_id=reply.submission.turn_id).one()
    deadline = datetime.fromisoformat(cast("str", turn.input_json["prepared_metadata"]["root_deadline"]))
    assert deadline == accepted_at + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
    assert deadline - entry.created_time > timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)


@pytest.mark.asyncio
async def test_a_lease_recovered_resend_reuses_the_stored_nomination_and_never_asks_the_model_again(db):
    """The accepted nomination is durable: a re-run that could get a different answer never strands a task."""

    loop = Loop(nominated())
    service = loop_service(loop)
    state = service.open(db, team_id=1, user_id=2)
    request = text(state, "记一条沟通", "resume-once")
    reply = await service.submit_text(db, team_id=1, user_id=2, request=request)
    entry = db.query(AssistantConversationEntry).one()
    assert entry.command_json["write_nomination"] == {"kind": "nominate_write", "capability": "activity"}
    # The worker died after the nomination was stored but before the task's turn was accepted, and the
    # lease then expired: a resend of the same request resumes that entry.
    entry.state = "ROUTING"
    entry.turn_public_id = None
    # The conversation lease outlives the loop budget, so by the time a resend can resume this entry the
    # budget written at the first acceptance has already run out.
    entry.command_json = {
        **entry.command_json,
        "root_deadline": (business_now() - timedelta(seconds=1)).isoformat(),
    }
    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)
    conversation.busy_entry_id = entry.public_id
    conversation.lease_expires_at = business_now() - timedelta(seconds=1)
    db.commit()
    loop.results = [answered("a different answer this time")]
    calls_before = len(loop.calls)

    resumed = await service.submit_text(db, team_id=1, user_id=2, request=request)

    assert len(loop.calls) == calls_before, "the model is not asked again"
    assert entry.error_code is None, "an expired loop budget must not fail the entry before the resume"
    assert resumed.submission is not None and resumed.submission.task_public_id == reply.submission.task_public_id
    assert db.query(AssistantTask).count() == 1
    assert db.query(AssistantTurn).count() == 1
    db.refresh(entry)
    assert entry.state == "READY" and entry.turn_public_id == reply.submission.turn_id


@pytest.mark.asyncio
async def test_a_retry_of_the_same_entry_never_opens_a_second_task(db):
    service = loop_service(Loop(nominated()))
    state = service.open(db, team_id=1, user_id=2)
    reply = await service.submit_text(db, team_id=1, user_id=2, request=text(state, "记一条沟通", "retry-once"))
    entry = db.query(AssistantConversationEntry).one()
    conversation = crud.owned_conversation(db, team_id=1, user_id=2, public_id=state.public_id)

    again = service._open_nominated_task(db, conversation, entry, capability=capability_for("activity"))

    assert again.public_id == reply.submission.task_public_id
    assert db.query(AssistantTask).count() == 1


# ------------------------------------------------- 先查再写: one message, one card


def _frozen_confirmation():
    preview = {
        "customer_name": "睿狐科技",
        "activity_kind": "PHONE_FOLLOW_UP",
        "title": "续约跟进",
        "summary": "电话沟通续约",
        "content_json": {},
        "source_content": "原文",
        "score": 85,
        "score_reason": "完整",
    }
    return {
        "type": "CONFIRMATION",
        "field": "activity_write",
        "question_id": "q_first",
        "prompt": PROMPT,
        "action_id": "awa_first",
        "confirmation_payload": {"kind": "activity_write", "preview": preview},
    }


@pytest.mark.asyncio
async def test_a_read_then_record_answer_and_its_card_are_one_message_with_one_interaction(db):
    loop = Loop(
        LoopResult(
            kind="answer",
            text="上周五你们过了 POC 测试环境。下面是整理好的今天的沟通，确认后才会写入。",
            blocks=[compose_text_block("上周五你们过了 POC 测试环境。下面是整理好的今天的沟通，确认后才会写入。")],
            process_steps=[
                {"key": "loop_1", "title": "读最近跟进", "status": "COMPLETED", "elapsed_ms": 1200, "clipped": False},
                {
                    "key": "loop_2", "title": "回答并提名记录", "status": "COMPLETED", "elapsed_ms": 600,
                    "clipped": False,
                },
            ],
            read_only=True,
            write_nomination={"capability": "activity"},
        )
    )
    service = loop_service(loop)
    state = service.open(db, team_id=1, user_id=2)
    reply = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, "看一下上周聊到哪了，然后记一条今天的沟通", "query-then-write")
    )
    assert reply.submission is not None
    nominated_task = db.query(AssistantTask).filter_by(public_id=reply.submission.task_public_id).one()

    # The background turn organizes the record and signs its first card: one stage, one waiting event.
    turn = db.query(AssistantTurn).filter_by(public_id=reply.submission.turn_id).one()
    nominated_task.waiting_type = "CONFIRMATION"
    nominated_task.waiting_field = "activity_write"
    nominated_task.waiting_json = {"action_id": "awa_first", "payload": _frozen_confirmation()}
    nominated_task.draft_json = TaskDraft(
        customer={"status": "ACCEPTED", "value": "睿狐科技"}, content={"status": "ACCEPTED", "value": "电话沟通续约"},
    ).model_dump(mode="json")
    nominated_task.version += 1
    turns.add_event(db, turn, "stage", {"stage": "quality_gate", "phase": "done", "ms": 820})
    turns.add_event(
        db, turn, "waiting",
        {"task": task_view(nominated_task, db).model_dump(mode="json"), "message": PROMPT},
    )
    turn.status = "SUCCEEDED"
    turn.lease_owner = None
    turn.lease_expires_at = None
    nominated_task.active_turn_id = None
    db.commit()

    view = service.read(db, team_id=1, user_id=2, conversation_id=state.public_id)
    assistants = [message for message in view.messages if message.role == "assistant"]

    assert len(assistants) == 1, "the first card is never a message of its own"
    merged = assistants[0]
    assert merged.merged_write_card is True and merged.task.public_id == nominated_task.public_id
    assert "上周五你们过了 POC 测试环境" in merged.text
    process = next(block for block in merged.ui.blocks if isinstance(block, ProcessBlock))
    assert [item.key for item in process.items] == ["loop_1", "loop_2", "quality_gate"]
    assert process.summary == "查了 3 步 · 耗时 1.8 秒"
    cards = [block for block in merged.ui.blocks if isinstance(block, InteractionBlock)]
    assert len(cards) == 1 and cards[0].state == "ACTIVE" and cards[0].business_action == "confirm_activity_write"
    assert [action.type for action in merged.ui.suggested_actions].count("ask_question") == 0
    displays = [
        block for block in merged.ui.blocks
        if not isinstance(block, (InteractionBlock, ProcessBlock))
    ]
    assert len(displays) == 1


@pytest.mark.asyncio
async def test_a_nomination_that_fails_to_organize_leaves_the_answer_a_plain_read(db):
    loop = Loop(
        LoopResult(
            kind="answer", text="上周五你们过了 POC 测试环境。",
            blocks=[compose_text_block("上周五你们过了 POC 测试环境。")],
            read_only=True, write_nomination={"capability": "activity"},
        )
    )
    service = loop_service(loop)
    state = service.open(db, team_id=1, user_id=2)
    reply = await service.submit_text(
        db, team_id=1, user_id=2, request=text(state, "看一下上周聊到哪了，然后记一条今天的沟通", "query-then-fail")
    )
    turn = db.query(AssistantTurn).filter_by(public_id=reply.submission.turn_id).one()
    task = db.query(AssistantTask).filter_by(public_id=reply.submission.task_public_id).one()
    turns.add_event(
        db, turn, "error",
        {"code": "STRUCTURING_UNAVAILABLE", "message": "整理没有完成", "retryable": True},
    )
    turn.status = "FAILED"
    task.active_turn_id = None
    db.commit()

    view = service.read(db, team_id=1, user_id=2, conversation_id=state.public_id)

    assistants = [message for message in view.messages if message.role == "assistant"]
    assert [message.outcome for message in assistants] == [None, "failure"]
    assert assistants[0].merged_write_card is True and assistants[0].task is not None


# ------------------------------------------------------- one sentence, several fields


TWO_FIELD_TEXT = "日期不对，是2026年12月7日；下一步改成下周三前给方案"
TWO_FIELD_CORRECTIONS = [
    {"field": "next_follow_time", "value": "2026年12月7日", "quote": "2026年12月7日"},
    {"field": "next_action", "value": "下周三前给方案", "quote": "下周三前给方案"},
]


def _quiet_loop_context(monkeypatch):
    """This fixture has no preference or convention tables; the loop reads them on every entry."""

    from app.services.assistant import conversation as conversation_module
    from app.services.assistant.loop.contracts import LoopTeamConventions, LoopUserPreferences

    monkeypatch.setattr(
        conversation_module.loop_context, "build_loop_user_preferences",
        lambda db, **kwargs: LoopUserPreferences(),
    )
    monkeypatch.setattr(
        conversation_module.loop_context, "build_loop_team_conventions",
        lambda db, **kwargs: LoopTeamConventions(),
    )
    monkeypatch.setattr(conversation_module, "schedule_turn", lambda *args, **kwargs: None)


def _correction_loop(task_public_id: str, corrections: list[dict[str, object]] | None = None):
    payload: dict[str, object] = {"target_wait_id": task_public_id, "answer_kind": "correction"}
    if corrections is None:
        payload.update({"field": "next_follow_time", "value": "2026年12月7日", "quote": "2026年12月7日"})
    else:
        payload["corrections"] = corrections
    return Loop(LoopResult(kind="answer_wait", wait_answer=payload, read_only=False))


@pytest.mark.asyncio
async def test_one_sentence_correcting_two_fields_refreezes_once_and_marks_both(confirmation_db, monkeypatch):
    session, factory, _permissions = confirmation_db
    task, _coordinator, gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    before = task.version
    old_waiting = load_waiting(task)
    gate_calls = len(gate.calls)
    _quiet_loop_context(monkeypatch)
    service = loop_service(_correction_loop(task.public_id, TWO_FIELD_CORRECTIONS))
    state = service.open(session, team_id=1, user_id=2)

    reply = await service.submit_text(
        session, team_id=1, user_id=2, request=text(state, TWO_FIELD_TEXT, "two-fields")
    )
    turn = session.query(AssistantTurn).filter_by(public_id=reply.submission.turn_id).one()
    await turns.execute_turn(turn.id, factory=factory)
    session.expire_all()
    session.refresh(task)

    waiting = load_waiting(task)
    command = load_authority(task).frozen_activity_command
    assert session.get(AssistantTurn, turn.id).status == "SUCCEEDED"
    assert task.version == before + 1 and waiting is not None and waiting.action_id != old_waiting.action_id
    assert (command["next_follow_time"], command["next_action"]) == ("2026-12-07T09:00:00", "下周三前给方案")
    assert len(gate.calls) == gate_calls + 1, "several fields are scored in one pass"
    audit = session.query(AssistantAction).filter_by(action="correct_activity_draft").one()
    assert audit.input_json["previous"] == {
        "next_follow_time": "2026年12月5日（周六）", "next_action": "发方案",
    }
    assert audit.input_json["quotes"] == ["2026年12月7日", "下周三前给方案"]
    assert marks_for_waiting(session, task, waiting.action_id) == audit.input_json["previous"]
    # Unchanged rows keep their places; the two moved rows go to the bottom with the value they replace.
    view = task_view(task, session)
    message = conversation_module.ConversationMessage(
        id="m_two", role="assistant", text=view.waiting.prompt, at="2026-01-01T00:00:00", task=view
    )
    card = next(
        block for block in project_assistant_message(message, active_waiting=True, active_boundary=False).blocks
        if isinstance(block, InteractionBlock)
    )
    assert {fact.key for fact in card.facts[-2:]} == {"next_follow_time", "next_action"}
    assert next(fact.key for fact in card.facts) == "customer"
    by_key = {fact.key: fact for fact in card.facts}
    assert by_key["next_follow_time"].previous_value == "2026年12月5日（周六）"
    assert by_key["next_action"].previous_value == "发方案"
    assert by_key["customer"].previous_value is None and by_key["summary"].previous_value is None


@pytest.mark.asyncio
async def test_a_correction_quote_that_is_not_in_the_sentence_changes_nothing(confirmation_db, monkeypatch):
    session, _factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    before = (task.version, session.query(AssistantTurn).count())
    _quiet_loop_context(monkeypatch)
    service = loop_service(
        _correction_loop(task.public_id, [
            {"field": "next_follow_time", "value": "2026年12月7日", "quote": "这句话里没有的引文"},
        ])
    )
    state = service.open(session, team_id=1, user_id=2)

    reply = await service.submit_text(session, team_id=1, user_id=2, request=text(state, TWO_FIELD_TEXT, "bad-quote"))

    assert reply.submission is None
    session.refresh(task)
    # The sentence is not a correction the server can bind: the same card is shown again, nothing moves.
    assert reply.conversation.messages[-1].text == load_waiting(task).prompt
    assert (task.version, session.query(AssistantTurn).count()) == before


@pytest.mark.asyncio
async def test_a_task_still_waiting_on_the_removed_edit_form_is_corrected_on_its_card(confirmation_db, monkeypatch):
    """The「修改内容」form is gone (CRM-296, retired in CRM-297): a task parked on one is answered on its card."""
    session, factory, _permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, monkeypatch)
    # The waiting the removed form used to issue: no command of its own, the frozen command stays in authority.
    apply_task_update(
        session,
        task,
        TaskUpdate(
            waiting=TaskWaiting(
                type="CONFIRMATION_EDIT", field="activity_write",
                question_id=f"q_edit_{task.public_id}_1", prompt="修改活动内容",
                form_revision=1, form_fields=[], hint="客户、评分和执行状态不能在这里修改。",
            ),
            preserve_version=True, action_actor="USER", action_name="request_activity_edit",
        ),
    )
    session.commit()
    session.refresh(task)
    assert load_waiting(task).type == "CONFIRMATION_EDIT"
    _quiet_loop_context(monkeypatch)
    service = loop_service(_correction_loop(task.public_id))
    state = service.open(session, team_id=1, user_id=2)

    reply = await service.submit_text(
        session, team_id=1, user_id=2, request=text(state, "下次跟进时间是2026年12月7日", "edit-form-parked")
    )
    turn = session.query(AssistantTurn).filter_by(public_id=reply.submission.turn_id).one()
    await turns.execute_turn(turn.id, factory=factory)
    session.expire_all()
    session.refresh(task)

    waiting = load_waiting(task)
    assert session.get(AssistantTurn, turn.id).status == "SUCCEEDED"
    assert waiting is not None and waiting.type == "CONFIRMATION"
    assert load_authority(task).frozen_activity_command["next_follow_time"] == "2026-12-07T09:00:00"


def test_changed_fields_come_from_the_applied_edit_not_from_the_raw_input():
    from app.services.assistant.activity_edit import apply_activity_edits

    draft = TaskDraft(
        channel_kind="WECHAT_FOLLOW_UP", channel_status="selected",
        content={"status": "ACCEPTED", "value": "客户预算已批准"},
        next_action={"status": "ACCEPTED", "value": "发方案"},
        next_follow_time={"status": "ACCEPTED", "value": "周五"},
    )
    anchor = datetime(2026, 12, 19, 10, 0)
    same, _ = apply_activity_edits(draft, {"next_action": "发方案"}, anchor=anchor)
    moved, _ = apply_activity_edits(
        draft, {"next_action": "下周三前给方案", "next_follow_time": "2026-12-25"}, anchor=anchor
    )
    assert edit_fields(draft, same) == []
    assert edit_fields(draft, moved) == ["next_action", "next_follow_time"], "card order, not the order typed"


# ------------------------------------------------ 回到确认卡: a permission change


@pytest.mark.asyncio
async def test_a_permission_change_retires_the_card_keeps_the_content_and_lets_the_owner_return(confirmation_db):
    session, factory, permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, MonkeyPatch())
    frozen = dict(load_authority(task).frozen_activity_command)
    permissions.clear()

    refused = await AssistantCoordinator(_NoChooser(), writer=RealActivityWriter()).handle_task(
        session, task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    task = refused.task
    assert task.status == "ACTIVE" and task.waiting_type is None
    assert task.last_error_code == "PERMISSION_DENIED"
    assert load_authority(task).frozen_activity_command["fingerprint"] == frozen["fingerprint"]
    assert load_authority(task).frozen_activity_command["summary"] == frozen["summary"]
    assert "没有写入" in refused.reply.message and "内容还在" in refused.reply.message
    assert (refused.reply.card, refused.reply.reply_category) == ("write_refused", "cannot_handle")
    assert session.query(CustomerActivity).count() == 0
    # Nothing else may re-sign the card: a plain confirm is refused, and the old card's action is gone.
    with pytest.raises(turns.AssistantStateConflict):
        turns.accept_submit(
            session, task=task, key="confirm-after-refusal",
            input_data={"kind": "confirm", "text": None, "choice": "confirm"},
            action_id="awa_gone", expected_version=task.version,
        )

    request = SubmitInputRequest.model_validate(
        {"kind": "reopen_confirmation", "client_request_id": "back-to-the-card-01"}
    )
    turn, accepted = turns.accept_submit(
        session, task=task, key=request.client_request_id, input_data=request.turn_input(),
        action_id=request.action_id, expected_version=request.expected_version,
    )
    assert accepted
    await turns.execute_turn(turn.id, factory=factory)
    session.expire_all()
    session.refresh(task)

    waiting = load_waiting(task)
    assert session.get(AssistantTurn, turn.id).status == "SUCCEEDED"
    assert waiting is not None and waiting.type == "CONFIRMATION" and waiting.field == "activity_write"
    assert task.last_error_code is None
    restored = load_authority(task).frozen_activity_command
    assert restored["execution_status"] == "PENDING"
    assert {key: restored[key] for key in frozen if key != "execution_status"} == {
        key: frozen[key] for key in frozen if key != "execution_status"
    }
    assert waiting.fingerprint == frozen["fingerprint"], "the card is the same content, only re-signed"
    reopened = session.query(AssistantAction).filter_by(action="reopen_confirmation").one()
    assert reopened.actor == "USER"


@pytest.mark.asyncio
async def test_returning_to_the_card_still_rechecks_the_permission_on_confirm(confirmation_db):
    session, _factory, permissions = confirmation_db
    task, _coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, MonkeyPatch())
    permissions.clear()
    coordinator = AssistantCoordinator(_NoChooser(), writer=RealActivityWriter())
    refused = await coordinator.handle_task(session, task, AssistantInput(kind="confirm", choice="confirm"))
    reopened = await coordinator.handle_task(
        session, refused.task, AssistantInput(kind="reopen_confirmation")
    )
    session.commit()
    assert load_waiting(reopened.task) is not None

    again = await coordinator.handle_task(
        session, reopened.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()

    assert again.task.waiting_type is None and again.task.last_error_code == "PERMISSION_DENIED"
    assert again.reply.card == "write_refused"
    assert session.query(CustomerActivity).count() == 0


@pytest.mark.asyncio
async def test_returning_to_the_card_keeps_the_rows_the_owners_edit_moved(confirmation_db):
    """The re-signed card is the same content, so 「已改」 and the old values survive the round trip."""

    from app.services.assistant.coordinator import NullProgressReporter

    session, factory, permissions = confirmation_db
    task, coordinator, _gate, _original = await persisted_temporal_confirmation(confirmation_db, MonkeyPatch())
    edited = await coordinator._apply_activity_correction(
        session, task, {"next_action": "下周三前给方案"}, reporter=NullProgressReporter(),
        quote="下周三前给方案",
    )
    session.commit()
    assert task_view(edited.task, session).edits == {"next_action": "发方案"}
    permissions.clear()
    refused = await coordinator.handle_task(
        session, edited.task, AssistantInput(kind="confirm", choice="confirm")
    )
    session.commit()
    assert refused.task.waiting_type is None

    reopened = await coordinator.handle_task(
        session, refused.task, AssistantInput(kind="reopen_confirmation")
    )
    session.commit()

    assert task_view(reopened.task, session).edits == {"next_action": "发方案"}

    # Refused again and reopened again: the third card still shows what the owner's edit moved.
    refused_again = await coordinator.handle_task(
        session, reopened.task, AssistantInput(kind="confirm", choice="confirm")
    )
    reopened_again = await coordinator.handle_task(
        session, refused_again.task, AssistantInput(kind="reopen_confirmation")
    )
    session.commit()

    assert task_view(reopened_again.task, session).edits == {"next_action": "发方案"}
    assert factory is not None


def test_an_answered_card_keeps_its_outcome_after_a_reload(db):
    """确认 / 取消 are read back from the entry that carried them: 已确认 or 已取消, never 历史."""

    from app.schemas.assistant_conversation import ConversationMessage
    from app.services.assistant.presentation import task_view
    from tests.unit.test_assistant_multi_conversation import confirmation_task

    row = confirmation_task(db)
    frozen = task_view(row, db)
    assert frozen.waiting is not None and frozen.waiting.action_id == "awa_wait"

    def project(**flags: bool):
        message = ConversationMessage(
            id="acm_one:atn:3", role="assistant", at="2026-01-01T00:00:00", text=frozen.waiting.prompt, task=frozen,
            **flags,
        )
        message.ui = project_assistant_message(message, active_waiting=False, active_boundary=False)
        return next(block for block in message.ui.blocks if isinstance(block, InteractionBlock))

    waiting_card = project()
    assert waiting_card.state == "READ_ONLY" and waiting_card.submitted_values is None
    for outcome in ("confirm", "reject"):
        answered = project(card_outcome=outcome)
        assert answered.state == "SUBMITTED" and answered.submit_action_id is None
        assert answered.submitted_values == {"choice": outcome}
        assert answered.secondary_action is None and not answered.cancel_reasons

    # The answer is read from the command entry that carried it, by the card's action id.
    from types import SimpleNamespace

    from app.services.assistant.conversation import ConversationService

    card = ConversationMessage(
        id="acm_one:atn:3", role="assistant", at="2026-01-01T00:00:00", text=frozen.waiting.prompt, task=frozen
    )
    untouched = ConversationMessage(
        id="acm_two:atn:1", role="assistant", at="2026-01-01T00:00:00", text="其它", task=None
    )
    rows = [
        SimpleNamespace(
            command_json={"prepared_input": {"kind": "confirm", "choice": "reject", "action_id": "awa_wait"}}
        ),
        SimpleNamespace(command_json={"prepared_input": {"kind": "text", "action_id": None}}),
    ]
    ConversationService._stamp_card_outcomes([card, untouched], rows)  # type: ignore[arg-type]
    assert card.card_outcome == "reject" and untouched.card_outcome is None


def test_the_refusal_is_a_notice_with_the_way_back_only_while_the_task_qualifies(confirmation_db):
    from app.schemas.assistant_conversation import ConversationMessage
    from app.services.assistant.ui_projection import _message_links

    session, _, _permissions = confirmation_db
    task, _customer, _draft = prepared(confirmation_db)
    session.commit()

    def refusal(**flags: bool) -> tuple[ConversationMessage, AgentUIEnvelope]:
        message = ConversationMessage(
            id="acm_refused:turn:1", role="assistant", at="2026-01-01T00:00:00",
            text="保存前复核时发现你已不负责这家客户，所以没有写入。整理好的内容还在；权限恢复后可以回到确认卡。",
            task=task_view(task, session), reply_category="cannot_handle", write_refused=True, **flags,
        )
        message.ui = project_assistant_message(message, active_waiting=False, active_boundary=False)
        return message, message.ui

    live_message, live = refusal(write_reopenable=True)
    notice = live.blocks[0]
    assert notice.type == "notice" and notice.title == "没有写入：你对睿狐科技的权限已变化"
    assert [action.type for action in notice.actions] == ["reopen_confirmation"]
    assert "整理好的内容还在" in notice.text
    assert [block.type for block in live.blocks if isinstance(block, InteractionBlock)] == []
    assert [link.label for link in _message_links(live_message)] == ["查看权限"]

    # After the owner returned to the card, or the task moved on, the old notice is history: no way back.
    stale_message, stale = refusal()
    assert stale.blocks[0].type == "notice" and not stale.blocks[0].actions
    assert stale.blocks[0].title == "没有写入：你对睿狐科技的权限已变化"
    assert _message_links(stale_message) == []


class _NoChooser:
    async def choose(self, task):
        raise AssertionError("a pending activity card never chooses a kind")
