from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session, selectinload

from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent, DealJourneyStatus
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.deal_journey import (
    BusinessJourneyBoardCard,
    BusinessJourneyBoardColumn,
    BusinessJourneyBoardOpportunitySummary,
    BusinessJourneyBoardResponse,
    BusinessJourneyBoardSummary,
    BusinessJourneyDetailResponse,
    BusinessJourneyListItem,
    BusinessJourneyMetricFields,
    BusinessJourneyOwner,
    CustomerDealJourneyOpportunitySummary,
    CustomerDealJourneyResponse,
    HiddenJourneyMetric,
)
from app.services.deal_journey_progress import load_cumulative_progress_percentages
from app.services.deal_journey_stage import (
    BOARD_COLUMNS,
    BOARD_STAGE_LABELS,
    BusinessJourneyContractSummary,
    BusinessJourneyInvoiceSummary,
    BusinessJourneyPaymentSummary,
    current_opportunity_win_probability,
    infer_board_stage,
    load_invoice_summaries,
)
from app.services.journey_metric_rules import (
    NO_CONTRACT,
    NO_PAYMENT,
    JourneyMetrics,
    empty_journey_metrics,
    load_journey_metrics,
)
from app.services.opportunity_presenter import opportunity_detail_response

if TYPE_CHECKING:
    from typing import SupportsFloat

    from app.services.business_journey_query_service import BusinessJourneyQueryRow

_EMPTY_INVOICE = BusinessJourneyInvoiceSummary(
    application_count=0,
    issued_count=0,
    applied_amount=0,
    issued_amount=0,
)

MemberCustomerIds = frozenset[int]


def _can_view(permission_codes: frozenset[str] | None, module: str) -> bool:
    """``{module}:view:all`` or ``view:own`` grants visibility. ``None`` means unrestricted (tests only)."""
    return permission_codes is None or bool(
        permission_codes & {f"{module}:view:all", f"{module}:view:own"}
    )


@dataclass(frozen=True)
class MetricVisibility:
    """查看人对一段旅程能看到哪几组金额；看板、列表、详情共用这一处判定。"""

    contract: bool
    payment: bool

    @property
    def hidden_metrics(self) -> list[HiddenJourneyMetric]:
        hidden: list[HiddenJourneyMetric] = []
        if not self.contract:
            hidden.append("contract")
        if not self.payment:
            hidden.append("payment")
        return hidden


def metric_visibility(
    permission_codes: frozenset[str] | None,
    member_customer_ids: MemberCustomerIds,
    customer_id: int,
) -> MetricVisibility:
    """合同汇总另对该客户的有效协作成员开放 (CRM-302); 回款汇总仍只看回款权限。"""
    return MetricVisibility(
        contract=_can_view(permission_codes, "contract") or customer_id in member_customer_ids,
        payment=_can_view(permission_codes, "payment"),
    )


def visible_summaries(
    metrics: JourneyMetrics, visibility: MetricVisibility
) -> tuple[BusinessJourneyContractSummary, BusinessJourneyPaymentSummary]:
    """Summaries the viewer may not see are emitted empty."""
    return (
        metrics.contract_summary if visibility.contract else NO_CONTRACT,
        metrics.payment_summary if visibility.payment else NO_PAYMENT,
    )


def visible_metric_fields(metrics: JourneyMetrics, visibility: MetricVisibility) -> BusinessJourneyMetricFields:
    """三个派生值：有依据且有权查看才给数，否则为空；被权限隐藏的指标组列在 ``hidden_metrics`` 里。"""
    return BusinessJourneyMetricFields(
        contract_amount=(
            scalar_number(metrics.contract_amount)
            if visibility.contract and metrics.contract_amount is not None
            else None
        ),
        payment_remaining_amount=(
            scalar_number(metrics.payment_remaining_amount)
            if visibility.payment and metrics.payment_remaining_amount is not None
            else None
        ),
        payment_progress=metrics.payment_progress if visibility.payment else None,
        hidden_metrics=visibility.hidden_metrics,
    )


def scalar_number(value: SupportsFloat | str | None) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def opportunity_amount(opportunity: Opportunity | None) -> float:
    if opportunity is None:
        return 0.0
    return scalar_number(opportunity.total_amount)


def customer_opportunity_summary(
    opportunity: Opportunity | None,
) -> CustomerDealJourneyOpportunitySummary | None:
    if opportunity is None:
        return None
    product = getattr(opportunity, "product", None)
    return CustomerDealJourneyOpportunitySummary(
        public_id=opportunity.public_id,
        opportunity_name=opportunity.opportunity_name,
        status=int(opportunity.status),
        approval_phase=opportunity.approval_phase,
        win_probability=current_opportunity_win_probability(opportunity),
        expected_closing_date=opportunity.expected_closing_date,
        product_name=product.name if product is not None else None,
    )




def customer_journey_response(
    journey: CustomerDealJourney,
    *,
    opportunity: Opportunity | None,
    contract_summary: BusinessJourneyContractSummary,
    payment_summary: BusinessJourneyPaymentSummary,
    invoice_summary: BusinessJourneyInvoiceSummary,
    cumulative_progress_percent: int,
) -> CustomerDealJourneyResponse:
    stage = infer_board_stage(
        journey,
        opportunity,
        contract_summary,
        payment_summary,
        invoice_summary,
    )
    return CustomerDealJourneyResponse(
        id=journey.public_id,
        public_id=journey.public_id,
        name=journey.name,
        status=journey.status,
        current_board_stage=stage,
        current_board_stage_label=BOARD_STAGE_LABELS[stage],
        amount=opportunity_amount(opportunity),
        purchase_type=opportunity.purchase_type if opportunity is not None else None,
        started_at=journey.started_at,
        closed_at=journey.closed_at,
        last_event_at=journey.last_event_at,
        primary_opportunity=customer_opportunity_summary(opportunity),
        cumulative_progress_percent=cumulative_progress_percent,
    )


def customer_journey_responses(
    db: Session,
    team_id: int,
    journeys: list[CustomerDealJourney],
) -> list[CustomerDealJourneyResponse]:
    journey_ids = [int(journey.id) for journey in journeys]
    metrics_map = load_journey_metrics(db, team_id, journey_ids)
    invoice_map = load_invoice_summaries(db, team_id, journey_ids)
    opportunity_ids = [
        int(journey.primary_opportunity_id)
        for journey in journeys
        if journey.primary_opportunity_id is not None
    ]
    opportunity_map: dict[int, Opportunity] = {}
    if opportunity_ids:
        opportunities = (
            db.query(Opportunity)
            .options(selectinload(Opportunity.product))
            .filter(Opportunity.id.in_(opportunity_ids), Opportunity.team_id == team_id)
            .all()
        )
        opportunity_map = {int(opportunity.id): opportunity for opportunity in opportunities}
    primary_opportunity_by_journey = {
        int(journey.id): opportunity_map.get(int(journey.primary_opportunity_id))
        for journey in journeys
        if journey.primary_opportunity_id is not None
    }
    progress_map = load_cumulative_progress_percentages(
        db,
        team_id,
        journeys,
        primary_opportunity_by_journey=primary_opportunity_by_journey,
    )

    return [
        customer_journey_response(
            journey,
            opportunity=primary_opportunity_by_journey.get(int(journey.id)),
            contract_summary=metrics.contract_summary,
            payment_summary=metrics.payment_summary,
            invoice_summary=invoice_map.get(int(journey.id), _EMPTY_INVOICE),
            cumulative_progress_percent=progress_map.get(int(journey.id), 0),
        )
        for journey in journeys
        for metrics in (metrics_map.get(int(journey.id)) or empty_journey_metrics(),)
    ]


def _owner_map(db: Session, rows: list[BusinessJourneyQueryRow]) -> dict[str, BusinessJourneyOwner]:
    owner_ids = {str(row.owner_id) for row in rows if row.owner_id}
    numeric_ids = [int(owner_id) for owner_id in owner_ids if owner_id.isdigit()]
    users = db.query(User).filter(User.id.in_(numeric_ids)).all() if numeric_ids else []
    return {
        str(user.id): BusinessJourneyOwner(
            id=str(user.id),
            name=user.name,
            avatar_url=user.avatar_url,
        )
        for user in users
    }


def _latest_event_map(
    db: Session,
    *,
    team_id: int,
    rows: list[BusinessJourneyQueryRow],
) -> dict[int, str]:
    journey_ids = [int(row.journey.id) for row in rows]
    if not journey_ids:
        return {}
    events = (
        db.query(CustomerDealJourneyEvent)
        .filter(
            CustomerDealJourneyEvent.team_id == team_id,
            CustomerDealJourneyEvent.deal_journey_id.in_(journey_ids),
        )
        .order_by(
            CustomerDealJourneyEvent.deal_journey_id.asc(),
            CustomerDealJourneyEvent.event_time.desc(),
        )
        .all()
    )
    result: dict[int, str] = {}
    for event in events:
        journey_id = int(event.deal_journey_id)
        if journey_id not in result and event.summary:
            result[journey_id] = event.summary
    return result


def list_items(
    db: Session,
    rows: list[BusinessJourneyQueryRow],
    *,
    permission_codes: frozenset[str] | None,
    member_customer_ids: MemberCustomerIds,
) -> list[BusinessJourneyListItem]:
    owners = _owner_map(db, rows)
    items: list[BusinessJourneyListItem] = []
    for row in rows:
        base = customer_journey_response(
            row.journey,
            opportunity=row.opportunity,
            contract_summary=row.contract_summary,
            payment_summary=row.payment_summary,
            invoice_summary=row.invoice_summary,
            cumulative_progress_percent=row.cumulative_progress_percent,
        )
        base_data = base.model_dump()
        visibility = metric_visibility(permission_codes, member_customer_ids, int(row.customer.id))
        contract_summary, payment_summary = visible_summaries(row.metrics, visibility)
        product = getattr(row.opportunity, "product", None) if row.opportunity is not None else None
        items.append(
            BusinessJourneyListItem(
                **base_data,
                **visible_metric_fields(row.metrics, visibility).model_dump(),
                customer_id=row.customer.public_id,
                customer_name=row.customer.account_name,
                owner=owners.get(str(row.owner_id)) if row.owner_id else None,
                primary_opportunity_name=(
                    row.opportunity.opportunity_name if row.opportunity is not None else None
                ),
                product_name=product.name if product is not None else None,
                created_time=row.opportunity.created_time if row.opportunity is not None else None,
                expected_closing_date=(
                    row.opportunity.expected_closing_date if row.opportunity is not None else None
                ),
                contract_summary=contract_summary,
                payment_summary=payment_summary,
            )
        )
    return items


def detail_response(
    db: Session,
    *,
    team_id: int,
    row: BusinessJourneyQueryRow,
    permission_codes: frozenset[str] | None,
    member_customer_ids: MemberCustomerIds,
    viewer_id: int | None = None,
) -> BusinessJourneyDetailResponse:
    journey = customer_journey_response(
        row.journey,
        opportunity=row.opportunity,
        contract_summary=row.contract_summary,
        payment_summary=row.payment_summary,
        invoice_summary=row.invoice_summary,
        cumulative_progress_percent=row.cumulative_progress_percent,
    )
    primary_opportunity = (
        opportunity_detail_response(
            db,
            row.opportunity,
            team_id,
            journey_public_id=row.journey.public_id,
            customer=row.customer,
            viewer_id=viewer_id,
        )
        if row.opportunity is not None
        else None
    )
    visibility = metric_visibility(permission_codes, member_customer_ids, int(row.customer.id))
    contract_summary, payment_summary = visible_summaries(row.metrics, visibility)
    return BusinessJourneyDetailResponse(
        journey=journey,
        primary_opportunity=primary_opportunity,
        contract_summary=contract_summary,
        payment_summary=payment_summary,
        **visible_metric_fields(row.metrics, visibility).model_dump(),
    )


def _board_opportunity_summary(
    opportunity: Opportunity | None,
) -> BusinessJourneyBoardOpportunitySummary | None:
    if opportunity is None:
        return None
    return BusinessJourneyBoardOpportunitySummary(
        public_id=opportunity.public_id,
        opportunity_name=opportunity.opportunity_name,
        amount=scalar_number(opportunity.total_amount),
        actual_amount=(
            scalar_number(opportunity.actual_amount)
            if opportunity.actual_amount is not None
            else None
        ),
        status=int(opportunity.status),
        current_stage_name=opportunity.current_stage_name,
        win_probability=current_opportunity_win_probability(opportunity),
        expected_closing_date=opportunity.expected_closing_date,
    )


def board_response(
    db: Session,
    *,
    team_id: int,
    rows: list[BusinessJourneyQueryRow],
    total: int,
    truncated: bool,
    permission_codes: frozenset[str] | None = None,
    member_customer_ids: MemberCustomerIds,
) -> BusinessJourneyBoardResponse:
    owners = _owner_map(db, rows)
    latest_events = _latest_event_map(db, team_id=team_id, rows=rows)
    can_view_invoice = _can_view(permission_codes, "invoice")

    columns = {
        key: BusinessJourneyBoardColumn(
            key=key,
            title=title,
            description=description,
            count=0,
            amount=0,
            cards=[],
        )
        for key, title, description in BOARD_COLUMNS
    }
    total_amount = 0.0
    active_count = 0
    completed_count = 0
    lost_count = 0

    for row in rows:
        amount = opportunity_amount(row.opportunity)
        total_amount += amount
        if row.journey.status == DealJourneyStatus.COMPLETED:
            completed_count += 1
        elif row.journey.status == DealJourneyStatus.LOST:
            lost_count += 1
        else:
            active_count += 1

        visibility = metric_visibility(permission_codes, member_customer_ids, int(row.customer.id))
        contract_summary, payment_summary = visible_summaries(row.metrics, visibility)
        card = BusinessJourneyBoardCard(
            **visible_metric_fields(row.metrics, visibility).model_dump(),
            public_id=row.journey.public_id,
            journey_name=row.journey.name,
            customer_id=row.customer.public_id,
            customer_name=row.customer.account_name,
            owner=owners.get(str(row.owner_id)) if row.owner_id else None,
            status=row.journey.status,
            current_board_stage=row.stage,
            started_at=row.journey.started_at,
            closed_at=row.journey.closed_at,
            last_event_at=row.journey.last_event_at,
            last_event_summary=latest_events.get(int(row.journey.id)),
            amount=amount,
            primary_opportunity=_board_opportunity_summary(row.opportunity),
            contract_summary=contract_summary,
            payment_summary=payment_summary,
            invoice_summary=row.invoice_summary if can_view_invoice else _EMPTY_INVOICE,
        )
        column = columns[row.stage]
        column.cards.append(card)
        column.count += 1
        column.amount += amount

    return BusinessJourneyBoardResponse(
        columns=[columns[key] for key, _, _ in BOARD_COLUMNS],
        summary=BusinessJourneyBoardSummary(
            total_count=total,
            total_amount=total_amount,
            active_count=active_count,
            completed_count=completed_count,
            lost_count=lost_count,
        ),
        truncated=truncated,
    )


__all__ = [
    "board_response",
    "customer_journey_response",
    "customer_journey_responses",
    "customer_opportunity_summary",
    "list_items",
    "opportunity_amount",
    "scalar_number",
]
