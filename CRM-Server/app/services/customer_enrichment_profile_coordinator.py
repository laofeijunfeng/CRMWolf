"""Coordinate initial enrichment completion hooks."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.models.customer_enrichment_job import CustomerEnrichmentJob
    from app.services.customer_enrichment_contracts import CustomerEnrichmentRunResult


class CustomerEnrichmentProfileCoordinator:
    """No-op completion coordinator after legacy customer intelligence removal."""

    def on_first_attempt_finished(self, job: CustomerEnrichmentJob) -> None:
        del job

    def on_terminal_success(
        self,
        job: CustomerEnrichmentJob,
        result: CustomerEnrichmentRunResult,
    ) -> None:
        del job, result

    def repair_missing_profile_receipt(
        self,
        db: Session,
        *,
        job: CustomerEnrichmentJob,
        now: datetime | None = None,
    ) -> bool:
        del db, job, now
        return False


customer_enrichment_profile_coordinator = CustomerEnrichmentProfileCoordinator()
