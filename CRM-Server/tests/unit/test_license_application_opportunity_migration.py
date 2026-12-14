"""Verify the originating-opportunity backfill of License applications (CRM-282)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

if TYPE_CHECKING:
    from types import ModuleType


MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "185_license_application_opportunity.py"
)


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("license_application_opportunity_185", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prepare_schema(connection: sa.Connection) -> None:
    connection.execute(sa.text("""
        CREATE TABLE crm_opportunities (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            customer_id INTEGER NOT NULL,
            created_time DATETIME NOT NULL
        )
    """))
    connection.execute(sa.text("""
        CREATE TABLE crm_contracts (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            customer_id INTEGER NOT NULL,
            opportunity_id INTEGER,
            deleted_at DATETIME
        )
    """))
    connection.execute(sa.text("""
        CREATE TABLE crm_customer_deal_journeys (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            customer_id INTEGER NOT NULL,
            primary_opportunity_id INTEGER,
            status VARCHAR(20) NOT NULL,
            started_at DATETIME,
            created_time DATETIME NOT NULL
        )
    """))
    connection.execute(sa.text("""
        CREATE TABLE crm_license_applications (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            customer_id INTEGER NOT NULL,
            contract_id INTEGER,
            application_number VARCHAR(50) NOT NULL,
            created_time DATETIME NOT NULL
        )
    """))
    connection.commit()


def _seed_data(connection: sa.Connection) -> None:
    # customer 1 belongs to team 1, customer 2 to team 2
    connection.execute(sa.text("""
        INSERT INTO crm_opportunities (id, team_id, customer_id, created_time) VALUES
            (1, 1, 1, '2026-11-20 09:00:00'),
            (2, 1, 1, '2026-12-14 08:00:00'),
            (3, 2, 2, '2026-11-01 00:00:00'),
            (4, 1, 1, '2026-10-01 00:00:00'),
            (5, 1, 1, '2026-11-20 09:00:00'),
            (7, 1, 1, '2026-11-19 00:00:00')
    """))
    connection.execute(sa.text("""
        INSERT INTO crm_customer_deal_journeys
            (id, team_id, customer_id, primary_opportunity_id, status, started_at, created_time) VALUES
            (1, 1, 1, 1, 'ACTIVE', '2026-11-20 09:00:00', '2026-07-29 00:00:00'),
            (2, 1, 1, 2, 'ACTIVE', '2026-12-14 08:00:00', '2026-12-14 08:00:00'),
            (3, 2, 2, 3, 'ACTIVE', '2026-11-01 00:00:00', '2026-11-01 00:00:00'),
            (4, 1, 1, NULL, 'ACTIVE', '2026-11-25 00:00:00', '2026-11-25 00:00:00'),
            (6, 1, 1, 5, 'LOST', '2026-11-20 09:00:00', '2026-11-20 09:00:05'),
            (7, 1, 1, 7, 'ACTIVE', NULL, '2026-11-19 00:00:00')
    """))
    connection.execute(sa.text("""
        INSERT INTO crm_contracts (id, team_id, customer_id, opportunity_id, deleted_at) VALUES
            (1, 1, 1, 4, NULL),
            (2, 1, 1, NULL, NULL),
            (3, 1, 99, 4, NULL)
    """))
    connection.execute(sa.text("""
        INSERT INTO crm_license_applications
            (id, team_id, customer_id, contract_id, application_number, created_time) VALUES
            (1, 1, 1, NULL, 'LIC-1', '2026-11-27 15:00:00'),
            (2, 1, 1, NULL, 'LIC-2', '2026-10-15 00:00:00'),
            (3, 1, 1, 1, 'LIC-3', '2026-11-28 00:00:00'),
            (4, 1, 1, NULL, 'LIC-4', '2026-12-14 10:00:00'),
            (5, 2, 2, NULL, 'LIC-5', '2026-11-27 00:00:00'),
            (6, 1, 1, 2, 'LIC-6', '2026-11-27 15:00:00'),
            (7, 1, 1, NULL, 'LIC-7', '2026-11-19 12:00:00'),
            (8, 1, 1, 3, 'LIC-8', '2026-11-27 15:00:00')
    """))
    connection.commit()


def _column_names(connection: sa.Connection, table_name: str) -> set[str]:
    return {column[1] for column in connection.execute(sa.text(f"PRAGMA table_info('{table_name}')"))}


def _opportunity_by_application(connection: sa.Connection) -> dict[int, int | None]:
    rows = connection.execute(
        sa.text("SELECT id, opportunity_id FROM crm_license_applications ORDER BY id")
    ).all()
    return {int(row[0]): (int(row[1]) if row[1] is not None else None) for row in rows}


def test_migration_revision_follows_current_head() -> None:
    migration = _load_migration()

    assert migration.revision == "185_license_application_opportunity"
    assert migration.down_revision == "184_customer_activity_brief_summary"


def test_migration_backfills_originating_opportunity_and_downgrades_cleanly() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    migration = _load_migration()

    with engine.connect() as connection:
        _prepare_schema(connection)
        _seed_data(connection)
        assert "opportunity_id" not in _column_names(connection, "crm_license_applications")

        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.commit()

        inspector = sa.inspect(connection)
        assert "opportunity_id" in _column_names(connection, "crm_license_applications")
        assert _index_present(inspector)
        assert _foreign_key_present(inspector)
        assert _opportunity_by_application(connection) == {
            1: 5,    # latest journey already started at 11-27; same started_at → higher id wins
            2: None, # no journey had started yet at 10-15
            3: 4,    # contract-bound application follows the contract's opportunity
            4: 2,    # journey started earlier the same day
            5: 3,    # other team/customer stays isolated
            6: 5,    # contract without opportunity falls back to the journey rule
            7: 7,    # journey without started_at falls back to created_time
            8: 5,    # contract of another customer is ignored → journey rule
        }

        migration.upgrade()
        connection.commit()
        assert _opportunity_by_application(connection)[2] is None

        migration.downgrade()
        connection.commit()

        assert "opportunity_id" not in _column_names(connection, "crm_license_applications")
        assert connection.execute(sa.text("SELECT COUNT(*) FROM crm_license_applications")).scalar_one() == 8


def _index_present(inspector: sa.Inspector) -> bool:
    names = {index["name"] for index in inspector.get_indexes("crm_license_applications")}
    return "idx_license_opportunity_id" in names


def _foreign_key_present(inspector: sa.Inspector) -> bool:
    return any(
        fk.get("name") == "fk_crm_license_applications_opportunity_id"
        for fk in inspector.get_foreign_keys("crm_license_applications")
    )
