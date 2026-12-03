"""align invoice reissue table collation with approval entity search (CRM-226)

The approval list entity-name CASE mixes every business table's title column.
crm_invoice_reissue_applications was created as utf8mb4_unicode_ci while the rest
are utf8mb4_general_ci, so MySQL resolves the CASE to collation NONE and any
LIKE search on the approval list fails with error 1267.

Revision ID: 176_invoice_reissue_table_collation
Revises: 175_contract_revokes
Create Date: 2026-12-03

"""
from collections.abc import Sequence

from alembic import op

revision: str = "176_invoice_reissue_table_collation"
down_revision: str | None = "175_contract_revokes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_invoice_reissue_applications"


def upgrade() -> None:
    if op.get_bind().dialect.name != "mysql":
        return
    op.execute(f"ALTER TABLE {_TABLE} CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")


def downgrade() -> None:
    if op.get_bind().dialect.name != "mysql":
        return
    op.execute(f"ALTER TABLE {_TABLE} CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
