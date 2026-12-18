"""CRM-294: one owner may hold many assistant conversations; every task belongs to one.

Revision ID: 189_assistant_multi_conversation
Revises: 188_assistant_metric_requests

Upgrade:
- crm_assistant_conversations: drop the owner unique constraint (it only paired the primary key with the
  owner and never allowed more than one row per owner); add title / title_edited / last_active_time /
  deleted_time and the owner listing index.
- crm_assistant_tasks.conversation_id: the column already exists in real databases (added by 154). Its
  values come from older revisions and may name rows of the legacy archive, which collide numerically with
  other owners' conversation ids, so they are never trusted: the legacy foreign key and indexes are replaced
  by a link to crm_assistant_conversations and every task is re-pointed at its owner's conversation (before
  this revision an owner had at most one). A task whose owner has no conversation yet stays NULL and is
  adopted when that owner's first conversation is created. An index by (conversation_id, status) is created.

Downgrade refuses while any owner has more than one conversation or any soft-deleted conversation:
the previous application version assumes exactly one conversation per owner. Task links are cleared
(the pre-upgrade state observed in every environment) and the legacy archive link is restored.

Every statement here runs on MySQL and on the SQLite migration harness, so the round trip is unit-tested.
"""

# ruff: noqa: RUF001 -- Chinese operator-facing copy uses native punctuation.

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

    from alembic.operations import AlembicBatchOperations

revision: str = "189_assistant_multi_conversation"
down_revision: str | None = "188_assistant_metric_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
_TASKS = "crm_assistant_tasks"
_CONVERSATIONS = "crm_assistant_conversations"
_TASK_FK = "fk_assistant_task_conversation"
_TASK_INDEX = "idx_assistant_task_conversation"
_LEGACY_TASK_FK = "fk_assistant_task_conversation_owner"
_LEGACY_CONVERSATIONS = "crm_assistant_conversations_legacy_156"


def _unique_exists(table: str, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(op.get_bind()).get_unique_constraints(table))


def _index_exists(table: str, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(op.get_bind()).get_indexes(table))


def _foreign_key_exists(table: str, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(op.get_bind()).get_foreign_keys(table))


def _drop_legacy_task_link(tasks: sa.Table, batch: AlembicBatchOperations, *, recreate: bool) -> None:
    """Drop the archive foreign key (named on MySQL, unnamed on SQLite) and its indexes inside `batch`."""

    for foreign_key in list(tasks.foreign_key_constraints):
        if foreign_key.name == _LEGACY_TASK_FK or foreign_key.referred_table.name == _LEGACY_CONVERSATIONS:
            # SQLite rebuilds the table from this reflection, so the constraint is gone once it is removed
            # here; MySQL alters in place and needs the explicit drop by name.
            tasks.constraints.discard(foreign_key)
            if foreign_key.name and not recreate:
                batch.drop_constraint(foreign_key.name, type_="foreignkey")
    # MySQL keeps the index it created for that foreign key; left alone it collides with the
    # constraint of the same name when the downgrade restores the legacy link.
    if _index_exists(_TASKS, _LEGACY_TASK_FK):
        batch.drop_index(_LEGACY_TASK_FK)
    if _index_exists(_TASKS, _TASK_INDEX):
        batch.drop_index(_TASK_INDEX)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    if _unique_exists(_CONVERSATIONS, "uq_assistant_conversation_owner"):
        with op.batch_alter_table(_CONVERSATIONS) as batch:
            batch.drop_constraint("uq_assistant_conversation_owner", type_="unique")
    op.add_column(_CONVERSATIONS, sa.Column("title", sa.String(80), nullable=True))
    op.add_column(_CONVERSATIONS, sa.Column("title_edited", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column(_CONVERSATIONS, sa.Column("last_active_time", sa.DateTime(), nullable=True))
    op.add_column(_CONVERSATIONS, sa.Column("deleted_time", sa.DateTime(), nullable=True))
    # Listing orders by activity; conversations that predate this revision start at their creation time.
    op.execute(
        sa.text("UPDATE crm_assistant_conversations SET last_active_time = created_time WHERE last_active_time IS NULL")
    )
    op.create_index(
        "idx_assistant_conversation_owner_list",
        _CONVERSATIONS,
        ["team_id", "user_id", "deleted_time", "last_active_time"],
    )

    if "conversation_id" not in {column["name"] for column in inspector.get_columns(_TASKS)}:
        op.add_column(_TASKS, sa.Column("conversation_id", _BIGINT, nullable=True))
    connection = op.get_bind()
    tasks = sa.Table(_TASKS, sa.MetaData(), autoload_with=connection)
    # SQLite cannot drop an unnamed foreign key in place: the table is rebuilt from the reflection above.
    with op.batch_alter_table(
        _TASKS, copy_from=tasks, recreate="always" if connection.dialect.name == "sqlite" else "auto"
    ) as batch:
        # The old link points at the legacy archive; its values are replaced below.
        _drop_legacy_task_link(tasks, batch, recreate=connection.dialect.name == "sqlite")
    # Before this revision an owner had at most one conversation, so the owner decides the link. Whatever
    # the column held before is discarded: legacy archive ids collide with other owners' conversation ids.
    op.execute(
        sa.text(
            """
            UPDATE crm_assistant_tasks
            SET conversation_id = (
                SELECT MIN(c.id) FROM crm_assistant_conversations c
                WHERE c.team_id = crm_assistant_tasks.team_id AND c.user_id = crm_assistant_tasks.user_id
            )
            """
        )
    )
    with op.batch_alter_table(_TASKS) as batch:
        if not _foreign_key_exists(_TASKS, _TASK_FK):
            batch.create_foreign_key(_TASK_FK, _CONVERSATIONS, ["conversation_id"], ["id"])
        if not _index_exists(_TASKS, _TASK_INDEX):
            batch.create_index(_TASK_INDEX, ["conversation_id", "status"])


def downgrade() -> None:
    connection = op.get_bind()
    multi_owner = connection.execute(
        sa.text(
            """
            SELECT COUNT(*) FROM (
                SELECT 1 FROM crm_assistant_conversations
                GROUP BY team_id, user_id HAVING COUNT(*) > 1
            ) AS owners
            """
        )
    ).scalar()
    deleted = connection.execute(
        sa.text("SELECT COUNT(*) FROM crm_assistant_conversations WHERE deleted_time IS NOT NULL")
    ).scalar()
    if (multi_owner or 0) > 0 or (deleted or 0) > 0:
        raise RuntimeError("无法降级：已有用户持有多个会话或存在已删除的会话；上一版本假设每人只有一个会话。")

    with op.batch_alter_table(_TASKS) as batch:
        if _foreign_key_exists(_TASKS, _TASK_FK):
            batch.drop_constraint(_TASK_FK, type_="foreignkey")
        if _index_exists(_TASKS, _TASK_INDEX):
            batch.drop_index(_TASK_INDEX)
        batch.drop_column("conversation_id")
        if sa.inspect(connection).has_table(_LEGACY_CONVERSATIONS):
            # Restore the pre-CRM-294 shape: the nullable link to the legacy archive, with no values.
            batch.add_column(sa.Column("conversation_id", _BIGINT, nullable=True))
            batch.create_index(_TASK_INDEX, ["team_id", "user_id", "conversation_id", "id"])
            batch.create_foreign_key(
                _LEGACY_TASK_FK,
                _LEGACY_CONVERSATIONS,
                ["conversation_id", "team_id", "user_id"],
                ["id", "team_id", "user_id"],
            )

    op.drop_index("idx_assistant_conversation_owner_list", table_name=_CONVERSATIONS)
    op.drop_column(_CONVERSATIONS, "deleted_time")
    op.drop_column(_CONVERSATIONS, "last_active_time")
    op.drop_column(_CONVERSATIONS, "title_edited")
    op.drop_column(_CONVERSATIONS, "title")
    with op.batch_alter_table(_CONVERSATIONS) as batch:
        batch.create_unique_constraint("uq_assistant_conversation_owner", ["id", "team_id", "user_id"])
