"""Re-derive deal-journey closure status by the shared contract scope (CRM-311).

Journey status is a derived value. Before this revision the derivation counted
revoked contracts as "must be paid" and only ran on payment writes, so a journey
whose remaining contracts were fully paid stayed WON (board stage 回款中) while
the progress bar already read 100%.

Upgrade re-evaluates every ACTIVE / WON journey (plus COMPLETED journeys that
have no completion time) through the runtime rule —
``DealJourneyService.refresh_closure_status`` — so the migration and the product
share one definition. Journeys the rule still sees as unfinished lose a stale
``closed_at``; LOST journeys (the loss flow is unchanged) and ARCHIVED journeys
are not selected. Only ``status`` / ``closed_at`` / ``updated_time`` on
``crm_customer_deal_journeys`` can change; payment records, contracts, invoices
and approvals are read, never written. A rerun selects the same rows and finds
nothing left to change.

Downgrade keeps the corrected values: the previous ones were the misaligned
statuses this migration fixes (same policy as revision 043).

Revision ID: 192_deal_journey_completion_realign
Revises: 191_assistant_uncovered_questions
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "192_deal_journey_completion_realign"
down_revision: str | None = "191_assistant_uncovered_questions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BATCH_SIZE = 200

logger = logging.getLogger("alembic.runtime.migration")


def _selected_journeys() -> sa.Select:
    from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus

    return (
        sa.select(CustomerDealJourney.id, CustomerDealJourney.status, CustomerDealJourney.closed_at)
        .where(
            sa.or_(
                CustomerDealJourney.status.in_(
                    [DealJourneyStatus.ACTIVE, DealJourneyStatus.WON]
                ),
                sa.and_(
                    CustomerDealJourney.status == DealJourneyStatus.COMPLETED,
                    CustomerDealJourney.closed_at.is_(None),
                ),
            )
        )
        .order_by(CustomerDealJourney.id)
    )


def upgrade() -> None:
    from sqlalchemy.orm import Session

    from app.services.deal_journey_service import deal_journey_service

    session = Session(bind=op.get_bind())
    try:
        rows = session.execute(_selected_journeys()).all()
        selected = {int(row[0]) for row in rows}
        before = {int(row[0]): (row[1], row[2]) for row in rows}
        journey_ids = sorted(selected)
        for start in range(0, len(journey_ids), _BATCH_SIZE):
            for journey_id in journey_ids[start:start + _BATCH_SIZE]:
                deal_journey_service.refresh_closure_status(session, journey_id)
            session.flush()
        after_rows = session.execute(_selected_journeys()).all() if selected else []
        still_selected = {int(row[0]) for row in after_rows}
        # A journey that left the selection changed by definition; one that stayed
        # is compared field by field below.
        changed = {journey_id for journey_id in selected if journey_id not in still_selected}
        for row in after_rows:
            journey_id = int(row[0])
            if journey_id in before and before[journey_id] != (row[1], row[2]):
                changed.add(journey_id)
        session.commit()
        logger.info(
            "CRM-311 journey closure realignment: %d journey(s) selected, %d corrected",
            len(selected),
            len(changed),
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def downgrade() -> None:
    # The corrected statuses are the whole point of this revision; restoring the
    # misaligned values would re-break the board. Nothing to do.
    pass
