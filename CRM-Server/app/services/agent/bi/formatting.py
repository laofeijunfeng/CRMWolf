"""Server-side display strings for aggregate values; the UI never formats numbers."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.agent.query.schemas import AnalyticsValueFormat

_CENT = Decimal("0.01")
_UNIT = Decimal(1)
_TENTH = Decimal("0.1")


def format_display(value: Decimal, value_format: AnalyticsValueFormat) -> str:
    """Round half up, then sign only a non-zero result so ``-0`` is never shown."""

    if value_format == "money":
        rounded = value.quantize(_CENT, rounding=ROUND_HALF_UP)
        return f"{_sign(rounded)}¥{abs(rounded):,.2f}"
    if value_format == "number":
        rounded = value.quantize(_UNIT, rounding=ROUND_HALF_UP)
        return f"{_sign(rounded)}{abs(rounded):,.0f}"
    if value_format == "decimal":
        rounded = value.quantize(_TENTH, rounding=ROUND_HALF_UP)
        return f"{_sign(rounded)}{abs(rounded):,.1f}"
    rounded = (value * 100).quantize(_TENTH, rounding=ROUND_HALF_UP)
    return f"{_sign(rounded)}{abs(rounded):.1f}%"


def format_point_display(value: Decimal) -> str:
    """A ratio difference in percentage points with an explicit sign, e.g. ``+2.4pt`` / ``-4.7pt``."""

    rounded = (value * 100).quantize(_TENTH, rounding=ROUND_HALF_UP)
    if rounded == 0:
        return f"{abs(rounded):.1f}pt"
    return f"{'-' if rounded < 0 else '+'}{abs(rounded):.1f}pt"


def _sign(rounded: Decimal) -> str:
    return "-" if rounded < 0 else ""
