"""Repair drift in durable customer initial-enrichment state."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.crud.customer_enrichment_job import CustomerEnrichmentJobCRUD, customer_enrichment_job_crud
from app.models.customer import Customer
from app.services.customer_enrichment_contracts import CustomerEnrichmentPurpose
from app.services.customer_enrichment_plan import (
    ACTIVE_CUSTOMER_ENRICHMENT_PLAN,
    CustomerEnrichmentFieldRegistry,
    CustomerEnrichmentPlan,
)
from app.services.customer_enrichment_profile_coordinator import (
    CustomerEnrichmentProfileCoordinator,
    customer_enrichment_profile_coordinator,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class CustomerEnrichmentReconciliationResult:
    scanned: int
    jobs_created: int
    gates_released: int
    gates_cancelled: int
    refreshes_repaired: int
    errors: int
    next_customer_id: int | None
    next_orphan_job_id: int | None
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CustomerEnrichmentReconciliationService:
    def __init__(
        self,
        *,
        job_crud: CustomerEnrichmentJobCRUD | None = None,
        profile_coordinator: CustomerEnrichmentProfileCoordinator | None = None,
        max_attempts: int | None = None,
        plan: CustomerEnrichmentPlan | None = None,
        field_registry: CustomerEnrichmentFieldRegistry | None = None,
    ) -> None:
        self.job_crud = job_crud or customer_enrichment_job_crud
        self.profile_coordinator = profile_coordinator or customer_enrichment_profile_coordinator
        self.max_attempts = max_attempts
        self.plan = plan or ACTIVE_CUSTOMER_ENRICHMENT_PLAN
        self.field_registry = field_registry or CustomerEnrichmentFieldRegistry()

    def reconcile_once(
        self,
        db: Session,
        *,
        team_id: int | None = None,
        limit: int,
        after_customer_id: int | None = None,
        after_orphan_job_id: int | None = None,
        dry_run: bool = False,
    ) -> CustomerEnrichmentReconciliationResult:
        del after_orphan_job_id
        page_size = max(1, int(limit))
        query = db.query(Customer).order_by(Customer.id.asc())
        if team_id is not None:
            query = query.filter(Customer.team_id == team_id)
        if after_customer_id is not None:
            query = query.filter(Customer.id > after_customer_id)
        customers = query.limit(page_size).all()

        jobs_created = 0
        errors = 0
        now = business_now()
        max_attempts = self._resolved_max_attempts()

        for customer in customers:
            customer_jobs_created = 0
            try:
                with db.begin_nested():
                    job = self.job_crud.get_by_identity(
                        db,
                        team_id=int(customer.team_id),
                        customer_id=int(customer.id),
                        plan_version=self.plan.version,
                    )
                    if job is None and self.plan.backfill_enabled and self._fields_missing(customer):
                        customer_jobs_created = 1
                        if not dry_run:
                            job = self.job_crud.ensure(
                                db,
                                team_id=int(customer.team_id),
                                customer_id=int(customer.id),
                                purpose=CustomerEnrichmentPurpose.HISTORICAL_BACKFILL.value,
                                plan_version=self.plan.version,
                                requested_fields=list(self.plan.fields),
                                available_at=now,
                                profile_gate_deadline_at=None,
                                max_attempts=max_attempts,
                                commit=False,
                            )

                jobs_created += customer_jobs_created
            except Exception:
                errors += 1
                logger.exception(
                    "客户初始补全对账失败: team_id=%s customer_id=%s",
                    getattr(customer, "team_id", None),
                    getattr(customer, "id", None),
                )

        return CustomerEnrichmentReconciliationResult(
            scanned=len(customers),
            jobs_created=jobs_created,
            gates_released=0,
            refreshes_repaired=0,
            gates_cancelled=0,
            errors=errors,
            next_customer_id=int(customers[-1].id) if customers else None,
            next_orphan_job_id=None,
            dry_run=dry_run,
        )

    def _resolved_max_attempts(self) -> int:
        if self.max_attempts is not None:
            return max(1, int(self.max_attempts))
        return max(1, int(get_settings().CUSTOMER_INITIAL_ENRICHMENT_MAX_ATTEMPTS))

    def _fields_missing(self, customer: Customer) -> bool:
        return any(
            self.field_registry.is_missing(field, getattr(customer, field, None))
            for field in self.plan.fields
        )



customer_enrichment_reconciliation_service = CustomerEnrichmentReconciliationService()
