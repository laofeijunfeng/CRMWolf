"""Create contract revoke request table and add revoked_at to crm_contracts (CRM-216)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence


revision: str = "175_contract_revokes"
down_revision: str | None = "174_realign_opportunity_procurement_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_contract_revokes"
_INDEXES = (
    "idx_contract_revoke_contract",
    "idx_contract_revoke_phase",
)
_UNIQUE = "uq_contract_revoke_pending_guard"


def upgrade() -> None:
    op.add_column(
        "crm_contracts",
        sa.Column("revoked_at", sa.DateTime(), nullable=True, comment="合同撤销生效时间"),
    )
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
        sa.Column("contract_id", sa.BigInteger(), nullable=False, comment="原合同ID"),
        sa.Column("creator_id", sa.String(length=100), nullable=False, comment="申请人系统用户ID"),
        sa.Column("reason", sa.Text(), nullable=False, comment="撤销原因"),
        sa.Column(
            "approval_phase",
            sa.String(length=20),
            nullable=False,
            server_default="draft",
            comment="审批流程状态：draft/pending_review/approved/rejected",
        ),
        sa.Column(
            "pending_guard",
            sa.String(length=20),
            nullable=True,
            comment="待审批唯一性保护标记；待审批时由服务层设为 pending，终态置空",
        ),
        sa.Column(
            "fulfillment_snapshot_json",
            sa.JSON(),
            nullable=False,
            comment="提交时履行状态快照（未回款计划数、回款/开票/License计数等）",
        ),
        sa.Column("attachment_path", sa.String(length=500), nullable=True, comment="撤销凭证附件路径（相对路径）"),
        sa.Column("attachment_name", sa.String(length=255), nullable=True, comment="撤销凭证附件原始文件名"),
        sa.Column("attachment_size", sa.BigInteger(), nullable=True, comment="撤销凭证附件大小（字节）"),
        sa.Column("attachment_mime_type", sa.String(length=100), nullable=True, comment="撤销凭证附件 MIME 类型"),
        sa.Column("applied_at", sa.DateTime(), nullable=True, comment="撤销审批通过并生效时间"),
        sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
        sa.Column("deleted_at", sa.DateTime(), nullable=True, comment="删除时间（软删除标记）"),
        sa.ForeignKeyConstraint(["contract_id"], ["crm_contracts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("team_id", "contract_id", "pending_guard", name=_UNIQUE),
        comment="合同撤销申请表",
    )
    op.create_index(_INDEXES[0], _TABLE, ["team_id", "contract_id"])
    op.create_index(_INDEXES[1], _TABLE, ["team_id", "approval_phase"])


def downgrade() -> None:
    for index_name in reversed(_INDEXES):
        op.drop_index(index_name, table_name=_TABLE)
    op.drop_table(_TABLE)
    op.drop_column("crm_contracts", "revoked_at")
