from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import TYPE_CHECKING, TypeVar

from sqlalchemy import and_, case, or_

from app.core.list_query.catalogs.common import escape_like_wildcards
from app.core.list_query.errors import ListQueryError
from app.core.list_query.parse import parse_filters, parse_sorts, uses_unified_list_query
from app.core.list_query.types import (
    DATE_PRESET_OPS,
    EMPTY_OPS,
    ListQueryContext,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from sqlalchemy.orm import Query
    from sqlalchemy.sql.elements import ColumnElement

    from app.core.list_query.catalog import ListQueryCatalog, ListQueryField
    from app.core.list_query.types import JoinSpec

_RowT = TypeVar("_RowT")


def apply_search(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    search: str | None,
    *,
    context: ListQueryContext | None = None,
) -> Query[_RowT]:
    """Apply an explicitly submitted, module-scoped search before filters and count."""
    normalized = (search or "").strip()
    if catalog.search_predicate is None or normalized == "":
        return query
    clause = catalog.search_predicate(normalized, context or ListQueryContext())
    if clause is None:
        return query
    return query.filter(clause)


def apply_filters(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    filters: Iterable[object],
    *,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
) -> Query[_RowT]:
    ctx = context or ListQueryContext()
    joined_keys = joined if joined is not None else set()
    for condition in parse_filters(list(filters)):
        if condition.field in catalog.ignored_legacy_fields:
            continue
        field = _require_field(catalog, condition.field, kind="筛选")
        if condition.op not in field.ops():
            raise ListQueryError(f"字段 {field.key} 不支持操作符 {condition.op}")
        parsed_value = None
        if condition.op not in EMPTY_OPS and condition.op not in DATE_PRESET_OPS:
            if _is_blank_raw_value(condition.value):
                continue
            parsed_value = _prepare_value(field, condition.value, ctx)
            if parsed_value is None:
                continue
            if condition.op == "between":
                if field.type == "date" and _closed_date_pair(parsed_value) is None:
                    continue
                if field.type == "number" and _closed_number_pair(parsed_value) is None:
                    raise ListQueryError(f"字段 {field.key} 的区间筛选值无效")
        query = _apply_joins(query, field.joins, joined_keys)
        if field.predicate_builder is not None:
            clause = field.predicate_builder(condition, field, ctx, parsed_value)
            if clause is not None:
                query = query.filter(clause)
            continue
        expression = field.filter_expression(ctx)
        if expression is None:
            raise ListQueryError(f"字段 {field.key} 未配置查询表达式")
        query = query.filter(_build_clause(field, expression, condition.op, parsed_value, ctx))
    return query


def apply_sorts(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    sorts: Iterable[object],
    *,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
) -> Query[_RowT]:
    ctx = context or ListQueryContext()
    joined_keys = joined if joined is not None else set()
    parsed = [item for item in parse_sorts(list(sorts)) if item.field not in catalog.ignored_legacy_fields]
    effective = parsed or list(catalog.default_sorts)
    for sort in effective:
        field = _require_field(catalog, sort.field, kind="排序")
        expression = field.order_expression(ctx)
        if expression is None:
            raise ListQueryError(f"字段 {field.key} 未配置排序表达式")
        query = _apply_joins(query, field.sort_joins or field.joins, joined_keys)
        null_present = field.null_present_expression(ctx)
        if null_present is not None:
            # Direction-independent: NULL-but-present rows always follow every non-null value.
            query = query.order_by(case((null_present, 1), else_=0).asc())
        if field.nulls_last:
            query = query.order_by(case((expression.is_(None), 1), else_=0).asc())
        query = query.order_by(expression.desc() if sort.direction == "desc" else expression.asc())
    return query


def apply_list_query(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    filters: Iterable[object],
    sorts: Iterable[object],
    *,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
) -> Query[_RowT]:
    joined_keys = joined if joined is not None else set()
    query = apply_filters(query, catalog, filters, context=context, joined=joined_keys)
    query = apply_sorts(query, catalog, sorts, context=context, joined=joined_keys)
    return query


def execute_list_query(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    filters: Iterable[object],
    sorts: Iterable[object],
    *,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
    skip: int = 0,
    limit: int = 100,
) -> tuple[list[_RowT], int]:
    joined_keys = joined if joined is not None else set()
    query = apply_filters(query, catalog, filters, context=context, joined=joined_keys)
    total = query.count()
    query = apply_sorts(query, catalog, sorts, context=context, joined=joined_keys)
    return query.offset(skip).limit(limit).all(), total


def build_optional_list_query(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    *,
    filters: Iterable[object] | None = None,
    sorts: Iterable[object] | None = None,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
    legacy_filters: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    legacy_sorts: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    search: str | None = None,
) -> tuple[Query[_RowT], Query[_RowT]]:
    """Return (filtered_query, ordered_query) without count or pagination."""
    ctx = context or ListQueryContext()
    joined_keys = joined if joined is not None else set()
    unified_protocol = uses_unified_list_query(filters=filters, sorts=sorts)
    filtered = apply_search(query, catalog, search, context=ctx)
    if unified_protocol:
        filtered = apply_filters(filtered, catalog, filters or [], context=ctx, joined=joined_keys)
    elif legacy_filters is not None:
        filtered = legacy_filters(filtered)
    if unified_protocol:
        ordered = apply_sorts(filtered, catalog, sorts or [], context=ctx, joined=joined_keys)
    elif legacy_sorts is not None:
        ordered = legacy_sorts(filtered)
    else:
        ordered = filtered
    return filtered, ordered


def apply_optional_list_query(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    *,
    filters: Iterable[object] | None = None,
    sorts: Iterable[object] | None = None,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
    legacy_filters: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    legacy_sorts: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    search: str | None = None,
) -> tuple[Query[_RowT], int]:
    filtered, ordered = build_optional_list_query(
        query,
        catalog,
        filters=filters,
        sorts=sorts,
        context=context,
        joined=joined,
        legacy_filters=legacy_filters,
        legacy_sorts=legacy_sorts,
        search=search,
    )
    return ordered, filtered.count()


def paginate_optional_list_query(
    query: Query[_RowT],
    catalog: ListQueryCatalog,
    *,
    skip: int = 0,
    limit: int = 100,
    filters: Iterable[object] | None = None,
    sorts: Iterable[object] | None = None,
    context: ListQueryContext | None = None,
    joined: set[str] | None = None,
    legacy_filters: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    legacy_sorts: Callable[[Query[_RowT]], Query[_RowT]] | None = None,
    search: str | None = None,
) -> tuple[list[_RowT], int]:
    query, total = apply_optional_list_query(
        query,
        catalog,
        filters=filters,
        sorts=sorts,
        context=context,
        joined=joined,
        legacy_filters=legacy_filters,
        legacy_sorts=legacy_sorts,
        search=search,
    )
    return query.offset(skip).limit(limit).all(), total


def _require_field(catalog: ListQueryCatalog, key: str, *, kind: str) -> ListQueryField:
    field = catalog.get(key)
    if field is None:
        raise ListQueryError(f"未知{kind}字段: {key}")
    return field


def _apply_joins(query: Query[_RowT], joins: Iterable[JoinSpec], joined_keys: set[str]) -> Query[_RowT]:
    for spec in joins:
        if spec.key in joined_keys or _query_already_joined(query, spec.target):
            joined_keys.add(spec.key)
            continue
        query = query.join(spec.target, spec.onclause, isouter=spec.isouter)
        joined_keys.add(spec.key)
    return query


def _query_already_joined(query: Query[_RowT], target: object) -> bool:
    setup_joins = getattr(query, "_setup_joins", None) or ()
    target_table = getattr(target, "__table__", None)
    for item in setup_joins:
        joined = item[0]
        joined_table = getattr(joined, "__table__", joined)
        if joined == target:
            return True
        if joined == target_table or joined_table == target_table:
            return True

    mapper = getattr(target, "__mapper__", target)
    for attr in ("_join_entities", "_legacy_join_entities"):
        entities = getattr(query, attr, None)
        if not entities:
            continue
        if mapper in entities or target in entities:
            return True
    try:
        from sqlalchemy.orm import Query as RuntimeQuery

        if isinstance(query, RuntimeQuery):
            for item in query.column_descriptions:
                entity = item.get("entity")
                if entity is target or getattr(entity, "__mapper__", None) is mapper:
                    return True
    except Exception:
        return False
    return False


def _is_blank_raw_value(value: object) -> bool:
    if value is None or value == "":
        return True
    return isinstance(value, list) and len(value) == 0


def _prepare_value(field: ListQueryField, value: object, context: ListQueryContext) -> object:
    parsed = _parse_value(field, value)
    if parsed is None:
        return None
    values: list[object] = parsed if isinstance(parsed, list) else [parsed]
    if field.resolve_person_aliases:
        values = [_resolve_person_alias(item, context) for item in values]
    if field.resolve_values is not None:
        values = field.resolve_values(values, context)
    if isinstance(parsed, list) or len(values) != 1:
        return values
    return values[0] if values else []


def _resolve_person_alias(value: object, context: ListQueryContext) -> object:
    text = str(value).strip().lower()
    if text in {"me", "my"} and context.current_user_id is not None:
        return str(context.current_user_id)
    return value


def _parse_value(field: ListQueryField, value: object) -> object:
    if value is None or value == "":
        return None
    if isinstance(value, list):
        parsed = [_parse_value(field, item) for item in value]
        return [item for item in parsed if item is not None]
    if field.enum_type is not None:
        return _parse_enum(field.enum_type, value)
    if field.type == "number":
        return _parse_number(value)
    if field.type == "date":
        return parse_date_value(value)
    return str(value).strip()


def _parse_enum(enum_type: Iterable[object], value: object) -> object:
    text = str(value).strip()
    for member in enum_type:
        member_value = member.value if isinstance(member, Enum) else member
        member_name = member.name if isinstance(member, Enum) else str(member)
        if value == member:
            return member
        if value == member_value or text == str(member_value) or text == member_name:
            return member
    return None


def _parse_number(value: object) -> Decimal | int | None:
    try:
        text = str(value).strip()
        if text == "":
            return None
        if "." in text:
            return Decimal(text)
        return int(text)
    except (TypeError, ValueError, InvalidOperation):
        return None


def _closed_date_pair(value: object) -> tuple[datetime, datetime] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    left, right = value
    if not isinstance(left, datetime) or not isinstance(right, datetime):
        return None
    if left <= right:
        return left, right
    return right, left


def _closed_number_pair(value: object) -> tuple[Decimal | int, Decimal | int] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    left, right = value
    if isinstance(left, bool) or isinstance(right, bool):
        return None
    if not isinstance(left, (int, Decimal)) or not isinstance(right, (int, Decimal)):
        return None
    if left > right:
        return None
    return left, right


def parse_date_value(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value).strip()
    if text == "":
        return None
    try:
        if len(text) == 10:
            return datetime.fromisoformat(f"{text}T00:00:00")
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _build_clause(
    field: ListQueryField,
    expression: ColumnElement[object],
    op: str,
    parsed_value: object,
    context: ListQueryContext,
) -> ColumnElement[bool]:
    if op in EMPTY_OPS:
        null_present: ColumnElement[bool] | None = field.null_present_expression(context)
        if field.treats_blank_as_empty():
            empty = or_(expression.is_(None), expression == "")
            not_empty = and_(expression.is_not(None), expression != "")
        else:
            empty = expression.is_(None)
            not_empty = expression.is_not(None)
        if null_present is not None:
            empty = and_(empty, ~null_present)
            not_empty = or_(not_empty, null_present)
        return empty if op == "is_empty" else not_empty

    if field.type == "date" and op in DATE_PRESET_OPS:
        return _date_preset_clause(field, expression, op, context)
    if field.type == "date":
        return _date_clause(field, expression, op, parsed_value)

    values = parsed_value if isinstance(parsed_value, list) else [parsed_value]
    comparable = [_enum_value(item, field) for item in values]

    if op == "in":
        return expression.in_(comparable)
    if op == "not_in":
        clause: ColumnElement[bool] = expression.notin_(comparable)
        return or_(expression.is_(None), clause) if field.neq_includes_null else clause

    if op in {"eq", "contains"} and (isinstance(parsed_value, list) or (field.type == "enum" and op == "contains")):
        if field.type == "text" and op == "contains" and not isinstance(parsed_value, list):
            return expression.like(f"%{escape_like_wildcards(str(parsed_value))}%", escape="\\")
        return expression.in_(comparable)
    if op in {"neq", "not_contains"} and (
        isinstance(parsed_value, list) or (field.type == "enum" and op == "not_contains")
    ):
        if field.type == "text" and op == "not_contains" and not isinstance(parsed_value, list):
            clause = expression.notlike(f"%{escape_like_wildcards(str(parsed_value))}%", escape="\\")
            return or_(expression.is_(None), clause) if field.neq_includes_null else clause
        clause = expression.notin_(comparable)
        return or_(expression.is_(None), clause) if field.neq_includes_null else clause
    if op == "eq":
        return expression == comparable[0]
    if op == "neq":
        clause = expression != comparable[0]
        return or_(expression.is_(None), clause) if field.neq_includes_null else clause
    if op == "gt":
        return expression > comparable[0]
    if op == "gte":
        return expression >= comparable[0]
    if op == "lt":
        return expression < comparable[0]
    if op == "lte":
        return expression <= comparable[0]
    if op == "between" and field.type == "number":
        pair = _closed_number_pair(parsed_value)
        if pair is None:
            raise ListQueryError(f"字段 {field.key} 的介于需要两个数字")
        start, end = pair
        return and_(expression >= start, expression <= end)
    if op == "contains" and field.type == "text":
        return expression.like(f"%{escape_like_wildcards(str(parsed_value))}%", escape="\\")
    if op == "not_contains" and field.type == "text":
        clause = expression.notlike(f"%{escape_like_wildcards(str(parsed_value))}%", escape="\\")
        return or_(expression.is_(None), clause) if field.neq_includes_null else clause
    raise ListQueryError(f"字段 {field.key} 不支持操作符 {op}")


def _enum_value(value: object, field: ListQueryField) -> object:
    if isinstance(value, Enum):
        return value.name if field.enum_persist == "name" else value.value
    return value


def _date_clause(
    field: ListQueryField,
    expression: ColumnElement[object],
    op: str,
    parsed_value: object,
) -> ColumnElement[bool]:
    if op == "between":
        pair = _closed_date_pair(parsed_value)
        if pair is None:
            raise ListQueryError(f"字段 {field.key} 的介于需要两个日期")
        start_day = pair[0].date()
        end_day = pair[1].date()
        if field.date_kind == "date":
            return and_(expression >= start_day, expression <= end_day)
        start = datetime.combine(start_day, time.min)
        end = datetime.combine(end_day, time.max)
        return and_(expression >= start, expression <= end)
    if not isinstance(parsed_value, datetime):
        raise ListQueryError(f"字段 {field.key} 的日期值无法解析")
    if field.date_kind == "date":
        day = parsed_value.date()
        if op == "eq":
            return expression == day
        if op == "after":
            return expression >= day if field.date_semantics == "day_bounds" else expression > day
        if op == "before":
            return expression <= day if field.date_semantics == "day_bounds" else expression < day
        raise ListQueryError(f"字段 {field.key} 不支持操作符 {op}")

    start = datetime.combine(parsed_value.date(), time.min)
    end = datetime.combine(parsed_value.date(), time.max)
    if op == "eq":
        return and_(expression >= start, expression <= end)
    if op == "after":
        return expression >= start if field.date_semantics == "day_bounds" else expression > parsed_value
    if op == "before":
        return expression <= end if field.date_semantics == "day_bounds" else expression < parsed_value
    raise ListQueryError(f"字段 {field.key} 不支持操作符 {op}")


def _shift_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(day.day, last_day))


def _date_preset_bounds(op: str, today: date) -> tuple[date, date]:
    if op == "past_3_days":
        return today - timedelta(days=2), today
    if op == "past_1_week":
        return today - timedelta(days=6), today
    if op == "past_1_month":
        return _shift_months(today, -1), today
    quarter_start = date(today.year, (today.month - 1) // 3 * 3 + 1, 1)
    quarter_end = _shift_months(quarter_start, 3) - timedelta(days=1)
    if op == "current_quarter":
        return quarter_start, quarter_end
    if op == "previous_quarter":
        return _shift_months(quarter_start, -3), quarter_start - timedelta(days=1)
    if op == "current_year":
        return date(today.year, 1, 1), date(today.year + 1, 1, 1) - timedelta(days=1)
    if op == "previous_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    raise ListQueryError(f"不支持的日期快捷项 {op}")


def _date_preset_clause(
    field: ListQueryField,
    expression: ColumnElement[object],
    op: str,
    context: ListQueryContext,
) -> ColumnElement[bool]:
    start_day, end_day = _date_preset_bounds(op, context.business_today())
    if field.date_kind == "date":
        return and_(expression >= start_day, expression <= end_day)
    start = datetime.combine(start_day, time.min)
    end = datetime.combine(end_day, time.max)
    return and_(expression >= start, expression <= end)
