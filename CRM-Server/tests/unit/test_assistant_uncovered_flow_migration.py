"""Revision 193: uncovered-questions workflow columns/index and trace-export entry index (CRM-307)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models.assistant_conversation import AssistantConversation
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion

if TYPE_CHECKING:
    from types import ModuleType

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations/versions"
REVISION = "193_assistant_uncovered_flow"
UNCOVERED_TABLE = "crm_assistant_uncovered_questions"
ENTRY_TABLE = "crm_assistant_conversation_entries"


def _load(revision: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(revision, MIGRATIONS / f"{revision}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine: sa.Engine, revision: str, operation: str) -> None:
    with engine.begin() as connection:
        module = _load(revision)
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, operation)()


def _prepare_pre_193(engine: sa.Engine) -> None:
    _run(engine, "190_assistant_settings", "upgrade")
    _run(engine, "191_assistant_uncovered_questions", "upgrade")
    AssistantConversation.__table__.create(engine, checkfirst=True)
    # Create entries table without the 193 index to verify 193 adds it.
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE TABLE {ENTRY_TABLE} ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "public_id VARCHAR(64) NOT NULL, "
            "conversation_id INTEGER NOT NULL, "
            "team_id INTEGER NOT NULL, "
            "user_id INTEGER NOT NULL, "
            "created_time DATETIME NOT NULL)"
        )
        conn.exec_driver_sql(
            f"INSERT INTO {UNCOVERED_TABLE} "
            "(team_id, user_id, conversation_id, entry_public_id, reason, detail, created_time) "
            "VALUES (7, 42, 1, 'acm_legacy_1', 'not_in_crm', '缺流失率', '2026-12-16 10:00:00')"
        )


def test_193_upgrade_backfills_open_adds_indexes_and_is_idempotent() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _prepare_pre_193(engine)

    migration = _load(REVISION)
    assert (migration.revision, migration.down_revision) == (REVISION, "192_deal_journey_completion_realign")

    _run(engine, REVISION, "upgrade")
    # Rerunning upgrade must be a no-op.
    _run(engine, REVISION, "upgrade")

    inspector = sa.inspect(engine.connect())
    cols = {c["name"] for c in inspector.get_columns(UNCOVERED_TABLE)}
    assert cols == set(AssistantUncoveredQuestion.__table__.columns.keys())

    uncovered_indexes = {idx["name"]: idx["column_names"] for idx in inspector.get_indexes(UNCOVERED_TABLE)}
    assert uncovered_indexes["idx_assistant_uncovered_team_status_time"] == ["team_id", "status", "created_time"]

    entry_indexes = {idx["name"]: idx["column_names"] for idx in inspector.get_indexes(ENTRY_TABLE)}
    assert entry_indexes["idx_assistant_entry_team_created"] == ["team_id", "created_time", "id"]

    with engine.connect() as conn:
        sql = f"SELECT status, tags_json FROM {UNCOVERED_TABLE} WHERE entry_public_id = 'acm_legacy_1'"
        row = conn.execute(sa.text(sql)).one()
        assert row[0] == "OPEN"
        assert row[1] is None

    engine.dispose()


def test_193_downgrade_removes_added_columns_and_indexes() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _prepare_pre_193(engine)
    _run(engine, REVISION, "upgrade")
    _run(engine, REVISION, "downgrade")

    inspector = sa.inspect(engine.connect())
    cols = {c["name"] for c in inspector.get_columns(UNCOVERED_TABLE)}
    assert "status" not in cols
    assert "tags_json" not in cols
    assert "resolution_kind" not in cols

    entry_indexes = {idx["name"] for idx in inspector.get_indexes(ENTRY_TABLE)}
    assert "idx_assistant_entry_team_created" not in entry_indexes
    engine.dispose()
