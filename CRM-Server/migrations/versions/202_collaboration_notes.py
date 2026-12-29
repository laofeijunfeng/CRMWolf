# ruff: noqa: RUF001 -- Chinese comments in migration.
"""CRM-325: two-layer collaboration notes table (customer long-term & deal-journey notes).

Revision ID: 202_collaboration_notes
Revises: 201_internal_discussions
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "202_collaboration_notes"
down_revision: str | None = "201_internal_discussions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _table_exists("crm_collaboration_notes"):
        op.create_table(
            "crm_collaboration_notes",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(length=64), nullable=False, comment="对外笔记ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "scope_type",
                sa.String(length=24),
                nullable=False,
                comment="归属层级：CUSTOMER(客户长期笔记) / DEAL_JOURNEY(大单协作笔记)",
            ),
            sa.Column(
                "scope_id",
                sa.BigInteger(),
                nullable=False,
                comment="归属对象主键ID（CUSTOMER为customer_id，DEAL_JOURNEY为deal_journey_id）",
            ),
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
                sa.ForeignKey("crm_customer_deal_journeys.id", ondelete="CASCADE"),
                nullable=True,
                comment="关联业务旅程ID（仅DEAL_JOURNEY非空）",
            ),
            sa.Column("title", sa.String(length=200), nullable=False, server_default="", comment="笔记标题"),
            sa.Column(
                "content",
                sa.Text().with_variant(mysql.MEDIUMTEXT, "mysql"),
                nullable=False,
                comment="笔记正文（标准轻量Markdown）",
            ),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1", comment="乐观锁版本号"),
            sa.Column(
                "created_by_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
                comment="创建人用户ID",
            ),
            sa.Column(
                "updated_by_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
                comment="最近更新人用户ID",
            ),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.UniqueConstraint("team_id", "scope_type", "scope_id", name="uq_collab_note_team_scope"),
            sa.CheckConstraint(
                "scope_type IN ('CUSTOMER', 'DEAL_JOURNEY')",
                name="ck_collab_note_scope_type",
            ),
            sa.CheckConstraint("version >= 1", name="ck_collab_note_version_positive"),
            comment="两层打通内部协作笔记表（客户长期笔记与大单协作笔记）",
        )
        op.create_index(
            "ix_crm_collaboration_notes_public_id",
            "crm_collaboration_notes",
            ["public_id"],
            unique=True,
        )
        op.create_index(
            "ix_crm_collaboration_notes_team_id",
            "crm_collaboration_notes",
            ["team_id"],
            unique=False,
        )
        op.create_index(
            "idx_collab_note_team_customer",
            "crm_collaboration_notes",
            ["team_id", "customer_id", "scope_type", "updated_time"],
            unique=False,
        )
        op.create_index(
            "idx_collab_note_team_journey",
            "crm_collaboration_notes",
            ["team_id", "deal_journey_id"],
            unique=False,
        )


def downgrade() -> None:
    if _table_exists("crm_collaboration_notes"):
        op.drop_table("crm_collaboration_notes")
