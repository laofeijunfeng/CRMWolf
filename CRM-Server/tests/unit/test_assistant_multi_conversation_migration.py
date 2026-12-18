"""Revision 189: every task is re-pointed at its owner's conversation and the legacy link is replaced (CRM-294)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations/versions/189_assistant_multi_conversation.py"

# The 154→157 shape this revision meets in real databases: conversations with the owner unique constraint,
# tasks whose conversation_id points at the legacy archive, and a separate archive table.
PRE_189_STATEMENTS = (
    """
    CREATE TABLE crm_assistant_conversations (
        id INTEGER PRIMARY KEY,
        public_id VARCHAR(64) NOT NULL,
        team_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        version INTEGER NOT NULL,
        pending_choice_id VARCHAR(64),
        busy_entry_id VARCHAR(64),
        lease_expires_at DATETIME,
        focused_task_public_id VARCHAR(64),
        created_time DATETIME NOT NULL,
        last_modified_time DATETIME NOT NULL,
        CONSTRAINT uq_assistant_conversation_owner UNIQUE (id, team_id, user_id)
    )
    """,
    """
    CREATE INDEX idx_assistant_conversation_owner
        ON crm_assistant_conversations (team_id, user_id, last_modified_time, id)
    """,
    """
    CREATE TABLE crm_assistant_conversations_legacy_156 (
        id INTEGER PRIMARY KEY,
        team_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        CONSTRAINT uq_legacy_archive_owner UNIQUE (id, team_id, user_id)
    )
    """,
    """
    CREATE TABLE crm_assistant_tasks (
        id INTEGER PRIMARY KEY,
        public_id VARCHAR(64) NOT NULL,
        team_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        status VARCHAR(20) NOT NULL,
        conversation_id INTEGER,
        CONSTRAINT fk_assistant_task_conversation_owner FOREIGN KEY (conversation_id, team_id, user_id)
            REFERENCES crm_assistant_conversations_legacy_156 (id, team_id, user_id)
    )
    """,
    "CREATE INDEX idx_assistant_task_conversation ON crm_assistant_tasks (team_id, user_id, conversation_id, id)",
)

PRE_189_ROWS = (
    # Legacy archive ids and canonical conversation ids are both small autoincrements, so they collide
    # across owners: archive 1 belongs to user 10, canonical conversation 1 belongs to user 3.
    "INSERT INTO crm_assistant_conversations_legacy_156 (id, team_id, user_id) VALUES (1, 1, 10), (2, 1, 3)",
    """
    INSERT INTO crm_assistant_conversations
        (id, public_id, team_id, user_id, version, created_time, last_modified_time) VALUES
        (1, 'asc_user3', 1, 3, 0, '2026-12-01 09:00:00', '2026-12-01 09:00:00'),
        (2, 'asc_user10', 1, 10, 0, '2026-12-02 09:00:00', '2026-12-02 09:00:00')
    """,
    """
    INSERT INTO crm_assistant_tasks (id, public_id, team_id, user_id, status, conversation_id) VALUES
        (1, 'ast_user10_legacy', 1, 10, 'CANCELLED', 1),
        (2, 'ast_user3_legacy', 1, 3, 'ACTIVE', 2),
        (3, 'ast_user3_null', 1, 3, 'ACTIVE', NULL)
    """,
)

# What the upgrade must leave: the owner decides the link, whatever the column held before.
UPGRADED_LINKS = {"ast_user10_legacy": 2, "ast_user3_legacy": 1, "ast_user3_null": 1}
LEGACY_LINKS = {"ast_user10_legacy": None, "ast_user3_legacy": None, "ast_user3_null": None}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("assistant_multi_conversation_189", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def engine() -> Iterator[sa.Engine]:
    engine = sa.create_engine("sqlite:///:memory:")

    @sa.event.listens_for(engine, "connect")
    def _enforce_foreign_keys(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    with engine.begin() as connection:
        for statement in (*PRE_189_STATEMENTS, *PRE_189_ROWS):
            connection.exec_driver_sql(statement)
    try:
        yield engine
    finally:
        engine.dispose()


def _run(engine: sa.Engine, operation: str) -> None:
    with engine.begin() as connection:
        module = _load()
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, operation)()


def _task_links(engine: sa.Engine) -> dict[str, int | None]:
    with engine.begin() as connection:
        rows = connection.exec_driver_sql(
            "SELECT public_id, conversation_id FROM crm_assistant_tasks ORDER BY id"
        ).fetchall()
    return {row[0]: row[1] for row in rows}


def _foreign_keys(engine: sa.Engine, table: str) -> dict[str, str]:
    inspector = sa.inspect(engine.connect())
    return {item["name"]: item["referred_table"] for item in inspector.get_foreign_keys(table)}


def _index_columns(engine: sa.Engine, table: str, name: str) -> list[str]:
    inspector = sa.inspect(engine.connect())
    return next(item["column_names"] for item in inspector.get_indexes(table) if item["name"] == name)


def _columns(engine: sa.Engine, table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(engine.connect()).get_columns(table)}


def test_upgrade_repoints_every_task_to_its_owner_whatever_the_column_held(engine: sa.Engine) -> None:
    _run(engine, "upgrade")

    assert _task_links(engine) == UPGRADED_LINKS
    assert _foreign_keys(engine, "crm_assistant_tasks") == {
        "fk_assistant_task_conversation": "crm_assistant_conversations"
    }
    assert _index_columns(engine, "crm_assistant_tasks", "idx_assistant_task_conversation") == [
        "conversation_id",
        "status",
    ]
    with engine.begin() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        activity = connection.exec_driver_sql(
            "SELECT public_id, last_active_time FROM crm_assistant_conversations ORDER BY id"
        ).fetchall()
    assert [row[1] for row in activity] == ["2026-12-01 09:00:00", "2026-12-02 09:00:00"]
    assert _columns(engine, "crm_assistant_conversations") >= {
        "title",
        "title_edited",
        "last_active_time",
        "deleted_time",
    }
    assert sa.inspect(engine.connect()).get_unique_constraints("crm_assistant_conversations") == []


def test_downgrade_restores_the_legacy_shape_and_clears_the_links(engine: sa.Engine) -> None:
    _run(engine, "upgrade")
    _run(engine, "downgrade")

    assert _task_links(engine) == LEGACY_LINKS
    assert _foreign_keys(engine, "crm_assistant_tasks") == {
        "fk_assistant_task_conversation_owner": "crm_assistant_conversations_legacy_156"
    }
    assert _index_columns(engine, "crm_assistant_tasks", "idx_assistant_task_conversation") == [
        "team_id",
        "user_id",
        "conversation_id",
        "id",
    ]
    assert _columns(engine, "crm_assistant_conversations") == {
        "id",
        "public_id",
        "team_id",
        "user_id",
        "version",
        "pending_choice_id",
        "busy_entry_id",
        "lease_expires_at",
        "focused_task_public_id",
        "created_time",
        "last_modified_time",
    }
    inspector = sa.inspect(engine.connect())
    assert [item["name"] for item in inspector.get_unique_constraints("crm_assistant_conversations")] == [
        "uq_assistant_conversation_owner"
    ]
    assert "idx_assistant_conversation_owner_list" not in {
        item["name"] for item in inspector.get_indexes("crm_assistant_conversations")
    }
    # The restored database is one the next upgrade can take again.
    _run(engine, "upgrade")
    assert _task_links(engine) == UPGRADED_LINKS


def test_downgrade_refuses_once_an_owner_holds_two_conversations(engine: sa.Engine) -> None:
    _run(engine, "upgrade")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            INSERT INTO crm_assistant_conversations
                (id, public_id, team_id, user_id, version, title_edited, created_time, last_modified_time) VALUES
                (3, 'asc_user3_second', 1, 3, 0, 0, '2026-12-03 09:00:00', '2026-12-03 09:00:00')
            """
        )
    with pytest.raises(RuntimeError, match="无法降级"):
        _run(engine, "downgrade")
    assert _task_links(engine) == UPGRADED_LINKS


def test_downgrade_refuses_once_a_conversation_was_deleted(engine: sa.Engine) -> None:
    _run(engine, "upgrade")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE crm_assistant_conversations SET deleted_time = '2026-12-04 09:00:00' WHERE id = 2"
        )
    with pytest.raises(RuntimeError, match="无法降级"):
        _run(engine, "downgrade")
    assert _task_links(engine) == UPGRADED_LINKS
