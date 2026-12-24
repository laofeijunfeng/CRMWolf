from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Literal, cast

from pydantic import BaseModel
from sqlalchemy import case, func

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import SupportsFloat

    from sqlalchemy.orm import Session
    from sqlalchemy.sql import ColumnElement

    from app.models.opportunity import Opportunity

BoardStageKey = Literal[
    "early_communication",
    "active_progress",
    "closing_soon",
    "contract_processing",
    "payment_processing",
    "invoice_processing",
    "approval_rejected",
    "completed",
    "lost",
]

BOARD_STAGE_LABELS: dict[BoardStageKey, str] = {
    "early_communication": "初期交流",
    "active_progress": "持续推进",
    "closing_soon": "即将签约",
    "contract_processing": "签约中",
    "payment_processing": "回款中",
    "invoice_processing": "开票中",
    "approval_rejected": "已驳回",
    "completed": "已完成",
    "lost": "已输单",
}


BOARD_COLUMNS: list[tuple[BoardStageKey, str, str]] = [
    ("early_communication", "初期交流", "赢率 0%-49% 或尚未评估的成交旅程"),
    ("active_progress", "持续推进", "赢率 50%-79% 的成交旅程"),
    ("closing_soon", "即将签约", "赢率 80%-99% 或商机已赢单但尚未进入合同处理的成交旅程"),
    ("contract_processing", "签约中", "已创建合同\uff0c正在签约或合同履约前置处理"),
    ("payment_processing", "回款中", "已有回款计划或回款记录\uff0c合同尚未完成回款"),
    ("invoice_processing", "开票中", "已有发票申请\uff0c仍有发票未完成开具"),
    ("approval_rejected", "已驳回", "商机审批已驳回"),
    ("completed", "已完成", "旅程已完成闭环"),
    ("lost", "已输单", "商机或旅程已输单"),
]


class BusinessJourneyContractSummary(BaseModel):
    count: int
    signed_count: int
    amount: float


class BusinessJourneyPaymentSummary(BaseModel):
    plan_count: int
    record_count: int
    planned_amount: float
    paid_amount: float
    remaining_amount: float


class BusinessJourneyInvoiceSummary(BaseModel):
    application_count: int
    issued_count: int
    applied_amount: float
    issued_amount: float


def _scalar_number(value: SupportsFloat | str | None) -> float:
    if value is None:
        return 0
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def infer_board_stage(
    journey: CustomerDealJourney,
    opportunity: Opportunity | None,
    contract_summary: BusinessJourneyContractSummary,
    payment_summary: BusinessJourneyPaymentSummary,
    invoice_summary: BusinessJourneyInvoiceSummary,
) -> BoardStageKey:
    if journey.status == DealJourneyStatus.LOST:
        return "lost"
    if journey.status == DealJourneyStatus.COMPLETED:
        return "completed"
    if opportunity is not None and opportunity.approval_phase == ApprovalPhase.REJECTED.value:
        return "approval_rejected"
    if invoice_summary.application_count > invoice_summary.issued_count:
        return "invoice_processing"
    if payment_summary.plan_count > 0 or payment_summary.record_count > 0:
        return "payment_processing"
    if contract_summary.count > 0:
        return "contract_processing"
    if journey.status == DealJourneyStatus.WON:
        return "closing_soon"
    return infer_active_opportunity_stage(opportunity)


def current_opportunity_win_probability(opportunity: Opportunity) -> int | None:
    """Current-stage win probability, falling back to the stored opportunity value."""
    return cast("int | None", opportunity.current_win_probability or opportunity.win_probability)


def infer_active_opportunity_stage(opportunity: Opportunity | None) -> BoardStageKey:
    if opportunity is None:
        return "early_communication"
    win_probability = current_opportunity_win_probability(opportunity)
    if win_probability is None:
        return "early_communication"
    if win_probability < 50:
        return "early_communication"
    if win_probability < 80:
        return "active_progress"
    return "closing_soon"


def journey_contract_conditions(
    *,
    team_id: int,
    journey_ids: Sequence[int],
) -> list[ColumnElement[bool]]:
    """Contracts that belong to the given journeys.

    The board contract summary, cumulative progress and the closure status all
    read contracts through this one scope: same team, linked to the journey,
    not deleted, not revoked (CRM-311). A revoked contract no longer blocks the
    journey from completing. Trade-party contracts keep the journey's customer
    (``trade_party_customer_id`` is a separate column), so they are never
    excluded here.
    """
    return [
        Contract.team_id == team_id,
        Contract.deleted_at.is_(None),
        Contract.status != ContractStatus.REVOKED,
        Contract.deal_journey_id.in_(journey_ids),
    ]


def load_contract_summaries(
    db: Session,
    team_id: int,
    journey_ids: list[int],
) -> dict[int, BusinessJourneyContractSummary]:
    if not journey_ids:
        return {}

    rows = (
        db.query(
            Contract.deal_journey_id,
            func.count(Contract.id),
            func.coalesce(func.sum(Contract.total_amount), 0),
            func.sum(case((Contract.signing_date.isnot(None), 1), else_=0)),
        )
        .filter(
            *journey_contract_conditions(team_id=team_id, journey_ids=journey_ids),
        )
        .group_by(Contract.deal_journey_id)
        .all()
    )
    return {
        int(deal_journey_id): BusinessJourneyContractSummary(
            count=int(count or 0),
            signed_count=int(signed_count or 0),
            amount=_scalar_number(amount),
        )
        for deal_journey_id, count, amount, signed_count in rows
        if deal_journey_id is not None
    }


def load_payment_summaries(
    db: Session,
    team_id: int,
    journey_ids: list[int],
) -> dict[int, BusinessJourneyPaymentSummary]:
    if not journey_ids:
        return {}

    plan_rows = (
        db.query(
            PaymentPlan.deal_journey_id,
            func.count(PaymentPlan.id),
            func.coalesce(func.sum(PaymentPlan.planned_amount), 0),
        )
        .filter(
            PaymentPlan.team_id == team_id,
            PaymentPlan.deal_journey_id.in_(journey_ids),
            PaymentPlan.status != PaymentPlanStatus.INVALIDATED,
        )
        .group_by(PaymentPlan.deal_journey_id)
        .all()
    )
    record_rows = (
        db.query(
            PaymentRecord.deal_journey_id,
            func.count(PaymentRecord.id),
            func.coalesce(func.sum(PaymentRecord.actual_amount), 0),
        )
        .filter(
            PaymentRecord.team_id == team_id,
            PaymentRecord.deal_journey_id.in_(journey_ids),
            PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED,
        )
        .group_by(PaymentRecord.deal_journey_id)
        .all()
    )

    summaries: dict[int, BusinessJourneyPaymentSummary] = {}
    for deal_journey_id, count, amount in plan_rows:
        if deal_journey_id is None:
            continue
        summaries[int(deal_journey_id)] = BusinessJourneyPaymentSummary(
            plan_count=int(count or 0),
            record_count=0,
            planned_amount=_scalar_number(amount),
            paid_amount=0,
            remaining_amount=_scalar_number(amount),
        )

    for deal_journey_id, count, amount in record_rows:
        if deal_journey_id is None:
            continue
        key = int(deal_journey_id)
        summary = summaries.get(key, BusinessJourneyPaymentSummary(
            plan_count=0,
            record_count=0,
            planned_amount=0,
            paid_amount=0,
            remaining_amount=0,
        ))
        paid_amount = _scalar_number(amount)
        summary.record_count = int(count or 0)
        summary.paid_amount = paid_amount
        summary.remaining_amount = max(summary.planned_amount - paid_amount, 0)
        summaries[key] = summary

    return summaries


def load_invoice_summaries(
    db: Session,
    team_id: int,
    journey_ids: list[int],
) -> dict[int, BusinessJourneyInvoiceSummary]:
    if not journey_ids:
        return {}

    rows = (
        db.query(
            InvoiceApplication.deal_journey_id,
            func.count(InvoiceApplication.id),
            func.coalesce(func.sum(InvoiceApplication.invoice_amount), 0),
            func.sum(case((InvoiceApplication.status == InvoiceApplicationStatus.ISSUED, 1), else_=0)),
            func.coalesce(func.sum(case(
                (InvoiceApplication.status == InvoiceApplicationStatus.ISSUED, InvoiceApplication.invoice_amount),
                else_=0,
            )), 0),
        )
        .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.deal_journey_id.in_(journey_ids))
        .group_by(InvoiceApplication.deal_journey_id)
        .all()
    )
    return {
        int(deal_journey_id): BusinessJourneyInvoiceSummary(
            application_count=int(count or 0),
            issued_count=int(issued_count or 0),
            applied_amount=_scalar_number(applied_amount),
            issued_amount=_scalar_number(issued_amount),
        )
        for deal_journey_id, count, applied_amount, issued_count, issued_amount in rows
        if deal_journey_id is not None
    }
