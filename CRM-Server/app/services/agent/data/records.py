# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Record query engine (CRM-292, CRM-305): validate a ``RecordQuery`` against the registration and dispatch.

Every check reads the object registration: the projection is its registered fields, filters and sorts must
be registered capabilities, and the visibility rule decides both the permission error and the scope the
result reports in its provenance.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from sqlalchemy import exists, select

from app.models.customer import CustomerMember
from app.services.agent.bi.relative_period import period_filters, resolve_period
from app.services.agent.data.adapters import (
    CommitmentAdapter,
    LegacyBridgeAdapter,
    ListAPIAdapter,
    RecordPage,
    reject,
)
from app.services.agent.data.labels import all_record_objects, object_label
from app.services.agent.query.cursor import CRMQueryCursorError
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import (
    MAX_ANALYTICS_SPAN_DAYS,
    AnalyticsTimeWindow,
    CRMFilter,
    CRMQueryResult,
    ProvenanceMetadata,
    QueryWarning,
    VerifyRoute,
)
from app.services.agent.tools.api_client import InternalCRMAPIClient
from app.services.journey_metric_rules import JOURNEY_METRIC_DEFINITIONS
from app.utils.time import business_today

if TYPE_CHECKING:
    from app.services.agent.data.contracts import RecordQuery
    from app.services.agent.data.objects import RecordObject
    from app.services.agent.tools.base import AgentToolContext

_RELATED_FIELD = {"customer": "customer_id", "contract": "contract_id", "payment_plan": "payment_plan_id"}
ALL_RECORD_OBJECTS: dict[str, RecordObject] = {obj.resource: obj for obj in all_record_objects()}


class RecordQueryEngine:
    """One entry point for every record object; adapters do the transport."""

    def __init__(self, api_client: InternalCRMAPIClient | None = None) -> None:
        client = api_client or InternalCRMAPIClient()
        self._list_adapter = ListAPIAdapter(client)
        self._commitment_adapter = CommitmentAdapter()
        self._legacy_adapter = LegacyBridgeAdapter(client)

    async def execute(self, query: RecordQuery, context: AgentToolContext) -> CRMQueryResult:
        obj = ALL_RECORD_OBJECTS.get(query.resource)
        if obj is None:
            raise reject("QUERY_UNSUPPORTED", f"{object_label(query.resource)}不支持查记录明细")
        self._check_permission(query, obj, context)
        filters = self._related_filters(query, obj)
        prepared = query.model_copy(update={"filters": [*query.filters, *filters]})
        prepared, pruned = self._prune_projection(prepared, obj)
        if query.period is not None:
            # Same contract as aggregates (CRM-286): the server owns the calendar and the model's own
            # dates on the same field give way to it.
            target = query.time_field or obj.business_date
            if target is None:
                raise reject("QUERY_INVALID", f"{obj.label} 没有登记业务日期，请指定时间字段")
            start, end = resolve_period(query.period, business_today())
            prepared = prepared.model_copy(
                update={
                    "filters": [
                        *[flt for flt in prepared.filters if flt.field != target],
                        *period_filters(target, start, end),
                    ]
                }
            )
        self._check_field_access(prepared, obj, context)
        codes = frozenset(context.permission_codes)
        window = _record_window(obj, prepared.filters, business_today().isoformat())
        if window is None:
            # Same bound as aggregation: the provenance bar can only show a window of up to 366 days, and a
            # refused query is honest where a made-up period is not. Refused before any page endpoint is read.
            raise reject(
                "QUERY_LIMIT_EXCEEDED",
                f"{obj.label}查询的时间范围超过 {MAX_ANALYTICS_SPAN_DAYS} 天，请缩小时间范围",
            )
        if obj.customer_required and not any(
            flt.field == "customer_id" and flt.operator == "eq" and isinstance(flt.value, str) and flt.value
            for flt in prepared.filters
        ):
            raise reject("QUERY_INVALID", f"{obj.label} 只能按客户查询，请提供客户")
        try:
            if obj.resource == "sales_commitment":
                page = await self._commitment_adapter.execute(prepared, context, obj)
            elif obj.legacy_adapter:
                page = await self._legacy_adapter.execute(prepared, context, obj)
            else:
                page = await self._list_adapter.execute(prepared, context, obj)
        except CRMQueryCursorError as exc:
            raise reject("QUERY_INVALID", str(exc)) from exc
        status: Literal["SUCCESS", "EMPTY", "PARTIAL"] = (
            "EMPTY" if not page.rows else "PARTIAL" if page.next_cursor else "SUCCESS"
        )
        warnings: list[QueryWarning] = []
        if page.next_cursor and page.total is not None:
            warnings.append(
                QueryWarning(
                    code="RESULT_TRUNCATED",
                    message=f"当前返回 {len(page.rows)} 条，共 {page.total} 条。",
                    resource=query.resource,
                )
            )
        if pruned:
            warnings.append(
                QueryWarning(
                    code="PROJECTION_PRUNED",
                    message=f"已忽略{obj.label}没有登记的字段：{'、'.join(pruned[:8])}；其余字段照常返回。",
                    resource=query.resource,
                )
            )
        if page.rows and page.hidden_modules:
            hidden = _hidden_fields_warning(obj, prepared.projection, page.hidden_modules)
            if hidden is not None:
                warnings.append(hidden)
        return CRMQueryResult(
            query_id=f"qry_{uuid4().hex}",
            resource=query.resource,
            status=status,
            rows=page.rows,
            entity_refs=page.entity_refs,
            total=page.total,
            next_cursor=page.next_cursor,
            applied_filters=prepared.filters,
            applied_sorts=query.sorts,
            warnings=warnings,
            provenance=self._provenance(query, obj, prepared, codes, window),
        )

    # --------------------------------------------------------------- validation

    def _check_permission(self, query: RecordQuery, obj: RecordObject, context: AgentToolContext) -> None:
        codes = frozenset(context.permission_codes)
        member = obj.access.member_access and self._has_customer_membership(context)
        if not obj.access.allows(codes, member=member):
            raise reject("PERMISSION_DENIED", obj.access.denied_message(obj.label))
        if query.scope == "team" and not obj.access.grants_team(codes):
            raise reject("PERMISSION_DENIED", obj.access.team_denied_message(obj.label))

    @staticmethod
    def _has_customer_membership(context: AgentToolContext) -> bool:
        if context.db is None:
            return False
        stmt = select(exists().where(
            CustomerMember.team_id == context.team_id,
            CustomerMember.user_id == str(context.user_id),
            CustomerMember.is_active.is_(True),
        ))
        return bool(context.db.execute(stmt).scalar())

    def _related_filters(self, query: RecordQuery, obj: RecordObject) -> list[CRMFilter]:
        if query.related_to is None:
            return []
        field = _RELATED_FIELD.get(query.related_to.resource)
        registered = obj.field(field) if field is not None else None
        if registered is None or "eq" not in registered.filter_ops:
            raise reject("QUERY_INVALID", f"{obj.label} 没有登记与{query.related_to.resource}的关联")
        return [CRMFilter(field=registered.query_key, operator="eq", value=query.related_to.public_id)]

    @staticmethod
    def _prune_projection(query: RecordQuery, obj: RecordObject) -> tuple[RecordQuery, list[str]]:
        """Drop the projection fields the object never registered instead of failing the whole call.

        The planner names fields from memory, and one unknown field used to cost the call and a retry step
        (the same lookup was seen failing eight times in a row). Nothing unregistered is ever returned, so
        this is the same boundary with one round trip fewer; the result says what was dropped.
        """

        leaked = [field for field in query.projection if field not in obj.projection]
        if not leaked:
            return query, []
        kept = [field for field in query.projection if field in obj.projection]
        kept = kept or [field for field in (obj.id_field, obj.display_field) if field in obj.projection]
        kept = kept or sorted(obj.projection)[:8]
        return query.model_copy(update={"projection": kept}), leaked

    @staticmethod
    def _check_field_access(query: RecordQuery, obj: RecordObject, context: AgentToolContext) -> None:
        """A field guarded by its own view permission may not be filtered or sorted without that permission."""

        codes = frozenset(context.permission_codes)
        for flt in query.filters:
            _require_field_access(obj, flt.field, codes, "筛选")
        for sort in query.sorts:
            _require_field_access(obj, sort.field, codes, "排序")

    # -------------------------------------------------------------- provenance

    @staticmethod
    def _provenance(
        query: RecordQuery,
        obj: RecordObject,
        prepared: RecordQuery,
        codes: frozenset[str],
        window: AnalyticsTimeWindow,
    ) -> ProvenanceMetadata:
        """口径、周期、范围、核对入口 for a record list, read from the same registration the rows came from."""

        definitions = [
            f"{item.label}：{JOURNEY_METRIC_DEFINITIONS[item.key]}"
            for item in obj.fields
            if item.key in query.projection and item.key in JOURNEY_METRIC_DEFINITIONS
        ]
        metric_definition = "；".join(definitions) if definitions else f"{obj.label}明细：按登记字段返回记录，不做汇总"
        scope_label, clipped, reason = _record_scope(obj, query.scope, codes)
        # The verification list opens on the same breadth the rows were read with: team-wide when the caller may
        # read the whole team, otherwise their own records.
        route_query: dict[str, str] = {"scope": "team" if scope_label == "团队全部数据" else "mine"}
        for flt in prepared.filters:
            if len(route_query) >= 20:
                break
            # The page filters by its own list-query key (``name`` is ``journey_name`` on the journey list).
            registered = obj.field(flt.field)
            key = (registered.query_key if registered is not None else flt.field)[:64]
            if flt.operator == "eq" and flt.value is not None and not isinstance(flt.value, (list, dict)):
                route_query[key] = str(flt.value)[:500]
            elif flt.operator == "in" and isinstance(flt.value, list):
                route_query[key] = ",".join(str(item) for item in flt.value)[:500]
        return ProvenanceMetadata(
            metric_definition=metric_definition[:500],
            time_window=window,
            scope_label=scope_label,
            scope_clipped=clipped,
            scope_clip_reason=reason,
            verify_route=VerifyRoute(name=obj.verify_route, query=route_query),
        )


_MODULE_LABELS = {"payment": "回款", "contract": "合同"}


def _hidden_fields_warning(
    obj: RecordObject, projection: list[str], hidden_modules: frozenset[str]
) -> QueryWarning | None:
    """Projected fields the page withheld for lack of a view permission come back empty; say so, not just blanks.

    Which groups were withheld is the page endpoint's own verdict (``hidden_metrics``), so a collaboration
    member who may read contract amounts never reads that they were hidden.
    """

    parts: list[str] = []
    for module in sorted(hidden_modules):
        labels = [
            field.label
            for field in obj.fields
            if field.key in projection and any(code.startswith(f"{module}:") for code in field.view_codes)
        ]
        if labels:
            parts.append(f"没有{_MODULE_LABELS.get(module, module)}查看权限，{'、'.join(labels)}不显示")
    return QueryWarning(code="PARTIAL_RESULT", message="；".join(parts), resource=obj.resource) if parts else None


def _require_field_access(obj: RecordObject, key: str, codes: frozenset[str], verb: str) -> None:
    registered = obj.field(key)
    if registered is None or not registered.view_codes or registered.view_codes & codes:
        return
    raise reject("PERMISSION_DENIED", f"按{registered.label}{verb}需要 {' 或 '.join(sorted(registered.view_codes))}")


def _record_scope(obj: RecordObject, scope: str, codes: frozenset[str]) -> tuple[str, bool, str | None]:
    if scope == "team":
        return "团队全部数据", False, None
    if scope == "mine":
        return "仅本人", False, None
    if obj.access.grants_team(codes):
        return "团队全部数据", False, None
    label = obj.access.own_scope_label
    if obj.access.team_codes:
        return label, True, f"无 {' 或 '.join(sorted(obj.access.team_codes))}，已按{label}范围返回"
    return label, False, None


def _record_window(obj: RecordObject, filters: list[CRMFilter], today: str) -> AnalyticsTimeWindow | None:
    """The period of a record list: the bounds named on its business date, otherwise 「截至今天」.

    A bound that does not parse is skipped while the other one stands. ``None`` when the bounds span more days
    than the provenance bar can show; the caller refuses that query instead of captioning it with a made-up period.
    """

    start: date | None = None
    end: date | None = None

    def parse(value: object) -> date | None:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    for flt in filters:
        if flt.field != obj.business_date:
            continue
        if flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
            start, end = parse(flt.value[0]) or start, parse(flt.value[1]) or end
        elif flt.operator == "eq" and flt.value is not None:
            bound = parse(flt.value)
            start, end = bound or start, bound or end
        elif flt.operator == "gte" and flt.value is not None:
            start = parse(flt.value) or start
        elif flt.operator == "lte" and flt.value is not None:
            end = parse(flt.value) or end
    today_date = date.fromisoformat(today)
    start = start or end or today_date
    end = end or today_date
    if end < start:
        start, end = end, start
    if (end - start).days > MAX_ANALYTICS_SPAN_DAYS:
        return None
    label = f"截至 {end.isoformat()}" if start == end else f"{start.isoformat()} 至 {end.isoformat()}"
    return AnalyticsTimeWindow(start=start, end=end, grain="day", label=label[:50])


__all__ = ["ALL_RECORD_OBJECTS", "CRMQueryExecutionError", "RecordPage", "RecordQueryEngine"]
