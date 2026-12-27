"""Deterministic policy validation for model-produced CRM query specifications."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Never
from zoneinfo import ZoneInfo

from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.catalog import CRMQueryCatalog, CRMQueryCatalogError
from app.services.agent.query.schemas import (
    MAX_ANALYTICS_SPAN_DAYS,
    MAX_MONTHLY_TREND_SPAN_DAYS,
    CRMQuerySpec,
    QueryError,
)

if TYPE_CHECKING:
    from app.services.agent.bi.semantic_registry import DimensionDefinition, SemanticRegistry, ThemeDefinition
    from app.services.agent.query.catalog import CRMQueryResourceDefinition
    from app.services.agent.query.schemas import CRMFilterOperator, QueryErrorCode
    from app.services.agent.tools.base import AgentToolContext


class QueryPolicyError(ValueError):
    """A typed policy rejection safe to map to the public query error contract."""

    def __init__(self, error: QueryError) -> None:
        super().__init__(error.message)
        self.error = error


MAX_QUERY_PAGE_SIZE = 50
MAX_TEMPORAL_SPAN_DAYS = 366
_TEMPORAL_FIELDS = frozenset({"created_time", "tracking_time", "occurred_at"})
_COLLECTION_OPERATORS = frozenset({"in", "not_in"})
_SEGMENT_OPERATORS = frozenset({"eq", "in", "not_in"})
MAX_GROUP_BY_DIMENSIONS = 2


def is_analytics_spec(spec: CRMQuerySpec) -> bool:
    """Aggregate intent is carried by spec content; dotted fields alone stay detail traversal."""

    return bool(
        spec.metrics or spec.group_by or spec.time_grain or spec.compare_period or spec.top_n is not None
    )


class QueryPolicyValidator:
    """Validate query shape and requested scope before any CRM API call."""

    def __init__(
        self,
        catalog: CRMQueryCatalog | None = None,
        registry: SemanticRegistry | None = None,
    ) -> None:
        self._catalog = catalog or CRMQueryCatalog()
        self._registry = registry or DEFAULT_SEMANTIC_REGISTRY

    def validate(self, spec: CRMQuerySpec, context: AgentToolContext) -> CRMQuerySpec:
        self._require_server_context(context)
        try:
            definition = self._catalog.resolve(spec.resource)
        except CRMQueryCatalogError as exc:
            self._reject("QUERY_UNSUPPORTED", str(exc))

        if is_analytics_spec(spec):
            return self._validate_analytics(spec, definition, context)

        self._reject_relation_traversal(spec)
        if spec.time_field is not None or spec.chart_hint is not None:
            self._reject("QUERY_INVALID", "time_field and chart_hint are only valid for aggregate queries")
        if spec.page_size > MAX_QUERY_PAGE_SIZE:
            self._reject(
                "QUERY_LIMIT_EXCEEDED",
                f"page_size exceeds the P0 single-tool limit: {MAX_QUERY_PAGE_SIZE}",
            )

        for field in spec.projection:
            if field not in definition.projection_fields:
                self._reject("QUERY_INVALID", f"projection field is not allowed: {field}", field=field)

        for condition in spec.filters:
            operators = definition.filter_operators(condition.field)
            if not operators:
                self._reject(
                    "QUERY_INVALID",
                    f"filter field is not allowed: {condition.field}; filterable fields: "
                    f"{', '.join(sorted(definition.filterable_fields))}",
                    field=condition.field,
                )
            if condition.operator not in operators:
                self._reject(
                    "QUERY_INVALID",
                    f"filter operator is not allowed for {condition.field}: {condition.operator}",
                    field=condition.field,
                    operator=condition.operator,
                )
            self._validate_filter_value(
                condition.field,
                condition.operator,
                condition.value,
                temporal=condition.field in _TEMPORAL_FIELDS,
                max_span_days=MAX_TEMPORAL_SPAN_DAYS,
            )

        for sort in spec.sorts:
            if sort.field not in definition.sortable_fields:
                self._reject("QUERY_INVALID", f"sort field is not allowed: {sort.field}", field=sort.field)

        for required_field in definition.required_exact_filters:
            matching = [
                condition
                for condition in spec.filters
                if condition.field == required_field and condition.operator == "eq"
            ]
            if len(matching) != 1 or not isinstance(matching[0].value, str) or not matching[0].value.strip():
                self._reject(
                    "QUERY_INVALID",
                    f"exact filter is required: {required_field}",
                    field=required_field,
                )

        self._validate_scope(spec, definition, context)
        return spec

    def _validate_analytics(
        self,
        spec: CRMQuerySpec,
        definition: CRMQueryResourceDefinition,
        context: AgentToolContext,
    ) -> CRMQuerySpec:
        theme = self._registry.get(spec.resource)
        if theme is None:
            self._reject("QUERY_UNSUPPORTED", f"aggregate queries are not supported for {spec.resource}")

        dimensions, joined = self._resolve_dimensions(spec, theme)
        # Local import: scope_guard imports this package's siblings.
        from app.services.agent.bi.scope_guard import theme_visible

        for item in (theme, *joined):
            if not theme_visible(context, item):
                self._reject(
                    "PERMISSION_DENIED", f"aggregate over {item.key} requires {item.own_permission_text}"
                )

        if spec.page_size > MAX_QUERY_PAGE_SIZE:
            self._reject(
                "QUERY_LIMIT_EXCEEDED",
                f"page_size exceeds the P0 single-tool limit: {MAX_QUERY_PAGE_SIZE}",
            )
        if spec.cursor is not None:
            self._reject("QUERY_INVALID", "aggregate queries are not paginated")

        self._validate_metrics(spec, theme)

        if len(spec.group_by) > MAX_GROUP_BY_DIMENSIONS:
            self._reject("QUERY_LIMIT_EXCEEDED", f"group_by allows at most {MAX_GROUP_BY_DIMENSIONS} dimensions")
        if len(set(spec.group_by)) != len(spec.group_by):
            self._reject("QUERY_INVALID", "group_by dimensions must be unique")
        for field in spec.group_by:
            _owner, dimension = self._require_dimension(dimensions, field)
            if dimension.kind == "entity" and spec.top_n is None:
                self._reject("QUERY_INVALID", f"entity group_by requires top_n: {field}", field=field)

        max_span_days = MAX_MONTHLY_TREND_SPAN_DAYS if spec.time_grain == "month" else MAX_ANALYTICS_SPAN_DAYS
        for condition in spec.filters:
            owner, dimension = self._require_dimension(dimensions, condition.field)
            if condition.operator not in owner.query.filterable_fields.get(dimension.key, frozenset()):
                self._reject(
                    "QUERY_INVALID",
                    f"filter operator is not allowed for {condition.field}: {condition.operator}",
                    field=condition.field,
                    operator=condition.operator,
                )
            self._validate_filter_value(
                condition.field,
                condition.operator,
                condition.value,
                temporal=dimension.kind == "temporal",
                max_span_days=max_span_days,
            )
            if dimension.segments and condition.operator in _SEGMENT_OPERATORS:
                values = condition.value if isinstance(condition.value, list) else [condition.value]
                segment_keys = {key for key, _label in dimension.segments}
                if any(not isinstance(value, str) or value not in segment_keys for value in values):
                    self._reject(
                        "QUERY_INVALID",
                        f"filter value is not a registered segment of {condition.field}",
                        field=condition.field,
                        operator=condition.operator,
                    )
        self._validate_closed_ranges(spec, dimensions, max_span_days)
        self._validate_time_axis(spec, theme)
        self._validate_derived_metrics(spec, theme, dimensions, context)

        output_fields = {*spec.group_by, *(metric.key for metric in spec.metrics)}
        if spec.time_grain is not None and spec.time_field is not None:
            output_fields.add(spec.time_field)
        for field in spec.projection:
            if field not in output_fields:
                self._reject("QUERY_INVALID", f"aggregate projection must be a group or metric: {field}", field=field)
        for sort in spec.sorts:
            if sort.field not in output_fields:
                self._reject(
                    "QUERY_INVALID", f"aggregate sort must be a group or metric: {sort.field}", field=sort.field
                )
        if spec.top_n is not None and not spec.group_by:
            self._reject("QUERY_INVALID", "top_n requires group_by", field="top_n")

        self._validate_scope(spec, definition, context)
        return spec

    def _resolve_dimensions(
        self, spec: CRMQuerySpec, theme: ThemeDefinition
    ) -> tuple[dict[str, tuple[ThemeDefinition, DimensionDefinition]], tuple[ThemeDefinition, ...]]:
        """Map each dimension-addressing field to its owning theme; collect every joined hop."""

        fields = [
            *spec.projection,
            *(condition.field for condition in spec.filters),
            *(sort.field for sort in spec.sorts),
            *spec.group_by,
            *(metric.field for metric in spec.metrics if metric.field is not None),
        ]
        dimensions: dict[str, tuple[ThemeDefinition, DimensionDefinition]] = {
            item.key: (theme, item) for item in theme.dimensions
        }
        joined: dict[str, ThemeDefinition] = {}
        for field in fields:
            if "." not in field or field in dimensions:
                continue
            resolved = self._registry.resolve_path(theme.key, field)
            if resolved is None:
                self._reject("QUERY_UNSUPPORTED", f"relation path is not a registered join: {field}", field=field)
            dimension = resolved.target.dimension(resolved.field)
            if dimension is None:
                self._reject("QUERY_INVALID", f"{resolved.target.key} has no dimension {resolved.field}", field=field)
            dimensions[field] = (resolved.target, dimension)
            for hop in resolved.hops:
                hop_theme = self._registry.get(hop)
                if hop_theme is not None:
                    joined[hop] = hop_theme
        return dimensions, tuple(joined.values())

    @staticmethod
    def _require_dimension(
        dimensions: dict[str, tuple[ThemeDefinition, DimensionDefinition]], field: str
    ) -> tuple[ThemeDefinition, DimensionDefinition]:
        found = dimensions.get(field)
        if found is None:
            QueryPolicyValidator._reject("QUERY_INVALID", f"field is not a registered dimension: {field}", field=field)
        return found

    @staticmethod
    def _validate_metrics(spec: CRMQuerySpec, theme: ThemeDefinition) -> None:
        if not spec.metrics:
            QueryPolicyValidator._reject("QUERY_INVALID", "aggregate queries require at least one metric")
        if len({metric.key for metric in spec.metrics}) != len(spec.metrics):
            QueryPolicyValidator._reject("QUERY_INVALID", "metric keys must be unique")
        for metric in spec.metrics:
            registered = theme.metric(metric.key)
            if registered is None:
                derived = theme.derived_metric(metric.key)
                if derived is None:
                    QueryPolicyValidator._reject(
                        "QUERY_INVALID", f"metric is not registered for {theme.key}: {metric.key}"
                    )
                registered = theme.metric(derived.numerator)
                assert registered is not None
            if (metric.operator, metric.field) != (registered.operator, registered.field):
                QueryPolicyValidator._reject(
                    "QUERY_INVALID",
                    f"metric {metric.key} must be {registered.operator}({registered.field or '*'})",
                )
            # A distinct count of a column cannot be rolled up over time buckets without overcounting.
            if metric.operator == "count" and metric.field is not None and (
                spec.time_grain is not None or spec.compare_period is not None
            ):
                QueryPolicyValidator._reject(
                    "QUERY_INVALID", f"distinct count {metric.key} cannot be bucketed over time", field=metric.key,
                )

    def _validate_derived_metrics(
        self,
        spec: CRMQuerySpec,
        theme: ThemeDefinition,
        dimensions: dict[str, tuple[ThemeDefinition, DimensionDefinition]],
        context: AgentToolContext,
    ) -> None:
        derived_list = [d for m in spec.metrics if (d := theme.derived_metric(m.key)) is not None]
        if not derived_list:
            return
        if spec.group_by:
            self._reject("QUERY_INVALID", "derived metrics cannot be combined with group_by", field="group_by")
        temporal_filter_fields = {
            c.field for c in spec.filters if dimensions[c.field][1].kind == "temporal"
        }
        if spec.time_field is not None:
            window_field: str | None = spec.time_field
        elif len(temporal_filter_fields) > 1:
            self._reject("QUERY_INVALID", "derived metrics allow at most one temporal filter field")
        else:
            window_field = next(iter(temporal_filter_fields), None)
        for condition in spec.filters:
            if window_field is None or condition.field != window_field:
                self._reject(
                    "QUERY_INVALID",
                    f"derived metrics only allow filters on the time window field: {condition.field}",
                    field=condition.field,
                )
        for derived in derived_list:
            owner = self._registry.metric_owner(derived.denominator)
            if owner is None:
                self._reject("QUERY_INVALID", f"unknown denominator metric: {derived.denominator}")
            denom_theme = owner[0]
            if not denom_theme.has_view(frozenset(context.permission_codes)):
                self._reject(
                    "PERMISSION_DENIED",
                    f"derived metric {derived.key} requires {denom_theme.own_permission_text}",
                )
            if window_field is not None:
                denom_dim = denom_theme.dimension(window_field)
                if denom_dim is None or denom_dim.kind != "temporal":
                    self._reject(
                        "QUERY_INVALID",
                        (
                            f"derived metric {derived.key} denominator {denom_theme.key} "
                            f"lacks temporal field: {window_field}"
                        ),
                        field=window_field,
                    )
            # Bucket distinct counts do not add up to a distinct total, so a deduplicated denominator
            # may only be computed over one window, never rolled up over a time axis.
            denom_metric = owner[1]
            if spec.time_grain is not None and denom_metric.operator == "count" and denom_metric.field is not None:
                self._reject(
                    "QUERY_INVALID",
                    f"derived metric {derived.key} cannot be bucketed over time: its denominator is a distinct count",
                    field=derived.key,
                )

    @staticmethod
    def _validate_closed_ranges(
        spec: CRMQuerySpec,
        dimensions: dict[str, tuple[ThemeDefinition, DimensionDefinition]],
        max_span_days: int,
    ) -> None:
        """A gte/lte pair is a range too: bound its effective span like ``between``."""

        for field, (_owner, dimension) in dimensions.items():
            if dimension.kind != "temporal":
                continue
            lower = [c for c in spec.filters if c.field == field and c.operator == "gte"]
            upper = [c for c in spec.filters if c.field == field and c.operator == "lte"]
            if not lower or not upper:
                continue
            starts_at = max(QueryPolicyValidator._parse_temporal(field, c.value, "gte") for c in lower)
            ends_at = min(QueryPolicyValidator._parse_temporal(field, c.value, "lte") for c in upper)
            QueryPolicyValidator._check_span(field, "lte", starts_at, ends_at, max_span_days)

    @staticmethod
    def _validate_time_axis(spec: CRMQuerySpec, theme: ThemeDefinition) -> None:
        if spec.time_grain is None and spec.compare_period is None:
            if spec.time_field is not None:
                QueryPolicyValidator._reject(
                    "QUERY_INVALID", "time_field requires time_grain or compare_period", field="time_field"
                )
            return
        if spec.time_field is None:
            QueryPolicyValidator._reject(
                "QUERY_INVALID", "time_grain and compare_period require time_field", field="time_field"
            )
        if spec.time_field not in theme.temporal_fields:
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"time_field must be a temporal dimension of {theme.key}: {spec.time_field}",
                field=spec.time_field,
            )
        operators = {condition.operator for condition in spec.filters if condition.field == spec.time_field}
        if "between" not in operators and not {"gte", "lte"} <= operators:
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"time axis requires a closed range on {spec.time_field}",
                field=spec.time_field,
            )

    @staticmethod
    def _validate_scope(
        spec: CRMQuerySpec, definition: CRMQueryResourceDefinition, context: AgentToolContext
    ) -> None:
        if spec.scope not in definition.allowed_scopes:
            QueryPolicyValidator._reject("QUERY_INVALID", f"scope is not allowed for {spec.resource}: {spec.scope}")

        if (
            spec.scope == "team"
            and definition.team_scope_permission
            and definition.team_scope_permission not in context.permission_codes
        ):
            QueryPolicyValidator._reject(
                "PERMISSION_DENIED",
                f"team scope requires {definition.team_scope_permission}",
            )

    @staticmethod
    def _reject_relation_traversal(spec: CRMQuerySpec) -> None:
        fields = [
            *spec.projection,
            *(condition.field for condition in spec.filters),
            *(sort.field for sort in spec.sorts),
            *spec.group_by,
            *(metric.field for metric in spec.metrics if metric.field is not None),
        ]
        dotted = next((field for field in fields if "." in field), None)
        if dotted is not None:
            QueryPolicyValidator._reject(
                "QUERY_UNSUPPORTED",
                f"relation traversal is not supported in QuerySpec fields: {dotted}",
                field=dotted,
            )

    @staticmethod
    def _validate_filter_value(
        field: str,
        operator: CRMFilterOperator,
        value: object,
        *,
        temporal: bool,
        max_span_days: int,
    ) -> None:
        if operator in _COLLECTION_OPERATORS and (
            not isinstance(value, list)
            or not value
            or any(isinstance(item, (list, dict)) or item is None for item in value)
        ):
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"{operator} filter requires a non-empty array of scalar values: {field}",
                field=field,
                operator=operator,
            )
        if operator == "between" and (not isinstance(value, list) or len(value) != 2):
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"between filter requires exactly two values: {field}",
                field=field,
                operator=operator,
            )
        if temporal:
            values = value if isinstance(value, list) else [value]
            parsed = [QueryPolicyValidator._parse_temporal(field, item, operator) for item in values]
            if operator == "between":
                starts_at, ends_at = parsed
                QueryPolicyValidator._check_span(field, operator, starts_at, ends_at, max_span_days)

    @staticmethod
    def _check_span(
        field: str, operator: CRMFilterOperator, starts_at: datetime, ends_at: datetime, max_span_days: int
    ) -> None:
        if starts_at > ends_at:
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"temporal range start must not be after end: {field}",
                field=field,
                operator=operator,
            )
        if (ends_at - starts_at).days > max_span_days:
            QueryPolicyValidator._reject(
                "QUERY_LIMIT_EXCEEDED",
                f"temporal range exceeds {max_span_days} days: {field}",
                field=field,
                operator=operator,
            )

    @staticmethod
    def _parse_temporal(field: str, value: object, operator: CRMFilterOperator) -> datetime:
        if not isinstance(value, str) or not value.strip():
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"temporal filter requires an ISO date or datetime string: {field}",
                field=field,
                operator=operator,
            )
        normalized = value.strip().replace("Z", "+00:00")
        try:
            if "T" in normalized or " " in normalized:
                parsed = datetime.fromisoformat(normalized)
                if parsed.utcoffset() is not None:
                    return parsed.astimezone(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
                return parsed
            return datetime.combine(date.fromisoformat(normalized), datetime.min.time())
        except ValueError:
            QueryPolicyValidator._reject(
                "QUERY_INVALID",
                f"invalid ISO temporal value: {field}",
                field=field,
                operator=operator,
            )

    @staticmethod
    def _require_server_context(context: AgentToolContext) -> None:
        if context.team_id <= 0 or context.user_id <= 0 or context.session_id <= 0:
            QueryPolicyValidator._reject("QUERY_INVALID", "invalid server query context")
        if not context.authorization.strip():
            QueryPolicyValidator._reject("PERMISSION_DENIED", "missing server authorization")

    @staticmethod
    def _reject(
        code: QueryErrorCode,
        message: str,
        *,
        field: str | None = None,
        operator: CRMFilterOperator | None = None,
    ) -> Never:
        raise QueryPolicyError(
            QueryError(
                code=code,
                message=message,
                retryable=False,
                field=field,
                operator=operator,
            )
        )
