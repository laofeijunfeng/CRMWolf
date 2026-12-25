"""Revision 191: the uncovered-questions table behind the weekly report (CRM-295)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app.models.assistant_uncovered_question import AssistantUncoveredQuestion

if TYPE_CHECKING:
    from types import ModuleType

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations/versions"
REVISION = "191_assistant_uncovered_questions"
TABLE = "crm_assistant_uncovered_questions"
UNIQUE = "uq_assistant_uncovered_entry"
INDEX = "idx_assistant_uncovered_team_time"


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


def _upgrade_from_190(engine: sa.Engine) -> set[str]:
    """Bring an empty database to 190 and return the tables it has there, before 191 runs."""
    _run(engine, "190_assistant_settings", "upgrade")
    return set(sa.inspect(engine.connect()).get_table_names())


def _table_names(engine: sa.Engine) -> set[str]:
    return set(sa.inspect(engine.connect()).get_table_names())


def _index_columns(engine: sa.Engine) -> dict[str | None, list[str | None]]:
    return {index["name"]: index["column_names"] for index in sa.inspect(engine.connect()).get_indexes(TABLE)}


def _unique_columns(engine: sa.Engine) -> dict[str | None, list[str]]:
    inspector = sa.inspect(engine.connect())
    return {item["name"]: item["column_names"] for item in inspector.get_unique_constraints(TABLE)}


def _record(team_id: int, entry: str, reason: str, detail: str = "") -> AssistantUncoveredQuestion:
    return AssistantUncoveredQuestion(
        team_id=team_id, user_id=2, conversation_id=3, entry_public_id=entry, reason=reason, detail=detail
    )


def test_upgrade_from_190_creates_the_table_with_its_key_and_index_and_leaves_the_rest_alone() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    tables_before = _upgrade_from_190(engine)
    assert TABLE not in tables_before

    migration = _load(REVISION)
    assert (migration.revision, migration.down_revision) == (REVISION, "190_assistant_settings")
    _run(engine, REVISION, "upgrade")

    inspector = sa.inspect(engine.connect())
    assert set(inspector.get_table_names()) == tables_before | {TABLE}
    # Revision 191 creates the initial 8 columns; revision 193 adds tags_json and workflow columns.
    assert [column["name"] for column in inspector.get_columns(TABLE)] == [
        "id",
        "team_id",
        "user_id",
        "conversation_id",
        "entry_public_id",
        "reason",
        "detail",
        "created_time",
    ]
    assert not [column["name"] for column in inspector.get_columns(TABLE) if column["nullable"]]
    assert inspector.get_foreign_keys(TABLE) == []
    assert _index_columns(engine)[INDEX] == ["team_id", "created_time"]
    assert _unique_columns(engine)[UNIQUE] == ["team_id", "entry_public_id"]

    insert_sql = sa.text(
        "INSERT INTO crm_assistant_uncovered_questions "
        "(team_id, user_id, conversation_id, entry_public_id, reason, detail, created_time) "
        "VALUES (:team_id, 2, 3, :entry, :reason, :detail, '2026-12-16 10:00:00')"
    )
    with engine.begin() as conn:
        conn.execute(insert_sql, {"team_id": 1, "entry": "acm_reply_1", "reason": "not_in_crm", "detail": "缺回款记录"})
        conn.execute(
            insert_sql,
            {"team_id": 1, "entry": "acm_reply_2", "reason": "unsupported_combination", "detail": ""},
        )
        conn.execute(insert_sql, {"team_id": 9, "entry": "acm_reply_1", "reason": "not_in_crm", "detail": ""})
        rows = conn.execute(
            sa.text(
                "SELECT id, team_id, entry_public_id, reason, detail, created_time "
                "FROM crm_assistant_uncovered_questions ORDER BY id"
            )
        ).all()
        assert [row[0] for row in rows] == [1, 2, 3]
        assert [(row[1], row[2], row[3], row[4]) for row in rows] == [
            (1, "acm_reply_1", "not_in_crm", "缺回款记录"),
            (1, "acm_reply_2", "unsupported_combination", ""),
            (9, "acm_reply_1", "not_in_crm", ""),
        ]
        assert all(row[5] is not None for row in rows)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        # The same entry is one record per team: this team already has it.
        conn.execute(
            insert_sql,
            {"team_id": 1, "entry": "acm_reply_1", "reason": "unsupported_combination", "detail": ""},
        )
    engine.dispose()


def test_upgrade_run_twice_changes_nothing_and_recreates_only_what_is_missing() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _upgrade_from_190(engine)
    _run(engine, REVISION, "upgrade")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO crm_assistant_uncovered_questions "
            "(team_id, user_id, conversation_id, entry_public_id, reason, detail, created_time) "
            "VALUES (1, 2, 3, 'acm_reply_1', 'not_in_crm', '', '2026-12-16 10:00:00')"
        )
    shape = (_index_columns(engine), _unique_columns(engine))

    _run(engine, REVISION, "upgrade")

    assert (_index_columns(engine), _unique_columns(engine)) == shape
    assert list(_index_columns(engine)).count(INDEX) == 1

    # A run that resumes after a crash between the two steps finds the table and adds only the index.
    with engine.begin() as connection:
        connection.exec_driver_sql(f"DROP INDEX {INDEX}")
    assert INDEX not in _index_columns(engine)

    _run(engine, REVISION, "upgrade")

    assert (_index_columns(engine), _unique_columns(engine)) == shape
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM crm_assistant_uncovered_questions").scalar_one() == 1
    engine.dispose()


def test_downgrade_drops_the_table_and_a_later_upgrade_brings_it_back() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    tables_before = _upgrade_from_190(engine)
    _run(engine, REVISION, "upgrade")

    _run(engine, REVISION, "downgrade")

    assert _table_names(engine) == tables_before

    # What a redeploy does.
    _run(engine, REVISION, "upgrade")
    assert _table_names(engine) == tables_before | {TABLE}
    assert _index_columns(engine)[INDEX] == ["team_id", "created_time"]
    assert _unique_columns(engine)[UNIQUE] == ["team_id", "entry_public_id"]
    engine.dispose()
