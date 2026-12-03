"""Create crm_customer_relations table for bidirectional customer links (CRM-238)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "179_customer_relations"
down_revision: str | None = "178_split_customer_edit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_customer_relations"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
            comment="主键",
        ),
        sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
        sa.Column(
            "source_customer_id",
            sa.BigInteger(),
            sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
            nullable=False,
            comment="规范源客户ID（上级集团/推荐方/原签约主体/对称关系较小ID）",
        ),
        sa.Column(
            "target_customer_id",
            sa.BigInteger(),
            sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
            nullable=False,
            comment="规范目标客户ID（子公司/被推荐方/新签约主体/对称关系较大ID）",
        ),
        sa.Column("pair_low_id", sa.BigInteger(), nullable=False, comment="规范无序对较小客户ID"),
        sa.Column("pair_high_id", sa.BigInteger(), nullable=False, comment="规范无序对较大客户ID"),
        sa.Column(
            "relation_type",
            sa.String(length=32),
            nullable=False,
            comment="关系类型：GROUP_SUBSIDIARY/SIBLING/REFERRAL/ENTITY_CHANGE/OTHER",
        ),
        sa.Column("remark", sa.String(length=500), nullable=True, comment="关系备注"),
        sa.Column("created_by", sa.String(length=100), nullable=False, comment="创建人用户ID"),
        sa.Column("updated_by", sa.String(length=100), nullable=True, comment="最后更新人用户ID"),
        sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "team_id",
            "pair_low_id",
            "pair_high_id",
            "relation_type",
            name="uq_customer_relation_pair_type",
        ),
        sa.CheckConstraint("source_customer_id <> target_customer_id", name="ck_customer_relation_no_self"),
        comment="客户双向关联关系表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_general_ci",
    )
    op.create_index("idx_customer_relation_team_source", _TABLE, ["team_id", "source_customer_id"])
    op.create_index("idx_customer_relation_team_target", _TABLE, ["team_id", "target_customer_id"])


def downgrade() -> None:
    op.drop_index("idx_customer_relation_team_target", table_name=_TABLE)
    op.drop_index("idx_customer_relation_team_source", table_name=_TABLE)
    op.drop_table(_TABLE)
