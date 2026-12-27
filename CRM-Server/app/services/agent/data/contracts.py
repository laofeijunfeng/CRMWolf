"""Read-tool contracts of the 3.0 data foundation (CRM-292).

These are the loop-facing inputs and outputs of the fixed read tools. They are deliberately separate
from ``CRMQuerySpec``: the 2.0 entry keeps its own contract byte-for-byte, and the data layer compiles
these into specs for the shared semantic engine. Every model is closed (``extra="forbid"``) and strict.
"""

from __future__ import annotations

from decimal import Decimal  # noqa: TC003 -- Pydantic resolves annotations at runtime.
from typing import Literal, Self, TypeAlias

from pydantic import Field, model_validator

from app.services.agent.bi.relative_period import BIPeriod  # noqa: TC001 -- Pydantic resolves annotations at runtime.
from app.services.agent.query.schemas import (
    AggregateSeries,
    AnalyticsComparePeriod,
    AnalyticsTimeGrain,
    ComparisonDelta,
    CRMFilter,
    CRMQuerySpec,
    CRMResource,
    CRMSort,
    EntityRef,
    ProvenanceMetadata,
    QueryContractModel,
    QueryWarning,
)

MeasureOperator: TypeAlias = Literal["count", "sum", "avg", "min", "max"]
_KEY_PATTERN = r"^[a-z][a-z0-9_]*$"


class MeasureSpec(QueryContractModel):
    """One generic measure over a registered field: an operator, a field and an optional registered rule."""

    key: str = Field(min_length=1, max_length=64, pattern=_KEY_PATTERN)
    label: str | None = Field(default=None, min_length=1, max_length=60)
    operator: MeasureOperator
    field: str | None = Field(default=None, min_length=1, max_length=64)
    rule: str | None = Field(default=None, min_length=1, max_length=64)


class RatioSpec(QueryContractModel):
    """Numerator / denominator over the same object; both sides may carry their own rule."""

    key: str = Field(min_length=1, max_length=64, pattern=_KEY_PATTERN)
    label: str = Field(min_length=1, max_length=60)
    numerator: MeasureSpec
    denominator: MeasureSpec
    # Extra predicates that narrow only the numerator, e.g. a confirmed threshold (``total_amount gte 1000000``).
    numerator_filters: list[CRMFilter] = Field(default_factory=list, max_length=5)


class ThresholdSpec(QueryContractModel):
    """A user-confirmed threshold on one registered amount/count field."""

    field: str = Field(min_length=1, max_length=64)
    gte: Decimal | None = Field(default=None)
    top_fraction: Decimal | None = Field(default=None, gt=0, le=1)

    @model_validator(mode="after")
    def exactly_one_bound(self) -> Self:
        if (self.gte is None) == (self.top_fraction is None):
            raise ValueError("threshold needs exactly one of gte or top_fraction")
        return self


class AggregateQuery(QueryContractModel):
    """Measures, dimensions, filters and time: the whole aggregate vocabulary the loop may ask for."""

    resource: CRMResource
    measures: list[MeasureSpec] = Field(default_factory=list, max_length=10)
    ratios: list[RatioSpec] = Field(default_factory=list, max_length=3)
    filters: list[CRMFilter] = Field(default_factory=list, max_length=20)
    group_by: list[str] = Field(default_factory=list, max_length=2)
    time_field: str | None = Field(default=None, min_length=1, max_length=64)
    time_grain: AnalyticsTimeGrain | None = None
    compare_period: AnalyticsComparePeriod | None = None
    top_n: int | None = Field(default=None, ge=1, le=50)
    sorts: list[CRMSort] = Field(default_factory=list, max_length=2)
    scope: Literal["accessible", "mine", "team"] = "accessible"
    # Relative time nominated by the model; the server owns the calendar arithmetic (CRM-286).
    period: BIPeriod | None = None
    threshold: ThresholdSpec | None = None

    @model_validator(mode="after")
    def asks_for_something_with_unique_keys(self) -> Self:
        keys = [measure.key for measure in self.measures] + [ratio.key for ratio in self.ratios]
        if not keys:
            raise ValueError("aggregate needs at least one measure or ratio")
        if len(set(keys)) != len(keys):
            raise ValueError("measure and ratio keys must be unique")
        return self


class MeasureDefinition(QueryContractModel):
    """Server-authored caliber of one measure: what the user reads in the provenance bar."""

    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)
    definition: str = Field(min_length=1, max_length=300)


class ResolvedThreshold(QueryContractModel):
    """The threshold actually applied, after a ``top_fraction`` was turned into a concrete amount."""

    field: str = Field(min_length=1, max_length=64)
    gte: Decimal
    label: str = Field(min_length=1, max_length=60)
    from_top_fraction: Decimal | None = None


class MeasureResult(QueryContractModel):
    """Aggregate output: series share one bucket axis, every number carries a server display."""

    query_id: str = Field(min_length=1, max_length=128)
    resource: CRMResource
    status: Literal["SUCCESS", "EMPTY"]
    series: list[AggregateSeries] = Field(max_length=20)
    comparisons: list[ComparisonDelta] = Field(default_factory=list, max_length=20)
    definitions: list[MeasureDefinition] = Field(min_length=1, max_length=13)
    provenance: ProvenanceMetadata
    resolved_threshold: ResolvedThreshold | None = None
    warnings: list[QueryWarning] = Field(default_factory=list, max_length=20)
    # The exact specs that ran, so the caller can audit or replay without re-deriving them.
    executed_queries: list[CRMQuerySpec] = Field(default_factory=list, max_length=8)


class RecordQuery(QueryContractModel):
    """Detail records of one object: projection, filters, sort, scope and cursor pagination."""

    resource: CRMResource
    projection: list[str] = Field(min_length=1, max_length=30)
    filters: list[CRMFilter] = Field(default_factory=list, max_length=20)
    sorts: list[CRMSort] = Field(default_factory=list, max_length=3)
    scope: Literal["accessible", "mine", "team"] = "accessible"
    page_size: int = Field(default=20, ge=1, le=50)
    cursor: str | None = Field(default=None, min_length=1, max_length=2048)
    time_field: str | None = Field(default=None, min_length=1, max_length=64)
    # Relative time nominated by the model; the server owns the calendar arithmetic (CRM-286), here
    # too: 「这周完成了哪些工作」 must not depend on the model knowing today's date.
    period: BIPeriod | None = None
    # Only records related to this server-issued reference (a registered join path), e.g. a customer's contracts.
    related_to: EntityRef | None = None


class TimelineQuery(QueryContractModel):
    """What happened to one customer, opportunity or contract, newest first."""

    subject: EntityRef
    since: str | None = Field(default=None, min_length=10, max_length=10)
    until: str | None = Field(default=None, min_length=10, max_length=10)
    limit: int = Field(default=20, ge=1, le=100)


class TimelineEntry(QueryContractModel):
    """One timeline fact with the record it came from; ``entity_ref`` is what makes it clickable."""

    id: str = Field(min_length=1, max_length=128)
    occurred_at: str = Field(min_length=1, max_length=64)
    kind: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    actor: str | None = Field(default=None, max_length=200)
    entity_ref: EntityRef | None = None


class TimelineResult(QueryContractModel):
    """Timeline for one subject; clipped sources are named so the caller never claims completeness."""

    query_id: str = Field(min_length=1, max_length=128)
    subject: EntityRef
    entries: list[TimelineEntry] = Field(default_factory=list, max_length=100)
    scope_label: str = Field(min_length=1, max_length=200)
    scope_clipped: bool
    scope_clip_reason: str | None = Field(default=None, min_length=1, max_length=500)
    truncated: bool = False


class ContentSearchQuery(QueryContractModel):
    """Workspace-wide search over follow-up records and meeting minutes the caller may view."""

    query: str = Field(min_length=1, max_length=200)
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    since: str | None = Field(default=None, min_length=10, max_length=10)
    until: str | None = Field(default=None, min_length=10, max_length=10)
    limit: int = Field(default=20, ge=1, le=50)
    customer_public_id: str | None = Field(default=None, min_length=1, max_length=128)


class ContentHit(QueryContractModel):
    """One matching activity with the user's own words and the record to open."""

    activity: EntityRef
    customer: EntityRef
    occurred_at: str = Field(min_length=1, max_length=64)
    kind: str = Field(min_length=1, max_length=64)
    snippet: str = Field(min_length=1, max_length=400)
    score: Decimal | None = None


class ContentCustomerSummary(QueryContractModel):
    """Per-customer roll-up for「哪些客户提过…」questions."""

    customer: EntityRef
    hits: int = Field(ge=1)
    latest_at: str = Field(min_length=1, max_length=64)
    snippets: list[str] = Field(min_length=1, max_length=3)


class ContentSearchResult(QueryContractModel):
    """Search hits plus the source statement the caller shows under the table."""

    query_id: str = Field(min_length=1, max_length=128)
    status: Literal["SUCCESS", "EMPTY"]
    mode_used: Literal["hybrid", "keyword", "semantic"]
    source_statement: str = Field(min_length=1, max_length=200)
    degraded_reason: str | None = Field(default=None, min_length=1, max_length=200)
    scope_label: str = Field(min_length=1, max_length=200)
    hits: list[ContentHit] = Field(default_factory=list, max_length=50)
    by_customer: list[ContentCustomerSummary] = Field(default_factory=list, max_length=50)


class RuleQuery(QueryContractModel):
    """Registered business rules, optionally narrowed to one object."""

    resource: CRMResource | None = None


class RuleInfo(QueryContractModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)
    definition: str = Field(min_length=1, max_length=300)
    applies_to: list[CRMResource] = Field(min_length=1, max_length=20)


class ThresholdCandidatesQuery(QueryContractModel):
    """Threshold candidates for one amount field (what a clarification card offers)."""

    resource: CRMResource
    field: str = Field(min_length=1, max_length=64)


class ThresholdCandidate(QueryContractModel):
    label: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=200)
    threshold: ThresholdSpec


class ThresholdCandidatesResult(QueryContractModel):
    resource: CRMResource
    field: str = Field(min_length=1, max_length=64)
    field_label: str = Field(min_length=1, max_length=60)
    candidates: list[ThresholdCandidate] = Field(min_length=2, max_length=5)


class CatalogValue(QueryContractModel):
    """One allowed value of a closed-vocabulary filter field and the label the user sees."""

    value: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)


class CatalogField(QueryContractModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)
    kind: str = Field(min_length=1, max_length=16)
    aggregable: bool
    filter_ops: list[str] = Field(default_factory=list, max_length=20)
    sortable: bool = False
    entity: CRMResource | None = None
    # Closed vocabulary of an enum-like filter field; empty when any registered value may be used.
    values: list[CatalogValue] = Field(default_factory=list, max_length=20)


class CatalogMeasure(QueryContractModel):
    """One registered metric; ``operator`` and ``field`` are what a call naming it must echo."""

    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)
    definition: str = Field(min_length=1, max_length=300)
    operator: MeasureOperator
    field: str | None = None


class CatalogDimension(QueryContractModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=60)
    kind: str = Field(min_length=1, max_length=16)


class CatalogObject(QueryContractModel):
    """One object as the loop sees it after permission filtering."""

    resource: CRMResource
    label: str = Field(min_length=1, max_length=60)
    aggregable: bool
    record_query: bool
    scope: Literal["all", "own"]
    business_date: str | None = None
    fields: list[CatalogField] = Field(default_factory=list, max_length=60)
    dimensions: list[CatalogDimension] = Field(default_factory=list, max_length=30)
    named_metrics: list[CatalogMeasure] = Field(default_factory=list, max_length=30)
    rules: list[str] = Field(default_factory=list, max_length=10)
    relations: list[str] = Field(default_factory=list, max_length=20)


class CatalogDenied(QueryContractModel):
    """An object that exists but the user cannot read; named so the loop can say so instead of guessing."""

    resource: CRMResource
    label: str = Field(min_length=1, max_length=60)


class DataCatalog(QueryContractModel):
    """The permission-filtered metadata catalog handed to the model each turn."""

    objects: list[CatalogObject] = Field(default_factory=list, max_length=40)
    denied: list[CatalogDenied] = Field(default_factory=list, max_length=40)
    rules: list[RuleInfo] = Field(default_factory=list, max_length=20)
    measure_operators: list[MeasureOperator] = Field(min_length=1, max_length=10)
    time_grains: list[AnalyticsTimeGrain] = Field(min_length=1, max_length=10)
    compare_periods: list[AnalyticsComparePeriod] = Field(min_length=1, max_length=10)
