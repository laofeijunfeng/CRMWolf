from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceRedOffset,
    InvoiceReissueApplication,
    InvoiceReissueApplicationStatus,
)
from app.models.opportunity import Opportunity, OpportunityStatus
from app.services.deal_journey_stage import current_opportunity_win_probability
from app.services.journey_metric_rules import journey_contract_conditions

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sqlalchemy.orm import Session

    from app.models.deal_journey import CustomerDealJourney


_DEAL_PERCENT = 50
_DEAL_PERCENT_BEFORE_WIN_CAP = 49
_SIGNED_PERCENT = 20
_INVOICED_PERCENT = 10
_PAID_PERCENT = 20
_ACTIVE_REISSUE_STATUSES = frozenset(
    {
        InvoiceReissueApplicationStatus.DRAFT,
        InvoiceReissueApplicationStatus.PENDING_REVIEW,
        InvoiceReissueApplicationStatus.APPROVED,
    }
)


def invoice_application_is_currently_valid(
    application: InvoiceApplication,
    reissues: Sequence[InvoiceReissueApplication],
    red_offsets: Sequence[InvoiceRedOffset],
) -> bool:
    """Return whether one invoice application currently represents a valid invoice."""
    if any(reissue.status in _ACTIVE_REISSUE_STATUSES for reissue in reissues):
        return False
    if any(
        reissue.status == InvoiceReissueApplicationStatus.COMPLETED
        and bool(reissue.new_invoice_file_path)
        for reissue in reissues
    ):
        return True
    if red_offsets:
        return False
    return application.status == InvoiceApplicationStatus.ISSUED


def _deal_progress_percent(opportunity: Opportunity | None) -> int:
    """Deal half: win-rate weighted before the win, fixed once won."""
    if opportunity is None:
        return 0
    if (
        opportunity.status == OpportunityStatus.LOST.value
        or opportunity.approval_phase == ApprovalPhase.REJECTED.value
    ):
        return 0
    if opportunity.status == OpportunityStatus.WON.value:
        return _DEAL_PERCENT
    win_probability = current_opportunity_win_probability(opportunity) or 0
    return min(_DEAL_PERCENT * win_probability // 100, _DEAL_PERCENT_BEFORE_WIN_CAP)


def calculate_cumulative_progress_percent(
    *,
    primary_opportunity: Opportunity | None,
    contracts: Sequence[Contract],
    invoice_applications: Sequence[InvoiceApplication],
    invoice_validity: Sequence[bool] | None = None,
) -> int:
    """Sum of the four milestones (deal 50, signed 20, invoiced 10, paid 20).

    The status column never feeds this number: a journey that is already
    ``COMPLETED`` but has no invoice yet reads 90, exactly as the milestone
    rule says (CRM-311).
    """
    signed = bool(contracts) and all(
        contract.status in {ContractStatus.SIGNED, ContractStatus.EFFECTIVE}
        for contract in contracts
    )
    paid = bool(contracts) and all(
        contract.payment_status == PaymentStatus.COMPLETED
        for contract in contracts
    )
    if invoice_validity is None:
        invoices_valid = bool(invoice_applications) and all(
            application.status == InvoiceApplicationStatus.ISSUED
            for application in invoice_applications
        )
    else:
        invoices_valid = (
            bool(invoice_applications)
            and len(invoice_validity) == len(invoice_applications)
            and all(invoice_validity)
        )
    return (
        _deal_progress_percent(primary_opportunity)
        + (_SIGNED_PERCENT if signed else 0)
        + (_INVOICED_PERCENT if invoices_valid else 0)
        + (_PAID_PERCENT if paid else 0)
    )


def load_cumulative_progress_percentages(
    db: Session,
    team_id: int,
    journeys: Sequence[CustomerDealJourney],
    *,
    primary_opportunity_by_journey: Mapping[int, Opportunity | None],
) -> dict[int, int]:
    """Batch-load current facts and calculate cumulative progress per journey.

    ``primary_opportunity_by_journey`` is supplied by callers that already
    selected the team-scoped primary opportunity.  The journey model does not
    expose a reliable ``primary_opportunity`` relationship, so progress must
    not lazy-load one.
    """
    if not journeys:
        return {}

    journey_ids = [int(journey.id) for journey in journeys]
    contracts_by_journey: dict[int, list[Contract]] = defaultdict(list)
    for contract in (
        db.query(Contract)
        .filter(*journey_contract_conditions(team_id=team_id, journey_ids=journey_ids))
        .all()
    ):
        if contract.deal_journey_id is not None:
            contracts_by_journey[int(contract.deal_journey_id)].append(contract)

    applications_by_journey: dict[int, list[InvoiceApplication]] = defaultdict(list)
    applications = (
        db.query(InvoiceApplication)
        .filter(
            InvoiceApplication.team_id == team_id,
            InvoiceApplication.deal_journey_id.in_(journey_ids),
        )
        .all()
    )
    application_ids = [int(application.id) for application in applications]
    for application in applications:
        if application.deal_journey_id is not None:
            applications_by_journey[int(application.deal_journey_id)].append(application)

    reissues_by_application: dict[int, list[InvoiceReissueApplication]] = defaultdict(list)
    red_offsets_by_application: dict[int, list[InvoiceRedOffset]] = defaultdict(list)
    if application_ids:
        for reissue in (
            db.query(InvoiceReissueApplication)
            .filter(
                InvoiceReissueApplication.team_id == team_id,
                InvoiceReissueApplication.original_invoice_application_id.in_(application_ids),
            )
            .all()
        ):
            reissues_by_application[int(reissue.original_invoice_application_id)].append(reissue)
    if application_ids:
        for red_offset in (
            db.query(InvoiceRedOffset)
            .filter(
                InvoiceRedOffset.team_id == team_id,
                InvoiceRedOffset.invoice_application_id.in_(application_ids),
            )
            .all()
        ):
            red_offsets_by_application[int(red_offset.invoice_application_id)].append(red_offset)

    progress: dict[int, int] = {}
    for journey in journeys:
        journey_id = int(journey.id)
        applications_for_journey = applications_by_journey.get(journey_id, [])
        invoice_validity = [
            invoice_application_is_currently_valid(
                application,
                reissues_by_application.get(int(application.id), []),
                red_offsets_by_application.get(int(application.id), []),
            )
            for application in applications_for_journey
        ]
        progress[journey_id] = calculate_cumulative_progress_percent(
            primary_opportunity=primary_opportunity_by_journey.get(journey_id),
            contracts=contracts_by_journey.get(journey_id, []),
            invoice_applications=applications_for_journey,
            invoice_validity=invoice_validity,
        )
    return progress


__all__ = [
    "calculate_cumulative_progress_percent",
    "invoice_application_is_currently_valid",
    "load_cumulative_progress_percentages",
]
