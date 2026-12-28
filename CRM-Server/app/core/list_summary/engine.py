"""Outer-aggregation SQL engine for full-dataset list footer summaries."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, case, false, func, literal, not_, or_, select
from sqlalchemy.sql.selectable import Join

from app.core.list_summary.types import NUMERIC_SUMMARY_KINDS, SummaryColumnSpec
from app.schemas.list_summary import ColumnSummaryStats, ListSummaryResponse

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sqlalchemy.orm import Query, Session

    from app.core.list_query.types import JoinSpec, ListQueryContext


def _collect_table_names(froms: Iterable[Any]) -> set[str]:
    names: set[str] = set()
    stack = list(froms)
    while stack:
        item = stack.pop()
        if isinstance(item, Join):
            stack.append(item.left)
            stack.append(item.right)
            continue
        name = getattr(item, "name", None)
        if isinstance(name, str):
            names.add(name)
    return names


def _target_table_name(target: object) -> str | None:
    table = getattr(target, "__table__", None)
    if table is not None:
        table_name = getattr(table, "name", None)
        if isinstance(table_name, str):
            return table_name
    name = getattr(target, "name", None)
    return name if isinstance(name, str) else None


def _ensure_joins(query: Query[Any], joins: Sequence[JoinSpec], existing_tables: set[str]) -> Query[Any]:
    for spec in joins:
        table_name = _target_table_name(spec.target)
        if table_name is not None and table_name in existing_tables:
            continue
        if spec.onclause is None:
            query = query.join(spec.target, isouter=spec.isouter)
        else:
            query = query.join(spec.target, spec.onclause, isouter=spec.isouter)
        if table_name is not None:
            existing_tables.add(table_name)
    return query


def _to_number(value: object, *, digits: int) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return round(float(value), digits)
    if isinstance(value, (int, float)):
        return round(float(value), digits)
    return round(float(str(value)), digits)


def compute_python_numeric_stats(
    values: Sequence[float | int | Decimal | None],
    *,
    kind: str = "percent",
) -> ColumnSummaryStats:
    """Compute ColumnSummaryStats for Python-derived numeric fields (e.g. business journey progress)."""
    non_null: list[float] = []
    empty_count = 0
    for item in values:
        if item is None:
            empty_count += 1
        else:
            non_null.append(float(item))
    filled_count = len(non_null)
    if filled_count == 0:
        return ColumnSummaryStats(
            kind=kind,  # type: ignore[arg-type]
            sum=None,
            avg=None,
            max=None,
            min=None,
            empty_count=empty_count,
            filled_count=0,
        )
    digits = 2 if kind in {"currency", "percent"} else 4
    total_val = sum(non_null)
    return ColumnSummaryStats(
        kind=kind,  # type: ignore[arg-type]
        sum=round(total_val, digits),
        avg=round(total_val / filled_count, 2),
        max=round(max(non_null), digits),
        min=round(min(non_null), digits),
        empty_count=empty_count,
        filled_count=filled_count,
    )


def execute_list_summary(
    db: Session,
    query: Query[Any],
    *,
    context: ListQueryContext,
    specs: Sequence[SummaryColumnSpec],
    permission_codes: set[str] | None = None,
    extra_columns: dict[str, ColumnSummaryStats] | None = None,
) -> ListSummaryResponse:
    """Run a single outer SQL aggregation over a projected subquery of the filtered list query."""
    allowed_specs: list[SummaryColumnSpec] = []
    hidden_columns: list[str] = []

    for spec in specs:
        if (
            spec.required_any_permissions
            and permission_codes is not None
            and not (permission_codes & set(spec.required_any_permissions))
        ):
            hidden_columns.append(spec.key)
            continue
        allowed_specs.append(spec)

    base_query = query.order_by(None).enable_eagerloads(False)
    get_froms = getattr(base_query.statement, "get_final_froms", None)
    existing_tables = _collect_table_names(get_froms() if callable(get_froms) else ())

    projections: list[Any] = [literal(1).label("__row_marker")]
    spec_has_null_present: list[bool] = []
    resolved_specs: list[SummaryColumnSpec] = []

    for spec in allowed_specs:
        expr = spec.resolve_expression(context)
        if expr is None:
            continue
        if spec.joins:
            base_query = _ensure_joins(base_query, spec.joins, existing_tables)
        idx = len(resolved_specs)
        projections.append(expr.label(f"col__{idx}"))
        if spec.null_present_expression_builder is not None:
            np_expr = spec.null_present_expression_builder(context)
            projections.append(func.coalesce(np_expr, false()).label(f"np__{idx}"))
            spec_has_null_present.append(True)
        else:
            spec_has_null_present.append(False)
        resolved_specs.append(spec)

    subq = base_query.with_entities(*projections).subquery("list_summary_src")

    outer_cols: list[Any] = [func.count().label("__total")]
    for idx, spec in enumerate(resolved_specs):
        col = subq.c[f"col__{idx}"]
        if spec.kind == "text" and spec.treats_blank_as_empty:
            empty_cond: Any = or_(col.is_(None), col == "")
        else:
            empty_cond = col.is_(None)
        if spec_has_null_present[idx]:
            np_col = subq.c[f"np__{idx}"]
            empty_cond = and_(empty_cond, not_(np_col))

        outer_cols.append(
            func.coalesce(func.sum(case((empty_cond, 1), else_=0)), 0).label(f"empty__{idx}")
        )
        if spec.kind in NUMERIC_SUMMARY_KINDS:
            outer_cols.append(func.sum(col).label(f"sum__{idx}"))
            outer_cols.append(func.avg(col).label(f"avg__{idx}"))
            outer_cols.append(func.max(col).label(f"max__{idx}"))
            outer_cols.append(func.min(col).label(f"min__{idx}"))

    row = db.execute(select(*outer_cols).select_from(subq)).mappings().one()
    total = int(row["__total"] or 0)

    columns: dict[str, ColumnSummaryStats] = {}
    for idx, spec in enumerate(resolved_specs):
        empty_count = int(row[f"empty__{idx}"] or 0)
        filled_count = max(0, total - empty_count)
        if spec.kind in NUMERIC_SUMMARY_KINDS:
            digits = 2 if spec.kind in {"currency", "percent"} else 4
            if total == 0 or filled_count == 0:
                columns[spec.key] = ColumnSummaryStats(
                    kind=spec.kind,
                    sum=None,
                    avg=None,
                    max=None,
                    min=None,
                    empty_count=empty_count,
                    filled_count=filled_count,
                )
            else:
                columns[spec.key] = ColumnSummaryStats(
                    kind=spec.kind,
                    sum=_to_number(row[f"sum__{idx}"], digits=digits),
                    avg=_to_number(row[f"avg__{idx}"], digits=2),
                    max=_to_number(row[f"max__{idx}"], digits=digits),
                    min=_to_number(row[f"min__{idx}"], digits=digits),
                    empty_count=empty_count,
                    filled_count=filled_count,
                )
        else:
            columns[spec.key] = ColumnSummaryStats(
                kind=spec.kind,
                sum=None,
                avg=None,
                max=None,
                min=None,
                empty_count=empty_count,
                filled_count=filled_count,
            )

    if extra_columns:
        hidden_set = set(hidden_columns)
        for key, stats in extra_columns.items():
            if key not in hidden_set:
                columns[key] = stats

    return ListSummaryResponse(
        total=total,
        columns=columns,
        hidden_columns=hidden_columns,
    )
