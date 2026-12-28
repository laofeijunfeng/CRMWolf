# ruff: noqa: RUF001 -- Chinese comments in migration.
"""CRM-324: internal discussions, discussion notifications, and discussion_notify outbound job event.

Revision ID: 201_internal_discussions
Revises: 200_todo_hub_collaboration_and_reminders
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "201_internal_discussions"
down_revision: str | None = "200_todo_hub_collaboration_and_reminders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PRIOR_EVENT_TYPES = (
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
    "todo_assigned",
    "todo_overdue",
)
_NEW_EVENT_TYPES = ("discussion_notify",)


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _replace_event_type_check(event_types: tuple[str, ...]) -> None:
    if not _table_exists("crm_outbound_notification_jobs"):
        return
    allowed = ", ".join(f"'{value}'" for value in event_types)
    inspector = sa.inspect(op.get_bind())
    existing_checks = {
        c.get("name") for c in inspector.get_check_constraints("crm_outbound_notification_jobs")
    }
    with op.batch_alter_table("crm_outbound_notification_jobs") as batch:
        if "ck_outbound_notification_job_event_type" in existing_checks:
            batch.drop_constraint("ck_outbound_notification_job_event_type", type_="check")
        batch.create_check_constraint(
            "ck_outbound_notification_job_event_type",
            f"event_type IN ({allowed})",
        )


def upgrade() -> None:
    if not _table_exists("crm_internal_discussions"):
        op.create_table(
            "crm_internal_discussions",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(length=64), nullable=False, unique=True, comment="对外讨论ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "customer_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属客户ID",
            ),
            sa.Column(
                "deal_journey_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customer_deal_journeys.id", ondelete="SET NULL"),
                nullable=True,
                comment="关联业务旅程ID",
            ),
            sa.Column(
                "entity_type",
                sa.String(length=24),
                nullable=False,
                comment="挂靠单据类型：CUSTOMER/OPPORTUNITY/DEAL_JOURNEY/CONTRACT",
            ),
            sa.Column("entity_id", sa.BigInteger(), nullable=False, comment="挂靠单据主键ID"),
            sa.Column(
                "parent_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
                nullable=True,
                comment="顶级讨论ID（单层回复时非空）",
            ),
            sa.Column(
                "author_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
                comment="作者用户ID",
            ),
            sa.Column("content", sa.Text(), nullable=False, comment="讨论正文"),
            sa.Column("mentioned_user_ids", sa.JSON(), nullable=False, comment="被 @ 同事用户ID列表"),
            sa.Column("edited_at", sa.DateTime(), nullable=True, comment="最近编辑时间"),
            sa.Column("deleted_at", sa.DateTime(), nullable=True, comment="软删除时间（已有回复占位）"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.CheckConstraint(
                "entity_type IN ('CUSTOMER', 'OPPORTUNITY', 'DEAL_JOURNEY', 'CONTRACT')",
                name="ck_internal_discussion_entity_type",
            ),
            comment="单据内部讨论表",
        )
        op.create_index("ix_crm_internal_discussions_public_id", "crm_internal_discussions", ["public_id"], unique=True)
        op.create_index("ix_crm_internal_discussions_team_id", "crm_internal_discussions", ["team_id"], unique=False)
        op.create_index(
            "idx_internal_disc_team_entity_time",
            "crm_internal_discussions",
            ["team_id", "entity_type", "entity_id", "created_time"],
            unique=False,
        )
        op.create_index(
            "idx_internal_disc_team_journey_time",
            "crm_internal_discussions",
            ["team_id", "deal_journey_id", "created_time"],
            unique=False,
        )
        op.create_index(
            "idx_internal_disc_team_customer_time",
            "crm_internal_discussions",
            ["team_id", "customer_id", "created_time"],
            unique=False,
        )
        op.create_index(
            "idx_internal_disc_parent_time",
            "crm_internal_discussions",
            ["parent_id", "created_time"],
            unique=False,
        )

    if not _table_exists("crm_discussion_notifications"):
        op.create_table(
            "crm_discussion_notifications",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(length=64), nullable=False, unique=True, comment="对外通知ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "discussion_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
                nullable=False,
                comment="触发提醒的讨论ID",
            ),
            sa.Column(
                "root_discussion_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属主讨论ID",
            ),
            sa.Column(
                "recipient_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
                comment="接收人用户ID",
            ),
            sa.Column(
                "actor_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
                comment="触发人用户ID",
            ),
            sa.Column("notification_type", sa.String(length=16), nullable=False, comment="提醒类型：MENTION / REPLY"),
            sa.Column(
                "is_read",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
                comment="是否已读",
            ),
            sa.Column("read_at", sa.DateTime(), nullable=True, comment="已读时间"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.UniqueConstraint(
                "discussion_id",
                "recipient_user_id",
                name="uq_discussion_notification_disc_recipient",
            ),
            sa.CheckConstraint(
                "notification_type IN ('MENTION', 'REPLY')",
                name="ck_discussion_notification_type",
            ),
            comment="单据内部讨论站内提醒表",
        )
        op.create_index(
            "ix_crm_discussion_notifications_public_id",
            "crm_discussion_notifications",
            ["public_id"],
            unique=True,
        )
        op.create_index(
            "ix_crm_discussion_notifications_team_id",
            "crm_discussion_notifications",
            ["team_id"],
            unique=False,
        )
        op.create_index(
            "idx_disc_notif_team_recipient_read_time",
            "crm_discussion_notifications",
            ["team_id", "recipient_user_id", "is_read", "created_time"],
            unique=False,
        )
        op.create_index(
            "idx_disc_notif_root_recipient",
            "crm_discussion_notifications",
            ["root_discussion_id", "recipient_user_id"],
            unique=False,
        )

    _replace_event_type_check(_PRIOR_EVENT_TYPES + _NEW_EVENT_TYPES)


def downgrade() -> None:
    if _table_exists("crm_outbound_notification_jobs"):
        op.execute(sa.text("DELETE FROM crm_outbound_notification_jobs WHERE event_type = 'discussion_notify'"))
        _replace_event_type_check(_PRIOR_EVENT_TYPES)

    if _table_exists("crm_discussion_notifications"):
        op.drop_table("crm_discussion_notifications")

    if _table_exists("crm_internal_discussions"):
        op.drop_table("crm_internal_discussions")
