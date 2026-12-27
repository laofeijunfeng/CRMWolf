"""Stable contracts for model-planned, deterministically executed CRM queries."""

from __future__ import annotations

from datetime import date  # noqa: TC003 -- Pydantic resolves annotations at runtime.
from decimal import Decimal  # noqa: TC003 -- Pydantic resolves annotations at runtime.
from typing import TYPE_CHECKING, Annotated, ClassVar, Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, model_validator
from pydantic_core import core_schema

if TYPE_CHECKING:
    from pydantic import GetCoreSchemaHandler
    from pydantic_core.core_schema import CoreSchema, SerializerFunctionWrapHandler

JsonDict: TypeAlias = dict[str, JsonValue]
CRMResource: TypeAlias = Literal[
    "customer",
    "contact",
    "customer_activity",
    "deployment_info",
    "follow_up_task",
    "completed_work",
    "opportunity",
    "contract",
    "payment_plan",
    "payment",
    "invoice",
    "license",
    "lead",
    "sales_commitment",
    "approval",
    "product",
    "business_journey",
    "invoice_title",
]
CRMFilterOperator: TypeAlias = Literal[
    "eq",
    "neq",
    "in",
    "not_in",
    "contains",
    "gte",
    "lte",
    "between",
    "is_null",
]
CRMMetricOperator: TypeAlias = Literal["count", "sum", "avg", "min", "max"]
AnalyticsTimeGrain: TypeAlias = Literal["day", "week", "month", "quarter", "year"]
AnalyticsComparePeriod: TypeAlias = Literal["mom", "yoy", "qoq", "previous_period"]
AnalyticsChartHint: TypeAlias = Literal["bar", "line", "donut", "funnel", "auto"]
AnalyticsValueFormat: TypeAlias = Literal["money", "number", "decimal", "ratio"]
AnalyticsComparisonKind: TypeAlias = Literal["previous_period", "year_over_year", "segment"]

# ADR 0010: one aggregate covers at most a year, or two years for a monthly trend.
MAX_ANALYTICS_SPAN_DAYS = 366
MAX_MONTHLY_TREND_SPAN_DAYS = 730
QueryWarningCode: TypeAlias = Literal[
    "RESULT_TRUNCATED",
    "PROJECTION_PRUNED",
    "PARTIAL_RESULT",
    "STALE_DATA",
    "CUSTOMER_INTELLIGENCE_DEGRADED",
]
QueryErrorCode: TypeAlias = Literal[
    "QUERY_INVALID",
    "QUERY_UNSUPPORTED",
    "QUERY_EMPTY",
    "PERMISSION_DENIED",
    "QUERY_LIMIT_EXCEEDED",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "MODEL_OUTPUT_INVALID",
    "INTERNAL_ERROR",
]


class LegacyCompatibleModel(BaseModel):
    """Omit only opted-in, unused UI extensions from the wire payload."""

    _omit_unused_extensions: ClassVar[dict[str, object]] = {}

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: type[BaseModel], handler: GetCoreSchemaHandler) -> CoreSchema:
        schema = handler(source_type)
        if not cls._omit_unused_extensions:
            return schema
        # No return_schema: keep the model's typed fields in serialization-mode OpenAPI.
        serializer = core_schema.wrap_serializer_function_ser_schema(cls._serialize_optional_extensions)
        return {**schema, "serialization": serializer}

    def _serialize_optional_extensions(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        payload: dict[str, object] = handler(self)
        for key, unused in self._omit_unused_extensions.items():
            if getattr(self, key) == unused:
                payload.pop(key, None)
        return payload


class QueryContractModel(LegacyCompatibleModel):
    """Closed-world base for contracts shared across planner and executor."""

    model_config = ConfigDict(extra="forbid", strict=True)


class EntityRef(QueryContractModel):
    """Server-issued reference to a CRM entity visible in a result set."""

    _omit_unused_extensions: ClassVar[dict[str, object]] = {"attributes": None}

    ref_id: str = Field(min_length=1, max_length=128)
    resource: CRMResource
    public_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=200)
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)
    attributes: JsonDict | None = None


class CRMFilter(QueryContractModel):
    """One catalog-validated predicate; never an HTTP, SQL, or ORM fragment."""

    field: str = Field(min_length=1, max_length=128)
    operator: CRMFilterOperator
    value: JsonValue


class CRMSort(QueryContractModel):
    """One catalog-validated deterministic sort."""

    field: str = Field(min_length=1, max_length=128)
    direction: Literal["asc", "desc"]


class CRMMetric(QueryContractModel):
    """One catalog-validated aggregate requested by the planner."""

    key: str = Field(min_length=1, max_length=128)
    operator: CRMMetricOperator
    field: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def require_field_for_value_aggregates(self) -> Self:
        if self.operator != "count" and self.field is None:
            raise ValueError(f"{self.operator} metric requires field")
        return self


class CRMQuerySpec(QueryContractModel):
    """The only contract accepted by the deterministic CRM query executor."""

    resource: CRMResource
    projection: list[str] = Field(min_length=1, max_length=50)
    filters: list[CRMFilter] = Field(default_factory=list, max_length=50)
    sorts: list[CRMSort] = Field(default_factory=list, max_length=10)
    metrics: list[CRMMetric] = Field(default_factory=list, max_length=20)
    group_by: list[str] = Field(default_factory=list, max_length=10)
    scope: Literal["accessible", "mine", "team"] = "accessible"
    page_size: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=2048)
    time_grain: AnalyticsTimeGrain | None = None
    time_field: str | None = Field(default=None, min_length=1, max_length=128)
    compare_period: AnalyticsComparePeriod | None = None
    top_n: int | None = Field(default=None, ge=1, le=50)
    chart_hint: AnalyticsChartHint | None = None

    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "time_grain": None,
        "time_field": None,
        "compare_period": None,
        "top_n": None,
        "chart_hint": None,
    }


class GroundedFact(QueryContractModel):
    """A user-visible fact tied to a deterministic or cited source."""

    # ``completed_work`` is a closed, server-owned HTTP contract and permits
    # fact ids up to 512 characters and titles up to 500 characters. Keep the
    # normalized query contract at the same boundary: rejecting a valid
    # returned fact here incorrectly turns an upstream data-shape problem
    # into a QuerySpec correction.
    fact_id: str = Field(min_length=1, max_length=512)
    label: str = Field(min_length=1, max_length=500)
    value: JsonValue
    source: Literal["CRM_API", "CUSTOMER_INTELLIGENCE", "DERIVED"]
    source_ref: str | None = Field(default=None, min_length=1, max_length=512)
    entity_ref: EntityRef | None = None


class QueryWarning(QueryContractModel):
    """Non-fatal degradation attached to an otherwise usable query result."""

    code: QueryWarningCode
    message: str = Field(min_length=1, max_length=1000)
    resource: CRMResource | None = None


class QueryError(QueryContractModel):
    """Stable query failure payload, distinct from empty and partial results."""

    code: QueryErrorCode
    message: str = Field(min_length=1, max_length=1000)
    retryable: bool
    field: str | None = Field(default=None, min_length=1, max_length=128)
    operator: CRMFilterOperator | None = None


class AnalyticsTimeWindow(QueryContractModel):
    """Closed date range an aggregate was computed over."""

    start: date
    end: date
    grain: AnalyticsTimeGrain
    label: str = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def bounded_span(self) -> Self:
        if self.end < self.start:
            raise ValueError("time window end must not be before start")
        limit = MAX_MONTHLY_TREND_SPAN_DAYS if self.grain == "month" else MAX_ANALYTICS_SPAN_DAYS
        if (self.end - self.start).days > limit:
            raise ValueError(f"time window exceeds {limit} days")
        return self


class VerifyRoute(QueryContractModel):
    """Registered list route that reproduces the number with the same filters."""

    name: str = Field(min_length=1, max_length=128)
    query: dict[Annotated[str, Field(min_length=1, max_length=64)], Annotated[str, Field(max_length=500)]] = Field(
        default_factory=dict, max_length=20
    )


class ProvenanceMetadata(QueryContractModel):
    """Where an aggregate came from: definition, window, scope and how to verify it."""

    metric_definition: str = Field(min_length=1, max_length=500)
    time_window: AnalyticsTimeWindow | None
    scope_label: str = Field(min_length=1, max_length=200)
    scope_clipped: bool
    scope_clip_reason: str | None = Field(default=None, min_length=1, max_length=500)
    verify_route: VerifyRoute

    @model_validator(mode="after")
    def clip_reason_only_when_clipped(self) -> Self:
        if self.scope_clipped != (self.scope_clip_reason is not None):
            raise ValueError("scope_clip_reason is required exactly when scope_clipped is true")
        return self


class CRMQueryResult(QueryContractModel):
    """Normalized deterministic output consumed by answer and UI composition."""

    query_id: str = Field(min_length=1, max_length=128)
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)
    resource: CRMResource
    status: Literal["SUCCESS", "EMPTY", "PARTIAL"]
    executed_query: CRMQuerySpec | None = None
    rows: list[JsonDict] = Field(default_factory=list, max_length=100)
    entity_refs: list[EntityRef] = Field(default_factory=list, max_length=100)
    total: int | None = Field(default=None, ge=0)
    next_cursor: str | None = Field(default=None, min_length=1, max_length=2048)
    applied_filters: list[CRMFilter] = Field(default_factory=list, max_length=50)
    applied_sorts: list[CRMSort] = Field(default_factory=list, max_length=10)
    facts: list[GroundedFact] = Field(default_factory=list, max_length=200)
    warnings: list[QueryWarning] = Field(default_factory=list, max_length=20)
    # 口径、周期、范围与核对入口 (CRM-305); None only for results produced without a registration (tests).
    provenance: ProvenanceMetadata | None = None


class AggregateBucket(QueryContractModel):
    """One server-computed aggregate point; ``display`` is the only text a UI may show."""

    _omit_unused_extensions: ClassVar[dict[str, object]] = {"entity_ref": None}

    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    value: Decimal | None
    display: str | None = Field(min_length=1, max_length=64)
    entity_ref: EntityRef | None = None

    @model_validator(mode="after")
    def display_only_for_present_values(self) -> Self:
        if (self.value is None) != (self.display is None):
            raise ValueError("display must be present exactly when value is present")
        return self


class AggregateSeries(QueryContractModel):
    """One metric over the shared bucket axis, primary or compared."""

    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    metric_key: str = Field(min_length=1, max_length=128)
    value_format: AnalyticsValueFormat
    role: Literal["primary", "comparison"]
    comparison_kind: AnalyticsComparisonKind | None = None
    buckets: list[AggregateBucket] = Field(max_length=100)

    @model_validator(mode="after")
    def comparison_names_its_kind(self) -> Self:
        if (self.role == "comparison") != (self.comparison_kind is not None):
            raise ValueError("comparison_kind is required exactly for comparison series")
        return self


class ComparisonDelta(QueryContractModel):
    """Server-computed change between the primary and a comparison series."""

    metric_key: str = Field(min_length=1, max_length=128)
    comparison_kind: AnalyticsComparisonKind
    absolute: Decimal
    absolute_display: str = Field(min_length=1, max_length=64)
    # None when the compared value is zero: a ratio would be infinite.
    ratio: Decimal | None
    ratio_display: str | None = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def ratio_display_only_for_present_ratio(self) -> Self:
        if (self.ratio is None) != (self.ratio_display is None):
            raise ValueError("ratio_display must be present exactly when ratio is present")
        return self




class CRMAnalyticsResult(QueryContractModel):
    """Normalized aggregate output; every number carries a server-formatted display."""

    query_id: str = Field(min_length=1, max_length=128)
    resource: CRMResource
    status: Literal["SUCCESS", "EMPTY"]
    executed_query: CRMQuerySpec
    series: list[AggregateSeries] = Field(max_length=10)
    comparisons: list[ComparisonDelta] = Field(default_factory=list, max_length=20)
    provenance: ProvenanceMetadata
    warnings: list[QueryWarning] = Field(default_factory=list, max_length=20)
    # Compiler identities bound by the executor at its trusted boundary; never serialized.
    _series_shape: tuple[tuple[str | None, ...], ...] | None = PrivateAttr(default=None)
    _comparison_pairs: tuple[tuple[str, str], ...] | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def series_share_one_bucket_axis(self) -> Self:
        axes = {tuple(bucket.key for bucket in series.buckets) for series in self.series}
        if len(axes) > 1:
            raise ValueError("all series must share the same ordered bucket keys")
        return self
