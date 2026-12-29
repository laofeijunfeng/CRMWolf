"""CRM-320: create campaign list tables and allow nullable customer_id on follow-up tasks for LEAD collaboration todos.

Revision ID: 202_campaign_lists
Revises: 201_internal_discussions

Upgrade:
- Create ``crm_campaign_lists``, ``crm_campaign_list_columns``, and ``crm_campaign_list_items`` tables & indexes.
- Relax ``crm_follow_up_tasks.customer_id`` to nullable so collaboration todos can link directly to unconverted leads.

Downgrade:
- Delete LEAD-linked follow-up tasks with NULL customer_id and restore NOT NULL on ``crm_follow_up_tasks.customer_id``.
- Drop ``crm_campaign_list_items``, ``crm_campaign_list_columns``, and ``crm_campaign_lists``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "202_campaign_lists"
down_revision: str | None = "201_internal_discussions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_nullable(table_name: str, column_name: str) -> bool | None:
    if not _table_exists(table_name):
        return None
    for col in sa.inspect(op.get_bind()).get_columns(table_name):
        if col["name"] == column_name:
            return bool(col.get("nullable"))
    return None


def upgrade() -> None:
    if not _table_exists("crm_campaign_lists"):
        op.create_table(
            "crm_campaign_lists",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True, comment="专题清单对外ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column("name", sa.String(120), nullable=False, comment="专题清单名称"),
            sa.Column("description", sa.String(500), nullable=True, comment="清单说明"),
            sa.Column("entity_type", sa.String(20), nullable=False, comment="绑定对象类型: LEAD/CUSTOMER/OPPORTUNITY"),
            sa.Column(
                "scope",
                sa.String(20),
                nullable=False,
                server_default=sa.text("'PERSONAL'"),
                comment="可见范围: PERSONAL/TEAM",
            ),
            sa.Column("owner_user_id", sa.BigInteger(), nullable=False, comment="创建/归属用户ID"),
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default=sa.text("'ACTIVE'"),
                comment="状态: ACTIVE/ARCHIVED",
            ),
            sa.Column("template_key", sa.String(40), nullable=True, comment="创建来源模板标识"),
            sa.Column("archived_at", sa.DateTime(), nullable=True, comment="归档时间"),
            sa.Column("archived_by", sa.BigInteger(), nullable=True, comment="归档操作人用户ID"),
            sa.Column("created_by", sa.BigInteger(), nullable=False, comment="创建人用户ID"),
            sa.Column("updated_by", sa.BigInteger(), nullable=False, comment="最后更新人用户ID"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            comment="专题作战清单主表",
        )
        op.create_index("ix_crm_campaign_lists_public_id", "crm_campaign_lists", ["public_id"], unique=True)
        op.create_index("ix_crm_campaign_lists_team_id", "crm_campaign_lists", ["team_id"])
        op.create_index("ix_crm_campaign_lists_owner_user_id", "crm_campaign_lists", ["owner_user_id"])
        op.create_index(
            "idx_campaign_lists_team_status_type",
            "crm_campaign_lists",
            ["team_id", "status", "entity_type"],
        )
        op.create_index(
            "idx_campaign_lists_team_scope_owner",
            "crm_campaign_lists",
            ["team_id", "scope", "owner_user_id", "status"],
        )

    if not _table_exists("crm_campaign_list_columns"):
        op.create_table(
            "crm_campaign_list_columns",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True, comment="专属列对外ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "campaign_list_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_campaign_lists.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属专题清单ID",
            ),
            sa.Column("column_key", sa.String(40), nullable=False, comment="清单内唯一列键"),
            sa.Column("name", sa.String(60), nullable=False, comment="列显示名称"),
            sa.Column(
                "field_type",
                sa.String(20),
                nullable=False,
                comment="列类型: SINGLE_SELECT/SHORT_TEXT/TEAM_MEMBER",
            ),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="排序序号"),
            sa.Column("options_json", sa.JSON(), nullable=True, comment="单选选项配置列表"),
            sa.Column("summary_mode", sa.String(30), nullable=True, comment="底部汇总口径"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.UniqueConstraint("campaign_list_id", "column_key", name="uq_campaign_list_col_key"),
            comment="专题作战清单专属列配置表",
        )
        op.create_index(
            "ix_crm_campaign_list_columns_public_id",
            "crm_campaign_list_columns",
            ["public_id"],
            unique=True,
        )
        op.create_index("ix_crm_campaign_list_columns_team_id", "crm_campaign_list_columns", ["team_id"])
        op.create_index(
            "ix_crm_campaign_list_columns_campaign_list_id",
            "crm_campaign_list_columns",
            ["campaign_list_id"],
        )
        op.create_index(
            "idx_campaign_list_cols_list_order",
            "crm_campaign_list_columns",
            ["campaign_list_id", "sort_order"],
        )

    if not _table_exists("crm_campaign_list_items"):
        op.create_table(
            "crm_campaign_list_items",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="主键"),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True, comment="清单成员对外ID"),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "campaign_list_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_campaign_lists.id", ondelete="CASCADE"),
                nullable=False,
                comment="所属专题清单ID",
            ),
            sa.Column("entity_type", sa.String(20), nullable=False, comment="业务对象类型: LEAD/CUSTOMER/OPPORTUNITY"),
            sa.Column("entity_id", sa.BigInteger(), nullable=False, comment="业务对象内部ID"),
            sa.Column("custom_values_json", sa.JSON(), nullable=False, comment="本清单专属列格值 JSON"),
            sa.Column("added_by", sa.BigInteger(), nullable=False, comment="拉入清单操作人用户ID"),
            sa.Column("updated_by", sa.BigInteger(), nullable=True, comment="最后更新格值操作人用户ID"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="入队时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.UniqueConstraint("campaign_list_id", "entity_id", name="uq_campaign_list_item_entity"),
            comment="专题作战清单成员与专属格值表",
        )
        op.create_index("ix_crm_campaign_list_items_public_id", "crm_campaign_list_items", ["public_id"], unique=True)
        op.create_index("ix_crm_campaign_list_items_team_id", "crm_campaign_list_items", ["team_id"])
        op.create_index("ix_crm_campaign_list_items_campaign_list_id", "crm_campaign_list_items", ["campaign_list_id"])
        op.create_index(
            "idx_campaign_list_items_entity_backlink",
            "crm_campaign_list_items",
            ["team_id", "entity_type", "entity_id"],
        )
        op.create_index(
            "idx_campaign_list_items_list_created",
            "crm_campaign_list_items",
            ["campaign_list_id", "created_time"],
        )

    if _column_nullable("crm_follow_up_tasks", "customer_id") is False:
        bind = op.get_bind()
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("crm_follow_up_tasks") as batch_op:
                batch_op.alter_column("customer_id", existing_type=sa.BigInteger(), nullable=True)
        else:
            op.alter_column(
                "crm_follow_up_tasks",
                "customer_id",
                existing_type=sa.BigInteger(),
                nullable=True,
                existing_comment="客户ID",
            )


def downgrade() -> None:
    if _column_nullable("crm_follow_up_tasks", "customer_id") is True:
        op.execute(sa.text("DELETE FROM crm_follow_up_tasks WHERE customer_id IS NULL"))
        bind = op.get_bind()
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("crm_follow_up_tasks") as batch_op:
                batch_op.alter_column("customer_id", existing_type=sa.BigInteger(), nullable=False)
        else:
            op.alter_column(
                "crm_follow_up_tasks",
                "customer_id",
                existing_type=sa.BigInteger(),
                nullable=False,
                existing_comment="客户ID",
            )

    if _table_exists("crm_campaign_list_items"):
        op.drop_table("crm_campaign_list_items")
    if _table_exists("crm_campaign_list_columns"):
        op.drop_table("crm_campaign_list_columns")
    if _table_exists("crm_campaign_lists"):
        op.drop_table("crm_campaign_lists")
