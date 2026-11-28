"""Transactional lifecycle for follow-up confirmation Cases."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.crud.sales_commitment import follow_up_task_confirmation_case_crud
from app.models.sales_commitment import FollowUpTaskConfirmationStatus
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.models.sales_commitment import FollowUpTaskConfirmationCase


class FollowUpConfirmationCaseLifecycleService:
    """Manage transactional lifecycle transitions for follow-up confirmation Cases."""

    def __init__(
        self,
        *,
        case_crud: object = follow_up_task_confirmation_case_crud,
    ) -> None:
        self.case_crud = case_crud

    def expire_locked_case(
        self,
        db: Session,
        *,
        team_id: int,
        case: FollowUpTaskConfirmationCase,
        reason: str = "CASE_EXPIRED",
        expired_at: datetime | None = None,
        commit: bool = False,
    ) -> FollowUpTaskConfirmationCase:
        """Expire a caller-locked Case."""

        if case.status != FollowUpTaskConfirmationStatus.PENDING:
            return case

        effective_time = expired_at or business_now()
        updated = self.case_crud.mark_expired(
            db,
            case,
            expired_at=effective_time,
            commit=False,
        )
        del team_id
        if commit:
            db.commit()
        return updated

    def cancel_locked_case(
        self,
        db: Session,
        *,
        team_id: int,
        case: FollowUpTaskConfirmationCase,
        reason: str,
        cancelled_at: datetime | None = None,
        cancelled_by_id: str | None = None,
        commit: bool = False,
    ) -> FollowUpTaskConfirmationCase:
        """Cancel a caller-locked Case.

        Callers that select Cases with ``FOR UPDATE`` should use this method so
        the business transition runs in one transaction. Terminal Cases are
        idempotent and are never rewritten.
        """

        if case.status != FollowUpTaskConfirmationStatus.PENDING:
            return case

        effective_time = cancelled_at or business_now()
        updated = self.case_crud.mark_cancelled(
            db,
            case,
            cancelled_at=effective_time,
            cancelled_by_id=cancelled_by_id,
            cancelled_reason=reason,
            commit=False,
        )
        del team_id
        if commit:
            db.commit()
        return updated


follow_up_confirmation_case_lifecycle_service = FollowUpConfirmationCaseLifecycleService()
