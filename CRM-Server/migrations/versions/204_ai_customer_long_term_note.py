# ruff: noqa: RUF001 -- Chinese comments in migration.
"""CRM-329: AI customer long-term note metadata, version snapshots, and debounced refine jobs.

Revision ID: 204_ai_customer_long_term_note
Revises: 203_campaign_lists
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "204_ai_customer_long_term_note"
down_revision: str | None = "203_campaign_lists"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_names(table_name: str) -> set[str]:
    if not _table_exists(table_name):
        return set()
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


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

    if _table_exists("crm_collaboration_notes"):
        existing_cols = _column_names("crm_collaboration_notes")
        if "last_source_type" not in existing_cols:
            op.add_column(
                "crm_collaboration_notes",
                sa.Column(
                    "last_source_type",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'MANUAL'"),
                    comment="最近更新来源：MANUAL/AI_AUTO/AI_MANUAL/RESTORE",
                ),
            )
        if "last_trigger_summary" not in existing_cols:
            op.add_column(
                "crm_collaboration_notes",
                sa.Column(
                    "last_trigger_summary",
                    sa.String(length=255),
                    nullable=True,
                    comment="最近更新触发原因摘要",
                ),
            )
        if "context_stats_json" not in existing_cols:
            op.add_column(
                "crm_collaboration_notes",
                sa.Column(
                    "context_stats_json",
                    sa.Text(),
                    nullable=True,
                    comment="本次提炼融合的上下文统计JSON",
                ),
            )
        if "legacy_deal_notes_absorbed_at" not in existing_cols:
            op.add_column(
                "crm_collaboration_notes",
                sa.Column(
                    "legacy_deal_notes_absorbed_at",
                    sa.DateTime(),
                    nullable=True,
                    comment="首次吸收历史大单协作笔记的时间戳",
                ),
            )

        need_created_nullable = _column_nullable("crm_collaboration_notes", "created_by_id") is False
        need_updated_nullable = _column_nullable("crm_collaboration_notes", "updated_by_id") is False
        if need_created_nullable or need_updated_nullable:
            if is_sqlite:
                with op.batch_alter_table("crm_collaboration_notes") as batch_op:
                    if need_created_nullable:
                        batch_op.alter_column("created_by_id", existing_type=sa.Integer(), nullable=True)
                    if need_updated_nullable:
                        batch_op.alter_column("updated_by_id", existing_type=sa.Integer(), nullable=True)
            else:
                if need_created_nullable:
                    op.alter_column(
                        "crm_collaboration_notes",
                        "created_by_id",
                        existing_type=sa.Integer(),
                        nullable=True,
                        existing_comment="创建人用户ID",
                    )
                if need_updated_nullable:
                    op.alter_column(
                        "crm_collaboration_notes",
                        "updated_by_id",
                        existing_type=sa.Integer(),
                        nullable=True,
                        existing_comment="最近更新人用户ID",
                    )

    if not _table_exists("crm_collaboration_note_versions"):
        op.create_table(
            "crm_collaboration_note_versions",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(length=64), nullable=False, comment="对外历史版本ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "note_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_collaboration_notes.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属笔记ID",
            ),
            sa.Column(
                "customer_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属客户ID",
            ),
            sa.Column("version", sa.Integer(), nullable=False, comment="版本号"),
            sa.Column("title", sa.String(length=200), nullable=False, server_default="", comment="该版本标题"),
            sa.Column(
                "content",
                sa.Text().with_variant(mysql.MEDIUMTEXT, "mysql"),
                nullable=False,
                comment="该版本完整正文（Markdown）",
            ),
            sa.Column(
                "source_type",
                sa.String(length=32),
                nullable=False,
                server_default=sa.text("'MANUAL'"),
                comment="更新来源：MANUAL/AI_AUTO/AI_MANUAL/RESTORE",
            ),
            sa.Column("trigger_summary", sa.String(length=255), nullable=True, comment="触发原因摘要"),
            sa.Column("change_summary", sa.String(length=255), nullable=True, comment="版本变更/吸收说明"),
            sa.Column(
                "restored_from_version",
                sa.Integer(),
                nullable=True,
                comment="若为恢复版本，记录来源版本号",
            ),
            sa.Column(
                "actor_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
                comment="操作人用户ID（纯系统AI自动提炼时为空）",
            ),
            sa.Column("context_stats_json", sa.Text(), nullable=True, comment="该版本对应的上下文统计JSON"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="快照创建时间"),
            sa.UniqueConstraint("team_id", "note_id", "version", name="uq_collab_note_version"),
            sa.CheckConstraint("version >= 1", name="ck_collab_note_version_num_positive"),
            sa.CheckConstraint(
                "source_type IN ('MANUAL', 'AI_AUTO', 'AI_MANUAL', 'RESTORE')",
                name="ck_collab_note_version_source_type",
            ),
            comment="客户长期笔记历史版本快照表",
        )
        op.create_index(
            "ix_crm_collaboration_note_versions_public_id",
            "crm_collaboration_note_versions",
            ["public_id"],
            unique=True,
        )
        op.create_index(
            "ix_crm_collaboration_note_versions_team_id",
            "crm_collaboration_note_versions",
            ["team_id"],
            unique=False,
        )
        op.create_index(
            "idx_collab_note_ver_team_note_ver",
            "crm_collaboration_note_versions",
            ["team_id", "note_id", "version"],
            unique=False,
        )
        op.create_index(
            "idx_collab_note_ver_team_customer",
            "crm_collaboration_note_versions",
            ["team_id", "customer_id", "created_time"],
            unique=False,
        )

    if not _table_exists("crm_collaboration_note_refine_jobs"):
        op.create_table(
            "crm_collaboration_note_refine_jobs",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(length=64), nullable=False, comment="对外提炼任务ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "customer_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属客户ID",
            ),
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default=sa.text("'PENDING'"),
                comment="任务状态：PENDING/RUNNING/COMPLETED/FAILED",
            ),
            sa.Column(
                "trigger_mode",
                sa.String(length=16),
                nullable=False,
                server_default=sa.text("'AUTO'"),
                comment="触发模式：AUTO/MANUAL",
            ),
            sa.Column("trigger_reason", sa.String(length=255), nullable=True, comment="本次提炼触发原因"),
            sa.Column(
                "trigger_actor_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
                comment="触发人用户ID（手动触发时记录）",
            ),
            sa.Column("run_after", sa.DateTime(), nullable=False, comment="防抖窗口后最早可执行时间"),
            sa.Column("first_queued_at", sa.DateTime(), nullable=False, comment="本轮防抖首次入队时间"),
            sa.Column(
                "needs_rerun",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
                comment="运行期间是否收到新触发需补跑一轮",
            ),
            sa.Column(
                "pending_trigger_mode",
                sa.String(length=16),
                nullable=True,
                comment="运行期间累计的新触发模式",
            ),
            sa.Column(
                "pending_trigger_reason",
                sa.String(length=255),
                nullable=True,
                comment="运行期间累计的新触发原因",
            ),
            sa.Column(
                "pending_trigger_actor_id",
                sa.Integer(),
                nullable=True,
                comment="运行期间累计的新触发人用户ID",
            ),
            sa.Column(
                "attempt_count",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
                comment="本轮已尝试次数",
            ),
            sa.Column(
                "max_attempts",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("2"),
                comment="本轮最大尝试次数",
            ),
            sa.Column(
                "conflict_retry_count",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
                comment="因人工并发保存导致的自动重排次数",
            ),
            sa.Column("lease_token", sa.String(length=64), nullable=True, comment="当前租约令牌"),
            sa.Column("lease_expires_at", sa.DateTime(), nullable=True, comment="当前租约过期时间"),
            sa.Column(
                "base_note_version",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
                comment="本轮开始提炼时的笔记基准版本号",
            ),
            sa.Column("last_error", sa.String(length=500), nullable=True, comment="最近失败原因"),
            sa.Column("started_at", sa.DateTime(), nullable=True, comment="本轮开始时间"),
            sa.Column("finished_at", sa.DateTime(), nullable=True, comment="本轮结束时间"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.UniqueConstraint("team_id", "customer_id", name="uq_collab_note_refine_job_team_customer"),
            sa.CheckConstraint(
                "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')",
                name="ck_collab_note_refine_job_status",
            ),
            sa.CheckConstraint(
                "trigger_mode IN ('AUTO', 'MANUAL')",
                name="ck_collab_note_refine_job_trigger_mode",
            ),
            comment="客户长期笔记 AI 持续提炼持久队列任务表",
        )
        op.create_index(
            "ix_crm_collaboration_note_refine_jobs_public_id",
            "crm_collaboration_note_refine_jobs",
            ["public_id"],
            unique=True,
        )
        op.create_index(
            "ix_crm_collaboration_note_refine_jobs_team_id",
            "crm_collaboration_note_refine_jobs",
            ["team_id"],
            unique=False,
        )
        op.create_index(
            "idx_collab_note_refine_recovery",
            "crm_collaboration_note_refine_jobs",
            ["status", "run_after", "lease_expires_at"],
            unique=False,
        )

    # Backfill baseline snapshots for pre-existing CUSTOMER collaboration notes.
    if _table_exists("crm_collaboration_notes") and _table_exists("crm_collaboration_note_versions"):
        rows = bind.execute(
            sa.text(
                "SELECT id, team_id, customer_id, version, title, content, "
                "updated_by_id, created_by_id, updated_time, created_time "
                "FROM crm_collaboration_notes WHERE scope_type = 'CUSTOMER'"
            )
        ).mappings().all()
        for row in rows:
            exists = bind.execute(
                sa.text(
                    "SELECT 1 FROM crm_collaboration_note_versions "
                    "WHERE team_id = :team_id AND note_id = :note_id AND version = :version LIMIT 1"
                ),
                {
                    "team_id": row["team_id"],
                    "note_id": row["id"],
                    "version": row["version"],
                },
            ).first()
            if exists is not None:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO crm_collaboration_note_versions "
                    "(public_id, team_id, note_id, customer_id, version, title, content, "
                    "source_type, trigger_summary, change_summary, restored_from_version, "
                    "actor_user_id, context_stats_json, created_time) "
                    "VALUES (:public_id, :team_id, :note_id, :customer_id, :version, :title, :content, "
                    "'MANUAL', '历史手工笔记基线', NULL, NULL, :actor_user_id, NULL, :created_time)"
                ),
                {
                    "public_id": f"cnv_{uuid4().hex}",
                    "team_id": row["team_id"],
                    "note_id": row["id"],
                    "customer_id": row["customer_id"],
                    "version": row["version"],
                    "title": row["title"] or "",
                    "content": row["content"] or "",
                    "actor_user_id": row["updated_by_id"] or row["created_by_id"],
                    "created_time": row["updated_time"] or row["created_time"],
                },
            )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if _table_exists("crm_collaboration_note_refine_jobs"):
        op.drop_table("crm_collaboration_note_refine_jobs")
    if _table_exists("crm_collaboration_note_versions"):
        op.drop_table("crm_collaboration_note_versions")

    if _table_exists("crm_collaboration_notes"):
        existing_cols = _column_names("crm_collaboration_notes")
        op.execute(
            sa.text(
                "DELETE FROM crm_collaboration_notes "
                "WHERE created_by_id IS NULL OR updated_by_id IS NULL"
            )
        )
        need_created_not_null = _column_nullable("crm_collaboration_notes", "created_by_id") is True
        need_updated_not_null = _column_nullable("crm_collaboration_notes", "updated_by_id") is True
        if is_sqlite:
            with op.batch_alter_table("crm_collaboration_notes") as batch_op:
                if need_created_not_null:
                    batch_op.alter_column("created_by_id", existing_type=sa.Integer(), nullable=False)
                if need_updated_not_null:
                    batch_op.alter_column("updated_by_id", existing_type=sa.Integer(), nullable=False)
                for col_name in (
                    "legacy_deal_notes_absorbed_at",
                    "context_stats_json",
                    "last_trigger_summary",
                    "last_source_type",
                ):
                    if col_name in existing_cols:
                        batch_op.drop_column(col_name)
        else:
            if need_created_not_null:
                op.alter_column(
                    "crm_collaboration_notes",
                    "created_by_id",
                    existing_type=sa.Integer(),
                    nullable=False,
                    existing_comment="创建人用户ID",
                )
            if need_updated_not_null:
                op.alter_column(
                    "crm_collaboration_notes",
                    "updated_by_id",
                    existing_type=sa.Integer(),
                    nullable=False,
                    existing_comment="最近更新人用户ID",
                )
            for col_name in (
                "legacy_deal_notes_absorbed_at",
                "context_stats_json",
                "last_trigger_summary",
                "last_source_type",
            ):
                if col_name in existing_cols:
                    op.drop_column("crm_collaboration_notes", col_name)
