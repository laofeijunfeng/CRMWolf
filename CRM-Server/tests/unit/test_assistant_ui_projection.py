# ruff: noqa: RUF001
"""Assistant conversation messages project to one crm.agent.ui.v1 carrier."""

from __future__ import annotations

from typing import TYPE_CHECKING, get_args

import pytest

from app.schemas.assistant import AssistantTaskView
from app.schemas.assistant_conversation import ConversationBoundary, ConversationMessage
from app.services.assistant.activity_channel import (
    FOLLOW_UP_KINDS,
    MEETING_KINDS,
    kind_choice_candidates,
)
from app.services.assistant.contracts import (
    AcceptedProposalReceipt,
    ActivityPreview,
    ActivityWriteConfirmation,
    DraftField,
    ProposalCandidate,
    ProposalConfirmation,
    TaskDraft,
    TaskWaiting,
)
from app.services.assistant.ui_projection import _KIND_LABELS, finalize_assistant_ui, project_assistant_message

if TYPE_CHECKING:
    from app.services.agent.ui.schemas import InteractionBlock


def _task(**overrides: object) -> AssistantTaskView:
    payload = {
        "public_id": "ast_one",
        "status": "ACTIVE",
        "goal": "客户沟通",
        "activity_kind": "FOLLOW_UP",
        "draft": TaskDraft(),
        "waiting": None,
        "committed": [],
        "budget_steps": 0,
        "budget_max_steps": 50,
        "version": 1,
    }
    payload.update(overrides)
    return AssistantTaskView.model_validate(payload)


def _message(
    message_id: str, text: str, task: AssistantTaskView | None = None, **overrides: object
) -> ConversationMessage:
    payload = {
        "id": message_id,
        "role": "assistant",
        "text": text,
        "at": "2026-10-28T10:00:00",
        "task": task,
        "boundary": None,
        "outcome": None,
    }
    payload.update(overrides)
    return ConversationMessage.model_validate(payload)


def _preview(**overrides: object) -> ActivityPreview:
    payload = {
        "customer_name": "原客户",
        "activity_kind": "ONLINE_MEETING",
        "title": "原会议主题",
        "summary": "原会议讨论",
        "content_json": {"participants": {"internal": ["虚构同事甲"], "customer": ["虚构客户乙"]}},
        "source_content": "原文",
        "score": 88,
        "score_reason": "原评分",
        "next_action": "原行动",
    }
    payload.update(overrides)
    return ActivityPreview.model_validate(payload)


def _confirmation(preview: ActivityPreview | None = None, **overrides: object) -> TaskWaiting:
    payload = {
        "type": "CONFIRMATION",
        "field": "activity_write",
        "question_id": "q1",
        "prompt": "确认后写入这条客户活动？",
        "action_id": "act_1",
        "expected_version": 1,
        "form_revision": 1,
        "confirmation_payload": ActivityWriteConfirmation(kind="activity_write", preview=preview or _preview()),
    }
    payload.update(overrides)
    return TaskWaiting.model_validate(payload)


def test_plain_reply_is_only_a_text_block() -> None:
    message = _message("m1", "今天先记到这里。", reply_category="chitchat")
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["text"]
    assert envelope.blocks[0].text == "今天先记到这里。"
    assert envelope.metadata.route == "CHITCHAT"
    assert envelope.schema_version == "crm.agent.ui.v1"


def test_completed_history_has_one_host_only_marker_without_rewriting_the_source() -> None:
    task = _task(status="COMPLETED")
    source = _message("terminal", "服务端收尾原文", task, outcome="task_completed")
    messages = [source]

    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)

    assert [(message.id, message.outcome) for message in messages] == [("completion:ast_one", "task_completed")]
    marker = messages[0]
    assert marker.text == "本次任务已完成"
    assert marker.task == task and marker.at == source.at
    assert marker.ui is None
    assert source.text == "服务端收尾原文" and source.outcome == "task_completed"
    assert project_assistant_message(source, active_waiting=False, active_boundary=False) is None
    assert project_assistant_message(marker, active_waiting=False, active_boundary=False) is None


def test_completed_activity_result_stays_before_the_completion_marker() -> None:
    task = _task(status="COMPLETED")
    result = _message("written", "已记录这条客户活动。", task, outcome="activity_written")
    messages = [result]

    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)

    assert [message.id for message in messages] == ["written", "completion:ast_one"]
    assert result.outcome == "activity_written"
    assert result.ui.blocks[0].type == "action_result"
    assert result.ui.blocks[0].status == "SUCCESS"
    assert messages[1].ui is None
    assert (
        project_assistant_message(result, active_waiting=False, active_boundary=False).blocks[0].type == "action_result"
    )


def test_completed_disposition_result_stays_before_the_completion_marker() -> None:
    task = _task(
        status="COMPLETED",
        follow_up_disposition={
            "status": "DONE",
            "items": [{"item_id": "i1", "title": "核对采购安排", "state": "complete", "result_title": "已完成"}],
        },
    )
    result = _message("settled", "历史跟进任务已处理", task, outcome="follow_up_disposition")
    messages = [result, _message("terminal", "收尾", task, outcome="task_completed")]

    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)

    assert [message.id for message in messages] == ["settled", "completion:ast_one"]
    interaction = next(block for block in result.ui.blocks if block.type == "interaction")
    assert interaction.disposition_items[0].state == "complete"
    assert interaction.state == "READ_ONLY" and interaction.submit_action_id is None
    assert messages[1].ui is None


def test_completion_boundary_follows_a_later_business_result_without_using_its_active_snapshot() -> None:
    completed = _task(status="COMPLETED", version=3)
    result = _message("written", "活动已写入", _task(version=2), outcome="activity_written")
    failure = _message("failure", "后续请求失败", completed, outcome="failure", error_code="INTERNAL_ERROR")
    messages = [_message("terminal", "收尾", completed, outcome="task_completed"), result, failure]

    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)

    assert [message.id for message in messages] == ["written", "completion:ast_one", "failure"]
    assert result.ui.blocks[0].type == "action_result"
    assert messages[1].task.status == "COMPLETED" and messages[1].task.version == 3
    assert failure.ui.blocks[0].type == "error"


def test_repeated_completed_snapshots_and_finalization_keep_one_marker_per_task() -> None:
    first = _task(status="COMPLETED")
    second = _task(public_id="ast_two", status="COMPLETED")
    messages = [
        _message("first_reply", "不同的终态原文", first, outcome="task_completed"),
        _message("written", "活动已写入", first, outcome="activity_written"),
        _message("first_terminal", "再次返回终态", first.model_copy(update={"version": 2}), outcome="task_completed"),
        _message("second_terminal", "第二项完成", second, outcome="task_completed"),
    ]

    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)

    assert [(message.id, message.outcome) for message in messages] == [
        ("written", "activity_written"),
        ("completion:ast_one", "task_completed"),
        ("completion:ast_two", "task_completed"),
    ]
    assert messages[1].task.version == 2
    assert messages[0].ui.blocks[0].type == "action_result"
    assert messages[1].ui is None and messages[2].ui is None


def test_completed_snapshot_on_a_rejected_command_does_not_move_completion_or_hide_the_warning() -> None:
    task = _task(status="COMPLETED")
    warning = _message("rejected:reply", "这张卡片状态已变化；这次没有新增写入。", task, reply_category="cannot_handle")
    messages = [_message("terminal", "收尾", task, outcome="task_completed"), warning]

    finalize_assistant_ui(messages, focused_task=task, pending_choice=None)

    assert [message.id for message in messages] == ["completion:ast_one", "rejected:reply"]
    assert warning.ui.blocks[0].text == warning.text


def test_noncompletion_snapshots_never_borrow_the_focused_tasks_completion() -> None:
    completed = _task(status="COMPLETED")
    waiting = _confirmation()
    messages = [
        _message("no_snapshot", "本次任务已完成。", reply_category="saved"),
        _message("active", "本次任务已完成。", _task(), reply_category="saved"),
        _message("cancelled", "本次任务已完成。", _task(status="CANCELLED"), reply_category="cancelled"),
        _message("failed", "本次任务已完成。", _task(status="FAILED"), reply_category="cannot_handle"),
        _message("waiting", waiting.prompt, _task(status="COMPLETED", waiting=waiting)),
        _message(
            "boundary",
            "继续吗？",
            completed,
            boundary=ConversationBoundary(entry_id="entry_1", prompt="继续吗？"),
        ),
        _message("failure", "写入失败", completed, outcome="failure", error_code="INTERNAL_ERROR"),
        _message(
            "unknown",
            "结果待核对",
            completed,
            outcome="failure",
            error_code="UNKNOWN_COMMIT_RESULT",
        ),
        _message("coded", "结果待核对", completed, error_code="UNKNOWN_COMMIT_RESULT"),
        _message("user", "本次任务已完成。", completed, role="user"),
    ]
    original_ids = [message.id for message in messages]

    finalize_assistant_ui(messages, focused_task=completed, pending_choice=None)

    assert [message.id for message in messages] == original_ids
    assert all(message.outcome != "task_completed" for message in messages)
    assert messages[6].ui.blocks[0].type == "error"
    assert messages[7].ui.blocks[0].type == "notice"
    assert messages[7].ui.blocks[0].tone == "warning"
    assert messages[9].ui is None


def test_field_gap_does_not_repeat_the_prompt_as_text() -> None:
    waiting = TaskWaiting(
        type="FIELD", field="customer", question_id="q1", prompt="请补充客户名称", action_id="act_1", expected_version=1
    )
    draft = TaskDraft(customer=DraftField(status="ACCEPTED", value="旧客户"))
    task = _task(draft=draft, waiting=waiting)
    message = _message("m1", "请补充客户名称", task)
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["interaction"]
    interaction = envelope.blocks[0]
    assert interaction.interaction_type == "text_input"
    assert interaction.prompt == "请补充客户名称"
    assert interaction.state == "ACTIVE"
    assert interaction.submit_action_id == "act_1"
    assert interaction.hint == "已确认：客户：旧客户"
    assert not any(block.type == "text" for block in envelope.blocks)


def test_temporal_choice_uses_signed_candidate_ids() -> None:
    waiting = TaskWaiting(
        type="FIELD",
        field="temporal_choice",
        question_id="q1",
        prompt="30 号是指哪个月？",
        action_id="act_time",
        expected_version=2,
        candidates=[{"id": "month_this", "label": "本月 30 号"}, {"id": "month_next", "label": "下月 30 号"}],
    )
    message = _message("m1", waiting.prompt, _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = envelope.blocks[0]
    assert interaction.interaction_type == "choice"
    assert interaction.business_action == "resolve_temporal_choice"
    assert [option.value for option in interaction.options] == ["month_this", "month_next"]
    assert not any(block.type == "text" for block in envelope.blocks)


def test_live_commitment_wait_labels_its_input_after_snapshot_round_trip() -> None:
    waiting = TaskWaiting.model_validate(
        {
            "type": "FIELD",
            "field": "next_follow_time",
            "question_id": "q_commitment",
            "prompt": "客户承诺的“今年三四月份以后”无法确定为唯一日期，请补充具体日期。",
            "action_id": "wait_commitment",
            "expected_version": 3,
            "temporal_target": {"mention_id": "tm_commitment", "reason": "DATE", "time_role": "CUSTOMER_COMMITMENT"},
        }
    )
    focused = _task(waiting=waiting, version=3)
    # History rebuilds the message from a JSON snapshot, which drops the server-only temporal target.
    snapshot = AssistantTaskView.model_validate(focused.model_dump(mode="json"))
    assert snapshot.waiting is not None and snapshot.waiting.temporal_target is None
    messages = [_message("m_commitment", waiting.prompt, snapshot)]

    finalize_assistant_ui(messages, focused_task=focused, pending_choice=None)

    assert messages[0].ui is not None
    interaction = next(block for block in messages[0].ui.blocks if block.type == "interaction")
    assert interaction.state == "ACTIVE" and interaction.fields[0].label == "客户承诺日期"
    assert "temporal_target" not in messages[0].model_dump(mode="json")["task"]["waiting"]


def test_historical_temporal_waiting_is_read_only_without_submit_action_id() -> None:
    old_waiting = TaskWaiting(
        type="FIELD",
        field="next_follow_time",
        question_id="q_old_date",
        prompt="请补充日期",
        action_id="wait_old_date",
        expected_version=1,
    )
    current_waiting = _confirmation(
        _preview(
            next_follow_time="2026-12-05T09:00:00",
            next_follow_time_text="12 月 5 号",
            next_follow_time_granularity="DATE",
        ),
        action_id="wait_confirm",
        expected_version=2,
    )
    current = _task(waiting=current_waiting, version=2)
    messages = [_message("old_temporal", old_waiting.prompt, _task(waiting=old_waiting))]
    finalize_assistant_ui(messages, focused_task=current, pending_choice=None)
    interactions = [block for message in messages for block in message.ui.blocks if block.type == "interaction"]
    assert [(block.state, block.submit_action_id) for block in interactions] == [
        ("READ_ONLY", None),
        ("ACTIVE", "wait_confirm"),
    ]
    assert interactions[1].interaction_type == "confirmation"


def test_confirmation_uses_frozen_preview_not_the_later_draft() -> None:
    preview = _preview()
    waiting = _confirmation(preview)
    draft = TaskDraft(
        customer=DraftField(status="ACCEPTED", value="新客户"),
        content=DraftField(status="CANDIDATE", value="新摘要"),
        next_action=DraftField(status="CANDIDATE", value="新行动"),
    )
    message = _message("m1", waiting.prompt, _task(draft=draft, waiting=waiting, activity_kind="ONLINE_MEETING"))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    values = {fact.key: fact.value for fact in interaction.facts}
    assert values["customer"] == "原客户"
    assert values["title"] == "原会议主题"
    assert values["summary"] == "原会议讨论"
    assert values["participants"] == "我方：虚构同事甲；客户方：虚构客户乙"
    assert values["next_action"] == "原行动"
    assert values["score"] == "88 / 100"
    assert "新客户" not in " ".join(values.values())
    assert [option.value for option in interaction.options] == ["confirm", "cancel"]


def test_missing_meeting_action_does_not_fall_back_to_the_draft() -> None:
    waiting = _confirmation(_preview(summary=None, next_action=None, content_json={}))
    draft = TaskDraft(
        content=DraftField(status="CANDIDATE", value="后来讨论"),
        next_action=DraftField(status="CANDIDATE", value="后来行动"),
    )
    message = _message("m1", waiting.prompt, _task(draft=draft, waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    values = {fact.key: fact.value for fact in interaction.facts}
    assert values["next_action"] == "未填写（本次不自动生成跟进待办）"
    assert "后来讨论" not in values.values()
    assert "后来行动" not in values.values()
    assert interaction.state == "READ_ONLY"
    assert interaction.submit_action_id is None


@pytest.mark.parametrize("activity_kind", ["PHONE_FOLLOW_UP", "WECHAT_FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"])
def test_empty_next_action_projects_optional_copy_for_follow_ups_and_meetings(activity_kind: str) -> None:
    waiting = _confirmation(_preview(activity_kind=activity_kind, next_action=None))
    message = _message("m1", waiting.prompt, _task(waiting=waiting, activity_kind=activity_kind))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    values = {fact.key: fact.value for fact in interaction.facts}
    assert values["next_action"] == "未填写（本次不自动生成跟进待办）"


def test_only_the_latest_matching_wait_stays_active() -> None:
    waiting = _confirmation()
    task = _task(waiting=waiting)
    older = _message("old", waiting.prompt, task)
    newer = _message("new", waiting.prompt, task)
    user = ConversationMessage(id="user", role="user", text="你好", at="2026-10-28T10:00:00")
    finalize_assistant_ui([older, user, newer], focused_task=task, pending_choice=None)
    older_block = next(block for block in older.ui.blocks if block.type == "interaction")
    newer_block = next(block for block in newer.ui.blocks if block.type == "interaction")
    assert older.ui is not None and older_block.state == "READ_ONLY"
    assert older_block.submit_action_id is None
    assert newer.ui is not None and newer_block.state == "ACTIVE"
    assert user.ui is None


def test_failure_uses_the_event_code_instead_of_the_sentence() -> None:
    message = _message(
        "m1", "没有找到客户「拒绝」", outcome="failure", error_code="CUSTOMER_NOT_FOUND", retryable=False
    )
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    error = envelope.blocks[0]
    assert error.type == "error"
    assert error.code == "CUSTOMER_NOT_FOUND"
    assert error.title == "尚未写入"
    assert error.retryable is False


def test_unknown_commit_is_a_notice_and_not_a_retryable_error() -> None:
    message = _message(
        "m1",
        "处理未完成，结果待核对，请查看最新任务状态。",
        outcome="failure",
        error_code="UNKNOWN_COMMIT_RESULT",
        retryable=True,
    )
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    notice = envelope.blocks[0]
    assert notice.type == "notice"
    assert notice.tone == "warning"
    assert notice.title == "结果待核对"
    assert envelope.state == "final"


def test_written_activity_is_a_result_block() -> None:
    message = _message("m1", "已记录这条客户活动。", outcome="activity_written")
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    result = envelope.blocks[0]
    assert result.type == "action_result"
    assert result.status == "SUCCESS"
    assert result.title == "已保存"
    assert result.message == "写到了客户追踪，这家客户的跟进记录，可以点开核对。"
    assert result.message != result.title


def test_written_activity_lists_accepted_snapshot_facts_once() -> None:
    task = _task(
        activity_kind="WECHAT_FOLLOW_UP",
        draft=TaskDraft(
            customer=DraftField(status="ACCEPTED", value="上海期货信息技术有限公司"),
            next_action=DraftField(status="ACCEPTED", value="11 月 15 日跟进付款"),
            content=DraftField(status="CANDIDATE", value="不该出现的候选正文"),
        ),
    )
    message = _message("m1", "活动已写入", task, outcome="activity_written")
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    result = envelope.blocks[0]
    assert result.type == "action_result"
    assert result.title == "已保存：上海期货信息技术有限公司 · 微信跟进"
    assert result.message == (
        "下一步：11 月 15 日跟进付款\n写到了客户追踪，上海期货信息技术有限公司的跟进记录，可以点开核对。"
    )
    assert "活动已写入" not in result.message
    assert "不该出现的候选正文" not in result.message


def test_confirmation_preserves_legacy_conflict_and_distinct_notices_once() -> None:
    waiting = _confirmation(
        _preview(
            change_signal="待确认",
            change_summary="来源有冲突，先不判断变化。",
            context_notices=["来源有冲突，先不判断变化。", "没有权限查看这部分内容", "没有权限查看这部分内容"],
            channel_source_text="从微信二字识别",
        )
    )
    message = _message("m1", "确认后写入这条客户活动？", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = envelope.blocks[0]
    assert interaction.type == "interaction"
    notices = [fact.value for fact in interaction.facts if fact.key == "context_status"]
    assert notices == ["来源有冲突，先不判断变化。；没有权限查看这部分内容"]
    assert interaction.submit_action_id == "act_1"


def test_confirmation_shows_ignored_noise_once_and_hides_it_when_absent() -> None:
    def ignored(preview):
        message = _message("m1", "确认后写入这条客户活动？", _task(waiting=_confirmation(preview)))
        interaction = project_assistant_message(message, active_waiting=True, active_boundary=False).blocks[0]
        return [fact.value for fact in interaction.facts if fact.key == "ignored_noise"]

    assert ignored(_preview(ignored_noise_summary="已忽略 3 处发言时间")) == ["已忽略 3 处发言时间"]
    assert ignored(_preview()) == []


def test_historical_activity_confirmation_cannot_be_submitted() -> None:
    waiting = _confirmation(_preview())
    message = _message("m1", "确认后写入这条客户活动？", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    interaction = envelope.blocks[0]
    assert interaction.type == "interaction"
    assert interaction.state == "READ_ONLY"
    assert interaction.submit_action_id is None


def test_boundary_choice_is_active_only_while_pending() -> None:
    boundary = ConversationBoundary(entry_id="entry_1", prompt="是接着刚才，还是另记一件？")
    message = _message("m1", boundary.prompt, boundary=boundary)
    active = project_assistant_message(message, active_waiting=False, active_boundary=True)
    historical = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert active.blocks[0].state == "ACTIVE"
    assert [option.value for option in active.blocks[0].options] == ["CONTINUE", "NEW"]
    assert historical.blocks[0].submit_action_id is None


def test_customer_choice_does_not_accept_a_raw_name_as_the_option_value() -> None:
    waiting = TaskWaiting(
        type="OBJECT_SELECTION",
        field="customer",
        question_id="q1",
        prompt="请选择客户",
        action_id="act_customer",
        expected_version=1,
        candidates=[{"id": "cus_b", "account_name": "睿狐集团"}],
    )
    message = _message("m1", waiting.prompt, _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    assert envelope.blocks[0].options[0].value == "cus_b"
    assert envelope.blocks[0].options[0].label == "睿狐集团"


def test_proposal_confirmation_is_its_own_interaction() -> None:
    candidate = ProposalCandidate(
        kind="opportunity_create",
        key="proposal-1",
        payload={"name": "年度合同"},
        evidence_quote="客户提到了年度合同",
        activity_id=1,
        customer_id=2,
        source_revision=1,
    )
    waiting = TaskWaiting(
        type="CONFIRMATION",
        field="proposal:opportunity_create",
        question_id="q1",
        prompt="要不要创建这条商机？",
        action_id="act_proposal",
        expected_version=3,
        confirmation_payload=ProposalConfirmation(
            kind="proposal",
            proposal_kind="opportunity_create",
            candidate=candidate,
        ),
    )
    message = _message("m1", waiting.prompt, _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = envelope.blocks[0]
    assert interaction.business_action == "confirm_proposal"
    assert interaction.facts[0].value == "创建商机"
    assert [block.type for block in envelope.blocks] == ["interaction"]


def test_different_prose_stays_beside_the_field_prompt() -> None:
    waiting = TaskWaiting(
        type="FIELD", field="customer", question_id="q1", prompt="请补充客户名称", action_id="act_1", expected_version=1
    )
    message = _message("m1", "整理暂时没有完成，请稍后重试。", _task(waiting=waiting), reply_category="needs_info")
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["notice", "interaction"]
    assert envelope.blocks[0].text == "整理暂时没有完成，请稍后重试。"
    assert envelope.blocks[1].prompt == "请补充客户名称"


def test_root_model_failures_use_fixed_copy_and_retry_only_three_codes() -> None:
    cases = {
        "CONFIGURATION_ERROR": (False, "助手服务未配置完成"),
        "UPSTREAM_UNAVAILABLE": (True, "助手暂时没有响应"),
        "UPSTREAM_TIMEOUT": (True, "助手响应超时"),
        "MODEL_OUTPUT_INVALID": (True, "整理结果异常"),
        "INTERNAL_ERROR": (False, "处理失败"),
    }
    for code, (retryable, title) in cases.items():
        message = _message(
            "acm_123:reply",
            "供应商原文 https://secret.example",
            outcome="failure",
            error_code=code,
            retryable=retryable,
        )
        envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
        error = envelope.blocks[0]
        assert error.type == "error"
        assert error.code == code
        assert error.title == title
        assert "secret.example" not in error.message
        assert "本次未写入 CRM" in error.message
        assert error.trace_id == "acm_123"
        if retryable:
            assert envelope.suggested_actions[0].action_id == "retry:acm_123"
            assert envelope.suggested_actions[0].label == "重试"
        else:
            assert envelope.suggested_actions == []


def test_protocol_and_auth_failures_never_gain_retry_from_message_flags() -> None:
    expected = {
        "REQUEST_PROTOCOL_ERROR": (
            "模型协议或参数不兼容",
            "当前团队配置的模型接口不接受助手请求格式，请联系团队管理员检查「设置 → AI 配置」。本次未写入 CRM。",
        ),
        "AUTHENTICATION_ERROR": (
            "模型认证失败",
            "当前配置的 API Key 无效或无权访问该模型，请联系团队管理员检查「设置 → AI 配置」。本次未写入 CRM。",
        ),
    }
    for code, (expected_title, expected_message) in expected.items():
        for message_id in ("acm_123:reply", "acm_123:atn_1:4"):
            message = _message(
                message_id,
                "供应商原文 https://secret.example sk-live",
                outcome="failure",
                error_code=code,
                retryable=True,
            )
            envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
            error = envelope.blocks[0]
            assert error.type == "error"
            assert error.code == code
            assert error.retryable is False
            assert error.actions == []
            assert envelope.suggested_actions == []
            assert "secret.example" not in error.message
            assert "sk-live" not in error.message
            assert error.title == expected_title
            assert error.message == expected_message


def test_config_error_projection_injects_open_page_action_only_for_ai_config_admins() -> None:
    for code in ("CONFIGURATION_ERROR", "AUTHENTICATION_ERROR", "REQUEST_PROTOCOL_ERROR"):
        query_msg = ConversationMessage(
            id="acm_q:reply",
            role="assistant",
            text="配置异常",
            at="2026-12-28T10:00:00",
            query_ui={
                "blocks": [
                    {
                        "id": "b_error_1",
                        "type": "error",
                        "code": code,
                        "title": "旧标题",
                        "message": "旧文案",
                        "retryable": False,
                    }
                ],
                "suggested_actions": [],
                "route": "QUERY",
                "analysis_context_chips": [],
            },
            loop_actions={"read_only": True, "model_failure": code, "retryable": False},
        )
        regular_env = project_assistant_message(
            query_msg, active_waiting=False, active_boundary=False, can_manage_ai_config=False
        )
        assert regular_env is not None
        assert regular_env.state == "failed"
        regular_err = regular_env.blocks[0]
        assert regular_err.type == "error"
        assert regular_err.actions == []
        assert "团队管理员" in regular_err.message

        admin_env = project_assistant_message(
            query_msg, active_waiting=False, active_boundary=False, can_manage_ai_config=True
        )
        assert admin_env is not None
        admin_err = admin_env.blocks[0]
        assert admin_err.type == "error"
        assert len(admin_err.actions) == 1
        assert admin_err.actions[0].type == "open_page"
        assert admin_err.actions[0].page == "ai_config"
        assert admin_err.actions[0].label == "前往 AI 配置"
        assert "请前往「设置 → AI 配置」" in admin_err.message

def test_organize_failure_keeps_saved_content_sentence_and_skips_root_retry() -> None:
    from app.services.assistant.failure_contract import ORGANIZE_FAILURE_MESSAGE

    message = _message(
        "acm_123:atn_1:4",
        ORGANIZE_FAILURE_MESSAGE,
        outcome="failure",
        error_code="UPSTREAM_TIMEOUT",
        retryable=True,
    )
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    error = envelope.blocks[0]
    assert error.type == "error"
    assert error.code == "UPSTREAM_TIMEOUT"
    assert error.title == "整理未完成"
    assert error.message == ORGANIZE_FAILURE_MESSAGE
    assert error.retryable is True
    assert error.trace_id is None
    assert envelope.suggested_actions == []

    hidden = _message(
        "acm_123:atn_1:5",
        ORGANIZE_FAILURE_MESSAGE,
        outcome="failure",
        error_code="CONFIGURATION_ERROR",
        retryable=False,
    )
    denied = project_assistant_message(hidden, active_waiting=False, active_boundary=False)
    assert denied.blocks[0].retryable is False
    assert denied.suggested_actions == []

    from app.services.assistant.failure_contract import QUALITY_GATE_FAILURE_MESSAGE, QUALITY_GATE_FAILURE_TITLE

    quality = _message(
        "acm_123:atn_1:6",
        QUALITY_GATE_FAILURE_MESSAGE,
        outcome="failure",
        error_code="UPSTREAM_TIMEOUT",
        retryable=True,
    )
    quality_envelope = project_assistant_message(quality, active_waiting=False, active_boundary=False)
    quality_error = quality_envelope.blocks[0]
    assert quality_error.title == QUALITY_GATE_FAILURE_TITLE
    assert quality_error.message == QUALITY_GATE_FAILURE_MESSAGE
    assert quality_envelope.suggested_actions == []


def test_downstream_failure_does_not_gain_a_root_retry_action() -> None:
    message = _message(
        "entry:turn:1",
        "处理未完成请重试",
        outcome="failure",
        error_code="RETRYABLE_DEPENDENCY_FAILURE",
        retryable=True,
    )
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert envelope.blocks[0].type == "error"
    assert envelope.blocks[0].message == "处理未完成请重试"
    assert envelope.blocks[0].retryable is False
    assert envelope.suggested_actions == []
    assert envelope.blocks[0].trace_id is None


def test_confirmation_card_splits_customer_segment_from_sales_date() -> None:
    content_json = {
        "temporal_evidence": {
            "version": "temporal-evidence-v1",
            "mentions": [
                {
                    "mention_id": "tm_customer",
                    "raw_text": "下个月初",
                    "source_segment_id": "seg",
                    "quote_start": 3,
                    "quote_end": 7,
                    "kind": "MONTH_SEGMENT",
                    "role": "CUSTOMER_COMMITMENT",
                    "action_id": "act_customer",
                    "year": 2026,
                    "month": 11,
                    "segment": "EARLY",
                    "granularity": "MONTH_SEGMENT",
                    "anchor_at": "2026-10-30T09:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": None,
                },
                {
                    "mention_id": "tm_sales",
                    "raw_text": "11 月 5 号",
                    "source_segment_id": "seg",
                    "quote_start": 10,
                    "quote_end": 18,
                    "kind": "MONTH_DAY",
                    "role": "SALES_FOLLOW_UP",
                    "action_id": "act_sales",
                    "granularity": "DATE",
                    "anchor_at": "2026-10-30T09:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": "2026-11-05T00:00:00",
                },
            ],
            "actions": [
                {
                    "action_id": "act_customer",
                    "owner_role": "CUSTOMER",
                    "action_text": "付款",
                    "action_status": "COMMITTED",
                    "source_segment_id": "seg",
                    "evidence_quote": "下个月初",
                    "quote_start": 3,
                    "quote_end": 7,
                    "temporal_mention_id": "tm_customer",
                },
                {
                    "action_id": "act_sales",
                    "owner_role": "SALES",
                    "action_text": "跟进付款进展",
                    "action_status": "PLANNED",
                    "source_segment_id": "seg",
                    "evidence_quote": "11 月 5 号",
                    "quote_start": 10,
                    "quote_end": 18,
                    "temporal_mention_id": "tm_sales",
                },
            ],
        }
    }
    waiting = _confirmation(
        _preview(
            activity_kind="PHONE_FOLLOW_UP",
            next_action="跟进付款进展",
            next_follow_time="2026-11-05T09:00:00",
            next_follow_time_text="11 月 5 号",
            next_follow_time_granularity="DATE",
            content_json=content_json,
        )
    )
    message = _message("m1", "确认后写入这条客户活动？", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    facts = {fact.key: fact for fact in interaction.facts}
    values = {key: fact.value for key, fact in facts.items()}
    labels = {key: fact.label for key, fact in facts.items()}
    assert labels["customer_commitment"] == "客户承诺"
    assert values["customer_commitment"] == "下个月初付款（模糊时间，未确定具体日期）"
    assert values["next_follow_time"] == "2026年11月5日（周四）09:00"
    assert facts["next_follow_time"].status_label == "默认时刻"
    assert facts["next_follow_time"].source == "原话：“11 月 5 号”"
    assert values["next_action"] == "跟进付款进展"


def test_confirmation_card_labels_a_full_month_without_a_default_day() -> None:
    content_json = {
        "temporal_evidence": {
            "version": "temporal-evidence-v1",
            "mentions": [
                {
                    "mention_id": "tm_customer",
                    "raw_text": "11月份",
                    "source_segment_id": "seg",
                    "quote_start": 2,
                    "quote_end": 6,
                    "kind": "FULL_MONTH",
                    "role": "CUSTOMER_COMMITMENT",
                    "action_id": "act_customer",
                    "year": 2026,
                    "month": 11,
                    "day": None,
                    "granularity": "FULL_MONTH",
                    "anchor_at": "2026-10-29T19:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": None,
                },
                {
                    "mention_id": "tm_sales",
                    "raw_text": "11月15号",
                    "source_segment_id": "seg",
                    "quote_start": 20,
                    "quote_end": 26,
                    "kind": "MONTH_DAY",
                    "role": "SALES_FOLLOW_UP",
                    "action_id": "act_sales",
                    "year": 2026,
                    "month": 11,
                    "day": 15,
                    "granularity": "DATE",
                    "anchor_at": "2026-10-29T19:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": "2026-11-15T00:00:00",
                },
            ],
            "actions": [
                {
                    "action_id": "act_customer",
                    "owner_role": "CUSTOMER",
                    "action_text": "预计11月份可以完成付款",
                    "action_status": "COMMITTED",
                    "source_segment_id": "seg",
                    "evidence_quote": "预计11月份可以完成付款",
                    "quote_start": 0,
                    "quote_end": 12,
                    "temporal_mention_id": "tm_customer",
                },
                {
                    "action_id": "act_sales",
                    "owner_role": "SALES",
                    "action_text": "11月15号跟进付款方面的情况",
                    "action_status": "PLANNED",
                    "source_segment_id": "seg",
                    "evidence_quote": "11月15号跟进付款方面的情况",
                    "quote_start": 13,
                    "quote_end": 28,
                    "temporal_mention_id": "tm_sales",
                },
            ],
        }
    }
    waiting = _confirmation(
        _preview(
            activity_kind="WECHAT_FOLLOW_UP",
            title="微信跟进",
            summary="预计11月份可以完成付款，11月15号跟进。",
            next_action="11月15号跟进付款方面的情况",
            next_follow_time="2026-11-15T09:00:00",
            next_follow_time_text="11月15号",
            next_follow_time_granularity="DATE",
            content_json=content_json,
        )
    )
    message = _message("m_full_month", "确认后写入这条客户活动？", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    values = {fact.key: fact.value for fact in interaction.facts}
    assert values["customer_commitment"] == "预计11月份可以完成付款（整月，未确定具体日期）"
    assert values["next_follow_time"] == "2026年11月15日（周日）09:00"
    assert values["next_action"] == "11月15号跟进付款方面的情况"
    assert "11月1日" not in values["customer_commitment"]
    assert "11月30" not in values["customer_commitment"]


def _follow_time_fact(**preview: object):
    waiting = _confirmation(_preview(**preview))
    message = _message("m_time", "确认后写入这条客户活动？", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    return next(fact for fact in interaction.facts if fact.key == "next_follow_time")


def test_temporal_confirmation_uses_full_chinese_date_and_source_quote() -> None:
    waiting = _confirmation(
        _preview(
            next_follow_time="2026-12-05T09:00:00",
            next_follow_time_text="12 月 5 号",
            next_follow_time_granularity="DATE",
        )
    )
    envelope = project_assistant_message(
        _message("normalized_date", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    assert [block.type for block in envelope.blocks] == ["interaction"]
    facts = [fact for fact in envelope.blocks[0].facts if fact.key == "next_follow_time"]
    assert len(facts) == 1
    assert facts[0].value == "2026年12月5日（周六）09:00"
    assert facts[0].source == "原话：“12 月 5 号”"


def test_temporal_correction_stays_in_existing_date_fact_source() -> None:
    waiting = _confirmation(
        _preview(
            next_follow_time="2026-12-06T09:00:00",
            next_follow_time_text="改成 6 号",
            next_follow_time_granularity="DATE",
            content_json={
                "temporal_evidence": {
                    "version": "temporal-evidence-v1",
                    "primary_action_id": "business_current",
                    "actions": [],
                    "mentions": [
                        {
                            "mention_id": "tm_old",
                            "raw_text": "12 月 5 号",
                            "source_segment_id": "seg_old",
                            "quote_start": 0,
                            "quote_end": 8,
                            "kind": "MONTH_DAY",
                            "role": "SALES_FOLLOW_UP",
                            "action_id": "business_current",
                            "granularity": "DATE",
                            "anchor_at": "2026-11-05T10:00:00",
                            "resolution_status": "RESOLVED",
                            "resolved_at": "2026-12-05T09:00:00",
                            "state": "SUPERSEDED",
                        },
                        {
                            "mention_id": "tm_new",
                            "raw_text": "6 号",
                            "source_segment_id": "seg_new",
                            "quote_start": 3,
                            "quote_end": 6,
                            "kind": "DAY_OF_MONTH",
                            "role": "SALES_FOLLOW_UP",
                            "action_id": "business_current",
                            "granularity": "DATE",
                            "anchor_at": "2026-11-05T10:01:00",
                            "resolution_status": "RESOLVED",
                            "resolved_at": "2026-12-06T09:00:00",
                            "correction_of": "tm_old",
                        },
                    ],
                }
            },
        )
    )
    envelope = project_assistant_message(
        _message("corrected_date", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    interaction = envelope.blocks[0]
    fact = next(fact for fact in interaction.facts if fact.key == "next_follow_time")
    assert fact.value == "2026年12月6日（周日）09:00"


def test_communication_time_is_read_only_fact_without_followup_prompt() -> None:
    content_json = {
        "temporal_evidence": {
            "version": "temporal-evidence-v1",
            "mentions": [
                {
                    "mention_id": "tm_meeting",
                    "raw_text": "今天",
                    "source_segment_id": "seg_meeting",
                    "quote_start": 0,
                    "quote_end": 2,
                    "kind": "RELATIVE_DAY",
                    "role": "COMMUNICATION_TIME",
                    "granularity": "DATE",
                    "anchor_at": "2026-11-05T10:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": "2026-11-05T00:00:00",
                    "communication_time": True,
                }
            ],
            "actions": [],
        }
    }
    waiting = _confirmation(_preview(content_json=content_json, next_action=None))
    envelope = project_assistant_message(
        _message("meeting_time", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    assert [block.type for block in envelope.blocks] == ["interaction"]
    interaction = envelope.blocks[0]
    facts = {fact.key: fact for fact in interaction.facts}
    assert facts["communication_time"].value == "2026年11月5日（周四）"
    assert facts["communication_time"].source == "原话：“今天”"
    assert facts["communication_time"].options == []
    assert "next_follow_time" not in facts
    assert interaction.interaction_type == "confirmation"


def test_malformed_temporal_evidence_does_not_break_confirmation_projection() -> None:
    waiting = _confirmation(
        _preview(
            content_json={
                "temporal_evidence": {
                    "version": "temporal-evidence-v1",
                    "mentions": [{"legacy": "payload"}],
                    "actions": [],
                }
            },
            next_action=None,
            next_follow_time="2026-11-11T09:00:00",
            next_follow_time_text="下周三",
            next_follow_time_granularity="DATE",
        )
    )
    envelope = project_assistant_message(
        _message("malformed_temporal_evidence", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    assert [block.type for block in envelope.blocks] == ["interaction"]
    interaction = envelope.blocks[0]
    assert interaction.interaction_type == "confirmation"
    facts = {fact.key: fact for fact in interaction.facts}
    assert "communication_time" not in facts
    assert facts["next_follow_time"].value == "2026年11月11日（周三）09:00"
    assert facts["next_follow_time"].source == "原话：“下周三”"

def test_mixed_malformed_temporal_evidence_keeps_valid_confirmation_labels() -> None:
    waiting = _confirmation(
        _preview(
            content_json={
                "temporal_evidence": {
                    "version": "temporal-evidence-v1",
                    "primary_action_id": "act_sales",
                    "mentions": [
                        {"legacy": "mention"},
                        {
                            "mention_id": "tm_customer",
                            "raw_text": "月底",
                            "source_segment_id": "seg",
                            "quote_start": 0,
                            "quote_end": 2,
                            "kind": "MONTH_SEGMENT",
                            "role": "CUSTOMER_COMMITMENT",
                            "action_id": "act_customer",
                            "year": 2026,
                            "month": 11,
                            "day": None,
                            "segment": "LATE",
                            "granularity": "MONTH_SEGMENT",
                            "anchor_at": "2026-11-01T09:00:00",
                            "resolution_status": "RESOLVED",
                            "resolved_at": None,
                        },
                        {
                            "mention_id": "tm_sales",
                            "raw_text": "11月15号",
                            "source_segment_id": "seg",
                            "quote_start": 3,
                            "quote_end": 9,
                            "kind": "MONTH_DAY",
                            "role": "SALES_FOLLOW_UP",
                            "action_id": "act_sales",
                            "year": 2026,
                            "month": 11,
                            "day": 15,
                            "granularity": "DATE",
                            "anchor_at": "2026-11-01T09:00:00",
                            "resolution_status": "RESOLVED",
                            "resolved_at": "2026-11-15T00:00:00",
                        },
                    ],
                    "actions": [
                        {"legacy": "action"},
                        {
                            "action_id": "act_customer",
                            "owner_role": "CUSTOMER",
                            "action_text": "付款",
                            "action_status": "COMMITTED",
                            "source_segment_id": "seg",
                            "evidence_quote": "月底",
                            "quote_start": 0,
                            "quote_end": 2,
                            "temporal_mention_id": "tm_customer",
                        },
                        {
                            "action_id": "act_sales",
                            "owner_role": "SALES",
                            "action_text": "跟进付款进展",
                            "action_status": "PLANNED",
                            "source_segment_id": "seg",
                            "evidence_quote": "11月15号",
                            "quote_start": 3,
                            "quote_end": 9,
                            "temporal_mention_id": "tm_sales",
                        },
                    ],
                }
            },
            next_action="跟进付款进展",
            next_follow_time=None,
            next_follow_time_text=None,
            next_follow_time_granularity="DATE",
        )
    )
    envelope = project_assistant_message(
        _message("mixed_malformed_temporal_evidence", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    assert [block.type for block in envelope.blocks] == ["interaction"]
    interaction = envelope.blocks[0]
    assert interaction.interaction_type == "confirmation"
    values = {fact.key: fact.value for fact in interaction.facts}
    assert values["customer_commitment"] == "月底付款（模糊时间，未确定具体日期）"
    assert values["next_follow_time"] == "11月15号"


def test_user_edited_communication_time_overrides_temporal_evidence() -> None:
    content_json = {
        "activity_edit_times": {
            "communication_time": {
                "value": "2026-11-20T14:00",
                "resolved_at": "2026-11-20T14:00:00",
                "granularity": "DATETIME",
                "source": "USER",
            }
        },
        "temporal_evidence": {
            "version": "temporal-evidence-v1",
            "mentions": [
                {
                    "mention_id": "tm_old",
                    "raw_text": "上周",
                    "source_segment_id": "seg_old",
                    "quote_start": 0,
                    "quote_end": 3,
                    "kind": "RELATIVE_DAY",
                    "role": "COMMUNICATION_TIME",
                    "granularity": "DATE",
                    "anchor_at": "2026-11-20T10:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": "2026-11-13T00:00:00",
                    "communication_time": True,
                }
            ],
            "actions": [],
        },
    }
    waiting = _confirmation(_preview(content_json=content_json, next_action=None))
    envelope = project_assistant_message(
        _message("edited_meeting_time", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    interaction = envelope.blocks[0]
    fact = next(fact for fact in interaction.facts if fact.key == "communication_time")
    assert fact.value == "2026年11月20日（周五）14:00"
    assert fact.value != "2026年11月13日（周五）"
    assert fact.source is None


def test_user_edited_communication_date_shows_date_without_midnight_time() -> None:
    waiting = _confirmation(
        _preview(
            content_json={
                "activity_edit_times": {
                    "communication_time": {
                        "value": "2026-11-20",
                        "resolved_at": "2026-11-20T00:00:00",
                        "granularity": "DATE",
                        "source": "USER",
                    }
                }
            },
            next_action=None,
        )
    )
    envelope = project_assistant_message(
        _message("edited_meeting_date", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    interaction = envelope.blocks[0]
    fact = next(fact for fact in interaction.facts if fact.key == "communication_time")
    assert fact.value == "2026年11月20日（周五）"


def test_cleared_communication_time_restores_the_evidence_row_like_the_write() -> None:
    waiting = _confirmation(
        _preview(
            content_json={
                "activity_edit_times": {
                    "communication_time": {
                        "value": None,
                        "resolved_at": None,
                        "granularity": "UNKNOWN",
                        "source": "USER",
                    }
                },
                "temporal_evidence": {
                    "version": "temporal-evidence-v1",
                    "mentions": [
                        {
                            "mention_id": "tm_old",
                            "raw_text": "上周",
                            "source_segment_id": "seg_old",
                            "quote_start": 0,
                            "quote_end": 3,
                            "kind": "RELATIVE_DAY",
                            "role": "COMMUNICATION_TIME",
                            "granularity": "DATE",
                            "anchor_at": "2026-11-20T10:00:00",
                            "resolution_status": "RESOLVED",
                            "resolved_at": "2026-11-13T00:00:00",
                            "communication_time": True,
                        }
                    ],
                    "actions": [],
                },
            },
            next_action=None,
        )
    )
    envelope = project_assistant_message(
        _message("cleared_meeting_time", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    interaction = envelope.blocks[0]
    fact = next(item for item in interaction.facts if item.key == "communication_time")
    assert fact.value == "2026年11月13日（周五）"
    assert fact.source == "原话：“上周”"


def test_cleared_communication_time_without_evidence_has_no_fact() -> None:
    waiting = _confirmation(
        _preview(
            content_json={
                "activity_edit_times": {
                    "communication_time": {
                        "value": None,
                        "resolved_at": None,
                        "granularity": "UNKNOWN",
                        "source": "USER",
                    }
                }
            },
            next_action=None,
        )
    )
    envelope = project_assistant_message(
        _message("cleared_meeting_time_without_evidence", waiting.prompt, _task(waiting=waiting)),
        active_waiting=True,
        active_boundary=False,
    )
    interaction = envelope.blocks[0]
    assert all(fact.key != "communication_time" for fact in interaction.facts)

def test_follow_time_shows_the_frozen_year_and_default_reminder_hour() -> None:
    fact = _follow_time_fact(
        next_follow_time="2027-01-15T09:00:00",
        next_follow_time_text="明年 1 月 15 号",
        next_follow_time_granularity="DATE",
    )
    assert (fact.value, fact.status_label, fact.source) == (
        "2027年1月15日（周五）09:00",
        "默认时刻",
        "原话：“明年 1 月 15 号”",
    )


def test_follow_time_with_a_spoken_clock_has_no_default_tag() -> None:
    fact = _follow_time_fact(
        next_follow_time="2026-11-11T15:00:00",
        next_follow_time_text="下周三下午 3 点",
        next_follow_time_granularity="DATETIME",
    )
    assert (fact.value, fact.status_label, fact.source) == (
        "2026年11月11日（周三）15:00",
        None,
        "原话：“下周三下午 3 点”",
    )


def test_follow_time_frozen_at_midnight_shows_what_is_written_without_the_default_tag() -> None:
    fact = _follow_time_fact(
        next_follow_time="2026-11-05T00:00:00",
        next_follow_time_text="11 月 5 号",
        next_follow_time_granularity="DATE",
    )
    assert (fact.value, fact.status_label) == ("2026年11月5日（周四）00:00", None)


def test_follow_time_without_a_resolved_instant_keeps_the_spoken_phrase() -> None:
    fact = _follow_time_fact(
        next_follow_time=None, next_follow_time_text="下周找时间", next_follow_time_granularity="UNKNOWN"
    )
    assert (fact.value, fact.status_label, fact.source) == ("下周找时间", None, None)


def test_activity_kind_card_offers_the_seven_kinds_and_the_trigger_wording() -> None:
    waiting = TaskWaiting(
        type="ACTIVITY_KIND",
        field="activity_kind",
        question_id="q_kind",
        prompt="这次沟通属于哪种活动？",
        action_id="act_kind",
        expected_version=1,
        candidates=kind_choice_candidates(),
        hint="原文提到：微信、线上会议",
    )
    message = _message("m_kind", waiting.prompt, _task(activity_kind=None, waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)

    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    assert interaction.state == "ACTIVE"
    assert interaction.interaction_type == "choice"
    assert interaction.business_action == "select_activity_kind"
    assert interaction.submit_action_id == "act_kind"
    assert interaction.submit_on_select is True
    assert interaction.hint == "原文提到：微信、线上会议"
    assert [option.value for option in interaction.options] == [
        candidate["id"] for candidate in kind_choice_candidates()
    ]
    assert [option.group for option in interaction.options] == ["会议", "会议", "跟进", "跟进", "跟进", "跟进", "跟进"]
    assert [option.label for option in interaction.options] == [
        "线上会议",
        "线下会议",
        "电话跟进",
        "微信跟进",
        "邮件跟进",
        "拜访跟进",
        "其他跟进",
    ]
    assert interaction.options[3].description == "微信 / 企业微信"


def test_history_keeps_the_chosen_kind_submitted_and_read_only() -> None:
    kind_waiting = TaskWaiting(
        type="ACTIVITY_KIND",
        field="activity_kind",
        question_id="q_kind",
        prompt="这次沟通属于哪种活动？",
        action_id="act_kind",
        expected_version=1,
        candidates=kind_choice_candidates(),
        hint="原文提到：微信",
    )
    history = _message("m_kind", kind_waiting.prompt, _task(activity_kind=None, waiting=kind_waiting))
    focused = _task(
        activity_kind="FOLLOW_UP",
        draft=TaskDraft(channel_kind="WECHAT_FOLLOW_UP"),
        waiting=_confirmation(_preview(activity_kind="WECHAT_FOLLOW_UP")),
    )

    finalize_assistant_ui([history], focused_task=focused, pending_choice=None)

    assert history.ui is not None
    interaction = next(block for block in history.ui.blocks if block.type == "interaction")
    assert interaction.state == "SUBMITTED"
    assert interaction.submitted_values == {"choice": "WECHAT_FOLLOW_UP"}
    assert interaction.submit_action_id is None


def test_confirmation_names_the_chosen_kind_and_offers_only_its_family_inline() -> None:
    """Meeting and follow-up content differ: crossing the family is said in a sentence, never an inline tile."""
    preview = _preview(
        activity_kind="WECHAT_FOLLOW_UP",
        channel_status="recognized",
        channel_status_label="已选择",
        channel_source_text="你选择：微信跟进",
        channel_options=[*FOLLOW_UP_KINDS, *MEETING_KINDS],
    )

    def project(waiting: TaskWaiting) -> InteractionBlock:
        message = _message("m_confirm", "确认后写入这条客户活动？", _task(activity_kind="FOLLOW_UP", waiting=waiting))
        envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
        return next(block for block in envelope.blocks if block.type == "interaction")

    interaction = project(_confirmation(preview))
    fact = next(item for item in interaction.facts if item.key == "activity_kind")
    assert fact.value == "微信跟进"
    assert fact.status_label == "已选择"
    assert fact.source == "你选择：微信跟进"
    assert [option.value for option in fact.options] == list(FOLLOW_UP_KINDS)
    # The only two commands are 「取消」 and 「确认写入」: a content change is typed, not a form (CRM-296).
    assert interaction.secondary_action is None and interaction.form_revision == 1
    # The inline edit echoes form_revision; a card issued without one cannot offer it.
    legacy = project(_confirmation(preview, form_revision=None))
    assert legacy.form_revision is None
    assert not next(item for item in legacy.facts if item.key == "activity_kind").options


def test_required_kind_keeps_the_reason_when_the_text_names_no_channel() -> None:
    preview = _preview(
        activity_kind=None,
        channel_status="required",
        channel_status_label="请选择类型",
        channel_source_text="原文没有写明渠道",
        channel_options=[*FOLLOW_UP_KINDS, *MEETING_KINDS],
    )
    message = _message(
        "m_required", "确认后写入这条客户活动？", _task(activity_kind=None, waiting=_confirmation(preview))
    )
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)

    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    fact = next(item for item in interaction.facts if item.key == "activity_kind")
    assert fact.source == "原文没有写明渠道"
    # No kind yet means no family to stay in: every issued kind is offered.
    every_kind = (*FOLLOW_UP_KINDS, *MEETING_KINDS)
    assert [option.label for option in fact.options] == [_KIND_LABELS[kind] for kind in every_kind]


def test_verified_comparison_keeps_both_sources_and_score_with_full_details() -> None:
    preview = _preview(
        comparison={
            "kind": "RESCHEDULE", "subject": "评审", "action_id": "action_1",
            "summary": "评审由11月12日改至11月13日",
            "current": {"segment_id": "s1", "quote_start": 0, "quote_end": 12, "quote": "客户将评审改至11月13日"},
            "previous": {
                "ref": "A1", "source_type": "电话跟进", "occurred_at": "2026-11-10",
                "quote_start": 0, "quote_end": 9, "quote": "评审定于11月12日",
            },
            "previous_date": "2026-11-12", "current_date": "2026-11-13",
        },
        opportunity_name="续费项目", opportunity_stage="方案评审",
        context_status="已核对历史记录", context_notices=[f"来源提示{i}" for i in range(12)],
        ignored_noise_summary="已忽略发言时间",
        next_follow_time="2026-11-13T09:00:00", next_follow_time_granularity="DATE",
    )
    envelope = project_assistant_message(
        _message("comparison", "确认", _task(waiting=_confirmation(preview)), reply_category="needs_info"),
        active_waiting=True, active_boundary=False,
    )
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    facts = {fact.key: fact for fact in interaction.facts}
    assert len(facts) <= 20
    assert facts["comparison_current"].value == "客户将评审改至11月13日"
    assert facts["comparison_previous"].value == "评审定于11月12日"
    assert facts["comparison_previous"].source == "电话跟进 · 2026-11-10"
    assert facts["opportunity"].value == "续费项目 · 方案评审"
    assert facts["score"].value == "88 / 100"
    assert facts["score_reason"].value == "原评分"
    assert "change_signal" not in facts


def test_legacy_signal_is_not_promoted_to_an_unverified_comparison() -> None:
    preview = _preview(change_signal="推进", change_summary="旧判断", opportunity_name="旧商机")
    envelope = project_assistant_message(
        _message("legacy", "确认", _task(waiting=_confirmation(preview)), reply_category="needs_info"),
        active_waiting=False, active_boundary=False,
    )
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    assert {fact.key for fact in interaction.facts}.isdisjoint({"change_signal", "change_summary"})
    assert next(fact.value for fact in interaction.facts if fact.key == "opportunity") == "旧商机"
    assert interaction.submit_action_id is None


def _round_task(*, batch_id="afb_one", version=1, done=False, title="核对采购安排", state="current"):
    return _task(
        version=version,
        committed=[{"kind": "customer_activity", "public_id": "activity_one"}],
        waiting=None if done else TaskWaiting(
            type="FOLLOW_UP_DISPOSITION", field="follow_up_disposition", question_id="q_round",
            action_id="action_round", expected_version=version, prompt="历史跟进任务",
        ),
        follow_up_disposition={
            "batch_id": batch_id, "status": "DONE" if done else "ACTIVE",
            "items": [{"item_id": "i1", "task_public_id": "fut_one", "title": title,
                       "state": state, "related": True, "evidence_quote": "已核对采购安排",
                       "result_title": "已完成" if state == "complete" else None}],
        },
    )


def test_activity_carrier_is_not_swallowed_by_disposition_waiting():
    task = _round_task()
    messages = [_message("written", "活动已写入", task, outcome="activity_written")]
    finalize_assistant_ui(messages, focused_task=task, pending_choice=None)
    blocks = [block for message in messages if message.ui for block in message.ui.blocks]
    assert sum(block.type == "action_result" and block.status == "SUCCESS" for block in blocks) == 1
    assert sum(block.type == "interaction" for block in blocks) == 1
    assert not any(block.type == "notice" and block.tone == "success" for block in blocks)


def test_final_disposition_anchors_on_question_slot_despite_title_change():
    early = _message("early", "历史跟进任务", _round_task(), outcome="follow_up_disposition")
    final = _message(
        "final",
        "已完成 1 条",
        _round_task(version=2, done=True, title="采购安排新标题", state="complete"),
        outcome="follow_up_disposition",
    )
    messages = [early, final]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    visible = [message for message in messages if not message.projection or message.projection.visibility != "COVERED"]
    assert [message.id for message in visible] == ["early"]
    assert final.projection.visibility == "COVERED"
    assert final.projection.covered_by == "early"
    interaction = next(block for block in early.ui.blocks if block.type == "interaction")
    assert interaction.disposition_items[0].state == "complete"
    assert interaction.disposition_items[0].title == "采购安排新标题"
    assert interaction.state == "READ_ONLY" and interaction.submit_action_id is None


def test_disposition_fallback_survives_without_loaded_final_carrier():
    early = _message("early", "先放着", _round_task(state="hold"), outcome="follow_up_disposition")
    messages = [early]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    assert early.projection.visibility == "FALLBACK_RECEIPT"
    assert early.ui is not None
    assert all(block.type != "interaction" for block in early.ui.blocks)
    assert any(block.type == "notice" and "先放着" in block.text for block in early.ui.blocks)

def test_distinct_disposition_batches_do_not_cover_each_other():
    messages = [
        _message(
            "one", "已完成", _round_task(batch_id="afb_one", done=True, state="complete"),
            outcome="follow_up_disposition",
        ),
        _message(
            "two", "已完成", _round_task(batch_id="afb_two", done=True, state="complete"),
            outcome="follow_up_disposition",
        ),
    ]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    assert all(message.projection.visibility != "COVERED" for message in messages)

def test_malformed_disposition_identity_does_not_cover_a_source_card():
    carrier = _message(
        "carrier", "最终", _round_task(version=2, done=True, state="complete"),
        outcome="follow_up_disposition",
    )
    source_task = _round_task(version=1, state="hold")
    source_task.follow_up_disposition["items"][0]["item_id"] = None
    source = _message("source", "先放着", source_task, outcome="follow_up_disposition")
    messages = [source, carrier]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    assert source.projection.visibility != "COVERED"

def test_disposition_fallback_receipt_keeps_result_and_evidence():
    task = _round_task(state="unknown")
    item = task.follow_up_disposition["items"][0]
    item.update({
        "result_title": "结果待核对",
        "result_message": "未确认是否已处理",
        "evidence_quote": "客户要求人工核对",
    })
    message = _message("unknown", "历史跟进任务", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=None, pending_choice=None)
    assert message.ui is not None
    notice = next(block for block in message.ui.blocks if block.type == "notice")
    assert "结果待核对" in notice.text
    assert "未确认是否已处理" in notice.text
    assert "客户要求人工核对" in notice.text


def test_failure_with_stale_coverage_metadata_stays_visible():
    from app.schemas.assistant_conversation import ConversationProjection

    message = _message("failure", "权限拒绝", _round_task(), outcome="failure")
    message.projection = ConversationProjection(visibility="COVERED", covered_by="success")
    finalize_assistant_ui([message], focused_task=None, pending_choice=None)
    assert message.ui is not None
    assert message.projection is None or message.projection.visibility == "VISIBLE"


def test_covered_receipt_retains_server_rendered_read_only_ui():
    source = _message("early", "先放着", _round_task(state="hold"), outcome="follow_up_disposition")
    carrier = _message("final", "先放着 1 条", _round_task(version=2, done=True, state="hold"),
                       outcome="follow_up_disposition")
    finalize_assistant_ui([source, carrier], focused_task=None, pending_choice=None)
    assert source.projection.visibility == "VISIBLE"
    assert carrier.projection.visibility == "COVERED"
    assert carrier.projection.covered_by == "early"
    assert carrier.ui is not None
    assert all(block.type != "interaction" or block.submit_action_id is None for block in carrier.ui.blocks)
    interaction = next(block for block in carrier.ui.blocks if block.type == "interaction")
    assert interaction.state == "READ_ONLY"
    assert any("核对采购安排" in item.title for item in interaction.disposition_items)

def test_missing_evidence_reason_in_carrier_preserves_fallback():
    task = _round_task(state="hold")
    task.follow_up_disposition["items"][0]["evidence_reason"] = "必须人工核对历史版本"
    source = _message("source", "先放着", task, outcome="follow_up_disposition")
    carrier = _message("final", "先放着 1 条", _round_task(version=2, done=True, state="hold"),
                       outcome="follow_up_disposition")
    finalize_assistant_ui([source, carrier], focused_task=None, pending_choice=None)
    assert source.projection.visibility == "FALLBACK_RECEIPT"
    assert any(block.type == "notice" and "必须人工核对历史版本" in block.text for block in source.ui.blocks)


def test_duplicate_item_identities_in_carrier_do_not_cover_a_source():
    task = _round_task(version=2, done=True, state="hold")
    task.follow_up_disposition["items"].append(dict(task.follow_up_disposition["items"][0]))
    source = _message("source", "先放着", _round_task(state="hold"), outcome="follow_up_disposition")
    carrier = _message("final", "先放着 1 条", task, outcome="follow_up_disposition")
    finalize_assistant_ui([source, carrier], focused_task=None, pending_choice=None)
    assert source.projection.visibility != "COVERED"


def test_disposition_projection_rejects_empty_identity_strings():
    import pytest
    from pydantic import ValidationError

    from app.schemas.assistant_conversation import ConversationDispositionProjection

    with pytest.raises(ValidationError):
        ConversationDispositionProjection(task_public_id="ast_one", batch_id="afb_one", item_ids=[""])


def test_large_fallback_preserves_every_task_without_exceeding_ui_contract():
    from app.services.agent.ui.schemas import AgentUIEnvelope

    task = _round_task(state="failed")
    task.follow_up_disposition["items"] = [
        {"item_id": f"i{index}", "task_public_id": f"fut_{index}", "title": f"任务{index:03d}" + "长" * 240,
         "state": "failed", "related": True, "evidence_quote": "证" * 250,
         "result_title": "未能完成", "result_message": "因" * 480}
        for index in range(100)
    ]
    message = _message("large", "历史跟进任务", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=None, pending_choice=None)
    assert message.ui is not None
    AgentUIEnvelope.model_validate(message.ui.model_dump(mode="json"))
    blocks = [part for block in message.ui.blocks for part in (block.blocks if block.type == "composite" else [block])]
    texts = "".join(block.text for block in blocks if block.type == "notice")
    assert all(f"任务{index:03d}" in texts for index in range(100))
    assert len(blocks) <= 30


def test_activity_legacy_receipt_is_covered_but_retains_accepted_result_ui():
    from app.schemas.assistant_conversation import ConversationProjection

    accepted = _message("accepted", "已写入", _round_task(), outcome="activity_written")
    legacy = _message("legacy", "旧回执", outcome="activity_written")
    legacy.projection = ConversationProjection(activity_public_id="activity_one")
    messages = [legacy, accepted]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    visible = [message for message in messages if not message.projection or message.projection.visibility != "COVERED"]
    assert sum(block.type == "action_result" for message in visible if message.ui for block in message.ui.blocks) == 1
    assert legacy.projection.visibility == "COVERED"
    assert legacy.ui.blocks[0].type == "action_result"


def test_coverage_is_stable_on_reprojection_and_incoming_order():
    for reverse in (True, False):
        source = _message("source", "先放着", _round_task(state="hold"), outcome="follow_up_disposition")
        carrier = _message("final", "先放着 1 条", _round_task(version=2, done=True, state="hold"),
                           outcome="follow_up_disposition")
        messages = [carrier, source] if reverse else [source, carrier]
        finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
        first = [message.model_dump(mode="json") for message in messages]
        finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
        assert [message.model_dump(mode="json") for message in messages] == first
        assert source.projection.visibility == "VISIBLE"
        assert carrier.projection.visibility == "COVERED"
        assert carrier.projection.covered_by == "source"


def test_disposition_stays_above_user_reply_with_completion_below():
    user_before = _message("u1", "不保存：客户简称", role="user", at="2026-10-28T10:00:00")
    question_task = _round_task(version=1, done=False, state="current")
    question_task.follow_up_disposition["customer_public_id"] = "cust_1"
    question = _message("m_q", "历史跟进任务", question_task, outcome="follow_up_disposition", at="2026-10-28T10:00:01")
    user_reply = _message("u2", "标记完成：核对采购安排", role="user", at="2026-10-28T10:00:02")
    final_task = _round_task(version=2, done=True, state="complete").model_copy(update={"status": "COMPLETED"})
    final_task.follow_up_disposition["customer_public_id"] = "cust_1"
    final = _message("m_f", "已完成 1 条", final_task, outcome="follow_up_disposition", at="2026-10-28T10:00:03")
    messages = [user_before, question, user_reply, final]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    visible = [message for message in messages if not message.projection or message.projection.visibility != "COVERED"]
    assert [message.id for message in visible] == ["u1", "m_q", "u2", "completion:ast_one"]
    interaction = next(block for block in question.ui.blocks if block.type == "interaction")
    assert interaction.state == "READ_ONLY"
    assert interaction.submit_action_id is None
    assert interaction.secondary_action is None
    assert interaction.disposition_items[0].state == "complete"
    assert any(link.page == "follow_up_tasks" and link.customer_public_id == "cust_1" for link in question.links)
    assert final.projection.visibility == "COVERED"
    assert final.projection.covered_by == "m_q"


def test_disposition_in_place_anchor_covers_suppress_and_unknown_boundaries():
    # Boundary 1: suppress_week (hold + suppression applied)
    q1 = _message("q1", "历史跟进任务", _round_task(batch_id="afb_hold", version=1, state="current"),
                  outcome="follow_up_disposition", at="2026-10-28T10:00:01")
    u1 = _message("u1", "本周不再提示", role="user", at="2026-10-28T10:00:02")
    f1_task = _round_task(batch_id="afb_hold", version=2, done=True, state="hold")
    f1_task.follow_up_disposition["suppression_status"] = "applied"
    f1 = _message("f1", "已记录", f1_task, outcome="follow_up_disposition", at="2026-10-28T10:00:03")
    messages_hold = [q1, u1, f1]
    finalize_assistant_ui(messages_hold, focused_task=None, pending_choice=None)
    visible_hold = [m for m in messages_hold if not m.projection or m.projection.visibility != "COVERED"]
    assert [m.id for m in visible_hold] == ["q1", "u1"]
    card1 = next(b for b in q1.ui.blocks if b.type == "interaction")
    assert card1.state == "READ_ONLY"
    assert card1.disposition_items[0].state == "hold"
    assert card1.hint and "本周不再提示此客户的历史任务" in card1.hint

    # Boundary 2: unknown / 结果待核对 (fail-closed)
    q2 = _message("q2", "历史跟进任务", _round_task(batch_id="afb_unk", version=1, state="current"),
                  outcome="follow_up_disposition", at="2026-10-28T10:01:01")
    u2 = _message("u2", "标记完成：核对采购安排", role="user", at="2026-10-28T10:01:02")
    f2_task = _round_task(batch_id="afb_unk", version=2, done=True, state="unknown")
    f2_task.follow_up_disposition["items"][0].update({
        "result_title": "结果待核对",
        "result_message": "请在客户追踪页核对是否已完成",
    })
    f2 = _message("f2", "结果待核对", f2_task, outcome="follow_up_disposition", at="2026-10-28T10:01:03")
    messages_unk = [q2, u2, f2]
    finalize_assistant_ui(messages_unk, focused_task=None, pending_choice=None)
    visible_unk = [m for m in messages_unk if not m.projection or m.projection.visibility != "COVERED"]
    assert [m.id for m in visible_unk] == ["q2", "u2"]
    card2 = next(b for b in q2.ui.blocks if b.type == "interaction")
    assert card2.state == "READ_ONLY"
    assert card2.submit_action_id is None
    assert card2.disposition_items[0].state == "unknown"
    assert card2.hint and "结果待核对" in card2.hint


def test_disposition_split_from_activity_anchors_before_user_reply_and_keeps_activity():
    written = _message("written", "活动已写入", _round_task(version=1, state="current"),
                       outcome="activity_written", at="2026-10-28T10:00:01")
    user_reply = _message("u_reply", "标记完成：核对采购安排", role="user", at="2026-10-28T10:00:02")
    final = _message("final", "已完成 1 条", _round_task(version=2, done=True, state="complete"),
                     outcome="follow_up_disposition", at="2026-10-28T10:00:03")
    messages = [written, user_reply, final]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    visible = [m for m in messages if not m.projection or m.projection.visibility != "COVERED"]
    assert [m.id for m in visible] == ["written", "written:disposition", "u_reply"]
    assert any(b.type == "action_result" and b.status == "SUCCESS" for b in written.ui.blocks)
    split_card = next(b for b in visible[1].ui.blocks if b.type == "interaction")
    assert split_card.state == "READ_ONLY"
    assert split_card.disposition_items[0].state == "complete"
    assert final.projection.visibility == "COVERED"
    assert final.projection.covered_by == "written:disposition"


def test_legacy_final_disposition_without_question_card_stays_visible():
    final = _message("final_only", "已完成 1 条", _round_task(version=2, done=True, state="complete"),
                     outcome="follow_up_disposition")
    messages = [final]
    finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
    assert final.projection.visibility == "VISIBLE"
    card = next(b for b in final.ui.blocks if b.type == "interaction")
    assert card.state == "READ_ONLY"
    assert card.disposition_items[0].state == "complete"

def test_forms_preserve_server_fields_and_only_live_form_can_submit_or_cancel() -> None:
    product = {
        "key": "product_public_id", "label": "产品", "field_type": "select",
        "default_value": "product_one", "options": [{"value": "product_one", "label": "产品一"}],
    }
    module = {
        "key": "product_module_public_ids", "label": "模块", "field_type": "multi_select",
        "depends_on_key": "product_public_id", "error_message": "请选择模块",
        "options": [{"value": "module_one", "label": "模块一", "depends_on_value": "product_one"}],
    }
    summary = {
        "key": "summary", "label": "摘要", "field_type": "textarea", "min_length": 1, "max_length": 300,
        "default_value": "沟通摘要", "source_label": "来自原文",
    }
    proposal = TaskWaiting(
        type="PROPOSAL_FORM", field="proposal:opportunity_create", question_id="q_form", prompt="为当前客户新建商机",
        action_id="act_form", expected_version=1, form_revision=2, form_fields=[product, module],
    )
    edit = TaskWaiting(
        type="CONFIRMATION_EDIT", field="activity_write", question_id="q_edit", prompt="修改活动内容",
        action_id="act_edit", expected_version=2, form_revision=1, form_fields=[summary],
    )
    focused = _task(waiting=proposal)
    messages = [_message("edit", edit.prompt, _task(waiting=edit)), _message("form", proposal.prompt, focused)]
    finalize_assistant_ui(messages, focused_task=focused, pending_choice=None)
    old, live = (message.ui.blocks[0] for message in messages)
    assert old.interaction_type == live.interaction_type == "form"
    assert old.business_action == "edit_confirmation" and live.business_action == "create_opportunity_proposal"
    assert old.state == "READ_ONLY" and old.submit_action_id is None and not old.allow_cancel
    assert live.state == "ACTIVE" and live.submit_action_id == "act_form" and live.allow_cancel
    assert old.fields[0].source_label == "来自原文"
    assert live.fields[1].options[0].depends_on_value == live.fields[0].default_value
    assert live.fields[1].depends_on_key == live.fields[0].key
    assert live.fields[1].error_message == "请选择模块"


def test_malformed_edit_form_does_not_expose_generic_input() -> None:
    waiting = TaskWaiting(
        type="CONFIRMATION_EDIT", field="activity_write", question_id="q_edit", prompt="修改活动内容",
        action_id="act_edit", expected_version=1, form_revision=1,
        form_fields=[{"key": "summary", "label": "摘要", "field_type": "textarea"}],
    )
    focused = _task(waiting=waiting)
    message = _message("invalid", waiting.prompt, focused)
    finalize_assistant_ui([message], focused_task=focused, pending_choice=None)
    assert [block.type for block in message.ui.blocks] == ["notice"]
    notice = message.ui.blocks[0]
    assert (notice.tone, notice.text) == ("warning", "这条跟进的卡片暂时无法显示，请刷新后继续处理")
    assert message.ui.state == "final"


def test_activity_edit_and_reject_reasons_are_active_only_without_adding_primary_options() -> None:
    wait = _confirmation(_preview(channel_status="required", channel_options=list(FOLLOW_UP_KINDS)))
    task = _task(waiting=wait)
    messages = [_message("old", wait.prompt, task), _message("live", wait.prompt, task)]
    finalize_assistant_ui(messages, focused_task=task, pending_choice=None)
    old, live = (message.ui.blocks[0] for message in messages)
    assert old.state == "READ_ONLY" and old.submit_action_id is None and old.secondary_action is None
    assert not old.cancel_reasons and not next(fact for fact in old.facts if fact.key == "activity_kind").options
    assert [option.value for option in live.options] == ["confirm", "cancel"] and live.options[0].disabled
    assert live.secondary_action is None and live.form_revision == wait.form_revision
    assert [reason.value for reason in live.cancel_reasons] == [
        "wrong_customer", "wrong_content", "should_not_record", "other",
    ]


def _proposal_wait(kind: str, payload: dict[str, object]) -> TaskWaiting:
    return TaskWaiting(
        type="CONFIRMATION", field=f"proposal:{kind}", question_id=f"q_{kind}", prompt="是否确认建议？",
        action_id=f"act_{kind}", expected_version=1,
        confirmation_payload=ProposalConfirmation(
            kind="proposal", proposal_kind=kind,
            candidate=ProposalCandidate(
                kind=kind, key="proposal_one", payload=payload, evidence_quote="客户同意下阶段方案",
                activity_id=1, customer_id=2, source_revision=1,
                due_date_granularity="DATETIME" if "due_date" in payload else None,
                target_public_id="opp_bound" if kind == "opportunity_stage" else None,
            ),
        ),
    )


def test_proposal_confirmations_show_only_frozen_stage_and_follow_up_facts() -> None:
    stage = _proposal_wait("opportunity_stage", {
        "opportunity_name": "续费项目", "current_stage_name": "初步接洽", "stage_name": "方案评审",
    })
    follow_up = _proposal_wait("follow_up_task_create", {
        "action": "回访客户", "owner": "我", "due_date": "2026-11-30T09:00:00",
    })
    for waiting, expected in (
        (stage, {"opportunity_name": "续费项目", "stage_transition": "初步接洽 → 方案评审"}),
        (follow_up, {"action": "回访客户", "owner": "我", "due_date": "2026-11-30T09:00:00"}),
    ):
        message = _message("proposal", waiting.prompt, _task(waiting=waiting))
        envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
        block = envelope.blocks[0]
        facts = {fact.key: fact.value for fact in block.facts}
        assert all(facts[key] == value for key, value in expected.items())
        assert all(not fact.options for fact in block.facts)
        assert block.secondary_action is None and not block.cancel_reasons


def test_disposition_bulk_keeps_frozen_order_and_folds_without_losing_choices() -> None:
    task = _round_task()
    payload = task.follow_up_disposition
    payload.update(total=51, visible_count=10, settling=False, customer_name="客户甲")
    ids = [f"i{index}" for index in range(51, 0, -1)]
    payload["items"] = [
        {"item_id": item_id, "task_public_id": f"fut_{item_id}", "state": "waiting", "title": f"跟进 {item_id}"}
        for item_id in ids
    ]
    message = _message("batch", "历史跟进任务", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=task, pending_choice=None)
    block = message.ui.blocks[0]
    assert block.state == "ACTIVE" and block.submit_action_id == "action_round"
    assert block.selection_mode == "multiple" and (block.min_selections, block.max_selections) == (0, 51)
    assert [option.value for option in block.options] == [row.item_id for row in block.disposition_items] == ids
    assert block.disposition_visible_count == 10 and not block.submit_on_select
    # The card points at the follow-up page, scoped to this customer.
    assert [(link.page, link.customer_public_id) for link in message.links] == [
        ("follow_up_tasks", task.follow_up_disposition.get("customer_public_id")),
    ]
    assert block.secondary_action.value == "suppress_week"


def test_disposition_frozen_before_visible_count_still_folds_at_default_page() -> None:
    task = _round_task()
    payload = task.follow_up_disposition
    payload.pop("visible_count", None)
    payload.update(total=14, settling=False)
    payload["items"] = [
        {"item_id": f"i{index}", "task_public_id": f"fut_i{index}", "state": "waiting", "title": f"跟进 {index}"}
        for index in range(14)
    ]
    message = _message("batch", "历史跟进任务", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=task, pending_choice=None)
    block = message.ui.blocks[0]
    assert len(block.disposition_items) == 14 and block.disposition_visible_count == 10


def test_settling_disposition_never_exposes_actions_even_if_a_wait_is_present() -> None:
    task = _round_task(state="waiting")
    task.follow_up_disposition.update(settling=True, total=1)
    message = _message("settling", "历史跟进任务结果待核对", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=task, pending_choice=None)
    block = message.ui.blocks[0]
    assert block.state == "READ_ONLY" and block.submit_action_id is None and block.secondary_action is None
    assert block.disposition_items[0].state == "waiting"


def test_settled_disposition_retains_each_result_and_suppression_status() -> None:
    task = _round_task(done=True, state="complete")
    task.follow_up_disposition.update(total=3, visible_count=2, suppression_status="applied")
    task.follow_up_disposition["items"].extend(
        [
            {
                "item_id": "i2",
                "title": "核对附件",
                "state": "failed",
                "result_title": "已被处理",
                "result_message": "任务已不是未完成状态",
                "evidence_reason": "客户提到同一附件",
                "failure_code": "ALREADY_HANDLED",
            },
            {
                "item_id": "i3",
                "title": "核对报价",
                "state": "unknown",
                "result_title": "结果待核对",
            },
        ]
    )
    message = _message("done", "历史跟进任务", task, outcome="follow_up_disposition")
    finalize_assistant_ui([message], focused_task=None, pending_choice=None)
    block = message.ui.blocks[0]
    assert block.state == "READ_ONLY" and block.secondary_action is None
    assert block.disposition_visible_count == 2
    assert [row.state for row in block.disposition_items] == ["complete", "failed", "unknown"]
    assert block.disposition_items[1].result_message == "任务已不是未完成状态"
    assert block.disposition_items[1].evidence_reason == "客户提到同一附件"
    assert "1 条已被处理" in block.hint and "未能处理" not in block.hint
    assert "本周不再提示" in block.hint


def test_overflow_is_a_warning_and_missing_batch_does_not_invent_a_card() -> None:
    task = _task(follow_up_disposition={"status": "OVERFLOW", "items": []})
    message = _message("overflow", "未完成任务超过 100 条，请到任务列表处理", task, outcome="follow_up_disposition")
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["notice"] and envelope.blocks[0].tone == "warning"
    no_batch = _message("absent", "没有新任务", _task(), reply_category="needs_info")
    no_batch_blocks = project_assistant_message(
        no_batch,
        active_waiting=False,
        active_boundary=False,
    ).blocks
    assert [block.type for block in no_batch_blocks] == ["notice"]


_CUSTOMER_ID = "cus_" + "a" * 32
_OPPORTUNITY_ID = "opp_" + "b" * 32


def test_new_proposal_receipt_stays_before_next_interaction_without_duplicate_prose() -> None:
    task = _task(waiting=_proposal_wait("follow_up_task_create", {}))
    message = _message("stage", "商机阶段已推进。是否确认建议？", task, proposal_receipt={
        "kind": "opportunity_stage", "public_id": _OPPORTUNITY_ID, "proposal_key": "stage_key",
        "customer_public_id": _CUSTOMER_ID, "detail": "续费项目：初步接洽 → 方案评审",
    })
    finalize_assistant_ui([message], focused_task=task, pending_choice=None)
    assert [block.type for block in message.ui.blocks] == ["action_result", "interaction"]
    result, interaction = message.ui.blocks
    assert result.status == "SUCCESS" and result.message == "续费项目：初步接洽 → 方案评审"
    assert result.entity_ref.resource == "opportunity" and result.entity_ref.public_id == _OPPORTUNITY_ID
    assert result.entity_ref.attributes == {"customer_public_id": _CUSTOMER_ID}
    assert interaction.state == "ACTIVE" and interaction.prompt == task.waiting.prompt


def test_terminal_create_receipt_requires_tied_approval_and_survives_reprojection() -> None:
    receipt = {"kind": "opportunity_create", "public_id": _OPPORTUNITY_ID, "proposal_key": "create_key",
               "customer_public_id": _CUSTOMER_ID, "approval_phase": "pending_review"}
    task = _task(status="COMPLETED")
    untied = _message("untied", "本次任务已完成", task, outcome="task_completed", proposal_receipt=receipt)
    result = project_assistant_message(untied, active_waiting=False, active_boundary=False).blocks[0]
    assert "待审批" not in result.title and "待审批" not in result.message

    accepted = _message("accepted", "本次任务已完成", task, outcome="task_completed",
                        proposal_receipt={**receipt, "approval_id": 23})
    messages = [accepted]
    for _ in range(2):
        finalize_assistant_ui(messages, focused_task=None, pending_choice=None)
        assert [message.id for message in messages] == ["accepted", "completion:ast_one"]
        result = accepted.ui.blocks[0]
        assert "待审批" in result.title or "待审批" in result.message
        assert result.entity_ref.public_id == _OPPORTUNITY_ID
        assert messages[1].ui is None and messages[1].proposal_receipt is None


def test_receipt_links_open_the_written_record_and_stay_bound_to_its_customer() -> None:
    activity_receipt = {"kind": "customer_activity", "public_id": "activity_one", "customer_id": 11,
                        "customer_public_id": _CUSTOMER_ID}
    follow_up_receipt = {
        "kind": "follow_up_task_create", "public_id": f"fut_{'a' * 32}", "proposal_key": "follow_up_key",
        "customer_id": 11, "customer_public_id": _CUSTOMER_ID, "name": "发方案", "detail": "发方案",
    }
    opportunity_receipt = {"kind": "opportunity_create", "public_id": _OPPORTUNITY_ID, "proposal_key": "create_key",
                           "customer_id": 11, "customer_public_id": _CUSTOMER_ID, "name": "睿狐 CRM 项目"}
    task = _task(committed=[activity_receipt, follow_up_receipt, opportunity_receipt])
    written = _message("written", "已记录", task, outcome="activity_written")
    created = _message("created", "已创建", task, proposal_receipt=follow_up_receipt)
    won = _message("created_opportunity", "已创建", task, proposal_receipt=opportunity_receipt)
    ordinary = _message("ordinary", "接下来再记一条", task, reply_category="needs_info")
    failed = _message("failed", "结果待核对", task, outcome="failure", error_code="UNKNOWN_COMMIT_RESULT",
                      proposal_receipt=follow_up_receipt)
    unbound = _message("unbound", "已创建", task, proposal_receipt={**follow_up_receipt, "customer_public_id": None})
    finalize_assistant_ui([written, created, won, ordinary, failed, unbound], focused_task=None, pending_choice=None)

    activity, follow_up, opportunity = (message.ui.blocks[0] for message in (written, created, won))
    # An activity opens its customer's activity panel; a task or an opportunity opens itself.
    assert activity.entity_ref.resource == "customer" and activity.entity_ref.public_id == _CUSTOMER_ID
    assert activity.entity_ref.attributes == {"customer_tab": "activities"}
    assert (follow_up.entity_ref.resource, follow_up.entity_ref.public_id) == (
        "follow_up_task", follow_up_receipt["public_id"],
    )
    assert follow_up.entity_ref.attributes == {"customer_public_id": _CUSTOMER_ID}
    assert (follow_up.title, follow_up.message, follow_up.entity_ref.display_name) == (
        "跟进任务已创建", "发方案", "发方案",
    )
    assert (opportunity.entity_ref.resource, opportunity.entity_ref.display_name) == ("opportunity", "睿狐 CRM 项目")
    assert opportunity.entity_ref.attributes == {"customer_public_id": _CUSTOMER_ID}
    assert [block.type for block in ordinary.ui.blocks] == ["notice"]
    assert [block.type for block in failed.ui.blocks] == ["notice"]
    assert unbound.ui.blocks[0].entity_ref is None


def test_every_accepted_proposal_receipt_kind_renders_a_structured_result() -> None:
    annotation = AcceptedProposalReceipt.model_fields["kind"].annotation
    kinds = {kind for part in get_args(annotation) for kind in get_args(part)}
    assert {"customer_fact", "follow_up_task"} <= kinds
    for kind in sorted(kinds):
        message = _message(f"receipt_{kind}", "已处理", _task(), proposal_receipt={
            "kind": kind,
            "public_id": _OPPORTUNITY_ID if kind.startswith("opportunity_") else f"{kind}_one",
            "proposal_key": f"{kind}_key",
            "customer_public_id": _CUSTOMER_ID,
        })

        finalize_assistant_ui([message], focused_task=None, pending_choice=None)

        assert [block.type for block in message.ui.blocks] == ["action_result"], kind


def test_legacy_proposal_receipts_keep_their_titles_detail_and_customer_link() -> None:
    for kind, title, fallback in (
        ("customer_fact", "客户事实已写入", "客户事实"),
        ("follow_up_task", "跟进任务已更新", "跟进任务"),
    ):
        receipt = {
            "kind": kind, "public_id": f"{kind}_one", "proposal_key": f"{kind}_key",
            "customer_public_id": _CUSTOMER_ID,
        }
        detailed = _message(f"detailed_{kind}", "已处理", _task(), proposal_receipt={**receipt, "detail": "预算已确认"})
        bare = _message(f"bare_{kind}", "已处理", _task(), proposal_receipt=receipt)

        for message, expected in ((detailed, "预算已确认"), (bare, fallback)):
            finalize_assistant_ui([message], focused_task=None, pending_choice=None)

            assert [block.type for block in message.ui.blocks] == ["action_result"]
            result = message.ui.blocks[0]
            assert result.status == "SUCCESS" and result.title == title
            assert result.message == expected
            assert result.entity_ref.resource == "customer" and result.entity_ref.public_id == _CUSTOMER_ID


def test_finalize_assistant_ui_enforces_at_most_one_active_interaction_across_conversation() -> None:
    first_waiting = TaskWaiting(
        type="FIELD",
        field="customer",
        question_id="q_first",
        prompt="请补充客户名称",
        action_id="act_first",
        expected_version=1,
    )
    second_waiting = TaskWaiting(
        type="FIELD",
        field="customer",
        question_id="q_second",
        prompt="请确认客户名称",
        action_id="act_second",
        expected_version=2,
    )
    first_task = _task(public_id="ast_first", waiting=first_waiting)
    second_task = _task(public_id="ast_second", waiting=second_waiting)
    m1 = _message(
        "m_first",
        "请选择",
        first_task,
        boundary=ConversationBoundary(entry_id="entry_1", prompt="要继续刚才的任务吗？"),
    )
    m2 = _message("m_second", second_waiting.prompt, second_task)

    finalize_assistant_ui([m1, m2], focused_task=second_task, pending_choice=m1.boundary)

    active_blocks = [
        block
        for msg in (m1, m2)
        if msg.ui is not None
        for block in msg.ui.blocks
        if block.type == "interaction" and block.state == "ACTIVE"
    ]
    assert len(active_blocks) == 1
    assert active_blocks[0].submit_action_id == "act_second"
    first_interaction = next(block for block in m1.ui.blocks if block.type == "interaction")
    assert first_interaction.state == "READ_ONLY"
    assert first_interaction.submit_action_id is None
    # A demoted card must still satisfy the closed wire contract (the client rejects unknown states).
    from app.services.agent.ui.schemas import AgentUIEnvelope

    AgentUIEnvelope.model_validate(m1.ui.model_dump(mode="json"))

def test_activity_written_replays_candidate_customer_name_when_activity_already_committed() -> None:
    """Historical tasks settled before customer promotion still show full customer name on replay."""
    task = _task(
        activity_kind="ONLINE_MEETING",
        draft=TaskDraft(
            customer=DraftField(status="CANDIDATE", value="示例保险股份有限公司"),
            content=DraftField(status="ACCEPTED", value="确认测试方案"),
        ),
        committed=[
            {
                "kind": "customer_activity",
                "public_id": "1001",
                "customer_id": 1,
                "customer_public_id": _CUSTOMER_ID,
            }
        ],
    )
    msg = _message("m_written", "活动已写入", task, outcome="activity_written")
    envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    result = next(block for block in envelope.blocks if block.type == "action_result")
    assert result.title == "已保存：示例保险股份有限公司 · 线上会议"
    assert result.message == "写到了客户追踪，示例保险股份有限公司的会议纪要，可以点开核对。"
    assert result.entity_ref is not None
    assert result.entity_ref.display_name == "示例保险股份有限公司"
    assert result.subject is not None
    assert result.subject.display_name == "示例保险股份有限公司"


def test_opportunity_create_proposal_after_committed_activity_uses_candidate_customer_name() -> None:
    task = _task(
        activity_kind="ONLINE_MEETING",
        draft=TaskDraft(
            customer=DraftField(status="CANDIDATE", value="示例保险股份有限公司"),
            content=DraftField(status="ACCEPTED", value="确认测试方案"),
        ),
        waiting=_proposal_wait("opportunity_create", {"name": "年度合作商机"}),
        committed=[
            {
                "kind": "customer_activity",
                "public_id": "1001",
                "customer_id": 1,
                "customer_public_id": _CUSTOMER_ID,
            }
        ],
    )
    msg = _message("m_prop", "是否确认建议？", task)
    envelope = project_assistant_message(msg, active_waiting=True, active_boundary=False)
    assert envelope is not None
    interaction = next(block for block in envelope.blocks if block.type == "interaction")
    assert any(fact.label == "客户" and fact.value == "示例保险股份有限公司" for fact in interaction.facts)


def test_uncommitted_candidate_customer_is_not_treated_as_committed() -> None:
    """Pre-commit CANDIDATE customer must remain unaccepted until a customer_activity receipt exists."""
    task = _task(
        activity_kind="ONLINE_MEETING",
        draft=TaskDraft(
            customer=DraftField(status="CANDIDATE", value="未确认客户"),
            content=DraftField(status="CANDIDATE", value="确认测试方案"),
        ),
        committed=[],
    )
    msg = _message("m_uncommitted", "活动已写入", task, outcome="activity_written")
    envelope = project_assistant_message(msg, active_waiting=False, active_boundary=False)
    assert envelope is not None
    result = next(block for block in envelope.blocks if block.type == "action_result")
    # An unaccepted customer never names the record; the kind alone is known.
    assert result.title == "已保存 · 线上会议"
    assert result.message == "写到了客户追踪，这家客户的会议纪要，可以点开核对。"
    assert result.entity_ref is None


def _no_deterministic_ui(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.services.assistant import ui_projection

    monkeypatch.setattr(
        ui_projection, "get_settings", lambda: SimpleNamespace(ASSISTANT_DETERMINISTIC_UI_MODE=False)
    )


def _metric(block_id: str = "b_plan_metric") -> dict[str, object]:
    return {
        "id": block_id, "type": "metric_group",
        "metrics": [{"key": "open", "label": "在跟商机", "value": {"kind": "number", "value": 12}}],
    }


def test_projection_bug_degrades_to_a_final_capability_notice_without_model_prose(monkeypatch) -> None:
    from app.services.assistant import ui_projection

    def broken(_message, **_kwargs):
        raise ValueError("broken projection")

    monkeypatch.setattr(ui_projection, "_query_ui_blocks", broken)
    message = _message("m1", "模型写的话", _task())
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    assert envelope.state == "final"
    assert [(block.type, block.tone) for block in envelope.blocks] == [("notice", "warning")]
    assert envelope.blocks[0].text == "这条跟进的卡片暂时无法显示，请刷新后继续处理"


def test_a_second_card_in_one_message_is_refused_rather_than_rendered(monkeypatch) -> None:
    from app.services.assistant import ui_projection

    original = ui_projection._waiting_blocks

    def doubled(*args, **kwargs):
        blocks = original(*args, **kwargs)
        return (*blocks, blocks[-1].model_copy(update={"id": "b_interaction_extra"}))

    monkeypatch.setattr(ui_projection, "_waiting_blocks", doubled)
    waiting = TaskWaiting(
        type="FIELD", field="customer", question_id="q1", prompt="请补充客户名称", action_id="act_1", expected_version=1
    )
    message = _message("m1", "请补充客户名称", _task(waiting=waiting))
    envelope = project_assistant_message(message, active_waiting=True, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["notice"]
    assert envelope.state == "final"


def test_unavailable_proposal_rides_on_its_result_as_a_hint() -> None:
    message = _message("m1", "商机已变化，这条建议不再提交", _task(), outcome="proposal_unavailable", proposal_receipt={
        "kind": "customer_fact", "public_id": "customer_fact_one", "proposal_key": "fact_key",
        "customer_public_id": _CUSTOMER_ID,
    })
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["action_result"]
    assert envelope.blocks[0].hint == "商机已变化，这条建议不再提交"


def test_ui_plan_is_ignored_in_deterministic_mode_and_inside_tasks(monkeypatch) -> None:
    plan = {"capability": "customer_create", "blocks": [_metric()]}
    plain = _message("m1", "今天的情况", reply_category="chitchat", ui_plan=plan)
    envelope = project_assistant_message(plain, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["text"]
    _no_deterministic_ui(monkeypatch)
    in_task = _message("m2", "今天的情况", _task(), reply_category="chitchat", ui_plan=plan)
    envelope = project_assistant_message(in_task, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["text"]


def test_valid_ui_plan_shares_the_display_slot_with_the_reply(monkeypatch) -> None:
    _no_deterministic_ui(monkeypatch)
    message = _message("m1", "今天的情况", reply_category="chitchat", ui_plan={"blocks": [_metric()]})
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    assert [block.type for block in envelope.blocks] == ["composite"]
    assert [(part.type, part.id) for part in envelope.blocks[0].blocks] == [
        ("text", "b_text_1"), ("metric_group", "b_plan_metric"),
    ]
    assert envelope.metadata.accessibility_label == "今天的情况 在跟商机 12"


def test_pruned_ui_plan_keeps_only_structured_facts_behind_the_capability_prompt(monkeypatch) -> None:
    from app.services.assistant.capability_registry import BY_KIND

    _no_deterministic_ui(monkeypatch)
    plan = {"capability": "customer_create", "blocks": [
        {"id": "b_plan_text", "type": "text", "format": "plain", "text": "模型自己写的结论"},
        {"id": "b_plan_card", "type": "interaction"},
        _metric("b_text_1"),
        _metric(),
    ]}
    message = _message("m1", "模型的回答", reply_category="chitchat", ui_plan=plan)
    envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
    parts = envelope.blocks[0].blocks
    assert [(part.type, part.id) for part in parts] == [
        ("notice", "b_notice_plan_1"), ("metric_group", "b_plan_metric"),
    ]
    assert parts[0].text == BY_KIND["customer_create"].fallback_prompt
    assert "模型" not in envelope.metadata.accessibility_label


def _opportunity_form(*fields: dict[str, object]) -> InteractionBlock:
    waiting = TaskWaiting(
        type="ENTITY_FORM", field="entity:opportunity_create", question_id="q_form", prompt="新建商机",
        action_id="act_form", expected_version=1, form_revision=1, form_fields=list(fields),
    )
    message = _message("m1", "新建商机", _task(waiting=waiting))
    return project_assistant_message(message, active_waiting=True, active_boundary=False).blocks[0]


_BOUNDS = {"minimum": 0, "maximum": 100}
_PROCUREMENT = {
    "key": "procurement_method_id", "label": "采购方式", "field_type": "select", "required": False,
    "options": [{"value": "1", "label": "招标"}],
}
_STAGE = {
    "key": "stage_id", "label": "阶段", "field_type": "select", "required": False,
    "depends_on_key": "procurement_method_id", "options": [{"value": "9", "label": "立项", "depends_on_value": "1"}],
}


def test_entity_form_folds_only_optional_registry_group_fields() -> None:
    interaction = _opportunity_form(
        {"key": "total_amount", "label": "金额", "field_type": "number", "required": True, **_BOUNDS},
        {"key": "subscription_years", "label": "订阅年限", "field_type": "number", "required": False, **_BOUNDS},
        {"key": "decision_maker_count", "label": "决策人数", "field_type": "number", "required": True, **_BOUNDS},
        _PROCUREMENT,
        _STAGE,
    )
    # A required Registry-group member stays visible; a folded child may sit under a visible parent.
    assert {field.key: field.group for field in interaction.fields} == {
        "total_amount": None, "subscription_years": "更多信息", "decision_maker_count": None,
        "procurement_method_id": None, "stage_id": "更多信息",
    }


def test_entity_form_never_folds_a_parent_away_from_its_child(monkeypatch) -> None:
    from dataclasses import replace

    from app.services.assistant import ui_projection
    from app.services.assistant.capability_registry import ENTITIES, OPPORTUNITY_CREATE

    entry = replace(ENTITIES[OPPORTUNITY_CREATE], field_groups=(("采购", ("procurement_method_id",)),))
    monkeypatch.setattr(ui_projection, "ENTITIES", {**ENTITIES, OPPORTUNITY_CREATE: entry})
    assert [field.group for field in _opportunity_form(_PROCUREMENT, _STAGE).fields] == [None, None]


def test_text_input_waiting_card_uses_generic_submit_label() -> None:
    waiting = TaskWaiting(
        type="FIELD",
        field="customer",
        question_id="q_cust",
        prompt="存到哪个客户？",
        action_id="act_cust",
        expected_version=1,
    )
    message = _message("m1", "存到哪个客户？", _task(waiting=waiting))
    interaction = project_assistant_message(message, active_waiting=True, active_boundary=False).blocks[0]
    assert interaction.interaction_type == "text_input"
    assert interaction.submit_label == "提交"
