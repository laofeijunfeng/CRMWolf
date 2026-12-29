"""CRM-332: Fuse Customer Timeline & Unified Todo Hub.

Adds business_type, dual-path completion, activity comments, and activity mentions.
Revision ID: 205_timeline_todo_hub_fusion
Revises: 204_ai_customer_long_term_note
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "205_timeline_todo_hub_fusion"
down_revision: str | None = "204_ai_customer_long_term_note"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_names(table_name: str) -> set[str]:
    if not _table_exists(table_name):
        return set()
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def _index_names(table_name: str) -> set[str]:
    if not _table_exists(table_name):
        return set()
    return {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(table_name) if idx.get("name")}



def _fk_names(table_name: str) -> set[str]:
    if not _table_exists(table_name):
        return set()
    return {fk["name"] for fk in sa.inspect(op.get_bind()).get_foreign_keys(table_name) if fk.get("name")}


def _check_names(table_name: str) -> set[str]:
    if not _table_exists(table_name):
        return set()
    return {ck["name"] for ck in sa.inspect(op.get_bind()).get_check_constraints(table_name) if ck.get("name")}


def _column_nullable(table_name: str, column_name: str) -> bool | None:
    if not _table_exists(table_name):
        return None
    for col in sa.inspect(op.get_bind()).get_columns(table_name):
        if col["name"] == column_name:
            return bool(col.get("nullable"))
    return None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    # 1. crm_follow_up_tasks: business_type, source_discussion_id, dual-path completion fields
    if _table_exists("crm_follow_up_tasks"):
        existing_cols = _column_names("crm_follow_up_tasks")
        if "business_type" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column(
                    "business_type",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'CUSTOMER_FOLLOW_UP'"),
                    comment="中性业务类型",
                ),
            )
            # Backfill legacy COLLABORATION rows by linked_entity_type; FOLLOW_UP stays CUSTOMER_FOLLOW_UP.
            bind.execute(
                sa.text(
                    """
                    UPDATE crm_follow_up_tasks
                    SET business_type = CASE
                        WHEN task_kind = 'FOLLOW_UP' THEN 'CUSTOMER_FOLLOW_UP'
                        WHEN linked_entity_type = 'CONTRACT' THEN 'CONTRACT_LEGAL'
                        WHEN linked_entity_type IN ('PAYMENT_PLAN', 'INVOICE') THEN 'FINANCE_PAYMENT'
                        ELSE 'OTHER_COLLABORATION'
                    END
                    """
                )
            )
        if "source_discussion_id" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column("source_discussion_id", sa.BigInteger(), nullable=True, comment="来源内部讨论ID"),
            )
            if (
                not is_sqlite
                and _table_exists("crm_internal_discussions")
                and "fk_follow_up_task_source_discussion" not in _fk_names("crm_follow_up_tasks")
            ):
                    op.create_foreign_key(
                        "fk_follow_up_task_source_discussion",
                        "crm_follow_up_tasks",
                        "crm_internal_discussions",
                        ["source_discussion_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )
        if "completion_mode" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column("completion_mode", sa.String(length=24), nullable=True, comment="完成沉淀路径"),
            )
        if "completion_note" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column("completion_note", sa.Text(), nullable=True, comment="仅标记完成时的一句话备注"),
            )
        if "completed_by" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column("completed_by", sa.String(length=100), nullable=True, comment="完成操作人"),
            )
        if "completed_activity_id" not in existing_cols:
            op.add_column(
                "crm_follow_up_tasks",
                sa.Column(
                    "completed_activity_id",
                    sa.BigInteger(),
                    nullable=True,
                    comment="完成并记跟进生成的客户活动ID",
                ),
            )
            if (
                not is_sqlite
                and _table_exists("crm_customer_activities")
                and "fk_follow_up_task_completed_activity" not in _fk_names("crm_follow_up_tasks")
            ):
                    op.create_foreign_key(
                        "fk_follow_up_task_completed_activity",
                        "crm_follow_up_tasks",
                        "crm_customer_activities",
                        ["completed_activity_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )

        existing_idx = _index_names("crm_follow_up_tasks")
        if "idx_follow_up_task_team_biz_status" not in existing_idx:
            op.create_index(
                "idx_follow_up_task_team_biz_status",
                "crm_follow_up_tasks",
                ["team_id", "business_type", "status", "due_at"],
            )
        if "idx_follow_up_task_team_customer_comp" not in existing_idx:
            op.create_index(
                "idx_follow_up_task_team_customer_comp",
                "crm_follow_up_tasks",
                ["team_id", "customer_id", "completion_mode", "completed_at"],
            )
        if "ix_crm_follow_up_tasks_source_discussion_id" not in existing_idx:
            op.create_index(
                "ix_crm_follow_up_tasks_source_discussion_id",
                "crm_follow_up_tasks",
                ["source_discussion_id"],
            )
        if "ix_crm_follow_up_tasks_completed_activity_id" not in existing_idx:
            op.create_index(
                "ix_crm_follow_up_tasks_completed_activity_id",
                "crm_follow_up_tasks",
                ["completed_activity_id"],
            )

    # 2. crm_customer_activities: source_task_id, mentioned_user_ids (keep all effectiveness_* columns untouched)
    if _table_exists("crm_customer_activities"):
        existing_cols = _column_names("crm_customer_activities")
        if "source_task_id" not in existing_cols:
            op.add_column(
                "crm_customer_activities",
                sa.Column("source_task_id", sa.BigInteger(), nullable=True, comment="来源待办ID"),
            )
            if (
                not is_sqlite
                and _table_exists("crm_follow_up_tasks")
                and "fk_customer_activity_source_task" not in _fk_names("crm_customer_activities")
            ):
                    op.create_foreign_key(
                        "fk_customer_activity_source_task",
                        "crm_customer_activities",
                        "crm_follow_up_tasks",
                        ["source_task_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )
        if "mentioned_user_ids" not in existing_cols:
            op.add_column(
                "crm_customer_activities",
                sa.Column("mentioned_user_ids", sa.JSON(), nullable=True, comment="正文中内联 @ 提醒的同事用户ID列表"),
            )
        existing_idx = _index_names("crm_customer_activities")
        if "idx_customer_activity_source_task" not in existing_idx:
            op.create_index(
                "idx_customer_activity_source_task",
                "crm_customer_activities",
                ["source_task_id"],
            )

    # 3. crm_internal_discussions: source_activity_id & expanded entity_type check constraint
    if _table_exists("crm_internal_discussions"):
        existing_cols = _column_names("crm_internal_discussions")
        if "source_activity_id" not in existing_cols:
            op.add_column(
                "crm_internal_discussions",
                sa.Column("source_activity_id", sa.BigInteger(), nullable=True, comment="挂载来源客户活动ID"),
            )
            if (
                not is_sqlite
                and _table_exists("crm_customer_activities")
                and "fk_internal_disc_source_activity" not in _fk_names("crm_internal_discussions")
            ):
                    op.create_foreign_key(
                        "fk_internal_disc_source_activity",
                        "crm_internal_discussions",
                        "crm_customer_activities",
                        ["source_activity_id"],
                        ["id"],
                        ondelete="CASCADE",
                    )
        existing_idx = _index_names("crm_internal_discussions")
        if "idx_internal_disc_source_activity" not in existing_idx:
            op.create_index(
                "idx_internal_disc_source_activity",
                "crm_internal_discussions",
                ["team_id", "source_activity_id", "created_time"],
            )

        new_check_sql = (
            "entity_type IN ('CUSTOMER', 'OPPORTUNITY', 'DEAL_JOURNEY', 'CONTRACT', 'CUSTOMER_ACTIVITY')"
        )
        if is_sqlite:
            with op.batch_alter_table("crm_internal_discussions") as batch_op:
                if "ck_internal_discussion_entity_type" in _check_names("crm_internal_discussions"):
                    batch_op.drop_constraint("ck_internal_discussion_entity_type", type_="check")
                batch_op.create_check_constraint("ck_internal_discussion_entity_type", new_check_sql)
        else:
            if "ck_internal_discussion_entity_type" in _check_names("crm_internal_discussions"):
                op.execute(
                    "ALTER TABLE crm_internal_discussions DROP CHECK ck_internal_discussion_entity_type"
                )
            op.create_check_constraint(
                "ck_internal_discussion_entity_type",
                "crm_internal_discussions",
                new_check_sql,
            )

    # 4. crm_discussion_notifications: nullable discussion_id/root_discussion_id + source_activity_id + source_kind
    if _table_exists("crm_discussion_notifications"):
        existing_cols = _column_names("crm_discussion_notifications")
        need_disc_nullable = _column_nullable("crm_discussion_notifications", "discussion_id") is False
        need_root_nullable = _column_nullable("crm_discussion_notifications", "root_discussion_id") is False

        if is_sqlite:
            with op.batch_alter_table("crm_discussion_notifications") as batch_op:
                if need_disc_nullable:
                    batch_op.alter_column("discussion_id", existing_type=sa.BigInteger(), nullable=True)
                if need_root_nullable:
                    batch_op.alter_column("root_discussion_id", existing_type=sa.BigInteger(), nullable=True)
                if "source_activity_id" not in existing_cols:
                    batch_op.add_column(
                        sa.Column("source_activity_id", sa.BigInteger(), nullable=True, comment="来源客户活动ID")
                    )
                if "source_kind" not in existing_cols:
                    batch_op.add_column(
                        sa.Column(
                            "source_kind",
                            sa.String(length=24),
                            nullable=False,
                            server_default=sa.text("'DISCUSSION'"),
                            comment="来源类型",
                        )
                    )
        else:
            if need_disc_nullable:
                op.alter_column(
                    "crm_discussion_notifications",
                    "discussion_id",
                    existing_type=sa.BigInteger(),
                    nullable=True,
                    existing_comment="触发提醒的讨论ID",
                )
            if need_root_nullable:
                op.alter_column(
                    "crm_discussion_notifications",
                    "root_discussion_id",
                    existing_type=sa.BigInteger(),
                    nullable=True,
                    existing_comment="所属主讨论ID",
                )
            if "source_activity_id" not in existing_cols:
                op.add_column(
                    "crm_discussion_notifications",
                    sa.Column("source_activity_id", sa.BigInteger(), nullable=True, comment="来源客户活动ID"),
                )
                if (
                    _table_exists("crm_customer_activities")
                    and "fk_disc_notif_source_activity" not in _fk_names("crm_discussion_notifications")
                ):
                        op.create_foreign_key(
                            "fk_disc_notif_source_activity",
                            "crm_discussion_notifications",
                            "crm_customer_activities",
                            ["source_activity_id"],
                            ["id"],
                            ondelete="CASCADE",
                        )
            if "source_kind" not in existing_cols:
                op.add_column(
                    "crm_discussion_notifications",
                    sa.Column(
                        "source_kind",
                        sa.String(length=24),
                        nullable=False,
                        server_default=sa.text("'DISCUSSION'"),
                        comment="来源类型",
                    ),
                )

        existing_idx = _index_names("crm_discussion_notifications")
        if "idx_disc_notif_source_activity_recipient" not in existing_idx:
            op.create_index(
                "idx_disc_notif_source_activity_recipient",
                "crm_discussion_notifications",
                ["source_activity_id", "recipient_user_id"],
            )
    # 5. Retire historical PENDING AI confirmation cases (keep underlying crm_follow_up_tasks intact)
    if _table_exists("crm_follow_up_task_confirmation_cases"):
        bind.execute(
            sa.text(
                """
                UPDATE crm_follow_up_task_confirmation_cases
                SET status = 'CANCELLED',
                    cancelled_at = COALESCE(cancelled_at, CURRENT_TIMESTAMP),
                    cancelled_reason = COALESCE(cancelled_reason, 'CRM332_RETIRED_CONFIRMATION_QUEUE')
                WHERE status = 'PENDING'
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if _table_exists("crm_discussion_notifications"):
        if not is_sqlite and "fk_disc_notif_source_activity" in _fk_names("crm_discussion_notifications"):
            op.drop_constraint(
                "fk_disc_notif_source_activity", "crm_discussion_notifications", type_="foreignkey"
            )
        existing_idx = _index_names("crm_discussion_notifications")
        if "idx_disc_notif_source_activity_recipient" in existing_idx:
            op.drop_index("idx_disc_notif_source_activity_recipient", table_name="crm_discussion_notifications")
        existing_cols = _column_names("crm_discussion_notifications")
        if is_sqlite:
            with op.batch_alter_table("crm_discussion_notifications") as batch_op:
                if "source_kind" in existing_cols:
                    batch_op.drop_column("source_kind")
                if "source_activity_id" in existing_cols:
                    batch_op.drop_column("source_activity_id")
        else:
            if "source_kind" in existing_cols:
                op.drop_column("crm_discussion_notifications", "source_kind")
            if "source_activity_id" in existing_cols:
                op.drop_column("crm_discussion_notifications", "source_activity_id")

    if _table_exists("crm_internal_discussions"):
        if not is_sqlite and "fk_internal_disc_source_activity" in _fk_names("crm_internal_discussions"):
            op.drop_constraint(
                "fk_internal_disc_source_activity", "crm_internal_discussions", type_="foreignkey"
            )
        if "idx_internal_disc_source_activity" in _index_names("crm_internal_discussions"):
            op.drop_index("idx_internal_disc_source_activity", table_name="crm_internal_discussions")
        if "source_activity_id" in _column_names("crm_internal_discussions"):
            op.drop_column("crm_internal_discussions", "source_activity_id")

    if _table_exists("crm_customer_activities"):
        if not is_sqlite and "fk_customer_activity_source_task" in _fk_names("crm_customer_activities"):
            op.drop_constraint(
                "fk_customer_activity_source_task", "crm_customer_activities", type_="foreignkey"
            )
        if "idx_customer_activity_source_task" in _index_names("crm_customer_activities"):
            op.drop_index("idx_customer_activity_source_task", table_name="crm_customer_activities")
        existing_cols = _column_names("crm_customer_activities")
        if "mentioned_user_ids" in existing_cols:
            op.drop_column("crm_customer_activities", "mentioned_user_ids")
        if "source_task_id" in existing_cols:
            op.drop_column("crm_customer_activities", "source_task_id")

    if _table_exists("crm_follow_up_tasks"):
        if not is_sqlite:
            fks = _fk_names("crm_follow_up_tasks")
            for fk_name in ("fk_follow_up_task_completed_activity", "fk_follow_up_task_source_discussion"):
                if fk_name in fks:
                    op.drop_constraint(fk_name, "crm_follow_up_tasks", type_="foreignkey")
        existing_idx = _index_names("crm_follow_up_tasks")
        for idx_name in (
            "ix_crm_follow_up_tasks_completed_activity_id",
            "ix_crm_follow_up_tasks_source_discussion_id",
            "idx_follow_up_task_team_customer_comp",
            "idx_follow_up_task_team_biz_status",
        ):
            if idx_name in existing_idx:
                op.drop_index(idx_name, table_name="crm_follow_up_tasks")
        existing_cols = _column_names("crm_follow_up_tasks")
        for col_name in (
            "completed_activity_id",
            "completed_by",
            "completion_note",
            "completion_mode",
            "source_discussion_id",
            "business_type",
        ):
            if col_name in existing_cols:
                op.drop_column("crm_follow_up_tasks", col_name)
