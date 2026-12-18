"""Revision 190: assistant settings tables and the convention-management permission (CRM-294)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.assistant_settings import (
    AssistantEntryFeedback,
    AssistantSavedQuestion,
    AssistantTeamConvention,
    AssistantUserPreference,
)

if TYPE_CHECKING:
    from types import ModuleType

MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations/versions/190_assistant_settings.py"
CODE = "assistant:convention:manage:team"
SETTINGS_TABLES = {
    "crm_assistant_user_preferences",
    "crm_assistant_team_conventions",
    "crm_assistant_saved_questions",
    "crm_assistant_entry_feedback",
}
_PERMISSIONS_WITH_IS_ACTIVE = """CREATE TABLE permissions (
    id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL, code VARCHAR(100) NOT NULL,
    resource VARCHAR(50) NOT NULL, action VARCHAR(50) NOT NULL, scope VARCHAR(50), description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT 1
)"""
_PERMISSIONS_WITHOUT_IS_ACTIVE = """CREATE TABLE permissions (
    id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL, code VARCHAR(100) NOT NULL,
    resource VARCHAR(50) NOT NULL, action VARCHAR(50) NOT NULL, scope VARCHAR(50)
)"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("assistant_settings_190", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine: sa.Engine, operation: str) -> None:
    with engine.begin() as connection:
        module = _load()
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, operation)()


def _seed(engine: sa.Engine, permissions_ddl: str = _PERMISSIONS_WITH_IS_ACTIVE) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(permissions_ddl)
        connection.exec_driver_sql(
            "CREATE TABLE role_permissions (role_id INTEGER NOT NULL, permission_id INTEGER NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO permissions (id, name, code, resource, action, scope) "
            "VALUES (1, '管理角色', 'role:manage', 'role', 'manage', NULL)"
        )
        connection.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) VALUES (1, 1)")


def _permission_rows(connection: sa.Connection) -> list[tuple[object, ...]]:
    return (
        connection.exec_driver_sql(
            "SELECT name, resource, action, scope FROM permissions WHERE code = ?", (CODE,)
        ).fetchall()
    )


def _holders(connection: sa.Connection) -> set[int]:
    rows = connection.exec_driver_sql(
        "SELECT rp.role_id FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id WHERE p.code = ?",
        (CODE,),
    )
    return {row[0] for row in rows}


def test_upgrade_creates_the_settings_tables_and_the_permission_without_granting_it() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)

    _run(engine, "upgrade")

    with engine.connect() as connection:
        inspector = sa.inspect(connection)
        assert set(inspector.get_table_names()) == SETTINGS_TABLES | {"permissions", "role_permissions"}
        assert _permission_rows(connection) == [("维护团队约定", "assistant_convention", "manage", "team")]
        assert _holders(connection) == set()
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM permissions").scalar_one() == 2
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM role_permissions").scalar_one() == 1
        saved_question_indexes = inspector.get_indexes("crm_assistant_saved_questions")
        assert ("team_id", "user_id", "last_modified_time") in {
            tuple(index["column_names"] or ()) for index in saved_question_indexes
        }

    with Session(engine) as session:
        session.add_all([
            AssistantUserPreference(team_id=1, user_id=2, role_text="销售", feedback_sharing="never"),
            AssistantTeamConvention(team_id=1, kind="knowledge", title="报价流程", draft_body="先走审批", created_by=2),
            AssistantSavedQuestion(team_id=1, user_id=2, title="问法", content="本月回款多少"),
            AssistantEntryFeedback(team_id=1, user_id=2, entry_public_id="acm_reply", rating="useful"),
        ])
        session.commit()
        assert [row.public_id.startswith("atc_") for row in session.query(AssistantTeamConvention)] == [True]
        assert [row.public_id.startswith("asq_") for row in session.query(AssistantSavedQuestion)] == [True]
        assert [
            (row.role_text, row.feedback_sharing, row.default_meanings)
            for row in session.query(AssistantUserPreference)
        ] == [("销售", "never", [])]
        assert [(row.rating, row.shared) for row in session.query(AssistantEntryFeedback)] == [("useful", False)]

    with Session(engine) as session, pytest.raises(IntegrityError):
        session.add(AssistantUserPreference(team_id=1, user_id=2))
        session.commit()
    with Session(engine) as session, pytest.raises(IntegrityError):
        session.add(AssistantEntryFeedback(team_id=1, user_id=2, entry_public_id="acm_reply", rating="not_useful"))
        session.commit()


def test_upgrade_keeps_the_row_app_startup_may_already_have_inserted() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO permissions (name, code, resource, action, scope, is_active) VALUES (?, ?, ?, ?, ?, 1)",
            ("维护团队约定", CODE, "assistant_convention", "manage", "team"),
        )

    _run(engine, "upgrade")

    with engine.connect() as connection:
        assert len(_permission_rows(connection)) == 1
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM permissions").scalar_one() == 2


@pytest.mark.parametrize("permissions_ddl", [_PERMISSIONS_WITHOUT_IS_ACTIVE, _PERMISSIONS_WITH_IS_ACTIVE])
def test_upgrade_inserts_the_permission_whatever_columns_the_table_has(permissions_ddl: str) -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine, permissions_ddl)

    _run(engine, "upgrade")

    with engine.connect() as connection:
        assert _permission_rows(connection) == [("维护团队约定", "assistant_convention", "manage", "team")]


def test_upgrade_on_a_database_without_the_permission_tables_only_creates_the_tables() -> None:
    engine = sa.create_engine("sqlite:///:memory:")

    _run(engine, "upgrade")

    assert set(sa.inspect(engine.connect()).get_table_names()) == SETTINGS_TABLES


def test_downgrade_drops_the_tables_and_deletes_only_an_unreferenced_permission() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    _run(engine, "upgrade")

    _run(engine, "downgrade")

    with engine.connect() as connection:
        assert not SETTINGS_TABLES & set(sa.inspect(connection).get_table_names())
        assert _permission_rows(connection) == []
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM permissions").scalar_one() == 1
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM role_permissions").scalar_one() == 1

    # Re-granting after a downgrade is what a redeploy does; the row comes back exactly once.
    _run(engine, "upgrade")
    with engine.connect() as connection:
        assert len(_permission_rows(connection)) == 1


def test_downgrade_keeps_the_permission_while_a_role_still_holds_it() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    _run(engine, "upgrade")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT 7, id FROM permissions WHERE code = ?",
            (CODE,),
        )

    _run(engine, "downgrade")

    with engine.connect() as connection:
        assert not SETTINGS_TABLES & set(sa.inspect(connection).get_table_names())
        assert _permission_rows(connection) == [("维护团队约定", "assistant_convention", "manage", "team")]
        assert _holders(connection) == {7}
