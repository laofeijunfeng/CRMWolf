from __future__ import annotations


import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.crud.customer_enrichment_job import CustomerEnrichmentJobCRUD
from app.models.customer import Customer
from app.models.customer_enrichment_job import CustomerEnrichmentJob
from app.services.customer_enrichment_contracts import CustomerEnrichmentPurpose
from app.services.customer_enrichment_plan import ACTIVE_CUSTOMER_ENRICHMENT_PLAN, CustomerEnrichmentPlan
from app.services.customer_enrichment_reconciliation_service import (
    CustomerEnrichmentReconciliationService,
)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            Customer.__table__,
            CustomerEnrichmentJob.__table__,
        ],
    )
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()
    engine.dispose()


def _customer(db, *, team_id: int = 2, industry: str | None = None) -> Customer:
    customer = Customer(
        team_id=team_id,
        account_name=f"customer-{team_id}-{db.query(Customer).count()}",
        city="Shanghai",
        industry=industry,
        creator_id="9",
    )
    db.add(customer)
    db.flush()
    return customer


def _service(*, job_crud=None, plan=None):
    return CustomerEnrichmentReconciliationService(
        job_crud=job_crud,
        plan=plan,
        max_attempts=3,
    )


def test_reconciliation_creates_missing_job_as_historical_and_is_idempotent(db_session):
    customer = _customer(db_session)
    service = _service()

    first = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)
    second = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)

    assert first.jobs_created == 1
    assert second.jobs_created == 0
    job = db_session.query(CustomerEnrichmentJob).one()
    assert job.customer_id == customer.id
    assert job.purpose == CustomerEnrichmentPurpose.HISTORICAL_BACKFILL.value
    assert job.plan_version == ACTIVE_CUSTOMER_ENRICHMENT_PLAN.version



def test_reconciliation_creates_one_job_for_blank_industry_and_skips_filled(db_session):
    blank = _customer(db_session, industry="  \t")
    _customer(db_session, industry="software")
    service = _service()

    first = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)
    second = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)

    assert first.jobs_created == 1
    assert second.jobs_created == 0
    assert db_session.query(CustomerEnrichmentJob).one().customer_id == blank.id


@pytest.mark.parametrize("dry_run", [False, True])
def test_reconciliation_disabled_backfill_plan_does_not_create_historical_jobs(
    db_session,
    dry_run,
):
    _customer(db_session)
    plan = CustomerEnrichmentPlan(
        version="customer-initial-disabled",
        fields=("industry",),
        backfill_enabled=False,
    )
    service = _service(plan=plan)

    result = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=dry_run)

    assert result.jobs_created == 0
    assert db_session.query(CustomerEnrichmentJob).count() == 0


def test_reconciliation_dry_run_does_not_mutate_and_returns_stable_cursor(db_session):
    first = _customer(db_session)
    second = _customer(db_session)
    service = _service()

    result = service.reconcile_once(db_session, team_id=None, limit=1, dry_run=True)

    assert result.scanned == 1
    assert result.jobs_created == 1
    assert result.next_customer_id == first.id
    assert result.dry_run is True
    assert db_session.query(CustomerEnrichmentJob).count() == 0

    next_page = service.reconcile_once(
        db_session,
        team_id=None,
        limit=1,
        after_customer_id=result.next_customer_id,
        dry_run=True,
    )
    assert next_page.next_customer_id == second.id





def test_reconciliation_does_not_count_rolled_back_customer_work(db_session):
    _customer(db_session)

    class FailingCRUD:
        def get_by_identity(self, db, **kwargs):
            del db, kwargs
            return None

        def ensure(self, db, **kwargs):
            del db, kwargs
            raise RuntimeError("ensure failed")

    service = CustomerEnrichmentReconciliationService(
        job_crud=FailingCRUD(),
        max_attempts=3,
    )

    result = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)

    assert result.scanned == 1
    assert result.errors == 1
    assert result.jobs_created == 0
    assert db_session.query(CustomerEnrichmentJob).count() == 0

def test_reconciliation_isolates_customer_errors_in_savepoints(db_session):
    failing = _customer(db_session)
    healthy = _customer(db_session)

    class FailingForCustomerCRUD(CustomerEnrichmentJobCRUD):
        def ensure(self, db, **kwargs):
            if int(kwargs["customer_id"]) == int(failing.id):
                raise RuntimeError("ensure failed")
            return super().ensure(db, **kwargs)

    service = _service(job_crud=FailingForCustomerCRUD())

    result = service.reconcile_once(db_session, team_id=2, limit=50, dry_run=False)

    assert result.scanned == 2
    assert result.errors == 1
    assert result.jobs_created == 1
    assert (
        db_session.query(CustomerEnrichmentJob)
        .filter(CustomerEnrichmentJob.customer_id == failing.id)
        .count()
        == 0
    )
    assert (
        db_session.query(CustomerEnrichmentJob)
        .filter(CustomerEnrichmentJob.customer_id == healthy.id)
        .one()
        .purpose
        == CustomerEnrichmentPurpose.HISTORICAL_BACKFILL.value
    )
