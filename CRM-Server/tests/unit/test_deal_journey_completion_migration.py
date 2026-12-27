"""Alembic 192 re-derives journey closure status by the shared contract scope (CRM-311)."""

from __future__ import annotations

import importlib.util
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.opportunity import Opportunity
from app.models.payment import (
    PaymentConfirmationStatus,
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)

if TYPE_CHECKING:
    from types import ModuleType

MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "192_deal_journey_completion_realign.py"
)

CONFIRMED_AT = datetime(2026, 11, 20, 15, 30)
LEGACY_CLOSED_AT = datetime(2026, 7, 8, 18, 23)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):  # noqa: ARG001
    return "INTEGER"


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deal_journey_completion_realign_192", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create_tables(engine: sa.Engine, tables: list[sa.Table]) -> None:
    # Several models declare idx_team_id; SQLite index names are database-wide,
    # so keep the first declaration while building the test schema.
    seen: set[str] = set()
    removed: list[tuple[sa.Table, sa.Index]] = []
    for table in tables:
        for index in list(table.indexes):
            if index.name in seen:
                table.indexes.discard(index)
                removed.append((table, index))
            else:
                seen.add(index.name)
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table, index in removed:
            table.indexes.add(index)


def _journey(db, journey_id: int, *, status: str, closed_at: datetime | None, team_id: int = 1) -> None:
    db.add(CustomerDealJourney(
        id=journey_id, team_id=team_id, customer_id=team_id, primary_opportunity_id=journey_id * 10,
        name=f"旅程{journey_id}", status=status, closed_at=closed_at, started_at=datetime(2026, 7, 1),
        created_time=datetime(2026, 7, 1), updated_time=datetime(2026, 7, 1),
    ))
    db.flush()


def _opportunity(db, journey_id: int, *, team_id: int = 1) -> None:
    db.add(Opportunity(
        id=journey_id * 10, team_id=team_id, customer_id=team_id, opportunity_number=f"OPP-{journey_id}",
        opportunity_name=f"商机{journey_id}", deal_journey_id=journey_id, total_amount=Decimal("1000"),
        user_count=1, unit_price=Decimal("1000"), license_type="PERPETUAL", purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31), win_probability=100, status=1, owner_id="1", creator_id="1",
        created_time=datetime(2026, 7, 1),
    ))
    db.flush()


def _contract(
    db, contract_id: int, *, journey_id: int, status: str, payment_status: str, team_id: int = 1,
    paid_at: datetime | None = None,
) -> None:
    db.add(Contract(
        id=contract_id, team_id=team_id, customer_id=team_id,
        contract_number=f"CT-{contract_id}", contract_name=f"合同{contract_id}",
        opportunity_id=journey_id * 10, deal_journey_id=journey_id, user_count=1, total_amount=Decimal("1000"),
        license_type="PERPETUAL", standard_unit_price=Decimal("1000"), status=status, payment_status=payment_status,
        owner_id="1", creator_id="1", created_time=datetime(2026, 7, 1), last_modified_time=datetime(2026, 7, 1),
    ))
    db.flush()
    if paid_at is not None:
        db.add(PaymentPlan(
            id=contract_id * 10, team_id=team_id, contract_id=contract_id, deal_journey_id=journey_id,
            plan_number=f"PP-{contract_id}", stage_name="全款", planned_amount=Decimal("1000"),
            due_date=date(2026, 8, 1), status=PaymentPlanStatus.COMPLETED, created_time=datetime(2026, 7, 1),
        ))
        db.flush()
        db.add(PaymentRecord(
            id=contract_id * 10 + 1, team_id=team_id, record_number=f"PAY-{contract_id}",
            payment_plan_id=contract_id * 10, deal_journey_id=journey_id, actual_amount=Decimal("1000"),
            payment_date=paid_at.date(), creator_id="1", confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            approval_phase="approved", confirmed_time=paid_at, created_time=datetime(2026, 7, 1),
        ))
        db.flush()



def _paid(db, contract_id: int, *, journey_id: int, team_id: int = 1) -> None:
    _contract(
        db, contract_id, journey_id=journey_id, status=ContractStatus.SIGNED,
        payment_status=PaymentStatus.COMPLETED, team_id=team_id, paid_at=CONFIRMED_AT,
    )

def _seed(db) -> None:
    db.add(Customer(id=1, team_id=1, account_name="团队一客户", city="上海", creator_id="1"))
    db.add(Customer(id=2, team_id=2, account_name="团队二客户", city="北京", creator_id="2"))

    # 1: the reported shape — a revoked sibling blocks a fully paid contract.
    _journey(db, 1, status=DealJourneyStatus.WON, closed_at=None)
    _opportunity(db, 1)
    _contract(db, 101, journey_id=1, status=ContractStatus.REVOKED, payment_status=PaymentStatus.UNPAID)
    _paid(db, 102, journey_id=1)
    # 2: still unpaid, but carries a stale completion time.
    _journey(db, 2, status=DealJourneyStatus.WON, closed_at=LEGACY_CLOSED_AT)
    _opportunity(db, 2)
    _contract(db, 201, journey_id=2, status=ContractStatus.SIGNED, payment_status=PaymentStatus.PARTIAL)
    # 3: already completed with a historical completion time — must stay as is.
    _journey(db, 3, status=DealJourneyStatus.COMPLETED, closed_at=LEGACY_CLOSED_AT)
    _opportunity(db, 3)
    _paid(db, 301, journey_id=3)
    # 4 / 5: lost and archived journeys are out of scope.
    _journey(db, 4, status=DealJourneyStatus.LOST, closed_at=LEGACY_CLOSED_AT)
    _opportunity(db, 4)
    _paid(db, 401, journey_id=4)
    _journey(db, 5, status=DealJourneyStatus.ARCHIVED, closed_at=None)
    # 6: completed but never got a completion time.
    _journey(db, 6, status=DealJourneyStatus.COMPLETED, closed_at=None)
    _opportunity(db, 6)
    _paid(db, 601, journey_id=6)
    # 7 / 8 (team 2): a paid contract of another team on the journey must not close it.
    _journey(db, 7, status=DealJourneyStatus.WON, closed_at=None, team_id=2)
    _opportunity(db, 7, team_id=2)
    _paid(db, 701, journey_id=7, team_id=2)
    _journey(db, 8, status=DealJourneyStatus.ACTIVE, closed_at=None, team_id=2)
    _opportunity(db, 8, team_id=2)
    _paid(db, 801, journey_id=8, team_id=1)
    db.commit()


def _journey_rows(db) -> dict[int, tuple[str, datetime | None]]:
    return {
        int(row.id): (row.status, row.closed_at)
        for row in db.query(CustomerDealJourney).order_by(CustomerDealJourney.id).all()
    }


def _business_rows(connection: sa.Connection) -> list[tuple]:
    rows: list[tuple] = []
    for table in ("crm_contracts", "crm_contract_payment_plans", "crm_payment_records", "crm_opportunities"):
        rows.extend(connection.execute(sa.text(f"SELECT * FROM {table} ORDER BY id")).all())
    return rows


def test_migration_revision_follows_current_head() -> None:
    migration = _load_migration()

    assert migration.revision == "192_deal_journey_completion_realign"
    assert migration.down_revision == "191_assistant_uncovered_questions"


def test_upgrade_corrects_misaligned_journeys_only_and_is_idempotent() -> None:
    engine = create_engine("sqlite:///:memory:")
    _create_tables(engine, [
        Customer.__table__, Opportunity.__table__, Contract.__table__, PaymentPlan.__table__,
        PaymentRecord.__table__, CustomerDealJourney.__table__,
    ])
    migration = _load_migration()
    session_factory = sessionmaker(bind=engine)

    with engine.connect() as connection:
        db = session_factory(bind=connection)
        _seed(db)
        before_business = _business_rows(connection)

        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.commit()
        after = _journey_rows(db)
        db.commit()
        # 1 is the task's reported journey: completed at the last confirmation.
        assert after[1] == (DealJourneyStatus.COMPLETED, CONFIRMED_AT)
        # 2 stays open and loses its stale completion time.
        assert after[2] == (DealJourneyStatus.WON, None)
        # 3 keeps its historical completion time (Q2=A: only misaligned rows change).
        assert after[3] == (DealJourneyStatus.COMPLETED, LEGACY_CLOSED_AT)
        assert after[4] == (DealJourneyStatus.LOST, LEGACY_CLOSED_AT)
        assert after[5] == (DealJourneyStatus.ARCHIVED, None)
        # 6 gets the completion time it was missing.
        assert after[6] == (DealJourneyStatus.COMPLETED, CONFIRMED_AT)
        # Team 2: its own paid contract completes 7; the team-1 contract on 8 never
        # completes it (the won opportunity keeps it at WON).
        assert after[7] == (DealJourneyStatus.COMPLETED, CONFIRMED_AT)
        assert after[8] == (DealJourneyStatus.WON, None)

        # Payment records, plans, contracts and opportunities are read, never written.
        assert _business_rows(connection) == before_business

        migration.upgrade()
        connection.commit()
        assert _journey_rows(db) == after
        db.close()

    migration.downgrade()  # documented no-op: the corrected statuses are the point
    engine.dispose()
