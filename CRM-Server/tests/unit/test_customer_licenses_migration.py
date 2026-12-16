"""Verify the per-product License backfill of CRM-298 (most urgent License represents the customer)."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

if TYPE_CHECKING:
    from types import ModuleType


MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "187_customer_licenses.py"


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("customer_licenses_187", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prepare_schema(connection: sa.Connection) -> None:
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            connection.execute(sa.text(statement))


_SCHEMA = """
        CREATE TABLE crm_products (id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL);
        CREATE TABLE crm_deployment_infos (id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL);
        CREATE TABLE crm_customers (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            account_name VARCHAR(255) NOT NULL,
            license_type VARCHAR(20),
            license_expiry_date DATE,
            license_is_permanent BOOLEAN NOT NULL DEFAULT 0,
            license_authorized_users INTEGER
        );
        CREATE TABLE crm_license_applications (
            id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            customer_id INTEGER NOT NULL,
            product_id INTEGER,
            license_type VARCHAR(20) NOT NULL,
            is_permanent BOOLEAN NOT NULL DEFAULT 0,
            expiry_date DATE,
            authorized_users INTEGER NOT NULL,
            status VARCHAR(20) NOT NULL,
            deployment_info_id INTEGER,
            approved_time DATETIME,
            last_modified_time DATETIME
        );
"""


def _seed(connection: sa.Connection) -> None:
    customers = [
        # id, team, type, expiry, permanent, users
        (1, 1, "OFFICIAL", None, True, 50),  # old "best" snapshot: permanent product 10
        (2, 1, "TRIAL", "2027-03-01", False, 5),  # hand-typed only, no applications
        (3, 1, "OFFICIAL", "2026-02-02", False, 8),  # edited by hand after the issue
        (4, 1, None, None, False, None),  # nothing at all
        (5, 1, None, None, False, 9),  # users without a License pair
        (6, 2, "TRIAL", "2026-12-30", False, 3),  # another team
        (7, 1, "TRIAL", "2026-12-31", False, 77),  # issued License whose user count was edited by hand,
    ]
    for row in customers:
        connection.execute(
            sa.text(
                "INSERT INTO crm_customers (id, team_id, account_name, license_type, license_expiry_date, "
                "license_is_permanent, license_authorized_users) "
                "VALUES (:id, :team, 'c', :type, :expiry, :perm, :users)"
            ),
            {
                "id": row[0],
                "team": row[1],
                "type": row[2],
                "expiry": row[3],
                "perm": row[4],
                "users": row[5],
            },
        )
    applications = [
        # id, team, customer, product, type, permanent, expiry, users, status, deployment, approved, modified
        (1, 1, 1, 10, "OFFICIAL", True, None, 50, "ISSUED", None, datetime(2026, 1, 1), datetime(2026, 1, 1)),
        (2, 1, 1, 20, "TRIAL", False, "2027-06-30", 10, "ISSUED", None, datetime(2026, 6, 1), datetime(2026, 6, 1)),
        (
            3,
            1,
            1,
            20,
            "TRIAL",
            False,
            "2026-12-28",
            10,
            "ISSUED",
            7,
            datetime(2026, 12, 1),
            datetime(2026, 12, 1),
        ),
        (4, 1, 1, 30, "TRIAL", False, "2026-12-20", 2, "DRAFT", None, None, datetime(2026, 12, 2)),
        (5, 1, 3, 10, "OFFICIAL", False, "2028-01-01", 8, "ISSUED", None, datetime(2026, 5, 1), datetime(2026, 5, 1)),
        (
            6,
            2,
            6,
            10,
            "TRIAL",
            False,
            "2026-12-30",
            3,
            "ISSUED",
            None,
            datetime(2026, 12, 3),
            datetime(2026, 12, 3),
        ),
        (7, 1, 7, 40, "TRIAL", False, "2026-12-31", 5, "ISSUED", None, datetime(2026, 12, 10), datetime(2026, 12, 10)),
    ]
    for row in applications:
        connection.execute(
            sa.text(
                "INSERT INTO crm_license_applications (id, team_id, customer_id, product_id, license_type, "
                "is_permanent, "
                "expiry_date, authorized_users, status, deployment_info_id, approved_time, last_modified_time) "
                "VALUES (:id, :team, :customer, :product, :type, :perm, :expiry, :users, :status, :deployment, "
                ":approved, :modified)"
            ),
            {
                "id": row[0],
                "team": row[1],
                "customer": row[2],
                "product": row[3],
                "type": row[4],
                "perm": row[5],
                "expiry": row[6],
                "users": row[7],
                "status": row[8],
                "deployment": row[9],
                "approved": row[10],
                "modified": row[11],
            },
        )
    connection.commit()


def _plain(value: object) -> object:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _licenses(connection: sa.Connection) -> list[tuple[int, int | None, str, str, str | None, int | None, str | None]]:
    rows = connection.execute(
        sa.text(
            "SELECT customer_id, product_id, license_type, source, expiry_date, authorized_users, "
            "CAST(source_application_id AS TEXT) FROM crm_customer_licenses ORDER BY customer_id, id"
        )
    ).all()
    return [tuple(_plain(value) for value in row) for row in rows]  # type: ignore[misc]


def _summaries(connection: sa.Connection) -> dict[int, tuple[object, object, object, object]]:
    rows = connection.execute(
        sa.text(
            "SELECT id, license_type, license_expiry_date, license_is_permanent, license_authorized_users "
            "FROM crm_customers ORDER BY id"
        )
    ).all()
    return {int(row[0]): (_plain(row[1]), _plain(row[2]), bool(row[3]), row[4]) for row in rows}


def test_migration_revision_follows_current_head() -> None:
    migration = _load_migration()
    assert migration.revision == "187_customer_licenses"
    assert migration.down_revision == "186_trade_party"


def test_backfill_keeps_one_license_per_product_and_projects_the_most_urgent() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    migration = _load_migration()
    with engine.connect() as connection:
        _prepare_schema(connection)
        _seed(connection)

        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.commit()

        assert _licenses(connection) == [
            # the sooner trial License on product 20 is the current one, not the older one
            (1, 10, "OFFICIAL", "APPLICATION", None, 50, "1"),
            (1, 20, "TRIAL", "APPLICATION", "2026-12-28", 10, "3"),
            (2, None, "TRIAL", "MANUAL", "2027-03-01", 5, None),
            (3, 10, "OFFICIAL", "APPLICATION", "2028-01-01", 8, "5"),
            # a hand-edited summary that matches no issued application is kept as "未指定产品"
            (3, None, "OFFICIAL", "MANUAL", "2026-02-02", 8, None),
            (6, 10, "TRIAL", "APPLICATION", "2026-12-30", 3, "6"),
            # the hand-edited user count stays on the License; no duplicate manual row
            (7, 40, "TRIAL", "APPLICATION", "2026-12-31", 77, "7"),
        ]
        assert _summaries(connection) == {
            1: ("TRIAL", "2026-12-28", False, 10),  # was the permanent product
            2: ("TRIAL", "2027-03-01", False, 5),
            3: ("OFFICIAL", "2026-02-02", False, 8),
            4: (None, None, False, None),
            5: (None, None, False, None),  # users without a License pair are not migrated
            6: ("TRIAL", "2026-12-30", False, 3),
            7: ("TRIAL", "2026-12-31", False, 77),
        }

        migration.downgrade()
        connection.commit()
        assert "crm_customer_licenses" not in sa.inspect(connection).get_table_names()
    engine.dispose()
