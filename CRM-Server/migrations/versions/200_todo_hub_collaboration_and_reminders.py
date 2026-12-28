"""CRM-319: upgrade follow-up tasks to unified Todo Hub with cross-entity collaboration and Feishu reminders.

Revision ID: 200_todo_hub_collaboration_and_reminders
Revises: 199_ai_config_thinking_policy_and_json_object

Upgrade:
- Extend ``crm_follow_up_tasks`` with dual-track ``task_kind``, cross-entity linking columns,
  and Feishu reminder tracking columns + indexes.
- Extend ``crm_outbound_notification_jobs.ck_outbound_notification_job_event_type`` to allow
  ``todo_assigned`` and ``todo_overdue``.

Downgrade:
- Remove ``todo_assigned`` / ``todo_overdue`` outbound notification jobs and restore check constraint.
- Drop added indexes and columns on ``crm_follow_up_tasks``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "200_todo_hub_collaboration_and_reminders"
down_revision: str | None = "199_ai_config_thinking_policy_and_json_object"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PREVIOUS_EVENT_TYPES = (
    "approval_pending",
    "approval_approved",
    "approval_rejected",
    "approval_cancelled",
    "approval_issued",
    "approval_reminder",
    "approval_cc",
    "account_created",
    "account_status_won",
    "account_status_lost",
    "customer_returned",
    "lead_claimed",
    "lead_assigned",
    "lead_assigned_previous",
    "customer_transferred",
    "customer_transferred_previous",
    "opportunity_won",
    "opportunity_lost",
)
_NEW_EVENT_TYPES = (
    "todo_assigned",
    "todo_overdue",
)


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    cols = sa.inspect(op.get_bind()).get_columns(table_name)
    return any(col["name"] == column_name for col in cols)


def _index_exists(table_name: str, index_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    indexes = sa.inspect(op.get_bind()).get_indexes(table_name)
    return any(idx["name"] == index_name for idx in indexes)


def _replace_event_type_check(event_types: tuple[str, ...]) -> None:
    if not _table_exists("crm_outbound_notification_jobs"):
        return
    allowed = ", ".join(f"'{value}'" for value in event_types)
    with op.batch_alter_table("crm_outbound_notification_jobs") as batch:
        batch.drop_constraint("ck_outbound_notification_job_event_type", type_="check")
        batch.create_check_constraint(
            "ck_outbound_notification_job_event_type",
            f"event_type IN ({allowed})",
        )


def upgrade() -> None:
    if _table_exists("crm_follow_up_tasks"):
        columns: list[tuple[str, sa.Column]] = [
            (
                "task_kind",
                sa.Column(
                    "task_kind",
                    sa.String(20),
                    nullable=False,
                    server_default=sa.text("'FOLLOW_UP'"),
                    comment="任务双轨类型: FOLLOW_UP/COLLABORATION",
                ),
            ),
            (
                "linked_entity_type",
                sa.Column("linked_entity_type", sa.String(30), nullable=True, comment="关联单据类型"),
            ),
            (
                "linked_entity_id",
                sa.Column("linked_entity_id", sa.BigInteger(), nullable=True, comment="关联单据内部ID"),
            ),
            (
                "linked_entity_public_id",
                sa.Column("linked_entity_public_id", sa.String(64), nullable=True, comment="关联单据对外ID"),
            ),
            (
                "linked_entity_number",
                sa.Column("linked_entity_number", sa.String(64), nullable=True, comment="关联单据编号快照"),
            ),
            (
                "linked_entity_title",
                sa.Column("linked_entity_title", sa.String(255), nullable=True, comment="关联单据名称快照"),
            ),
            (
                "assigned_notified_at",
                sa.Column("assigned_notified_at", sa.DateTime(), nullable=True, comment="新派发飞书通知已入队时间"),
            ),
            (
                "overdue_reminded_at",
                sa.Column("overdue_reminded_at", sa.DateTime(), nullable=True, comment="本轮截止时间逾期飞书提醒时间"),
            ),
            (
                "reminder_suppressed_reason",
                sa.Column("reminder_suppressed_reason", sa.String(40), nullable=True, comment="自动停催原因"),
            ),
        ]
        for col_name, col_def in columns:
            if not _column_exists("crm_follow_up_tasks", col_name):
                op.add_column("crm_follow_up_tasks", col_def)

        indexes: list[tuple[str, list[str]]] = [
            ("idx_follow_up_task_creator_status_due", ["team_id", "creator_id", "status", "due_at"]),
            ("idx_follow_up_task_entity", ["team_id", "linked_entity_type", "linked_entity_id", "status"]),
            ("idx_follow_up_task_kind_status_due", ["team_id", "task_kind", "status", "due_at"]),
            ("idx_follow_up_task_journey_kind_status", ["team_id", "deal_journey_id", "task_kind", "status"]),
        ]
        for index_name, cols in indexes:
            if not _index_exists("crm_follow_up_tasks", index_name):
                op.create_index(index_name, "crm_follow_up_tasks", cols)

    _replace_event_type_check(_PREVIOUS_EVENT_TYPES + _NEW_EVENT_TYPES)


def downgrade() -> None:
    if _table_exists("crm_outbound_notification_jobs"):
        removed = ", ".join(f"'{value}'" for value in _NEW_EVENT_TYPES)
        op.execute(f"DELETE FROM crm_outbound_notification_jobs WHERE event_type IN ({removed})")
        _replace_event_type_check(_PREVIOUS_EVENT_TYPES)

    if _table_exists("crm_follow_up_tasks"):
        for index_name in (
            "idx_follow_up_task_journey_kind_status",
            "idx_follow_up_task_kind_status_due",
            "idx_follow_up_task_entity",
            "idx_follow_up_task_creator_status_due",
        ):
            if _index_exists("crm_follow_up_tasks", index_name):
                op.drop_index(index_name, table_name="crm_follow_up_tasks")

        for col_name in (
            "reminder_suppressed_reason",
            "overdue_reminded_at",
            "assigned_notified_at",
            "linked_entity_title",
            "linked_entity_number",
            "linked_entity_public_id",
            "linked_entity_id",
            "linked_entity_type",
            "task_kind",
        ):
            if _column_exists("crm_follow_up_tasks", col_name):
                op.drop_column("crm_follow_up_tasks", col_name)
