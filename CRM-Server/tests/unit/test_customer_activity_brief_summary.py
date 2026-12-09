"""One-sentence activity summary contract (CRM-262)."""
from __future__ import annotations

from types import SimpleNamespace

from app.models.assistant import AssistantTaskStatus
from app.services.assistant.activity_edit import apply_activity_edits
from app.services.assistant.confirmation import build_activity_confirmation
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.customer_activity_brief_summary import display_summary, normalize_brief_summary


def test_normalize_strips_action_ids_collapses_whitespace_and_clips() -> None:
    assert normalize_brief_summary("  王总确认预算\n\n下周三复盘（act_7920528c3ef90b77） ") == "王总确认预算 下周三复盘"
    assert normalize_brief_summary("   ") is None
    assert normalize_brief_summary(None) is None
    assert normalize_brief_summary("字" * 50) == "字" * 50
    assert normalize_brief_summary("字" * 51) == "字" * 50 + "…"


def test_display_summary_prefers_stored_brief_then_first_sentence_of_summary_then_source() -> None:
    assert display_summary("已存摘要。", "### 要点\n- **结论**：预算已批。下周签约。", "原文") == "已存摘要。"
    assert display_summary(None, "### 要点\n\n预算已批！下周签约。", "原文") == "预算已批！"
    assert display_summary("  ", None, "客户要求重新报价? 其余待定") == "客户要求重新报价?"
    assert display_summary(None, None, "长" * 80) == "长" * 50 + "…"
    assert display_summary(None, "", "") == ""


def _passing_draft() -> TaskDraft:
    return TaskDraft(
        channel_kind="PHONE_FOLLOW_UP",
        channel_status="recognized",
        source_segments=["和王总通了电话，预算确认，下周三复盘。"],
        content=DraftField(status="ACCEPTED", value="预算确认"),
        next_action=DraftField(status="ACCEPTED", value="下周三复盘"),
        quality_score=DraftField(status="CANDIDATE", value="82"),
        score_reason="信息完整",
        brief_summary="王总确认预算，下周三复盘。",
        content_json={"content": "预算确认", "next_action": "下周三复盘"},
    )


def _confirm(draft: TaskDraft) -> dict[str, object]:
    task = SimpleNamespace(
        public_id="atask_brief_1",
        team_id=1,
        user_id="user_1",
        activity_kind="PHONE_FOLLOW_UP",
        status=AssistantTaskStatus.ACTIVE,
        version=1,
    )
    customer = SimpleNamespace(public_id="cus_brief_1", account_name="睿狐科技")
    command, _ = build_activity_confirmation(task, draft=draft, customer=customer)
    return command


def test_confirmation_carries_ai_brief_until_user_rewrites_summary() -> None:
    draft = _passing_draft()
    assert _confirm(draft)["brief_summary"] == "王总确认预算，下周三复盘。"

    edited, changed = apply_activity_edits(draft, {"summary": "预算仍待财务终审。下周三复盘。"})
    assert changed is True
    command = _confirm(edited)
    # A user-rewritten summary would contradict the AI brief; display falls back to the rewrite.
    assert command["brief_summary"] is None
    assert display_summary(None, str(command["summary"]), "") == "预算仍待财务终审。"
