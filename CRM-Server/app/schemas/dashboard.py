# ruff: noqa: RUF001 -- Chinese validation messages use native punctuation.
"""Strict Pydantic v2 schemas for the unified Data Dashboards center (CRM-313 / CRM-314)."""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DashboardObjectKey = Literal[
    "lead",
    "customer",
    "business_journey",
    "opportunity",
    "contract",
    "payment_plan",
    "payment",
    "invoice",
    "customer_activity",
]

DashboardChartType = Literal["kpi", "bar", "line", "donut", "horizontal_bar", "funnel"]
DashboardWidgetKind = Literal["kpi", "chart"]
DashboardAnalysisMode = Literal[
    "current_distribution",
    "conversion_funnel",
    "stage_duration",
    "stage_advancement",
    "historical_snapshot",
]
DashboardTimeGrain = Literal["week", "month", "quarter", "year"]
DashboardMetricOp = Literal["count", "sum", "avg", "min", "max", "standard"]
DashboardFilterLogic = Literal["and", "or"]
DashboardFilterOp = Literal[
    "eq",
    "neq",
    "in",
    "not_in",
    "contains",
    "gt",
    "gte",
    "lt",
    "lte",
    "between",
    "is_null",
    "is_not_null",
    "relative_period",
    "ever_entered",
]
DashboardTeamAccessLevel = Literal["none", "view", "edit"]
DashboardShareAccessLevel = Literal["none", "view", "edit", "manage"]
DashboardEffectiveAccess = Literal["view", "edit", "manage"]
ChartTemplateScope = Literal["personal", "team"]
DashboardValueFormat = Literal["money", "number", "decimal", "ratio"]
DashboardKpiVizStyle = Literal["none", "sparkline", "progress", "ring"]
DashboardDwellAgg = Literal["avg", "max", "min"]
DashboardSnapshotSplitMode = Literal["none", "historical_status", "current_status"]
DashboardTone = Literal["neutral", "brand", "success", "warning", "danger"]

CURRENT_USER_SENTINEL = "__CURRENT_USER__"


class DashboardSchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ Filter & Config schemas


class DashboardFilterCondition(DashboardSchemaModel):
    field: str = Field(min_length=1, max_length=64)
    operator: DashboardFilterOp
    value: str | int | float | bool | list[str | int | float] | None = None


class DashboardFilterGroup(DashboardSchemaModel):
    logic: DashboardFilterLogic = "and"
    conditions: list[DashboardFilterCondition] = Field(default_factory=list, max_length=30)


class DashboardGlobalFilters(DashboardSchemaModel):
    date_preset: str | None = Field(default=None, max_length=32)
    start_date: date | None = None
    end_date: date | None = None
    owner_ids: list[str] = Field(default_factory=list, max_length=100)
    product_ids: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _validate_dates(self) -> DashboardGlobalFilters:
        if self.start_date is not None and self.end_date is not None and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class DashboardWidgetConfig(DashboardSchemaModel):
    object_key: DashboardObjectKey
    analysis_mode: DashboardAnalysisMode = "current_distribution"
    metric_op: DashboardMetricOp = "count"
    metric_field: str | None = Field(default=None, max_length=64)
    standard_metric: str | None = Field(default=None, max_length=64)
    base_rule: str | None = Field(default=None, max_length=64)
    primary_dimension: str | None = Field(default=None, max_length=64)
    time_grain: DashboardTimeGrain | None = None
    secondary_dimension: str | None = Field(default=None, max_length=64)
    chart_type: DashboardChartType = "bar"
    filters: DashboardFilterGroup = Field(default_factory=DashboardFilterGroup)
    stacked: bool = False
    compare_previous: bool = False
    target_value: float | None = Field(default=None, ge=0)
    target_label: str | None = Field(default=None, max_length=40)
    kpi_viz: DashboardKpiVizStyle = "none"
    subtitle: str | None = Field(default=None, max_length=120)
    # CRM-314 advanced analysis mode configuration (all optional for backward compatibility)
    stage_field: str | None = Field(default=None, max_length=64)
    stage_keys: list[str] = Field(default_factory=list, max_length=20)
    funnel_terminal_stage: str | None = Field(default=None, max_length=64)
    dwell_agg: DashboardDwellAgg = "avg"
    dwell_only_active: bool = False
    snapshot_split_mode: DashboardSnapshotSplitMode = "none"

    @model_validator(mode="after")
    def _validate_metric_and_dims(self) -> DashboardWidgetConfig:
        mode = self.analysis_mode
        if mode == "current_distribution":
            if self.chart_type == "funnel":
                raise ValueError("现状分布不支持漏斗图形态，请切换为转化漏斗分析方式")
            if self.metric_op in ("sum", "avg", "min", "max") and not self.metric_field:
                raise ValueError(f"{self.metric_op} 聚合必须选择数值字段")
            if self.metric_op == "standard" and not self.standard_metric:
                raise ValueError("标准指标模式必须选择已登记标准指标")
            if self.secondary_dimension and not self.primary_dimension:
                raise ValueError("设置二级拆分前请先选择主分组维度")
            if self.secondary_dimension and self.secondary_dimension == self.primary_dimension:
                raise ValueError("二级拆分维度不能与主分组维度相同")
            return self

        if mode == "conversion_funnel":
            if self.chart_type not in ("funnel", "bar", "kpi"):
                raise ValueError("转化漏斗仅支持漏斗图、柱图或指标卡形态")
            if self.funnel_terminal_stage and self.funnel_terminal_stage in self.stage_keys:
                raise ValueError("目标终态不能重复出现在漏斗前序阶段列表中")
            if "won" in self.stage_keys and "lost" in self.stage_keys:
                raise ValueError("转化漏斗不能同时混选赢单与输单终态")
            return self

        if mode == "stage_duration":
            if self.chart_type not in ("horizontal_bar", "bar"):
                raise ValueError("阶段停留天数仅支持横向条或柱图形态")
            return self

        if mode == "stage_advancement":
            if self.chart_type not in ("bar", "line"):
                raise ValueError("阶段推进量仅支持柱图或折线形态")
            if self.metric_op in ("sum", "avg", "min", "max") and not self.metric_field:
                raise ValueError(f"{self.metric_op} 聚合必须选择数值字段")
            if self.metric_op == "standard" and not self.standard_metric:
                raise ValueError("标准指标模式必须选择已登记标准指标")
            return self

        # historical_snapshot
        if self.chart_type not in ("line", "bar"):
            raise ValueError("历史快照趋势仅支持折线或柱图形态")
        if self.metric_op in ("sum", "avg", "min", "max") and not self.metric_field:
            raise ValueError(f"{self.metric_op} 聚合必须选择数值字段")
        if self.metric_op == "standard" and not self.standard_metric:
            raise ValueError("标准指标模式必须选择已登记标准指标")
        return self

# ------------------------------------------------------------------ Metadata schemas


class DashboardOptionItem(DashboardSchemaModel):
    value: str
    label: str


class DashboardFieldMeta(DashboardSchemaModel):
    key: str
    label: str
    kind: str
    aggregable: bool = False
    groupable: bool = False
    temporal: bool = False
    filterable: bool = True
    supports_current_user: bool = False
    filter_ops: list[str] = Field(default_factory=list)
    options: list[DashboardOptionItem] = Field(default_factory=list)


class DashboardStandardMetricMeta(DashboardSchemaModel):
    key: str
    label: str
    definition: str
    value_format: DashboardValueFormat
    default_rule: str | None = None



class DashboardStageMeta(DashboardSchemaModel):
    key: str
    label: str
    is_terminal: bool = False
    terminal_polarity: Literal["positive", "negative"] | None = None


class DashboardStageTrackMeta(DashboardSchemaModel):
    key: str
    label: str
    stages: list[DashboardStageMeta] = Field(default_factory=list)
    terminals: list[DashboardStageMeta] = Field(default_factory=list)
    default_stage_keys: list[str] = Field(default_factory=list)
    default_terminal_key: str | None = None

class DashboardObjectMeta(DashboardSchemaModel):
    key: DashboardObjectKey
    label: str
    business_date: str
    can_view: bool
    scope: Literal["none", "own", "all"]
    supports_product_split: bool
    supports_product_filter: bool
    fields: list[DashboardFieldMeta]
    dimensions: list[DashboardFieldMeta]
    standard_metrics: list[DashboardStandardMetricMeta]
    supported_analysis_modes: list[DashboardAnalysisMode] = Field(
        default_factory=lambda: ["current_distribution"]
    )
    stage_tracks: list[DashboardStageTrackMeta] = Field(default_factory=list)
    supports_historical_snapshot: bool = False
    snapshot_start_date: str | None = None


class DashboardMemberOption(DashboardSchemaModel):
    id: str
    name: str
    email: str | None = None
    role_names: list[str] = Field(default_factory=list)
    is_me: bool = False


class DashboardMetadataResponse(DashboardSchemaModel):
    can_manage_team_dashboards: bool
    team_name: str
    objects: list[DashboardObjectMeta]
    members: list[DashboardMemberOption]
    products: list[DashboardOptionItem]
    date_presets: list[DashboardOptionItem]


# ------------------------------------------------------------------ Dashboard & Widget CRUD schemas


class DashboardWidgetResponse(DashboardSchemaModel):
    public_id: str
    title: str
    widget_kind: DashboardWidgetKind
    chart_type: DashboardChartType
    config: DashboardWidgetConfig
    row_index: int
    col_order: int
    col_span: int
    height_px: int | None = None
    source_template_key: str | None = None
    created_time: datetime
    updated_time: datetime


class DashboardWidgetCreateRequest(DashboardSchemaModel):
    title: str = Field(min_length=1, max_length=120)
    widget_kind: DashboardWidgetKind | None = None
    chart_type: DashboardChartType | None = None
    config: DashboardWidgetConfig
    row_index: int | None = Field(default=None, ge=0)
    col_order: int | None = Field(default=None, ge=0)
    col_span: int | None = Field(default=None, ge=3, le=12)
    height_px: int | None = Field(default=None, ge=120, le=900)
    source_template_key: str | None = Field(default=None, max_length=80)


class DashboardWidgetUpdateRequest(DashboardSchemaModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    widget_kind: DashboardWidgetKind | None = None
    chart_type: DashboardChartType | None = None
    config: DashboardWidgetConfig | None = None
    col_span: int | None = Field(default=None, ge=3, le=12)
    height_px: int | None = Field(default=None, ge=120, le=900)


class DashboardWidgetCopyRequest(DashboardSchemaModel):
    target_dashboard_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=120)


class DashboardLayoutItem(DashboardSchemaModel):
    public_id: str = Field(min_length=1, max_length=64)
    row_index: int = Field(ge=0)
    col_order: int = Field(ge=0)
    col_span: int = Field(ge=3, le=12)


class DashboardLayoutUpdateRequest(DashboardSchemaModel):
    version: int | None = Field(default=None, ge=1)
    items: list[DashboardLayoutItem] = Field(min_length=0, max_length=100)


class DashboardSummaryResponse(DashboardSchemaModel):
    public_id: str
    name: str
    description: str | None = None
    is_system_preset: bool
    preset_key: str | None = None
    team_access: DashboardTeamAccessLevel
    owner_id: int
    owner_name: str
    is_owner: bool
    effective_access: DashboardEffectiveAccess
    is_pinned: bool
    pin_order: int | None = None
    widget_count: int
    share_summary: str
    preview_chart_types: list[DashboardChartType] = Field(default_factory=list)
    default_filters: DashboardGlobalFilters = Field(default_factory=DashboardGlobalFilters)
    version: int
    created_time: datetime
    updated_time: datetime


class DashboardDetailResponse(DashboardSummaryResponse):
    widgets: list[DashboardWidgetResponse] = Field(default_factory=list)


class DashboardListResponse(DashboardSchemaModel):
    pinned: list[DashboardSummaryResponse]
    items: list[DashboardSummaryResponse]
    can_manage_team_dashboards: bool


class DashboardCreateRequest(DashboardSchemaModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    source_dashboard_id: str | None = Field(default=None, max_length=64)
    source_preset_key: str | None = Field(default=None, max_length=64)
    default_filters: DashboardGlobalFilters | None = None
    pin: bool = True


class DashboardUpdateRequest(DashboardSchemaModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    default_filters: DashboardGlobalFilters | None = None


class DashboardPinOrderRequest(DashboardSchemaModel):
    dashboard_ids: list[str] = Field(min_length=0, max_length=50)


# ------------------------------------------------------------------ Sharing schemas


class DashboardShareMemberItem(DashboardSchemaModel):
    user_id: int
    name: str
    email: str | None = None
    role_names: list[str] = Field(default_factory=list)
    access_level: Literal["view", "edit", "manage"]
    is_owner: bool = False


class DashboardSharesResponse(DashboardSchemaModel):
    dashboard_id: str
    dashboard_name: str
    is_system_preset: bool
    can_manage_shares: bool
    can_manage_team_access: bool
    team_name: str
    team_access: DashboardTeamAccessLevel
    members: list[DashboardShareMemberItem]


class DashboardShareEntryInput(DashboardSchemaModel):
    user_id: int = Field(gt=0)
    access_level: DashboardShareAccessLevel


class DashboardSharesUpdateRequest(DashboardSchemaModel):
    team_access: DashboardTeamAccessLevel | None = None
    members: list[DashboardShareEntryInput] | None = None


# ------------------------------------------------------------------ Chart Templates schemas


class ChartTemplateItemResponse(DashboardSchemaModel):
    public_id: str
    key: str
    name: str
    description: str
    category: str
    scope: Literal["system", "team", "personal"]
    chart_type: DashboardChartType
    widget_kind: DashboardWidgetKind
    config: DashboardWidgetConfig
    owner_name: str | None = None
    can_delete: bool = False


class ChartTemplateCategoryCount(DashboardSchemaModel):
    key: str
    label: str
    count: int


class ChartTemplateListResponse(DashboardSchemaModel):
    categories: list[ChartTemplateCategoryCount]
    items: list[ChartTemplateItemResponse]
    can_share_team_template: bool


class ChartTemplateCreateRequest(DashboardSchemaModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    category: str = Field(default="custom", max_length=40)
    share_to_team: bool = False
    config: DashboardWidgetConfig


# ------------------------------------------------------------------ Query, Summary & Drilldown schemas


class DashboardQueryRequest(DashboardSchemaModel):
    config: DashboardWidgetConfig
    global_filters: DashboardGlobalFilters = Field(default_factory=DashboardGlobalFilters)
    dashboard_id: str | None = Field(default=None, max_length=64)
    widget_id: str | None = Field(default=None, max_length=64)


class DashboardSeriesPoint(DashboardSchemaModel):
    bucket_key: str
    bucket_label: str
    value: float | None = None
    display: str
    previous_value: float | None = None
    previous_display: str | None = None
    target_rate: float | None = None
    is_pre_snapshot: bool = False
    is_current_period: bool = False


class DashboardSeries(DashboardSchemaModel):
    key: str
    label: str
    points: list[DashboardSeriesPoint]


class DashboardSummaryTableColumn(DashboardSchemaModel):
    key: str
    label: str
    align: Literal["left", "right"] = "right"
    kind: Literal["dimension", "series", "total", "target_rate"] = "series"


class DashboardSummaryTableRow(DashboardSchemaModel):
    bucket_key: str
    bucket_label: str
    cells: dict[str, str]
    numeric_cells: dict[str, float | None] = Field(default_factory=dict)
    target_rate: float | None = None
    target_met: bool | None = None


class DashboardKpiSummary(DashboardSchemaModel):
    value: float | None = None
    display: str
    previous_value: float | None = None
    previous_display: str | None = None
    delta_rate: float | None = None
    delta_display: str | None = None
    delta_positive: bool | None = None
    target_value: float | None = None
    target_display: str | None = None
    target_rate: float | None = None
    secondary_left: str | None = None
    secondary_right: str | None = None
    sparkline: list[float] = Field(default_factory=list)



class DashboardFunnelStep(DashboardSchemaModel):
    key: str
    label: str
    count: int
    display: str
    step_rate: float
    overall_rate: float
    dropoff_count: int
    is_terminal: bool = False
    terminal_polarity: Literal["positive", "negative"] | None = None


class DashboardHeaderBadge(DashboardSchemaModel):
    label: str
    tone: DashboardTone = "neutral"
    dot: bool = False

class DashboardQueryResponse(DashboardSchemaModel):
    status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"]
    object_key: DashboardObjectKey
    object_label: str
    chart_type: DashboardChartType
    analysis_mode: DashboardAnalysisMode = "current_distribution"
    value_format: DashboardValueFormat
    metric_label: str
    primary_dimension_label: str | None = None
    secondary_dimension_label: str | None = None
    time_grain: DashboardTimeGrain | None = None
    kpi: DashboardKpiSummary | None = None
    series: list[DashboardSeries] = Field(default_factory=list)
    bucket_keys: list[str] = Field(default_factory=list)
    bucket_labels: list[str] = Field(default_factory=list)
    summary_columns: list[DashboardSummaryTableColumn] = Field(default_factory=list)
    summary_rows: list[DashboardSummaryTableRow] = Field(default_factory=list)
    target_value: float | None = None
    target_display: str | None = None
    scope_label: str | None = None
    scope_clipped: bool = False
    scope_clip_reason: str | None = None
    permission_message: str | None = None
    deprecated_notice: str | None = None
    product_filter_note: str | None = None
    total_records: int = 0
    fingerprint: str | None = None
    funnel_steps: list[DashboardFunnelStep] = Field(default_factory=list)
    header_badge: DashboardHeaderBadge | None = None
    bucket_tones: list[DashboardTone] = Field(default_factory=list)
    snapshot_start_date: str | None = None
    pre_snapshot_count: int = 0
    current_bucket_index: int | None = None


class DashboardRefreshCheckRequest(DashboardSchemaModel):
    global_filters: DashboardGlobalFilters = Field(default_factory=DashboardGlobalFilters)
    known_fingerprints: dict[str, str] = Field(default_factory=dict)


class DashboardRefreshCheckResponse(DashboardSchemaModel):
    has_updates: bool
    changed_widget_ids: list[str] = Field(default_factory=list)


class DashboardDrilldownRequest(DashboardSchemaModel):
    config: DashboardWidgetConfig
    global_filters: DashboardGlobalFilters = Field(default_factory=DashboardGlobalFilters)
    bucket_key: str | None = Field(default=None, max_length=128)
    bucket_label: str | None = Field(default=None, max_length=128)
    series_key: str | None = Field(default=None, max_length=128)
    series_label: str | None = Field(default=None, max_length=128)
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class DashboardDrilldownKpiCell(DashboardSchemaModel):
    key: str
    label: str
    value: str
    sub: str | None = None
    tone: Literal["default", "brand", "success", "warning", "danger"] = "default"


class DashboardDrilldownColumn(DashboardSchemaModel):
    key: str
    label: str
    width: str = "minmax(0, 1fr)"
    align: Literal["left", "right"] = "left"


class DashboardDrilldownRow(DashboardSchemaModel):
    row_id: str
    entity_type: DashboardObjectKey
    entity_id: str
    customer_id: str | None = None
    title: str
    subtitle: str | None = None
    cells: dict[str, str] = Field(default_factory=dict)
    status_domain: str | None = None
    status_value: str | None = None
    cell_tones: dict[str, DashboardTone] = Field(default_factory=dict)


class DashboardDrilldownResponse(DashboardSchemaModel):
    title: str
    badge: str | None = None
    header_badge: DashboardHeaderBadge | None = None
    object_key: DashboardObjectKey
    object_label: str
    total: int
    skip: int
    limit: int
    sort_label: str
    summary_cells: list[DashboardDrilldownKpiCell]
    columns: list[DashboardDrilldownColumn]
    items: list[DashboardDrilldownRow]
    scope_clipped: bool = False
    scope_clip_reason: str | None = None


# ------------------------------------------------------------------ AI Chart Generation schemas (CRM-315)


DashboardAIGenerateStatus = Literal[
    "ok",
    "ambiguous",
    "unsupported",
    "permission_denied",
    "error",
]


class DashboardAIGenerateRequest(DashboardSchemaModel):
    prompt: str = Field(min_length=1, max_length=500)
    dashboard_id: str | None = Field(default=None, max_length=64)


class DashboardAIGenerateResponse(DashboardSchemaModel):
    status: DashboardAIGenerateStatus
    title: str | None = Field(default=None, max_length=120)
    config: DashboardWidgetConfig | None = None
    preview: DashboardQueryResponse | None = None
    reason: str | None = Field(default=None, max_length=500)
    suggestions: list[str] = Field(default_factory=list, max_length=5)
