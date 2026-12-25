"""CRM-308: add team automations tables, extend activity source check, and migrate reminder rules.

Revision ID: 193_automations
Revises: 192_deal_journey_completion_realign

Upgrade:
- Create 6 automation tables (crm_automations, crm_automation_versions, crm_automation_events,
  crm_automation_runs, crm_automation_run_steps, crm_automation_confirmations).
- Extend ck_customer_activity_submission_source on crm_customer_activities to include AUTOMATION.
- Migrate executable legacy crm_reminder_rules (executable v1 and all v2) into published
  scheduled_reminder automations (version 1) while preserving crm_reminder_rules and
  crm_reminder_rule_runs untouched for rollback safety.
- Seed historical deduplication waterlines from crm_reminder_rule_runs into crm_automation_events
  (status=PROCESSED, source_kind=legacy_waterline) so the first scan after cutover never re-sends
  already delivered reminders.

Downgrade:
- Drop the 6 automation tables and restore ck_customer_activity_submission_source (only when no
  AUTOMATION rows remain). Legacy reminder tables remain intact.
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "193_automations"
down_revision: str | None = "192_deal_journey_completion_realign"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
_LONG_TEXT = sa.Text().with_variant(mysql.MEDIUMTEXT, "mysql")

_LEGACY_V1_EXECUTABLE = frozenset(
    {
        ("business_journey", "schedule"),
        ("opportunity", "schedule"),
        ("follow_up_task", "date"),
        ("customer", "schedule"),
        ("lead", "schedule"),
        ("approval", "schedule"),
        ("payment_plan", "date"),
    }
)


def _new_public_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def _json_load(value: object) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _is_executable_legacy(object_type: str, trigger: str, payload: dict[str, Any]) -> bool:
    version = payload.get("version", 1)
    if version == 2:
        return trigger == "schedule" and payload.get("object_type") == object_type
    return (object_type, trigger) in _LEGACY_V1_EXECUTABLE


def _resolve_owner_id(conn: sa.Connection, team_id: int, created_by: int | None) -> int | None:
    if created_by is not None:
        exists = conn.execute(
            sa.text(
                "SELECT u.id FROM users u "
                "JOIN user_teams ut ON ut.user_id = u.id "
                "WHERE u.id = :uid AND ut.team_id = :tid AND LOWER(u.status) = 'active' LIMIT 1"
            ),
            {"uid": created_by, "tid": team_id},
        ).scalar()
        if exists is not None:
            return int(exists)

    team_owner = conn.execute(
        sa.text("SELECT owner_id FROM teams WHERE id = :tid LIMIT 1"),
        {"tid": team_id},
    ).scalar()
    if team_owner is not None:
        active_owner = conn.execute(
            sa.text("SELECT id FROM users WHERE id = :uid AND LOWER(status) = 'active' LIMIT 1"),
            {"uid": int(team_owner)},
        ).scalar()
        if active_owner is not None:
            return int(active_owner)

    first_member = conn.execute(
        sa.text(
            "SELECT u.id FROM users u "
            "JOIN user_teams ut ON ut.user_id = u.id "
            "WHERE ut.team_id = :tid AND LOWER(u.status) = 'active' ORDER BY u.id ASC LIMIT 1"
        ),
        {"tid": team_id},
    ).scalar()
    return int(first_member) if first_member is not None else None


def _build_legacy_config(
    *,
    rule_id: int,
    object_type: str,
    trigger: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    version = int(payload.get("version") or 1)
    trigger_time = str(payload.get("trigger_time") or "09:00")
    raw_recipients = payload.get("recipients") if isinstance(payload.get("recipients"), list) else []
    recipients = [str(item) for item in raw_recipients if isinstance(item, str) and item.strip()]
    conditions = []
    if isinstance(payload.get("conditions"), list):
        for cond in payload["conditions"]:
            if isinstance(cond, dict) and cond.get("field") and cond.get("operator"):
                conditions.append(
                    {
                        "object_type": object_type,
                        "field": str(cond["field"]),
                        "operator": str(cond["operator"]),
                        "value": cond.get("value"),
                    }
                )
    return {
        "schema_version": 1,
        "object_type": object_type,
        "trigger": {
            "kind": "schedule",
            "frequency": "daily",
            "time": trigger_time,
        },
        "conditions": conditions,
        "steps": [
            {
                "key": "notify_step",
                "kind": "fixed_notify",
                "title": str(payload.get("message_title") or payload.get("name") or "定时提醒"),
                "message_template": str(payload.get("message_template") or ""),
            }
        ],
        "recipients": recipients or ["owner"],
        "confirmers": [],
        "allowed_writes": [],
        "legacy": {
            "version": version,
            "legacy_rule_id": int(rule_id),
            "object_type": object_type,
            "trigger": trigger,
            "rule": payload,
        },
    }


def _legacy_sentence(name: str, object_type: str, payload: dict[str, Any]) -> str:
    trigger_time = str(payload.get("trigger_time") or "09:00")
    labels = {
        "business_journey": "业务旅程",
        "opportunity": "商机",
        "customer": "客户",
        "lead": "线索",
        "follow_up_task": "跟进任务",
        "approval": "审批",
        "payment_plan": "回款计划",
    }
    obj_label = labels.get(object_type, object_type)
    return f"每天 {trigger_time} 检查符合条件的{obj_label}并发送飞书提醒（{name}）。"  # noqa: RUF001


def _extend_activity_check(conn: sa.Connection) -> None:
    inspector = sa.inspect(conn)
    if conn.dialect.name != "mysql":
        return
    if inspector.has_table("crm_customer_activities"):
        existing = conn.execute(
            sa.text(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'crm_customer_activities' "
                "AND CONSTRAINT_NAME = 'ck_customer_activity_submission_source'"
            )
        ).scalar()
        if existing:
            op.execute("ALTER TABLE crm_customer_activities DROP CHECK ck_customer_activity_submission_source")
        op.execute(
            "ALTER TABLE crm_customer_activities "
            "ADD CONSTRAINT ck_customer_activity_submission_source "
            "CHECK (submission_source IN ('AGENT', 'ASSISTANT_2', 'FORM', 'CUTOVER_MIGRATION', 'AUTOMATION'))"
        )
    if inspector.has_table("crm_customer_activity_ai_jobs"):
        existing_job = conn.execute(
            sa.text(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'crm_customer_activity_ai_jobs' "
                "AND CONSTRAINT_NAME = 'ck_customer_activity_ai_job_submission_source'"
            )
        ).scalar()
        if existing_job:
            op.execute(
                "ALTER TABLE crm_customer_activity_ai_jobs DROP CHECK ck_customer_activity_ai_job_submission_source"
            )
        op.execute(
            "ALTER TABLE crm_customer_activity_ai_jobs "
            "ADD CONSTRAINT ck_customer_activity_ai_job_submission_source "
            "CHECK (submission_source IN ('FORM', 'CUTOVER_MIGRATION', 'AUTOMATION'))"
        )


def _restore_activity_check(conn: sa.Connection) -> None:
    inspector = sa.inspect(conn)
    if conn.dialect.name != "mysql":
        return
    if inspector.has_table("crm_customer_activities"):
        existing = conn.execute(
            sa.text(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'crm_customer_activities' "
                "AND CONSTRAINT_NAME = 'ck_customer_activity_submission_source'"
            )
        ).scalar()
        if existing:
            op.execute("ALTER TABLE crm_customer_activities DROP CHECK ck_customer_activity_submission_source")
        op.execute(
            "ALTER TABLE crm_customer_activities "
            "ADD CONSTRAINT ck_customer_activity_submission_source "
            "CHECK (submission_source IN ('AGENT', 'ASSISTANT_2', 'FORM', 'CUTOVER_MIGRATION'))"
        )
    if inspector.has_table("crm_customer_activity_ai_jobs"):
        existing_job = conn.execute(
            sa.text(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'crm_customer_activity_ai_jobs' "
                "AND CONSTRAINT_NAME = 'ck_customer_activity_ai_job_submission_source'"
            )
        ).scalar()
        if existing_job:
            op.execute(
                "ALTER TABLE crm_customer_activity_ai_jobs DROP CHECK ck_customer_activity_ai_job_submission_source"
            )
        op.execute(
            "ALTER TABLE crm_customer_activity_ai_jobs "
            "ADD CONSTRAINT ck_customer_activity_ai_job_submission_source "
            "CHECK (submission_source IN ('FORM', 'CUTOVER_MIGRATION'))"
        )


def _migrate_legacy_reminders(conn: sa.Connection) -> None:
    inspector = sa.inspect(conn)
    if not inspector.has_table("crm_reminder_rules"):
        return

    rules = (
        conn.execute(
            sa.text(
                "SELECT id, team_id, name, object_type, `trigger`, rule, enabled, created_by, "
                "created_time, last_modified_time FROM crm_reminder_rules ORDER BY id ASC"
            )
            if conn.dialect.name == "mysql"
            else sa.text(
                'SELECT id, team_id, name, object_type, "trigger", rule, enabled, created_by, '
                "created_time, last_modified_time FROM crm_reminder_rules ORDER BY id ASC"
            )
        )
        .mappings()
        .all()
    )

    now = datetime.utcnow()
    migrated_map: dict[int, tuple[int, int]] = {}  # legacy_rule_id -> (automation_id, team_id)

    for row in rules:
        payload = _json_load(row["rule"])
        if payload is None:
            continue
        object_type = str(row["object_type"] or "")
        trigger = str(row["trigger"] or "")
        if not _is_executable_legacy(object_type, trigger, payload):
            continue
        team_id = int(row["team_id"])
        created_by = int(row["created_by"]) if row["created_by"] is not None else None
        owner_id = _resolve_owner_id(conn, team_id, created_by)
        if owner_id is None:
            continue
        legacy_rule_id = int(row["id"])
        name = str(row["name"] or f"定时提醒 #{legacy_rule_id}")[:120]
        config = _build_legacy_config(
            rule_id=legacy_rule_id,
            object_type=object_type,
            trigger=trigger,
            payload=payload,
        )
        sentence = _legacy_sentence(name, object_type, payload)[:500]
        enabled = bool(row["enabled"])
        status = "published" if enabled else "paused"
        created_time = row["created_time"] or now
        updated_time = row["last_modified_time"] or created_time
        config_str = json.dumps(config, ensure_ascii=False)

        result = conn.execute(
            sa.text(
                "INSERT INTO crm_automations ("
                "public_id, team_id, name, sentence, kind, template_key, status, enabled, "
                "owner_id, created_by, updated_by, draft_config_json, current_version, "
                "draft_revision, has_unpublished_changes, last_run_id, pause_reason, "
                "legacy_rule_id, created_time, updated_time"
                ") VALUES ("
                ":public_id, :team_id, :name, :sentence, 'agent', 'scheduled_reminder', :status, :enabled, "
                ":owner_id, :created_by, :updated_by, :draft_config_json, 1, "
                "1, :has_unpublished, NULL, NULL, :legacy_rule_id, :created_time, :updated_time"
                ")"
            ),
            {
                "public_id": _new_public_id("aut"),
                "team_id": team_id,
                "name": name,
                "sentence": sentence,
                "status": status,
                "enabled": enabled,
                "owner_id": owner_id,
                "created_by": created_by or owner_id,
                "updated_by": created_by or owner_id,
                "draft_config_json": config_str,
                "has_unpublished": False,
                "legacy_rule_id": legacy_rule_id,
                "created_time": created_time,
                "updated_time": updated_time,
            },
        )
        automation_id = int(result.lastrowid)
        conn.execute(
            sa.text(
                "INSERT INTO crm_automation_versions ("
                "team_id, automation_id, version, name, sentence, config_json, published_by, published_at"
                ") VALUES ("
                ":team_id, :automation_id, 1, :name, :sentence, :config_json, :published_by, :published_at"
                ")"
            ),
            {
                "team_id": team_id,
                "automation_id": automation_id,
                "name": name,
                "sentence": sentence,
                "config_json": config_str,
                "published_by": owner_id,
                "published_at": updated_time,
            },
        )
        migrated_map[legacy_rule_id] = (automation_id, team_id)

    if not migrated_map or not inspector.has_table("crm_reminder_rule_runs"):
        return

    runs = (
        conn.execute(
            sa.text(
                "SELECT rule_id, team_id, object_type, object_id, window_key, recipient_ids, created_time "
                "FROM crm_reminder_rule_runs ORDER BY id ASC"
            )
        )
        .mappings()
        .all()
    )

    for run_row in runs:
        legacy_rule_id = int(run_row["rule_id"])
        mapped = migrated_map.get(legacy_rule_id)
        if mapped is None:
            continue
        automation_id, team_id = mapped
        object_id = str(run_row["object_id"])
        window_key = str(run_row["window_key"])
        event_key = f"legacy:{automation_id}:{object_id}:{window_key}"[:200]
        raw_recipients = str(run_row["recipient_ids"] or "")
        delivered_ids = [int(item) for item in raw_recipients.split(",") if item.strip().isdigit()]
        payload_str = json.dumps(
            {
                "legacy_rule_id": legacy_rule_id,
                "window_key": window_key,
                "delivered_user_ids": sorted(set(delivered_ids)),
            },
            ensure_ascii=False,
        )
        created_time = run_row["created_time"] or now
        existing = conn.execute(
            sa.text("SELECT id FROM crm_automation_events WHERE team_id = :tid AND event_key = :ek LIMIT 1"),
            {"tid": team_id, "ek": event_key},
        ).scalar()
        if existing is not None:
            continue
        conn.execute(
            sa.text(
                "INSERT INTO crm_automation_events ("
                "public_id, team_id, event_key, source_kind, event_type, automation_id, "
                "object_type, object_id, object_public_id, object_name, payload_json, "
                "status, next_process_at, processed_at, error_message, created_time"
                ") VALUES ("
                ":public_id, :team_id, :event_key, 'legacy_waterline', 'scheduled_reminder', :automation_id, "
                ":object_type, :object_id, NULL, NULL, :payload_json, "
                "'PROCESSED', NULL, :processed_at, NULL, :created_time"
                ")"
            ),
            {
                "public_id": _new_public_id("aev"),
                "team_id": team_id,
                "event_key": event_key,
                "automation_id": automation_id,
                "object_type": str(run_row["object_type"] or ""),
                "object_id": object_id,
                "payload_json": payload_str,
                "processed_at": created_time,
                "created_time": created_time,
            },
        )


def upgrade() -> None:
    op.create_table(
        "crm_automations",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sentence", sa.String(500), nullable=False, server_default=""),
        sa.Column("kind", sa.String(20), nullable=False, server_default="agent"),
        sa.Column("template_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("owner_id", _BIGINT, nullable=False),
        sa.Column("created_by", _BIGINT, nullable=False),
        sa.Column("updated_by", _BIGINT, nullable=True),
        sa.Column("draft_config_json", sa.JSON(), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("draft_revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("has_unpublished_changes", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_run_id", _BIGINT, nullable=True),
        sa.Column("pause_reason", sa.String(255), nullable=True),
        sa.Column("legacy_rule_id", _BIGINT, nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("updated_time", sa.DateTime(), nullable=False),
        comment="团队自动化定义表",
    )
    op.create_index("idx_crm_automations_team_status", "crm_automations", ["team_id", "status", "enabled"])
    op.create_index("idx_crm_automations_team_updated", "crm_automations", ["team_id", "updated_time"])
    op.create_index("idx_crm_automations_owner", "crm_automations", ["owner_id"])
    op.create_index("idx_crm_automations_legacy", "crm_automations", ["legacy_rule_id"])

    op.create_table(
        "crm_automation_versions",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("automation_id", _BIGINT, sa.ForeignKey("crm_automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sentence", sa.String(500), nullable=False, server_default=""),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("published_by", _BIGINT, nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("automation_id", "version", name="uq_automation_version_num"),
        comment="自动化不可变发布版本表",
    )
    op.create_index(
        "idx_crm_automation_versions_team_auto",
        "crm_automation_versions",
        ["team_id", "automation_id", "version"],
    )

    op.create_table(
        "crm_automation_events",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("event_key", sa.String(200), nullable=False),
        sa.Column("source_kind", sa.String(20), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("automation_id", _BIGINT, nullable=True),
        sa.Column("object_type", sa.String(40), nullable=True),
        sa.Column("object_id", sa.String(64), nullable=True),
        sa.Column("object_public_id", sa.String(64), nullable=True),
        sa.Column("object_name", sa.String(255), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("next_process_at", sa.DateTime(), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("team_id", "event_key", name="uq_automation_event_team_key"),
        comment="自动化事件收件箱与去重表",
    )
    op.create_index("idx_crm_automation_events_status_next", "crm_automation_events", ["status", "next_process_at"])
    op.create_index("idx_crm_automation_events_team_type", "crm_automation_events", ["team_id", "event_type"])

    op.create_table(
        "crm_automation_runs",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("automation_id", _BIGINT, sa.ForeignKey("crm_automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "version_id", _BIGINT, sa.ForeignKey("crm_automation_versions.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("event_id", _BIGINT, sa.ForeignKey("crm_automation_events.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_key", sa.String(200), nullable=False),
        sa.Column("trigger_source", sa.String(30), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("object_type", sa.String(40), nullable=True),
        sa.Column("object_id", sa.String(64), nullable=True),
        sa.Column("object_public_id", sa.String(64), nullable=True),
        sa.Column("object_name", sa.String(255), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="QUEUED"),
        sa.Column("summary_text", sa.String(500), nullable=True),
        sa.Column("notified_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pending_confirmations_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("step_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost", sa.Numeric(10, 4), nullable=False, server_default="0"),
        sa.Column("cost_is_estimated", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("lease_token", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_retryable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_suggestion", sa.Text(), nullable=True),
        sa.Column("config_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("context_json", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("updated_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("automation_id", "event_key", name="uq_automation_run_event_key"),
        comment="自动化运行记录表",
    )
    op.create_index(
        "idx_crm_automation_runs_team_auto_time", "crm_automation_runs", ["team_id", "automation_id", "created_time"]
    )
    op.create_index(
        "idx_crm_automation_runs_recovery", "crm_automation_runs", ["status", "next_attempt_at", "lease_expires_at"]
    )
    op.create_index("idx_crm_automation_runs_team_day", "crm_automation_runs", ["team_id", "dry_run", "created_time"])

    op.create_table(
        "crm_automation_run_steps",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("run_id", _BIGINT, sa.ForeignKey("crm_automation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("step_key", sa.String(64), nullable=False),
        sa.Column("step_kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="PENDING"),
        sa.Column("input_json", sa.JSON(), nullable=True),
        sa.Column("output_json", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("run_id", "step_index", name="uq_automation_run_step_index"),
        comment="自动化运行步骤表",
    )
    op.create_index(
        "idx_crm_automation_run_steps_team_run", "crm_automation_run_steps", ["team_id", "run_id", "step_index"]
    )

    op.create_table(
        "crm_automation_confirmations",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("automation_id", _BIGINT, sa.ForeignKey("crm_automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", _BIGINT, sa.ForeignKey("crm_automation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("write_key", sa.String(64), nullable=False),
        sa.Column("action_label", sa.String(120), nullable=False),
        sa.Column("target_type", sa.String(40), nullable=False),
        sa.Column("target_id", _BIGINT, nullable=False),
        sa.Column("target_public_id", sa.String(64), nullable=True),
        sa.Column("target_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=True),
        sa.Column("confirmer_tokens_json", sa.JSON(), nullable=True),
        sa.Column("confirmer_user_ids_json", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_by", _BIGINT, nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("receipt_json", sa.JSON(), nullable=True),
        sa.Column("error_message", _LONG_TEXT, nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("updated_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("run_id", "step_index", "write_key", name="uq_automation_confirm_run_step_key"),
        comment="自动化写入确认卡表",
    )
    op.create_index(
        "idx_crm_automation_confirmations_team_status",
        "crm_automation_confirmations",
        ["team_id", "status", "expires_at"],
    )

    conn = op.get_bind()
    _extend_activity_check(conn)
    _migrate_legacy_reminders(conn)


def downgrade() -> None:
    conn = op.get_bind()
    op.drop_table("crm_automation_confirmations")
    op.drop_table("crm_automation_run_steps")
    op.drop_table("crm_automation_runs")
    op.drop_table("crm_automation_events")
    op.drop_table("crm_automation_versions")
    op.drop_table("crm_automations")
    _restore_activity_check(conn)
