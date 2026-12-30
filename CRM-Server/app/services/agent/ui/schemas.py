"""Closed-world contracts for CRM Agent messages, actions, and typed input."""

from __future__ import annotations

from datetime import date
from functools import cache
from typing import Annotated, ClassVar, Literal, Self, TypeAlias
from uuid import UUID  # noqa: TC003

from pydantic import ConfigDict, Field, JsonValue, field_validator, model_validator

from app.schemas.dashboard import DashboardWidgetConfig  # noqa: TC001
from app.services.agent.query.schemas import CRMResource, EntityRef, JsonDict, LegacyCompatibleModel
from app.services.agent.ui.markdown import RAW_HTML_PATTERN, contains_raw_html, validate_agent_markdown

AgentUIMessageDisplay: TypeAlias = Literal["MESSAGE", "STATE_UPDATE"]


AgentErrorCode: TypeAlias = Literal[
    "ROUTE_AMBIGUOUS",
    "ENTITY_AMBIGUOUS",
    "QUERY_INVALID",
    "QUERY_UNSUPPORTED",
    "QUERY_EMPTY",
    "PERMISSION_DENIED",
    "QUERY_LIMIT_EXCEEDED",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "CHECKPOINT_UNAVAILABLE",
    "MODEL_OUTPUT_INVALID",
    "RESULT_SET_EXPIRED",
    "ACTION_ALREADY_CONSUMED",
    "ACTION_EXPIRED",
    "ACTION_INVALID",
    "TURN_IN_PROGRESS",
    "IDEMPOTENCY_KEY_REUSED",
    "INTERNAL_ERROR",
    "AI_UNAVAILABLE",
    "QUALITY_NOT_PASSED",
    "CUSTOMER_NOT_FOUND",
    "CRM_WRITE_REJECTED",
    "UNKNOWN_ACTION_NOMINATED",
    "UNKNOWN_COMMIT_RESULT",
    "CONFIGURATION_ERROR",
    "REQUEST_PROTOCOL_ERROR",
    "AUTHENTICATION_ERROR",
    "STATE_CONFLICT",
    "RETRYABLE_DEPENDENCY_FAILURE",
    "STRUCTURING_UNAVAILABLE",
    "QUALITY_GATE_UNAVAILABLE",
]


class AgentUIContractModel(LegacyCompatibleModel):
    """Forbid undeclared protocol fields at every nested boundary."""

    model_config = ConfigDict(extra="forbid", strict=True)


class AgentUIValue(AgentUIContractModel):
    kind: Literal["text", "number", "money", "date", "datetime", "boolean", "status", "link"]
    value: str | int | float | bool | None
    display: str | None = Field(default=None, max_length=10000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_value_kind(self) -> Self:
        value = self.value
        if self.kind in {"number", "money"} and value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{self.kind} value must be numeric")
        elif self.kind == "boolean" and value is not None and not isinstance(value, bool):
            raise ValueError("boolean value must be boolean")
        elif self.kind not in {"number", "money", "boolean"} and value is not None and not isinstance(value, str):
            raise ValueError(f"{self.kind} value must be a string")
        if self.currency is not None and self.kind != "money":
            raise ValueError("currency is only valid for money values")
        return self


class AgentUIActionBase(AgentUIContractModel):
    action_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)


class OpenEntityAction(AgentUIActionBase):
    type: Literal["open_entity"]


class RefinementPatchOp(AgentUIContractModel):
    op: Literal["set", "remove"]
    target: Literal["filter", "dimension", "time_window", "metric"]
    key: str = Field(min_length=1, max_length=128)
    display: str = Field(min_length=1, max_length=200)


class RefinementPatch(AgentUIContractModel):
    ops: list[RefinementPatchOp] = Field(min_length=1, max_length=8)


class QueryRefinementAction(AgentUIActionBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"refinement_patch": None}

    type: Literal["query_refinement"]
    refinement_patch: RefinementPatch | None = None


class StartWorkflowAction(AgentUIActionBase):
    type: Literal["start_workflow"]


class SubmitInteractionAction(AgentUIActionBase):
    type: Literal["submit_interaction"]


class ReopenConfirmationAction(AgentUIActionBase):
    """Sign again the confirmation card a permission change retired; the host sends reopen_confirmation."""

    type: Literal["reopen_confirmation"]


class RetryAction(AgentUIActionBase):
    type: Literal["retry"]


class AskQuestionAction(AgentUIActionBase):
    """Server-issued alternative question; clicking sends the label as a new message."""

    type: Literal["ask_question"]
    # Marks that the question is expected to start a write; clicking still goes through the normal gates.
    write: bool = False


class ReanswerAction(AgentUIActionBase):
    type: Literal["reanswer"]
    mode: Literal["again", "detailed", "brief"]


class RequestMetricRegistrationAction(AgentUIActionBase):
    type: Literal["request_metric_registration"]


class FocusTaskAction(AgentUIActionBase):
    type: Literal["focus_task"]


class OpenPageAction(AgentUIActionBase):
    """Navigate to an approved in-app page (e.g. AI config for authorized admins, customer activities)."""

    type: Literal["open_page"]
    page: Literal["ai_config", "customer_activities"]
    customer_public_id: str | None = Field(default=None, min_length=1, max_length=64)

AgentUIAction: TypeAlias = Annotated[
    OpenEntityAction
    | QueryRefinementAction
    | StartWorkflowAction
    | SubmitInteractionAction
    | RetryAction
    | AskQuestionAction
    | ReanswerAction
    | RequestMetricRegistrationAction
    | FocusTaskAction
    | ReopenConfirmationAction
    | OpenPageAction,
    Field(discriminator="type"),
]


class AgentUIBlockBase(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)


class InlineEntityMention(AgentUIContractModel):
    """Exact text in a TextBlock plus the server-issued record it opens."""

    quote: str = Field(min_length=1, max_length=200)
    entity_ref: EntityRef


class TextBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"entity_mentions": None}

    type: Literal["text"]
    format: Literal["plain", "markdown"]
    text: str = Field(
        max_length=10000,
        json_schema_extra={"not": {"pattern": RAW_HTML_PATTERN}},
    )
    entity_mentions: list[InlineEntityMention] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def validate_text_format(self) -> Self:
        if self.format == "markdown":
            validate_agent_markdown(self.text)
        elif contains_raw_html(self.text):
            raise ValueError("text blocks must not contain raw HTML")
        return self


class EntityField(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    value: AgentUIValue


class EntityListItem(AgentUIContractModel):
    entity_ref: EntityRef


class EntityListBlock(AgentUIBlockBase):
    type: Literal["entity_list"]
    entity_type: CRMResource
    items: list[EntityListItem] = Field(default_factory=list, max_length=100)
    total: int = Field(ge=0)
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_entity_references(self) -> Self:
        for item in self.items:
            entity_ref = item.entity_ref
            if entity_ref.resource != self.entity_type:
                raise ValueError("entity resource must match entity_type")
            if entity_ref.result_set_id != self.result_set_id:
                raise ValueError("entity result_set_id must match list result_set_id")
        return self


class EntityCardSection(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    title: str | None = Field(default=None, max_length=200)
    fields: list[EntityField] = Field(default_factory=list, max_length=12)


class EntityCardBlock(AgentUIBlockBase):
    type: Literal["entity_card"]
    entity_type: CRMResource
    ref_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    sections: list[EntityCardSection] = Field(default_factory=list, max_length=8)
    actions: list[AgentUIAction] = Field(default_factory=list, max_length=5)


class TableColumn(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    align: Literal["left", "center", "right"] = "left"


class TableCell(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"entity_ref": None}

    column_key: str = Field(min_length=1, max_length=128)
    value: AgentUIValue
    entity_ref: EntityRef | None = None


class TableRow(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)
    cells: list[TableCell] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_unique_column_keys(self) -> Self:
        column_keys = [cell.column_key for cell in self.cells]
        if len(column_keys) != len(set(column_keys)):
            raise ValueError("table row column_key values must be unique")
        return self


def _parse_iso_date(value: str, field_name: str) -> date:
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{field_name} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid YYYY-MM-DD date") from exc


class UIAnalyticsTimeWindow(AgentUIContractModel):
    start: str = Field(min_length=10, max_length=10)
    end: str = Field(min_length=10, max_length=10)
    grain: Literal["day", "week", "month", "quarter", "year"]
    label: str = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        start_date = _parse_iso_date(self.start, "time_window.start")
        end_date = _parse_iso_date(self.end, "time_window.end")
        if end_date < start_date:
            raise ValueError("time_window.end must be >= time_window.start")
        if (end_date - start_date).days > 730:
            raise ValueError("time_window span exceeds 730 days")
        return self


class UIVerifyRoute(AgentUIContractModel):
    name: str = Field(min_length=1, max_length=128)
    query: dict[Annotated[str, Field(min_length=1, max_length=64)], Annotated[str, Field(max_length=500)]] = Field(
        default_factory=dict, max_length=20
    )


class UIProvenanceMetadata(AgentUIContractModel):
    metric_definition: str = Field(min_length=1, max_length=500)
    time_window: UIAnalyticsTimeWindow
    scope_label: str = Field(min_length=1, max_length=200)
    scope_clipped: bool
    scope_clip_reason: str | None = Field(default=None, min_length=1, max_length=500)
    verify_route: UIVerifyRoute

    @model_validator(mode="after")
    def validate_clip_reason(self) -> Self:
        if self.scope_clipped != (self.scope_clip_reason is not None):
            raise ValueError("scope_clip_reason is required exactly when scope_clipped is true")
        return self


class ChartSeries(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    role: Literal["primary", "comparison"]
    comparison_kind: Literal["previous_period", "year_over_year", "segment"] | None = None
    values: list[AgentUIValue] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_role_and_comparison(self) -> Self:
        if (self.role == "comparison") != (self.comparison_kind is not None):
            raise ValueError("comparison_kind is required exactly for comparison series")
        return self


class ChartCategory(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"drilldown_action_id": None}

    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    drilldown_action_id: str | None = Field(default=None, min_length=1, max_length=128)


class ChartPoint(AgentUIContractModel):
    key: str = Field(min_length=10, max_length=10)
    label: str = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_point_key(self) -> Self:
        _parse_iso_date(self.key, "points[].key")
        return self


class DrilldownTemplate(AgentUIContractModel):
    label: str = Field(min_length=1, max_length=200)
    dimension: str = Field(min_length=1, max_length=128)


class ChartHeaderBadge(AgentUIContractModel):
    label: str = Field(min_length=1, max_length=64)
    tone: Literal["neutral", "brand", "success", "warning", "danger"] = "neutral"
    dot: bool = False


class ChartFunnelStep(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    count: int = Field(ge=0)
    display: str = Field(min_length=1, max_length=64)
    step_rate: float = Field(ge=0.0, le=100.0)
    overall_rate: float = Field(ge=0.0, le=100.0)
    dropoff_count: int = Field(ge=0)
    is_terminal: bool = False
    terminal_polarity: Literal["positive", "negative"] | None = None


class ChartSnapshotMeta(AgentUIContractModel):
    snapshot_start_date: str | None = Field(default=None, min_length=10, max_length=10)
    pre_snapshot_count: int = Field(default=0, ge=0)
    current_bucket_index: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_snapshot_start_date(self) -> Self:
        if self.snapshot_start_date is not None:
            _parse_iso_date(self.snapshot_start_date, "snapshot_meta.snapshot_start_date")
        return self


class ChartDashboardSaveSpec(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "config": None,
        "disabled_reason": None,
    }

    saveable: bool
    default_title: str = Field(min_length=1, max_length=120)
    config: DashboardWidgetConfig | None = None
    disabled_reason: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_save_spec(self) -> Self:
        if self.saveable and self.config is None:
            raise ValueError("saveable dashboard_save requires config")
        if self.saveable and self.disabled_reason is not None:
            raise ValueError("saveable dashboard_save must not set disabled_reason")
        if not self.saveable and self.disabled_reason is None:
            raise ValueError("unsaveable dashboard_save requires disabled_reason")
        return self


class ChartBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "unit": None,
        "drilldown_action_template": None,
        "stacked": False,
        "target_value": None,
        "target_display": None,
        "target_label": None,
        "header_badge": None,
        "bucket_tones": None,
        "funnel_steps": None,
        "snapshot_meta": None,
        "dashboard_save": None,
    }

    type: Literal["chart"]
    chart_type: Literal["bar", "line", "donut", "funnel", "horizontal_bar"]
    title: str = Field(min_length=1, max_length=200)
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    series: list[ChartSeries] = Field(min_length=1, max_length=8)
    categories: list[ChartCategory] | None = None
    points: list[ChartPoint] | None = None
    drilldown_action_template: DrilldownTemplate | None = None
    stacked: bool = False
    target_value: float | None = Field(default=None, ge=0)
    target_display: str | None = Field(default=None, min_length=1, max_length=64)
    target_label: str | None = Field(default=None, min_length=1, max_length=40)
    header_badge: ChartHeaderBadge | None = None
    bucket_tones: list[Literal["neutral", "brand", "success", "warning", "danger"]] | None = Field(
        default=None, min_length=1, max_length=50
    )
    funnel_steps: list[ChartFunnelStep] | None = Field(default=None, min_length=1, max_length=8)
    snapshot_meta: ChartSnapshotMeta | None = None
    dashboard_save: ChartDashboardSaveSpec | None = None
    provenance: UIProvenanceMetadata

    @model_validator(mode="after")
    def validate_chart_shape(self) -> Self:
        primary_indices = [idx for idx, item in enumerate(self.series) if item.role == "primary"]
        if primary_indices != [0]:
            raise ValueError("chart series must have exactly one primary series at index 0")
        if self.chart_type in {"donut", "funnel"} and len(self.series) != 1:
            raise ValueError(f"{self.chart_type} chart must have exactly one series")
        series_keys = [item.key for item in self.series]
        if len(series_keys) != len(set(series_keys)):
            raise ValueError("chart series keys must be unique")

        if (self.target_value is None) != (self.target_display is None):
            raise ValueError("target_display is required exactly when target_value is set")
        if self.target_label is not None and self.target_value is None:
            raise ValueError("target_label requires target_value")

        start_date = _parse_iso_date(self.provenance.time_window.start, "provenance.time_window.start")
        end_date = _parse_iso_date(self.provenance.time_window.end, "provenance.time_window.end")
        max_span = 730 if self.chart_type == "line" else 366
        if (end_date - start_date).days > max_span:
            raise ValueError(f"{self.chart_type} chart provenance time_window exceeds {max_span} days")

        if self.chart_type == "line":
            if self.categories is not None:
                raise ValueError("line chart must not include categories")
            if not self.points or len(self.points) > 100:
                raise ValueError("line chart requires 1 to 100 points")
            point_dates = [_parse_iso_date(point.key, "points[].key") for point in self.points]
            if any(point_dates[i] >= point_dates[i + 1] for i in range(len(point_dates) - 1)):
                raise ValueError("line chart points must be strictly ascending and unique")
            axis_len = len(self.points)
        else:
            if self.points is not None:
                raise ValueError(f"{self.chart_type} chart must not include points")
            max_categories = {"bar": 50, "horizontal_bar": 50, "donut": 6, "funnel": 8}[self.chart_type]
            if not self.categories or len(self.categories) > max_categories:
                raise ValueError(f"{self.chart_type} chart requires 1 to {max_categories} categories")
            category_keys = [cat.key for cat in self.categories]
            if len(category_keys) != len(set(category_keys)):
                raise ValueError("chart category keys must be unique")
            if self.drilldown_action_template is None and any(
                cat.drilldown_action_id is not None for cat in self.categories
            ):
                raise ValueError("drilldown_action_id requires drilldown_action_template")
            axis_len = len(self.categories)

        if self.bucket_tones is not None and len(self.bucket_tones) != axis_len:
            raise ValueError("bucket_tones length must match categories or points length")
        if self.funnel_steps is not None:
            if self.chart_type != "funnel":
                raise ValueError("funnel_steps is only valid for funnel charts")
            if len(self.funnel_steps) != axis_len:
                raise ValueError("funnel_steps length must match funnel categories length")

        if any(len(item.values) != axis_len for item in self.series):
            raise ValueError("each chart series values length must match categories or points length")
        return self

class AnalysisContextItem(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    target: Literal["filter", "dimension", "time_window", "metric"]
    label: str = Field(min_length=1, max_length=50)
    display: str = Field(min_length=1, max_length=200)
    origin: Literal["inherited", "current"]


class AnalysisContextBlock(AgentUIBlockBase):
    type: Literal["analysis_context"]
    context_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=200)
    items: list[AnalysisContextItem] = Field(min_length=1, max_length=12)


class TableBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"provenance": None}

    type: Literal["table"]
    columns: list[TableColumn] = Field(min_length=1, max_length=20)
    rows: list[TableRow] = Field(default_factory=list, max_length=100)
    caption: str | None = Field(default=None, max_length=200)
    provenance: UIProvenanceMetadata | None = None

    @model_validator(mode="after")
    def validate_table_shape(self) -> Self:
        column_keys = [column.key for column in self.columns]
        if len(column_keys) != len(set(column_keys)):
            raise ValueError("table column keys must be unique")
        allowed_keys = set(column_keys)
        for row in self.rows:
            if any(cell.column_key not in allowed_keys for cell in row.cells):
                raise ValueError("table row references an unknown column_key")
        return self


class TimelineItem(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)
    occurred_at: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    actor: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=128)


class TimelineBlock(AgentUIBlockBase):
    type: Literal["timeline"]
    items: list[TimelineItem] = Field(default_factory=list, max_length=100)


ProcessItemStatus: TypeAlias = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "WAITING",
    "FAILED",
    "CANCELLED",
    "SKIPPED",
]


class ProcessItemCall(AgentUIContractModel):
    """One executed call under a process step: counts and server-authored words, never result rows."""

    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "source": "",
        "conditions": [],
        "elapsed_ms": None,
        "hits": None,
        "empty": False,
        "truncated": False,
        "scope_clipped": False,
        "scope_clip_reason": None,
        "retried": False,
        "error_code": None,
        "error_message": None,
    }

    tool: str = Field(min_length=1, max_length=64)
    source: str = Field(default="", max_length=120)
    conditions: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=8)
    status: Literal["RUNNING", "COMPLETED", "FAILED", "REJECTED", "CANCELLED"]
    elapsed_ms: int | None = Field(default=None, ge=0)
    hits: int | None = Field(default=None, ge=0)
    empty: bool = False
    truncated: bool = False
    scope_clipped: bool = False
    scope_clip_reason: str | None = Field(default=None, max_length=200)
    retried: bool = False
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=300)


class ProcessItem(AgentUIContractModel):
    # ``model_ms`` is a duration, not a pydantic model field prefix.
    model_config = ConfigDict(extra="forbid", strict=True, protected_namespaces=())

    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "elapsed_ms": None,
        "clipped": False,
        "calls": [],
        "model_ms": None,
        "rejected": False,
    }

    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    title: str = Field(min_length=1, max_length=200)
    status: ProcessItemStatus
    description: str | None = Field(default=None, max_length=2_000)
    elapsed_ms: int | None = Field(default=None, ge=0)
    # Legacy flag written before step calls existed: it always meant "the result was truncated".
    clipped: bool = False
    calls: list[ProcessItemCall] = Field(default_factory=list, max_length=4)
    model_ms: int | None = Field(default=None, ge=0)
    rejected: bool = False


class ProcessBlock(AgentUIBlockBase):
    """Compact execution-process projection; distinct from business timelines."""

    _omit_unused_extensions: ClassVar[dict[str, object]] = {"summary": None, "elapsed_ms": None}

    type: Literal["process"]
    title: str = Field(min_length=1, max_length=200)
    items: list[ProcessItem] = Field(min_length=1, max_length=20)
    summary: str | None = Field(default=None, max_length=200)
    elapsed_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_unique_item_keys(self) -> Self:
        keys = [item.key for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("process item keys must be unique")
        return self


class AgentUIMetric(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    value: AgentUIValue
    change: AgentUIValue | None = None


class MetricGroupBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"provenance": None}

    type: Literal["metric_group"]
    metrics: list[AgentUIMetric] = Field(min_length=1, max_length=12)
    provenance: UIProvenanceMetadata | None = None


class NoticeBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"code": None, "actions": []}

    type: Literal["notice"]
    tone: Literal["info", "success", "warning"]
    title: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=10000)
    code: Literal["PROPOSAL_UNAVAILABLE"] | None = None
    # Server-issued read-only follow-ups rendered under the notice; never a main interaction.
    actions: list[AgentUIAction] = Field(default_factory=list, max_length=3)


class ErrorBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"actions": []}

    type: Literal["error"]
    code: AgentErrorCode
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)
    retryable: bool
    trace_id: str | None = Field(default=None, min_length=1, max_length=128)
    actions: list[AgentUIAction] = Field(default_factory=list, max_length=3)


class InteractionOption(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"depends_on_value": None}

    value: str = Field(min_length=1, max_length=500)
    label: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    group: str | None = Field(default=None, max_length=40)
    disabled: bool = False
    depends_on_value: str | None = Field(default=None, min_length=1, max_length=500)


class InteractionField(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "source_label": None,
        "depends_on_key": None,
        "error_message": None,
        "suggestions": [],
        "read_only": False,
        "group": None,
    }
    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=200)
    field_type: Literal["text", "textarea", "number", "date", "datetime", "select", "multi_select", "boolean"]
    required: bool = False
    placeholder: str | None = Field(default=None, max_length=200)
    default_value: JsonValue = None
    min_length: int | None = Field(default=None, ge=0, le=10000)
    max_length: int | None = Field(default=None, ge=1, le=10000)
    minimum: float | None = None
    maximum: float | None = None
    options: list[InteractionOption] = Field(default_factory=list, max_length=50)
    # Provenance tag for a prefilled value, e.g. "来自原文"; display-only.
    source_label: str | None = Field(default=None, max_length=40)
    depends_on_key: str | None = Field(default=None, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    error_message: str | None = Field(default=None, min_length=1, max_length=500)
    # Server-offered one-tap values for a text field (e.g. 生产环境 / 测试环境); tapping only fills the field.
    suggestions: list[str] = Field(default_factory=list, max_length=8)
    read_only: bool = False
    # Title of the fold an optional field renders under; folding is display-only, its value is still submitted.
    group: str | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_field_constraints(self) -> Self:
        if self.min_length is not None and self.max_length is not None and self.min_length > self.max_length:
            raise ValueError("min_length cannot exceed max_length")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum")
        if self.field_type in {"select", "multi_select"} and not self.options:
            raise ValueError("select fields require options")
        if self.field_type not in {"select", "multi_select"} and self.options:
            raise ValueError("options are only valid for select fields")
        if self.depends_on_key is not None and self.field_type not in {"select", "multi_select"}:
            raise ValueError("depends_on_key is only valid for select fields")
        if self.depends_on_key is None and any(option.depends_on_value is not None for option in self.options):
            raise ValueError("dependent options require depends_on_key")
        if len({option.value for option in self.options}) != len(self.options):
            raise ValueError("interaction field option values must be unique")
        if self.field_type in {"text", "textarea"} and (self.min_length is None or self.max_length is None):
            raise ValueError("text fields require min_length and max_length")
        if self.field_type == "number" and (self.minimum is None or self.maximum is None):
            raise ValueError("number fields require minimum and maximum")
        return self


class InteractionConfirmationFact(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"previous_value": None}

    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=10_000)
    group: Literal["write", "activity_kind", "context", "score"] = "write"
    status_label: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=1000)
    options: list[InteractionOption] = Field(default_factory=list, max_length=10)
    # What this row showed before the owner's last edit. Only a row that edit moved carries it; the card
    # then groups the moved rows below the unchanged ones and strikes the old value through.
    previous_value: str | None = Field(default=None, min_length=1, max_length=10_000)


class OpenFollowUpDispositionCardItem(AgentUIContractModel):
    item_id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=255)
    owner_line: str | None = Field(default=None, max_length=300)
    related: bool = False
    evidence_quote: str | None = Field(default=None, max_length=255)
    evidence_reason: str | None = Field(default=None, max_length=500)
    state: Literal["current", "waiting", "complete", "hold", "skip", "failed", "unknown"]
    result_title: str | None = Field(default=None, max_length=80)
    result_message: str | None = Field(default=None, max_length=500)


# Secondary commands are closed: one per surface, never a second primary action.
_CONFIRMATION_SECONDARY_ACTION = "request_edit"
_DISPOSITION_SECONDARY_ACTION = "suppress_week"
_CANCEL_REASON_VALUES = frozenset({"wrong_customer", "wrong_content", "should_not_record", "other"})
_CANCELLABLE_FORM_ACTIONS = frozenset({"create_opportunity_proposal", "edit_confirmation"})


@cache
def _cancellable_form_actions() -> frozenset[str]:
    """Fixed form actions plus every direct-create entity form the Capability Registry declares."""
    # Imported lazily: the registry pulls in the assistant forms, which build on these UI schemas.
    from app.services.assistant.capability_registry import ENTITIES

    return _CANCELLABLE_FORM_ACTIONS | {entry.business_action for entry in ENTITIES.values()}


class InteractionBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "secondary_action": None,
        "cancel_reasons": [],
        "disposition_visible_count": None,
        "subject": None,
        "form_revision": None,
        "gate_stage": None,
    }

    type: Literal["interaction"]
    interaction_id: str = Field(min_length=1, max_length=128)
    interaction_type: Literal["choice", "form", "confirmation", "text_input"]
    business_action: str | None = Field(default=None, min_length=1, max_length=128)
    allow_cancel: bool = False
    presentation: Literal["COMPACT_TASK_COMPLETION", "OPEN_FOLLOW_UP_DISPOSITION"] | None = None
    disposition_items: list[OpenFollowUpDispositionCardItem] = Field(default_factory=list, max_length=100)
    state: Literal["ACTIVE", "SUBMITTED", "EXPIRED", "CANCELLED", "READ_ONLY"]
    prompt: str = Field(min_length=1, max_length=10000)
    # The customer an entity form saves into, rendered as the customer line under the title.
    subject: EntityRef | None = None
    hint: str | None = Field(default=None, max_length=400)
    fields: list[InteractionField] = Field(default_factory=list, max_length=20)
    facts: list[InteractionConfirmationFact] = Field(default_factory=list, max_length=20)
    options: list[InteractionOption] = Field(default_factory=list, max_length=100)
    selection_mode: Literal["single", "multiple"] | None = None
    min_selections: int | None = Field(default=None, ge=0, le=100)
    max_selections: int | None = Field(default=None, ge=1, le=100)
    allow_blank: bool | None = None
    submit_on_select: bool = False
    submit_label: str = Field(default="提交", min_length=1, max_length=200)
    submit_action_id: str | None = Field(min_length=1, max_length=128)
    submitted_values: dict[str, JsonValue] | None = None
    secondary_action: InteractionOption | None = None
    cancel_reasons: list[InteractionOption] = Field(default_factory=list, max_length=4)
    # How many disposition rows start expanded; the rest stay behind one summary row.
    disposition_visible_count: int | None = Field(default=None, ge=1, le=100)
    # Active activity confirmation only: echoed by revise_confirmation_metadata to edit metadata in place.
    form_revision: int | None = Field(default=None, ge=0)
    # collect_field only: which of the dual gates (s05) asked; the client badges the two differently.
    gate_stage: Literal["quality", "next_action"] | None = None

    @model_validator(mode="after")
    def validate_interaction_shape(self) -> Self:
        if self.gate_stage is not None and self.business_action != "collect_field":
            raise ValueError("gate_stage is only valid on collect_field")
        if self.state == "ACTIVE" and self.submit_action_id is None:
            raise ValueError("active interaction requires submit_action_id")
        if self.state != "ACTIVE" and self.submit_action_id is not None:
            raise ValueError("non-active interaction cannot expose submit_action_id")
        if self.allow_cancel and not (
            (self.business_action == "provide_follow_up_content" and self.interaction_type in {"text_input", "form"})
            or (self.business_action in _cancellable_form_actions() and self.interaction_type == "form")
        ):
            raise ValueError("cancellation is only available for follow-up content input and assistant forms")
        if len({option.value for option in self.options}) != len(self.options):
            raise ValueError("interaction option values must be unique")
        if (
            self.min_selections is not None
            and self.max_selections is not None
            and self.min_selections > self.max_selections
        ):
            raise ValueError("min_selections cannot exceed max_selections")
        if self.presentation == "COMPACT_TASK_COMPLETION" and (
            self.interaction_type != "choice"
            or self.selection_mode != "single"
            or self.min_selections != 1
            or self.max_selections != 1
            or not self.submit_on_select
            or len(self.options) != 1
            or self.disposition_items
        ):
            raise ValueError("compact task completion requires one submit-on-select choice")
        if self.presentation == "OPEN_FOLLOW_UP_DISPOSITION":
            # Previously persisted cards may still describe the old three-way
            # decision, but may never expose it as an active interaction.
            archived_legacy = (
                self.state != "ACTIVE"
                and self.selection_mode == "single"
                and self.min_selections == self.max_selections == 1
                and len(self.options) <= 50
            )
            batch = (
                self.selection_mode == "multiple"
                and self.min_selections == 0
                and self.max_selections == len(self.options)
                and [option.value for option in self.options] == [item.item_id for item in self.disposition_items]
            )
            if (
                self.interaction_type != "choice"
                or not (batch or archived_legacy)
                or self.submit_on_select
                or not self.disposition_items
            ):
                raise ValueError("open follow-up disposition requires one optional checkbox per frozen task")
        else:
            if self.disposition_items or self.disposition_visible_count is not None:
                raise ValueError("disposition items and link require the open follow-up presentation")
            if len(self.options) > 50 or (self.max_selections is not None and self.max_selections > 50):
                raise ValueError("generic interactions support at most 50 options")

        if self.interaction_type == "choice":
            if (
                self.fields
                or not self.options
                or self.selection_mode is None
                or self.min_selections is None
                or self.max_selections is None
                or self.allow_blank is not None
            ):
                raise ValueError("choice interaction requires options, selection_mode, and selection bounds only")
            if self.max_selections > len(self.options):
                raise ValueError("max_selections cannot exceed option count")
            if self.selection_mode == "single" and self.max_selections != 1:
                raise ValueError("single choice requires max_selections=1")
        elif self.interaction_type == "form":
            if (
                not self.fields
                or self.options
                or self.selection_mode is not None
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is not None
            ):
                raise ValueError("form interaction requires fields and no top-level choice constraints")
        elif self.interaction_type == "confirmation":
            option_values = {option.value for option in self.options}
            if (
                self.fields
                or len(self.options) != 2
                or self.selection_mode != "single"
                or option_values != {"confirm", "cancel"}
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is not None
            ):
                raise ValueError("confirmation requires exactly one confirm and one cancel option")
        elif self.interaction_type == "text_input":
            valid_text_field = len(self.fields) == 1 and self.fields[0].field_type in {"text", "textarea"}
            field = self.fields[0] if valid_text_field else None
            if (
                not valid_text_field
                or field is None
                or field.min_length is None
                or field.max_length is None
                or self.options
                or self.selection_mode is not None
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is None
            ):
                raise ValueError("text_input requires one bounded text field and allow_blank")
            if not self.allow_blank and field.min_length == 0:
                raise ValueError("non-blank text_input requires min_length greater than zero")
        if self.submit_on_select:
            if self.interaction_type == "choice":
                valid_submit_shape = (
                    self.selection_mode == "single" and self.min_selections == 1 and self.max_selections == 1
                )
            elif self.interaction_type == "confirmation":
                # A confirmation is intrinsically a single binary decision; it
                # does not need the generic choice selection bounds.
                valid_submit_shape = self.selection_mode == "single"
            else:
                valid_submit_shape = False
            if not valid_submit_shape:
                raise ValueError("submit_on_select requires an exact single-choice interaction")
        if self.facts and self.interaction_type != "confirmation":
            raise ValueError("facts are only valid for confirmation interactions")
        if self.secondary_action is not None:
            expected = (
                _CONFIRMATION_SECONDARY_ACTION
                if self.interaction_type == "confirmation"
                else _DISPOSITION_SECONDARY_ACTION
                if self.presentation == "OPEN_FOLLOW_UP_DISPOSITION"
                else None
            )
            if self.state != "ACTIVE" or self.secondary_action.value != expected:
                raise ValueError("secondary_action is limited to confirmation edit and disposition weekly suppression")
        if self.cancel_reasons:
            values = [reason.value for reason in self.cancel_reasons]
            if (
                self.interaction_type != "confirmation"
                or self.state != "ACTIVE"
                or len(set(values)) != len(values)
                or not set(values) <= _CANCEL_REASON_VALUES
            ):
                raise ValueError("cancel_reasons are unique closed reasons on an active confirmation")
        return self


class ActionResultBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"subject": None, "hint": None}

    type: Literal["action_result"]
    action_id: str = Field(min_length=1, max_length=128)
    status: Literal["SUCCESS", "FAILED", "CANCELLED"]
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)
    entity_ref: EntityRef | None = None
    # The owning customer; its name on the customer line links to the customer page.
    subject: EntityRef | None = None
    # A short follow-up note folded into the result instead of a second display block.
    hint: str | None = Field(default=None, min_length=1, max_length=400)


class PaginationBlock(AgentUIBlockBase):
    type: Literal["pagination"]
    result_set_id: str = Field(min_length=1, max_length=128)
    range_start: int = Field(ge=1)
    range_end: int = Field(ge=1)
    total: int | None = Field(default=None, ge=0)
    previous_action_id: str | None = Field(default=None, min_length=1, max_length=128)
    next_action_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.range_end < self.range_start:
            raise ValueError("range_end cannot be less than range_start")
        if self.total is not None and self.range_end > self.total:
            raise ValueError("range_end cannot exceed total")
        return self


CompositePart: TypeAlias = Annotated[
    TextBlock
    | EntityListBlock
    | EntityCardBlock
    | TableBlock
    | TimelineBlock
    | MetricGroupBlock
    | ChartBlock
    | NoticeBlock
    | ErrorBlock
    | ActionResultBlock
    | PaginationBlock,
    Field(discriminator="type"),
]


class CompositeBlock(AgentUIBlockBase):
    """One display slot holding several read-only parts; never interaction or process."""

    type: Literal["composite"]
    blocks: list[CompositePart] = Field(min_length=2, max_length=28)


AgentUIBlock: TypeAlias = Annotated[
    TextBlock
    | EntityListBlock
    | EntityCardBlock
    | TableBlock
    | TimelineBlock
    | ProcessBlock
    | MetricGroupBlock
    | ChartBlock
    | AnalysisContextBlock
    | NoticeBlock
    | ErrorBlock
    | InteractionBlock
    | ActionResultBlock
    | PaginationBlock
    | CompositeBlock,
    Field(discriminator="type"),
]


class TurnUIPlan(AgentUIContractModel):
    """Optional model-proposed display plan; each raw block is validated on projection."""

    capability: str | None = Field(default=None, min_length=1, max_length=64)
    blocks: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=30)


class AgentUIMetadata(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"analysis_context_chips": None}

    display: AgentUIMessageDisplay = "MESSAGE"
    route: Literal["QUERY", "WORKFLOW", "CLARIFY", "CHITCHAT"] | None = None
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)
    accessibility_label: str | None = Field(default=None, max_length=10000)
    analysis_context_chips: list[AnalysisContextItem] | None = Field(default=None, max_length=12)


class AgentUIEnvelope(AgentUIContractModel):
    schema_version: Literal["crm.agent.ui.v1"]
    message_id: int = Field(gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    role: Literal["user", "assistant", "system"]
    state: Literal["streaming", "final", "failed"]
    blocks: list[AgentUIBlock] = Field(max_length=30)
    suggested_actions: list[AgentUIAction] = Field(default_factory=list, max_length=10)
    metadata: AgentUIMetadata

    @model_validator(mode="after")
    def require_unique_ids(self) -> Self:
        block_ids = [block.id for block in self.blocks]
        block_ids.extend(part.id for block in self.blocks if isinstance(block, CompositeBlock) for part in block.blocks)
        if len(block_ids) != len(set(block_ids)):
            raise ValueError("block ids must be unique within an envelope")
        context_indices = [idx for idx, block in enumerate(self.blocks) if isinstance(block, AnalysisContextBlock)]
        if len(context_indices) > 1 or (context_indices and context_indices[0] != 0):
            raise ValueError("at most one analysis_context block is allowed and it must be first")
        action_ids = [action.action_id for action in self.suggested_actions]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("suggested action ids must be unique within an envelope")
        return self


class AppendTextOperation(AgentUIContractModel):
    op: Literal["append_text"]
    block_id: str = Field(min_length=1, max_length=128)
    delta: str = Field(min_length=1, max_length=10000)


class UpsertBlockOperation(AgentUIContractModel):
    """Replace one temporary block projection with its latest typed snapshot."""

    op: Literal["upsert_block"]
    block: AgentUIBlock


AgentUIStreamOperation: TypeAlias = Annotated[
    AppendTextOperation | UpsertBlockOperation,
    Field(discriminator="op"),
]


class AgentUIDeltaStreamEvent(AgentUIContractModel):
    event: Literal["agent_ui"]
    phase: Literal["delta"]
    message_id: int | None = Field(default=None, gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1)
    operations: list[AgentUIStreamOperation] = Field(min_length=1, max_length=100)


class AgentUIFinalStreamEvent(AgentUIContractModel):
    event: Literal["agent_ui"]
    phase: Literal["final"]
    message_id: int = Field(gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1)
    message: AgentUIEnvelope

    @model_validator(mode="after")
    def validate_authoritative_message(self) -> Self:
        if self.message.state != "final":
            raise ValueError("final stream message must have final state")
        if self.message.message_id != self.message_id or self.message.turn_id != self.turn_id:
            raise ValueError("final stream identity must match message envelope")
        return self


class AgentTransportErrorEvent(AgentUIContractModel):
    event: Literal["transport_error"]
    code: AgentErrorCode
    message: str = Field(min_length=1, max_length=10000)
    retryable: bool
    session_id: int | None = Field(default=None, gt=0)
    status_code: int | None = Field(default=None, ge=400, le=599)


AgentUIStreamEvent: TypeAlias = Annotated[
    AgentUIDeltaStreamEvent | AgentUIFinalStreamEvent,
    Field(discriminator="phase"),
]


class TextAgentInput(AgentUIContractModel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=10000)

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text cannot be blank")
        return value


class InteractionSubmissionInput(AgentUIContractModel):
    type: Literal["interaction_submission"]
    action_id: str = Field(min_length=1, max_length=128)
    values: JsonDict


class EntityActionInput(AgentUIContractModel):
    type: Literal["entity_action"]
    action_id: str = Field(min_length=1, max_length=128)


AgentChatInput: TypeAlias = Annotated[
    TextAgentInput | InteractionSubmissionInput | EntityActionInput,
    Field(discriminator="type"),
]


class AgentChatRequest(AgentUIContractModel):
    session_id: int | None = Field(default=None, gt=0)
    session_key: str | None = Field(default=None, min_length=1, max_length=64)
    client_request_id: UUID = Field(strict=False)
    input: AgentChatInput
