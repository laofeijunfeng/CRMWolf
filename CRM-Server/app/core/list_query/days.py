from __future__ import annotations

from typing import Any

from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import FunctionElement
from sqlalchemy.types import Integer


class DaysBetween(FunctionElement[int]):
    """Dialect-portable whole calendar days from start to end (date parts only)."""

    type = Integer()
    inherit_cache = True
    name = "days_between"


@compiles(DaysBetween, "mysql")  # type: ignore[no-untyped-call, untyped-decorator]
def _mysql_days_between(element: DaysBetween, compiler: Any, **kw: Any) -> str:  # noqa: ANN401
    start, end = list(element.clauses)
    return f"DATEDIFF({compiler.process(end, **kw)}, {compiler.process(start, **kw)})"


@compiles(DaysBetween, "sqlite")  # type: ignore[no-untyped-call, untyped-decorator]
def _sqlite_days_between(element: DaysBetween, compiler: Any, **kw: Any) -> str:  # noqa: ANN401
    start, end = list(element.clauses)
    return (
        f"CAST(julianday(date({compiler.process(end, **kw)})) - "
        f"julianday(date({compiler.process(start, **kw)})) AS INTEGER)"
    )


def days_between(start: Any, end: Any) -> DaysBetween:  # noqa: ANN401
    return DaysBetween(start, end)
