"""Unit tests for CRM-198 meeting Markdown unification, act_* sanitization, and deterministic backfill."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.crud.customer_activity import (
    ACTIVITY_MARKDOWN_FORMAT_VERSION,
    customer_activity_crud,
    has_markdown_format_version,
)
from app.models.assistant import AssistantTask, AssistantTaskStatus, AssistantWaitingType
from app.models.customer import Customer
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_post_commit_job import CustomerActivityPostCommitJob
from app.models.lead import LeadFollowUp
from app.services.assistant.activity_edit import apply_activity_edits, editable_activity_fields
from app.services.assistant.confirmation import build_activity_confirmation
from app.services.assistant.contracts import DraftField, TaskDraft, TaskWaiting
from app.services.assistant.ui_projection import _activity_facts
from app.services.customer_activity_ai.structuring_agent import ActivityStructuringAgent
from app.services.customer_activity_contracts import (
    CustomerActivityProcessingStatus,
    CustomerActivitySubmissionSource,
)
from app.services.customer_activity_markdown_backfill_service import (
    CustomerActivityMarkdownBackfillService,
)
from app.services.customer_activity_meeting_markdown import (
    build_meeting_markdown_summary,
    format_meeting_action_item,
    strip_internal_action_ids,
)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):  # noqa: ARG001
    return "INTEGER"


def _make_session_factory(tmp_path):
    db_path = tmp_path / "crm198_meeting.sqlite3"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    Base.metadata.create_all(
        bind=engine,
        tables=[
            Customer.__table__,
            CustomerActivity.__table__,
            CustomerActivityPostCommitJob.__table__,
            LeadFollowUp.__table__,
        ],
    )
    return sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)


def _sample_meeting_content_json() -> dict[str, Any]:
    return {
        "meeting_title": "天融信 POC 方案评审会",
        "participants": {
            "internal": ["张三", "李四"],
            "customer": ["王总", "赵工"],
        },
        "key_minutes": [
            "双方确认了二期私有化部署架构与接口边界",
            "客户要求本周五前提供压测报告与报价明细",
            "客户技术团队认可现有权限模型，无需二次开发",
        ],
        "risks": [
            "法务合同条款审批周期较长，可能影响月底回款",
        ],
        "action_items": [
            {
                "item_id": "act_7920528c3ef90b77",
                "action_id": "act_a1b2c3d4e5f60001",
                "owner": "张三",
                "action": "周四前发送压测报告与正式报价单（act_7920528c3ef90b77）",
                "due_date": "2026-12-03",
                "internal_note": "should_not_leak",
            },
            {
                "item_id": "act_889900aabbccddee",
                "owner": "王总",
                "action": "协调法务提前介入审阅合同模板",
                "due_date": "2026-12-04",
            },
        ],
        "next_step_summary": "周四前发送压测报告与报价单；act_7920528c3ef90b77",
    }


def test_strip_internal_action_ids_and_action_item_whitelist() -> None:
    raw = (
        "1. **张三**：周四前发送方案（act_7920528c3ef90b77）\n"
        "  - act_1234abcd：跟进合同审批 | act_deadbeef01\n"
        "正常文本 act_short 与 active_user 不应被误删"
    )
    cleaned = strip_internal_action_ids(raw)
    assert "act_7920528c3ef90b77" not in cleaned
    assert "act_1234abcd" not in cleaned
    assert "act_deadbeef01" not in cleaned
    assert "周四前发送方案" in cleaned
    assert "  - 跟进合同审批" in cleaned
    assert "act_short" in cleaned
    assert "active_user" in cleaned

    formatted = format_meeting_action_item(
        {
            "item_id": "act_7920528c3ef90b77",
            "action_id": "act_deadbeef1234",
            "owner": "张三",
            "action": "周四前发送报价单（act_7920528c3ef90b77）",
            "due_date": "2026-12-03",
            "extra_secret": "leak_me",
        }
    )
    assert formatted == "**张三**（2026-12-03）：周四前发送报价单"
    assert "act_" not in formatted
    assert "leak_me" not in formatted


FULL_SAMPLE_MARKDOWN = (
    "> **参会人员**：我方：张三、李四；客户方：王总、赵工\n"
    "\n"
    "### 会议要点\n"
    "- 双方确认了二期私有化部署架构与接口边界\n"
    "- 客户要求本周五前提供压测报告与报价明细\n"
    "- 客户技术团队认可现有权限模型，无需二次开发\n"
    "\n"
    "### 行动计划\n"
    "| 负责人 | 事项 | 截止时间 |\n"
    "| --- | --- | --- |\n"
    "| 张三 | 周四前发送压测报告与正式报价单 | 2026-12-03 |\n"
    "| 王总 | 协调法务提前介入审阅合同模板 | 2026-12-04 |\n"
    "\n"
    "> [!WARNING]\n"
    "> - 法务合同条款审批周期较长，可能影响月底回款"
)


def _rich_meeting_content_json() -> dict[str, Any]:
    return {
        "meeting_background": "客户二期立项评审",
        "participants": {"internal": ["张三"], "customer": ["王总", " 王总 "]},
        "decisions_or_commitments": ["二期采用私有化部署", "二期采用私有化部署。"],
        "key_minutes": ["客户确认预算已批复", "部署：需支持双机热备。", "同步了上线排期"],
        "requirements": ["部署：需支持双机热备", "权限：按部门 | 角色隔离（act_7920528c3ef90b77）"],
        "action_items": [{"item_id": "act_889900aabbccddee", "action": "输出部署方案"}, "安排 POC 环境"],
        "qa_items": [
            {"question": "是否支持国产数据库？", "answer": "支持达梦与人大金仓"},
            {"question": "能否按月付费？"},
            {"answer": "数据可本地留存"},
            "接口文档后续补充",
        ],
        "risks": ["预算审批可能延期"],
        "concerns_or_objections": ["预算审批可能延期。", "客户担心迁移成本"],
    }


RICH_SAMPLE_MARKDOWN = (
    "> **会议背景**：客户二期立项评审\n"
    "> **参会人员**：我方：张三；客户方：王总\n"
    "\n"
    "### 核心结论\n"
    "- 二期采用私有化部署\n"
    "\n"
    "### 会议要点\n"
    "- 客户确认预算已批复\n"
    "- 同步了上线排期\n"
    "\n"
    "### 客户诉求\n"
    "| 诉求项 | 具体要求 |\n"
    "| --- | --- |\n"
    "| 部署 | 需支持双机热备 |\n"
    "| 权限 | 按部门 \\| 角色隔离 |\n"
    "\n"
    "### 行动计划\n"
    "- 输出部署方案\n"
    "- 安排 POC 环境\n"
    "\n"
    "### 关键问答\n"
    "- **Q：是否支持国产数据库？**\n"
    "  - **A**：支持达梦与人大金仓\n"
    "- **Q：能否按月付费？**\n"
    "- **A**：数据可本地留存\n"
    "- 接口文档后续补充\n"
    "\n"
    "> [!WARNING]\n"
    "> - 预算审批可能延期\n"
    "> - 客户担心迁移成本"
)


def test_build_meeting_markdown_summary_full_sample_golden() -> None:
    full_md = build_meeting_markdown_summary(_sample_meeting_content_json(), "")
    assert full_md == FULL_SAMPLE_MARKDOWN


def test_build_meeting_markdown_summary_rich_sample_golden() -> None:
    """Lead, cross-field minute dedupe, requirement table, list actions, nested Q/A, risk callout."""

    assert build_meeting_markdown_summary(_rich_meeting_content_json(), "") == RICH_SAMPLE_MARKDOWN


def test_build_meeting_markdown_summary_edge_shapes() -> None:
    short_payload = {
        "participants": {"internal": ["张三"], "customer": ["王总"]},
        "key_minutes": ["确认周三上线时间"],
        "next_step_summary": "周三上午 10 点同步发布窗口",
    }
    assert build_meeting_markdown_summary(short_payload, "") == (
        "> **参会人员**：我方：张三；客户方：王总\n\n确认周三上线时间"
    )
    assert build_meeting_markdown_summary({"participants": {"internal": ["张三"]}}, "") == (
        "> **参会人员**：我方：张三"
    )
    assert build_meeting_markdown_summary({"risks": ["法务审批周期长"]}, "") == (
        "> [!WARNING]\n> - 法务审批周期长"
    )
    # Minutes fully duplicated by risks -> 会议要点 section omitted.
    assert build_meeting_markdown_summary(
        {"key_minutes": ["预算审批可能延期"], "risks": ["预算审批可能延期。"]}, ""
    ) == "> [!WARNING]\n> - 预算审批可能延期。"
    # Requirements not all `标签：说明` -> list instead of table.
    assert build_meeting_markdown_summary(
        {"requirements": ["部署：需支持双机热备", "希望尽快给出报价"]}, ""
    ) == "### 客户诉求\n- 部署：需支持双机热备\n- 希望尽快给出报价"


def test_build_meeting_markdown_action_table_escapes_cells_and_strips_ids() -> None:
    payload = {
        "action_items": [
            {"owner": "act_7920528c3ef90b77", "action": "发合同|报价\n附件"},
            {"owner": "李四", "action": "复核（act_889900aabbccddee）", "due_date": "本周五"},
        ]
    }
    assert build_meeting_markdown_summary(payload, "") == (
        "### 行动计划\n"
        "| 负责人 | 事项 | 截止时间 |\n"
        "| --- | --- | --- |\n"
        "| — | 发合同\\|报价 附件 | — |\n"
        "| 李四 | 复核 | 本周五 |"
    )


def test_clean_activity_content_strips_act_ids_and_validates() -> None:
    agent = ActivityStructuringAgent()
    raw_payload: dict[str, Any] = {
        "title": "天融信 POC 方案评审会",
        "summary": "### 会议要点\n- 双方讨论了 POC 方案（act_7920528c3ef90b77）",
        "next_action": "周四前发送压测报告；act_7920528c3ef90b77",
        "content_json": {
            "content": "### 会议要点\n- 双方讨论了 POC 方案（act_7920528c3ef90b77）",
            "participants": {"internal": ["张三"], "customer": ["王总"]},
            "action_items": [],
            "risks": [],
            "next_action": "周四前发送压测报告",
            "next_follow_time_text": "本周四",
            "next_action_absence_reason": "",
        },
    }
    agent._clean_activity_content(raw_payload)
    agent._validate_activity_payload(raw_payload)
    assert "act_" not in raw_payload["content_json"]["content"]
    assert "### 会议要点" in raw_payload["content_json"]["content"]

def test_assistant_meeting_confirmation_edit_and_ui_projection() -> None:
    content_json = _sample_meeting_content_json()
    draft = TaskDraft(
        channel_kind="ONLINE_MEETING",
        channel_status="recognized",
        source_segments=["今天和王总、赵工开了线上评审会，确认二期部署架构，周四前发压测报告。"],
        content=DraftField(status="ACCEPTED", value="确认二期部署架构"),
        next_action=DraftField(status="ACCEPTED", value="周四前发送压测报告"),
        next_follow_time=DraftField(status="ACCEPTED", value="2026-12-03"),
        quality_score=DraftField(status="CANDIDATE", value="88"),
        score_reason="信息完整",
        score_detail={"model_name": "test-model"},
        content_json=content_json,
    )
    task = SimpleNamespace(
        public_id="atask_meeting_1",
        team_id=1,
        user_id="user_1",
        activity_kind="ONLINE_MEETING",
        status=AssistantTaskStatus.ACTIVE,
        version=1,
    )
    customer = SimpleNamespace(public_id="cus_meeting_1", account_name="天融信")

    command, waiting = build_activity_confirmation(task, draft=draft, customer=customer)
    summary = str(command["summary"])
    assert "### 会议要点" in summary
    assert "### 行动计划" in summary
    assert "**参会人员**" in summary
    assert "act_" not in summary
    assert waiting.confirmation_payload is not None
    assert waiting.confirmation_payload.preview.summary == summary
    fields = editable_activity_fields(draft)
    assert isinstance(fields["summary"], str)
    assert "### 会议要点" in fields["summary"]
    assert "act_" not in fields["summary"]

    edited_draft, changed = apply_activity_edits(
        draft,
        {"summary": "### 会议要点\n- 已更新报价口径（act_7920528c3ef90b77）"},
    )
    assert changed is True
    assert "act_" not in str(edited_draft.content_json.get("activity_edit_summary", ""))

    facts = _activity_facts(waiting.confirmation_payload.preview, editable=False, revisable=False)
    summary_facts = [fact for fact in facts if fact.key == "summary"]
    participant_facts = [fact for fact in facts if fact.key == "participants"]
    assert "\n" in summary_facts[0].value
    assert "### 会议要点" in summary_facts[0].value
    assert "act_" not in summary_facts[0].value
    # Participants already rendered inside summary -> avoid duplicate row on card.
    assert participant_facts == []


@pytest.mark.asyncio
async def test_meeting_backfill_upgrades_v3_to_v4_idempotently(tmp_path, monkeypatch) -> None:
    from app.services import customer_activity_markdown_backfill_service as backfill_mod

    monkeypatch.setattr(backfill_mod.ai_config_crud, "get_config", lambda db, team_id: SimpleNamespace(team_id=team_id))
    monkeypatch.setattr(backfill_mod.ai_config_crud, "get_decrypted_api_key", lambda db, team_id: "sk-test-key")
    session_factory = _make_session_factory(tmp_path)
    now = datetime(2026, 11, 30, 12, 0, 0)
    long_meeting_source = (
        "今天与天融信科技的王总、赵工以及我方张三、李四进行了线上 POC 方案评审会议。"
        "双方重点确认了二期私有化部署架构、安全合规边界和压力测试标准，王总强调需要支持双机热备并提供完整压测报告。"
        "法务审批周期较长可能影响签约节奏，我方需在本周四前发送压测报告并提前对接法务团队确认条款。"
    )
    with session_factory() as db:
        customer = Customer(
            team_id=1,
            account_name="天融信科技",
            city="北京",
            owner_id="user_owner",
            creator_id="user_creator",
        )
        db.add(customer)
        db.commit()
        db.refresh(customer)

        legacy_meeting = CustomerActivity(
            team_id=1,
            customer_id=customer.id,
            owner_id="user_owner",
            activity_kind="ONLINE_MEETING",
            submission_source=CustomerActivitySubmissionSource.ASSISTANT_2.value,
            submission_id=f"sub_{uuid.uuid4().hex[:12]}",
            submission_fingerprint=uuid.uuid4().hex * 2,
            processing_status=CustomerActivityProcessingStatus.COMPLETED.value,
            title="天融信 POC 方案评审会",
            source_content=long_meeting_source,
            summary="双方讨论了 POC 方案（act_7920528c3ef90b77）",
            content_json=json.dumps(
                {
                    **_sample_meeting_content_json(),
                    "markdown_format_version": 3,
                },
                ensure_ascii=False,
            ),
            next_action="周四前发送压测报告（act_7920528c3ef90b77）",
            occurred_at=now,
            effectiveness_status="COMPLETED",
            effectiveness_score=85,
            effectiveness_is_valid=True,
            activity_revision=1,
            creator_id="user_creator",
        )
        regular_follow_up = CustomerActivity(
            team_id=1,
            customer_id=customer.id,
            owner_id="user_owner",
            activity_kind="PHONE_FOLLOW_UP",
            submission_source=CustomerActivitySubmissionSource.FORM.value,
            processing_status=CustomerActivityProcessingStatus.COMPLETED.value,
            title="电话跟进",
            source_content="电话沟通报价",
            summary="电话沟通报价",
            content_json=json.dumps({"content": "电话沟通报价"}, ensure_ascii=False),
            occurred_at=now,
            effectiveness_status="COMPLETED",
            effectiveness_score=75,
            effectiveness_is_valid=True,
            activity_revision=1,
            creator_id="user_creator",
        )
        db.add_all([legacy_meeting, regular_follow_up])
        db.commit()
        meeting_id = int(legacy_meeting.id)
        follow_up_id = int(regular_follow_up.id)

    class _StubMeetingAgent:
        async def structure(self, *args, **kwargs):
            md = "### 会议要点\n- 确认二期部署架构\n\n### 行动计划\n- 周四前发送压测报告"
            return {
                "title": "天融信 POC 方案评审会",
                "summary": md,
                "next_action": "周四前发送压测报告",
                "content_json": {
                    "content": md,
                    "participants": {"internal": ["张三", "李四"], "customer": ["王总", "赵工"]},
                    "action_items": [{"owner": "李四", "action": "发送压测报告", "due_date": "本周四"}],
                    "risks": ["法务审批周期长"],
                    "next_action": "周四前发送压测报告",
                    "next_follow_time_text": "本周四",
                    "next_action_absence_reason": "",
                },
            }

    service = CustomerActivityMarkdownBackfillService(
        structuring_agent=_StubMeetingAgent(),
    )

    dry = await service.backfill_activities(
        session_factory=session_factory,
        category="MEETING",
        include_assistant_2=True,
        dry_run=True,
    )
    assert dry.candidates == 1
    assert dry.activity_ids == [meeting_id]

    first = await service.backfill_activities(
        session_factory=session_factory,
        category="MEETING",
        include_assistant_2=True,
        dry_run=False,
    )
    assert first.upgraded == 1
    assert first.llm_upgraded == 1
    assert first.failed == 0

    with session_factory() as db:
        upgraded = db.query(CustomerActivity).filter(CustomerActivity.id == meeting_id).one()
        untouched = db.query(CustomerActivity).filter(CustomerActivity.id == follow_up_id).one()
        assert "### 会议要点" in (upgraded.summary or "")
        assert "### 行动计划" in (upgraded.summary or "")
        assert "act_" not in (upgraded.summary or "")
        assert "act_" not in (upgraded.next_action or "")
        assert upgraded.source_content == long_meeting_source
        assert upgraded.effectiveness_score == 85
        assert upgraded.activity_revision == 1
        parsed = json.loads(upgraded.content_json)
        assert parsed["markdown_format_version"] == ACTIVITY_MARKDOWN_FORMAT_VERSION
        assert has_markdown_format_version(parsed, activity_kind="ONLINE_MEETING")
        assert untouched.summary == "电话沟通报价"

    second = await service.backfill_activities(
        session_factory=session_factory,
        category="MEETING",
        include_assistant_2=True,
        dry_run=False,
    )
    assert second.candidates == 0
    assert second.upgraded == 0
    assert second.skipped_already_upgraded == 1
