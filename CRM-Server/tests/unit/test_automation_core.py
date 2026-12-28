"""Unit tests for CRMWolf team automation domain, runtime, Agent bounds, writes & legacy migration."""
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import importlib.util
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationConfirmationStatus,
    AutomationEvent,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunStep,
    AutomationStatus,
    AutomationVersion,
)
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_ai_job import CustomerActivityAIJob
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent
from app.models.operation_log import OperationLog
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import FollowUpTask, FollowUpTaskEvent, FollowUpTaskSourceType
from app.models.system_config import SystemConfig
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.services.assistant.model_transport import TokenUsage
from app.services.automation.actions import ALLOWED_CONFIRM_WRITE_KEYS, is_confirm_write_allowed
from app.services.automation.agent import (
    AgentEvidenceItem,
    AgentFinalOutput,
    AgentProposedWrite,
    AutomationAgentRunner,
    AutomationAgentTurn,
    issue_owner_readonly_token,
)
from app.services.automation.confirmations import (
    ConfirmationStateError,
    cancel_card,
    confirm_card,
    create_confirmation_card,
    edit_confirmation_draft,
    expire_overdue_confirmations,
)
from app.services.automation.definitions import (
    create_automation_draft,
    pause_automation,
    publish_automation,
    restore_version_to_draft,
    transfer_automation_owner,
    update_automation_draft,
)
from app.services.automation.events import enqueue_in_transaction
from app.services.automation.runner import (
    cleanup_expired_runs,
    consume_pending_events,
    trigger_manual_or_dry_run,
)
from app.services.automation.scheduled_reminder import execute_scheduled_reminder_automation
from app.services.automation.templates import (
    describe_automation_config,
    get_template,
    validate_automation_config,
)
from app.services.automation.writes import AutomationPermissionDeniedError


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    tables = [
        Team.__table__,
        User.__table__,
        UserTeam.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        SystemConfig.__table__,
        Product.__table__,
        Customer.__table__,
        CustomerProduct.__table__,
        CustomerMember.__table__,
        Contact.__table__,
        Opportunity.__table__,
        PaymentPlan.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        CustomerActivity.__table__,
        CustomerActivityAIJob.__table__,
        OperationLog.__table__,
        FollowUpTask.__table__,
        FollowUpTaskEvent.__table__,
        Automation.__table__,
        AutomationVersion.__table__,
        AutomationEvent.__table__,
        AutomationRun.__table__,
        AutomationRunStep.__table__,
        AutomationConfirmation.__table__,
    ]

    @compiles(BigInteger, "sqlite")
    def _bigint_sqlite(_type, _compiler, **_kw):
        return "INTEGER"

    renamed = []
    for tbl in tables:
        for idx in tbl.indexes:
            if idx.name and not idx.name.startswith(f"{tbl.name}__"):
                renamed.append((idx, idx.name))
                idx.name = f"{tbl.name}__{idx.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for idx, orig in renamed:
            idx.name = orig
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        db.add(Team(id=101, name="测试团队", code="t101", owner_id=1))
        db.add_all(
            [
                User(id=1, name="管理员", email="admin@test.local", password_hash="x", status=UserStatus.ACTIVE),
                User(id=2, name="销售小王", email="sales@test.local", password_hash="x", status=UserStatus.ACTIVE),
                User(id=3, name="无权同事", email="viewer@test.local", password_hash="x", status=UserStatus.ACTIVE),
            ]
        )
        db.add_all(
            [
                UserTeam(team_id=101, user_id=1),
                UserTeam(team_id=101, user_id=2),
                UserTeam(team_id=101, user_id=3),
            ]
        )
        role_sales = Role(id=10, team_id=101, name="销售", template_key="sales_manager")
        perm_fu = Permission(
            id=1, code="customer:follow_up:all", name="写所有客户跟进", resource="customer", action="follow_up"
        )
        perm_view = Permission(id=2, code="customer:view:all", name="查看所有客户", resource="customer", action="view")
        perm_contact = Permission(
            id=3,
            code="customer:contact_manage:all",
            name="管理所有联系人",
            resource="customer",
            action="contact_manage",
        )
        db.add_all([role_sales, perm_fu, perm_view, perm_contact])
        db.flush()
        db.add_all(
            [
                RolePermission(role_id=10, permission_id=1),
                RolePermission(role_id=10, permission_id=2),
                RolePermission(role_id=10, permission_id=3),
                UserRole(user_id=1, role_id=10, team_id=101),
                UserRole(user_id=2, role_id=10, team_id=101),
            ]
        )
        db.add(
            Customer(
                id=501,
                public_id="cus_501",
                team_id=101,
                account_name="华东电力",
                city="上海",
                owner_id="2",
                creator_id="1",
                status=0,
            )
        )
        db.add(
            Contact(
                id=601,
                team_id=101,
                customer_id=501,
                name="张总",
                mobile="13800138000",
                remark="初次沟通",
            )
        )
        db.add(
            Opportunity(
                id=701,
                public_id="opp_701",
                team_id=101,
                opportunity_number="OPP-2026-0701",
                customer_id=501,
                opportunity_name="年度续购商机",
                total_amount=Decimal("100000.00"),
                user_count=50,
                unit_price=Decimal("2000.00"),
                license_type="SUBSCRIPTION",
                purchase_type="RENEWAL",
                expected_closing_date=date.today() + timedelta(days=30),
                owner_id="2",
                creator_id="1",
                status=0,
                current_stage_name="方案确认",
                current_stage_entered_at=datetime.utcnow() - timedelta(days=5),
            )
        )
        db.commit()
        yield db
    finally:
        db.close()


def test_template_validation_and_action_boundaries():
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    cfg = dict(tpl["default_config"])
    assert validate_automation_config("opportunity_stage_stagnant", cfg) == []
    assert "商机" in describe_automation_config(cfg)

    # Disallowed write key is rejected by catalogue and validation.
    assert not is_confirm_write_allowed(
        "mutate_contract_payment_invoice_approval", ["mutate_contract_payment_invoice_approval"]
    )
    assert {"customer_activity", "follow_up_task", "contact_supplement"} == ALLOWED_CONFIRM_WRITE_KEYS
    bad_cfg = {**cfg, "allowed_writes": ["mutate_contract_payment_invoice_approval"]}
    assert validate_automation_config("opportunity_stage_stagnant", bad_cfg)

    # Agent step without any read-only tool is rejected.
    no_tool_cfg = {
        **cfg,
        "steps": [{**cfg["steps"][0], "tools": []}],
    }
    assert any("只读工具" in e for e in validate_automation_config("opportunity_stage_stagnant", no_tool_cfg))


def test_draft_publish_version_restore_and_owner_transfer(db_session):
    tpl = get_template("contract_approval_notify")
    assert tpl is not None
    auto = create_automation_draft(
        db_session,
        team_id=101,
        user_id=1,
        name="合同审批通知",
        template_key="contract_approval_notify",
        config=tpl["default_config"],
    )
    assert auto.status == AutomationStatus.DRAFT
    assert auto.current_version == 0

    auto, v1 = publish_automation(db_session, team_id=101, automation=auto, user_id=1)
    assert auto.status == AutomationStatus.PUBLISHED
    assert v1.version == 1

    # Editing published automation modifies draft only until re-published.
    auto = update_automation_draft(
        db_session,
        team_id=101,
        automation=auto,
        user_id=1,
        name="合同审批通知（修订）",
        config=tpl["default_config"],
        expected_draft_revision=auto.draft_revision,
    )
    assert auto.has_unpublished_changes is True
    assert auto.current_version == 1

    auto, v2 = publish_automation(db_session, team_id=101, automation=auto, user_id=1)
    assert v2.version == 2

    # Restoring v1 loads it into draft without mutating v2.
    auto = restore_version_to_draft(db_session, team_id=101, automation=auto, version_number=1, user_id=1)
    assert auto.name == "合同审批通知"
    assert auto.has_unpublished_changes is True
    assert auto.current_version == 2

    auto = transfer_automation_owner(db_session, team_id=101, automation=auto, new_owner_id=2, operator_id=1)
    assert int(auto.owner_id) == 2

    auto = pause_automation(db_session, automation=auto, user_id=1)
    assert auto.status == AutomationStatus.PAUSED
    assert auto.enabled is False


def test_owner_readonly_token_excludes_write_permissions(db_session):
    auth_header, readonly_codes = issue_owner_readonly_token(
        db_session, team_id=101, owner_id=2, run_public_id="run_test"
    )
    assert auth_header.startswith("Bearer ")
    assert "customer:view:all" in readonly_codes
    assert "customer:follow_up:all" not in readonly_codes
    assert "customer:contact_manage:all" not in readonly_codes


def test_event_inbox_idempotency_and_approval_event_matching(db_session):
    tpl = get_template("contract_approval_notify")
    assert tpl is not None
    auto = create_automation_draft(
        db_session,
        team_id=101,
        user_id=1,
        name="合同审批通过通知",
        template_key="contract_approval_notify",
        config=tpl["default_config"],
    )
    publish_automation(db_session, team_id=101, automation=auto, user_id=1)

    ev1 = enqueue_in_transaction(
        db_session,
        team_id=101,
        event_key="approval:99:approved",
        source_kind="event",
        event_type="approval_approved",
        object_type="approval",
        object_id=99,
        payload={"business_type": "CONTRACT"},
    )
    ev2 = enqueue_in_transaction(
        db_session,
        team_id=101,
        event_key="approval:99:approved",
        source_kind="event",
        event_type="approval_approved",
        object_type="approval",
        object_id=99,
        payload={"business_type": "CONTRACT"},
    )
    db_session.commit()
    assert ev1 is not None and ev2 is not None and ev1.id == ev2.id

    created = asyncio.run(consume_pending_events(db_session))
    assert created == 1
    assert db_session.query(AutomationRun).count() == 1


def test_confirmation_card_edit_permission_gate_and_three_writes_idempotent(db_session):
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    auto = create_automation_draft(
        db_session,
        team_id=101,
        user_id=1,
        name="商机停留",
        template_key="opportunity_stage_stagnant",
        config=tpl["default_config"],
    )
    publish_automation(db_session, team_id=101, automation=auto, user_id=1)
    run = AutomationRun(
        team_id=101,
        automation_id=auto.id,
        version_number=1,
        event_key="manual:test_confirm",
        trigger_source="manual",
        dry_run=False,
        status=AutomationRunStatus.WAITING_CONFIRMATION,
        pending_confirmations_count=3,
    )
    db_session.add(run)
    db_session.flush()

    c_task = create_confirmation_card(
        db_session,
        team_id=101,
        automation_id=auto.id,
        run_id=run.id,
        step_index=2,
        write_key="follow_up_task",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"title": "跟进方案报价", "due_at": "2026-12-28"},
        evidence=[{"object_type": "opportunity", "record_id": "opp_701", "title": "年度续购商机"}],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2, 3],
    )
    c_act = create_confirmation_card(
        db_session,
        team_id=101,
        automation_id=auto.id,
        run_id=run.id,
        step_index=2,
        write_key="customer_activity",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"title": "阶段停留跟进记录", "content": "已停留 5 天，计划本周联系张总确认方案。"},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    c_contact = create_confirmation_card(
        db_session,
        team_id=101,
        automation_id=auto.id,
        run_id=run.id,
        step_index=2,
        write_key="contact_supplement",
        target_type="contact",
        target_id=601,
        target_public_id="contact:601",
        target_name="张总",
        payload={"wechat_id": "zhang_wx", "remark_append": "偏好微信沟通"},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    db_session.commit()

    user_no_perm = db_session.query(User).filter(User.id == 3).one()
    user_sales = db_session.query(User).filter(User.id == 2).one()

    # Unauthorized user is blocked AND card remains PENDING (invariant 12 / O4).
    with pytest.raises(AutomationPermissionDeniedError):
        confirm_card(db_session, team_id=101, public_id=c_task.public_id, user=user_no_perm)
    db_session.refresh(c_task)
    assert c_task.status == AutomationConfirmationStatus.PENDING

    # Edit draft in-place without calling LLM (Q6=A).
    edited = edit_confirmation_draft(
        db_session,
        team_id=101,
        public_id=c_task.public_id,
        user=user_sales,
        expected_version=1,
        updates={"title": "跟进方案报价与排期"},
    )
    assert edited.version == 2
    assert edited.payload_json["title"] == "跟进方案报价与排期"

    # Confirm follow_up_task twice -> idempotent single task created.
    confirmed1 = confirm_card(db_session, team_id=101, public_id=c_task.public_id, user=user_sales)
    confirmed2 = confirm_card(db_session, team_id=101, public_id=c_task.public_id, user=user_sales)
    assert confirmed1.status == AutomationConfirmationStatus.CONFIRMED
    assert confirmed2.receipt_json == confirmed1.receipt_json
    tasks = db_session.query(FollowUpTask).filter(FollowUpTask.source_type == FollowUpTaskSourceType.AUTOMATION).all()
    assert len(tasks) == 1
    assert tasks[0].title == "跟进方案报价与排期"

    # Confirm customer_activity -> creates activity + durable AIJob atomically.
    confirm_card(db_session, team_id=101, public_id=c_act.public_id, user=user_sales)
    activities = db_session.query(CustomerActivity).filter(CustomerActivity.submission_source == "AUTOMATION").all()
    assert len(activities) == 1
    jobs = db_session.query(CustomerActivityAIJob).filter(CustomerActivityAIJob.activity_id == activities[0].id).all()
    assert len(jobs) == 1

    # Confirm contact_supplement -> fills blank wechat_id and appends remark.
    confirm_card(db_session, team_id=101, public_id=c_contact.public_id, user=user_sales)
    contact = db_session.query(Contact).filter(Contact.id == 601).one()
    assert contact.wechat_id == "zhang_wx"
    assert "初次沟通" in (contact.remark or "")
    assert "偏好微信沟通" in (contact.remark or "")

    # Run transitioned to COMPLETED once all 3 confirmations resolved.
    db_session.refresh(run)
    assert run.status == AutomationRunStatus.COMPLETED
    assert run.pending_confirmations_count == 0


def test_confirmation_cancel_and_expiry_and_retention_cleanup(db_session):
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    auto = create_automation_draft(
        db_session,
        team_id=101,
        user_id=1,
        name="清理测试",
        template_key="opportunity_stage_stagnant",
        config=tpl["default_config"],
    )
    old_time = datetime.utcnow() - timedelta(days=95)
    old_done = AutomationRun(
        team_id=101,
        automation_id=auto.id,
        event_key="old:done",
        trigger_source="manual",
        status=AutomationRunStatus.COMPLETED,
        created_time=old_time,
    )
    old_pending = AutomationRun(
        team_id=101,
        automation_id=auto.id,
        event_key="old:pending",
        trigger_source="manual",
        status=AutomationRunStatus.WAITING_CONFIRMATION,
        created_time=old_time,
    )
    db_session.add_all([old_done, old_pending])
    db_session.flush()

    card_cancel = create_confirmation_card(
        db_session,
        team_id=101,
        automation_id=auto.id,
        run_id=old_pending.id,
        step_index=2,
        write_key="follow_up_task",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"title": "待取消"},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    card_expired = create_confirmation_card(
        db_session,
        team_id=101,
        automation_id=auto.id,
        run_id=old_pending.id,
        step_index=3,
        write_key="customer_activity",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"content": "待过期"},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    card_expired.expires_at = datetime.utcnow() - timedelta(hours=1)
    db_session.commit()

    # Retention keeps old_pending because it still has PENDING confirmations (Q11=A).
    cleaned = cleanup_expired_runs(db_session)
    assert cleaned == 1
    assert db_session.query(AutomationRun).filter(AutomationRun.id == old_done.id).first() is None
    assert db_session.query(AutomationRun).filter(AutomationRun.id == old_pending.id).first() is not None

    # Expire overdue card and cancel the other.
    expired_n = expire_overdue_confirmations(db_session)
    assert expired_n == 1
    user_sales = db_session.query(User).filter(User.id == 2).one()
    with pytest.raises(ConfirmationStateError):
        confirm_card(db_session, team_id=101, public_id=card_expired.public_id, user=user_sales)

    cancelled = cancel_card(db_session, team_id=101, public_id=card_cancel.public_id, user=user_sales)
    assert cancelled.status == AutomationConfirmationStatus.CANCELLED


def test_agent_runner_evidence_grounding_and_dry_run_no_side_effects(db_session, monkeypatch):
    seen_disable_thinking: list[bool] = []

    class FakeTransport:
        async def ainvoke_structured_with_usage(self, **kwargs: Any):
            seen_disable_thinking.append(bool(kwargs.get("disable_thinking")))
            return (
                AutomationAgentTurn(
                    kind="final",
                    final=AgentFinalOutput(
                        conclusion="年度续购商机已在方案确认停留 5 天，建议 3 天内回访：1. 核对报价 2. 确认排期。",
                        evidence=[
                            AgentEvidenceItem(object_type="opportunity", record_id="opp_701", title="年度续购商机"),
                            AgentEvidenceItem(object_type="opportunity", record_id="opp_FAKE_999", title="伪造商机"),
                        ],
                        draft_summary="建议创建跟进任务",
                        proposed_writes=[
                            AgentProposedWrite(
                                write_key="follow_up_task",
                                target_type="customer",
                                target_id=501,
                                target_public_id="cus_501",
                                target_name="华东电力",
                                payload={"title": "回访华东电力确认方案", "due_at": "2026-12-28"},
                            ),
                            AgentProposedWrite(
                                write_key="mutate_contract_payment_invoice_approval",
                                target_type="customer",
                                target_id=501,
                                target_name="华东电力",
                                payload={},
                            ),
                        ],
                    ),
                ),
                TokenUsage(prompt_tokens=1000, completion_tokens=500, total_tokens=1500, estimated=False),
            )

    monkeypatch.setattr(
        "app.services.automation.agent.team_model_credentials",
        lambda db, team_id: ("https://mock.llm", "sk-mock", "mock-model"),
    )
    monkeypatch.setattr("app.services.automation.agent.team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr("app.services.automation.agent.team_disable_thinking", lambda db, team_id: True)
    notified_calls: list[dict[str, Any]] = []

    async def fake_notify(*args: Any, **kwargs: Any) -> dict[str, int]:
        notified_calls.append(kwargs)
        return {"success": 1, "failed": 0}

    monkeypatch.setattr("app.services.automation.runner.send_automation_notification", fake_notify)
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    auto = create_automation_draft(
        db_session,
        team_id=101,
        user_id=2,
        name="商机停留分析",
        template_key="opportunity_stage_stagnant",
        config=tpl["default_config"],
    )
    publish_automation(db_session, team_id=101, automation=auto, user_id=2)

    runner = AutomationAgentRunner(transport=FakeTransport())  # type: ignore[arg-type]
    # Dry-run executes Agent but creates zero confirmation cards and zero CRM records.
    dry = asyncio.run(
        trigger_manual_or_dry_run(
            db_session, automation=auto, dry_run=True, object_type="opportunity", object_id="701", agent_runner=runner
        )
    )
    assert dry.status == AutomationRunStatus.COMPLETED
    assert dry.dry_run is True
    assert db_session.query(AutomationConfirmation).count() == 0
    assert len(notified_calls) == 0

    # Real run filters out fake evidence & forbidden write, produces 1 valid confirmation card.
    real = asyncio.run(
        trigger_manual_or_dry_run(
            db_session, automation=auto, dry_run=False, object_type="opportunity", object_id="701", agent_runner=runner
        )
    )
    assert real.status == AutomationRunStatus.WAITING_CONFIRMATION
    cards = db_session.query(AutomationConfirmation).filter(AutomationConfirmation.run_id == real.id).all()
    assert len(cards) == 1
    assert cards[0].write_key == "follow_up_task"
    assert len(cards[0].evidence_json) == 1
    assert cards[0].evidence_json[0]["record_id"] == "opp_701"
    assert len(notified_calls) == 1
    assert seen_disable_thinking and all(seen_disable_thinking)


def test_scheduled_reminder_respects_migrated_legacy_waterline(db_session):
    tpl = get_template("scheduled_reminder")
    assert tpl is not None
    cfg = {
        **tpl["default_config"],
        "conditions": [
            {"object_type": "opportunity", "field": "status", "operator": "in", "value": ["FOLLOWING"]},
            {
                "object_type": "opportunity",
                "field": "current_stage_entered_at",
                "operator": "older_than_days",
                "value": 3,
            },
        ],
    }
    auto = create_automation_draft(
        db_session, team_id=101, user_id=1, name="老商机提醒", template_key="scheduled_reminder", config=cfg
    )
    auto, ver = publish_automation(db_session, team_id=101, automation=auto, user_id=1)

    sent_calls: list[tuple[int, list[int], str, str]] = []

    async def fake_deliver(team_id: int, user_ids: list[int], title: str, content: str) -> dict[str, int]:
        sent_calls.append((team_id, user_ids, title, content))
        return {"sent": len(user_ids), "skipped": 0}

    now = datetime.utcnow().replace(hour=10, minute=0, second=0, microsecond=0)
    first = asyncio.run(
        execute_scheduled_reminder_automation(
            db_session,
            automation=auto,
            version_id=ver.id,
            version_number=ver.version,
            config=cfg,
            now=now,
            deliver=fake_deliver,
        )
    )
    second = asyncio.run(
        execute_scheduled_reminder_automation(
            db_session,
            automation=auto,
            version_id=ver.id,
            version_number=ver.version,
            config=cfg,
            now=now,
            deliver=fake_deliver,
        )
    )
    assert first == 1
    assert second == 0
    assert len(sent_calls) == 1


def test_migration_193_migrates_legacy_reminders_and_seeds_waterline(db_session):
    """Verify 193_automations legacy reminder migration + deduplication waterline seeding."""
    mig_path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "193_automations.py"
    spec = importlib.util.spec_from_file_location("mig_193_automations", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    conn = db_session.connection()
    conn.execute(
        text(
            "CREATE TABLE crm_reminder_rules ("
            "id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL, name VARCHAR(200) NOT NULL, "
            'object_type VARCHAR(50) NOT NULL, "trigger" VARCHAR(50) NOT NULL, '
            "rule TEXT NOT NULL, enabled INTEGER NOT NULL, created_by INTEGER, "
            "created_time DATETIME, last_modified_time DATETIME)"
        )
    )
    conn.execute(
        text(
            "CREATE TABLE crm_reminder_rule_runs ("
            "id INTEGER PRIMARY KEY, rule_id INTEGER NOT NULL, team_id INTEGER NOT NULL, "
            "object_type VARCHAR(50) NOT NULL, object_id VARCHAR(64) NOT NULL, "
            "window_key VARCHAR(120) NOT NULL, recipient_ids TEXT, created_time DATETIME)"
        )
    )
    # Executable legacy rule + non-executable rule (should be skipped)
    conn.execute(
        text(
            "INSERT INTO crm_reminder_rules "
            '(id, team_id, name, object_type, "trigger", rule, enabled, created_by, created_time, last_modified_time) '
            "VALUES (42, 101, '老商机停滞提醒', 'opportunity', 'schedule', "
            '\'{"version": 2, "object_type": "opportunity", "trigger_time": "09:00", '
            '"conditions": [], "recipients": ["owner"]}\', '
            "1, 1, '2026-12-01 09:00:00', '2026-12-01 09:00:00')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO crm_reminder_rules "
            '(id, team_id, name, object_type, "trigger", rule, enabled, created_by, created_time, last_modified_time) '
            "VALUES (43, 101, '无效占位规则', 'unknown_object', 'unsupported_trigger', '{}', "
            "1, 1, '2026-12-01 09:00:00', '2026-12-01 09:00:00')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO crm_reminder_rule_runs "
            "(id, rule_id, team_id, object_type, object_id, window_key, recipient_ids, created_time) "
            "VALUES (901, 42, 101, 'opportunity', '701', '2026-12-20', '[2]', '2026-12-20 09:00:00')"
        )
    )

    mod._migrate_legacy_reminders(conn)
    db_session.commit()

    migrated = db_session.query(Automation).filter(Automation.legacy_rule_id == 42).one_or_none()
    assert migrated is not None
    assert migrated.template_key == "scheduled_reminder"
    assert migrated.status == AutomationStatus.PUBLISHED
    assert db_session.query(Automation).filter(Automation.legacy_rule_id == 43).one_or_none() is None

    # Waterline event seeded so re-running scheduled_reminder does not re-notify same target.
    seeded_events = (
        db_session.query(AutomationEvent)
        .filter(AutomationEvent.automation_id == migrated.id, AutomationEvent.source_kind == "legacy_waterline")
        .all()
    )
    assert len(seeded_events) == 1
    assert seeded_events[0].object_id == "701"
