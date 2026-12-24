from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import PaginatedResponse
from app.schemas.opportunity import OpportunityDetailResponse
from app.services.deal_journey_stage import (
    BoardStageKey,
    BusinessJourneyContractSummary,
    BusinessJourneyInvoiceSummary,
    BusinessJourneyPaymentSummary,
)


class CustomerDealJourneyOpportunitySummary(BaseModel):
    public_id: str
    opportunity_name: str
    status: int
    approval_phase: str
    win_probability: int | None
    expected_closing_date: date | None
    product_name: str | None


class CustomerDealJourneyResponse(BaseModel):
    id: str
    public_id: str
    name: str
    status: str
    current_board_stage: BoardStageKey
    current_board_stage_label: str
    amount: float
    purchase_type: str | None
    started_at: datetime | None
    closed_at: datetime | None
    last_event_at: datetime | None
    primary_opportunity: CustomerDealJourneyOpportunitySummary | None
    cumulative_progress_percent: int


HiddenJourneyMetric = Literal["contract", "payment"]


class BusinessJourneyMetricFields(BaseModel):
    """页面展示的三个派生指标：服务端按登记口径算好，没有依据或没有查看权限时为空，前端不再计算。"""

    contract_amount: float | None
    payment_remaining_amount: float | None
    payment_progress: int | None
    # 因权限而不显示的指标组；与「没有数据」区分开，助手据此说明缺哪个权限。
    hidden_metrics: list[HiddenJourneyMetric] = []


class BusinessJourneyOwner(BaseModel):
    id: str
    name: str
    avatar_url: str | None = None


class BusinessJourneyListItem(BusinessJourneyMetricFields, CustomerDealJourneyResponse):
    customer_id: str
    customer_name: str
    owner: BusinessJourneyOwner | None
    primary_opportunity_name: str | None
    product_name: str | None
    created_time: datetime | None
    expected_closing_date: date | None
    contract_summary: BusinessJourneyContractSummary
    payment_summary: BusinessJourneyPaymentSummary


class BusinessJourneyListResponse(PaginatedResponse[BusinessJourneyListItem]):
    pass


class BusinessJourneyDetailResponse(BusinessJourneyMetricFields, BaseModel):
    journey: CustomerDealJourneyResponse
    primary_opportunity: OpportunityDetailResponse | None
    contract_summary: BusinessJourneyContractSummary
    payment_summary: BusinessJourneyPaymentSummary


class BusinessJourneyBoardOpportunitySummary(BaseModel):
    public_id: str
    opportunity_name: str
    amount: float
    actual_amount: float | None = None
    status: int
    current_stage_name: str | None = None
    win_probability: int | None = None
    expected_closing_date: date | None = None


class BusinessJourneyBoardCard(BusinessJourneyMetricFields, BaseModel):
    public_id: str
    journey_name: str
    customer_id: str
    customer_name: str
    owner: BusinessJourneyOwner | None = None
    status: str
    current_board_stage: BoardStageKey
    started_at: datetime | None = None
    closed_at: datetime | None = None
    last_event_at: datetime | None = None
    last_event_summary: str | None = None
    amount: float
    primary_opportunity: BusinessJourneyBoardOpportunitySummary | None = None
    contract_summary: BusinessJourneyContractSummary
    payment_summary: BusinessJourneyPaymentSummary
    invoice_summary: BusinessJourneyInvoiceSummary


class BusinessJourneyBoardColumn(BaseModel):
    key: BoardStageKey
    title: str
    description: str
    count: int
    amount: float
    cards: list[BusinessJourneyBoardCard]


class BusinessJourneyBoardSummary(BaseModel):
    total_count: int
    total_amount: float
    active_count: int
    completed_count: int
    lost_count: int


class BusinessJourneyBoardResponse(BaseModel):
    columns: list[BusinessJourneyBoardColumn]
    summary: BusinessJourneyBoardSummary
    truncated: bool


ChartCardKey = Literal[
    "stage",
    "purchase_type",
    "amount_band",
    "product",
    "recent_activity",
    "expected_closing",
]
ChartGraphic = Literal["horizontal_bar", "pie", "vertical_bar"]


class BusinessJourneyChartPreview(BaseModel):
    public_id: str
    customer_id: str
    name: str
    customer_name: str
    amount: float


class BusinessJourneyChartSegment(BaseModel):
    key: str
    label: str
    count: int
    amount: float
    preview: list[BusinessJourneyChartPreview]


class BusinessJourneyChartCard(BaseModel):
    key: ChartCardKey
    title: str
    description: str
    graphic: ChartGraphic
    segments: list[BusinessJourneyChartSegment]


class BusinessJourneyChartSummary(BaseModel):
    total_count: int
    total_amount: float


class BusinessJourneyChartResponse(BaseModel):
    summary: BusinessJourneyChartSummary
    cards: list[BusinessJourneyChartCard]


class BusinessJourneyChartSegmentItem(BaseModel):
    public_id: str
    customer_id: str
    name: str
    customer_name: str
    amount: float


class BusinessJourneyChartSegmentResponse(BaseModel):
    card: ChartCardKey
    segment: str
    label: str
    total: int
    items: list[BusinessJourneyChartSegmentItem]
