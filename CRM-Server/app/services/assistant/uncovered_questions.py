"""Uncovered questions of the sales assistant loop (CRM-295): what gets recorded, and the weekly report."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, cast

from app.crud.assistant_uncovered_question import insert_if_absent, team_rows_since
from app.schemas.assistant_uncovered import UncoveredExample, UncoveredReason, UncoveredWeekly, UncoveredWeekStats
from app.services.assistant.loop.contracts import UNCOVERED_REASONS as UNCOVERED_REASONS
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant_uncovered_question import AssistantUncoveredQuestion

DETAIL_MAX_CHARS = 1000
EXAMPLES_LIMIT = 20
WEEKS_MIN, WEEKS_MAX = 1, 52


def record_uncovered_question(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    conversation_id: int,
    entry_public_id: str,
    reason: str | None,
    detail: str,
    question: str = "",
) -> bool:
    """Record one uncovered entry inside the caller's transaction; False when nothing was written.

    Nothing is written for a reason outside ``UNCOVERED_REASONS`` (``None`` included) or for an entry the team
    already recorded. The detail is what the model said is missing; any run of the owner's own sentence it
    quoted is replaced (ADR 0013 §6: the row never carries the user's original words).
    """
    if reason is None or reason not in UNCOVERED_REASONS:
        return False
    return insert_if_absent(
        db,
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        entry_public_id=entry_public_id,
        reason=reason,
        detail=strip_verbatim(detail, question)[:DETAIL_MAX_CHARS],
    )


# A clause-length quote, not a topic phrase: 「没有按行业看回款的口径」 names what is missing and stays.
VERBATIM_MIN_CHARS = 10


def strip_verbatim(detail: str, question: str, *, min_chars: int = VERBATIM_MIN_CHARS) -> str:
    """Replace every clause-length run copied from ``question`` with an ellipsis."""

    if not question or not detail:
        return detail
    out: list[str] = []
    position = 0
    while position < len(detail):
        run = _longest_run(detail, question, position, min_chars)
        if run:
            out.append("…")
            position += run
        else:
            out.append(detail[position])
            position += 1
    return "".join(out)


def _longest_run(detail: str, question: str, position: int, min_chars: int) -> int:
    """Length of the longest detail[position:position + n] that occurs in question, or 0 below ``min_chars``."""

    low, high, best = min_chars, len(detail) - position, 0
    while low <= high:
        mid = (low + high) // 2
        if detail[position : position + mid] in question:
            best, low = mid, mid + 1
        else:
            high = mid - 1
    return best


def weekly_uncovered_questions(db: Session, *, team_id: int, weeks: int = 12) -> UncoveredWeekly:
    """The team's uncovered questions counted per ISO week (Monday to Sunday, business timezone), oldest week first."""
    if not WEEKS_MIN <= weeks <= WEEKS_MAX:
        raise ValueError(f"weeks must be between {WEEKS_MIN} and {WEEKS_MAX}, got {weeks}")
    first_monday = _week_monday(business_now().date()) - timedelta(weeks=weeks - 1)
    rows = team_rows_since(db, team_id=team_id, since=datetime.combine(first_monday, time.min))

    rows_of_week: dict[tuple[int, int], list[AssistantUncoveredQuestion]] = {}
    for row in rows:
        rows_of_week.setdefault(_iso_key(row.created_time), []).append(row)

    stats: list[UncoveredWeekStats] = []
    in_range: list[AssistantUncoveredQuestion] = []
    for offset in range(weeks):
        monday = first_monday + timedelta(weeks=offset)
        week_rows = rows_of_week.get(_iso_key(monday), [])
        counts = Counter(row.reason for row in week_rows)
        in_range.extend(week_rows)
        stats.append(
            UncoveredWeekStats(
                week=_week_label(_iso_key(monday)),
                week_start=monday.isoformat(),
                total=len(week_rows),
                by_reason=_by_reason(counts),
            )
        )

    newest_first = sorted(in_range, key=lambda row: (row.created_time, row.id), reverse=True)
    examples = [
        UncoveredExample(
            week=_week_label(_iso_key(row.created_time)),
            reason=cast("UncoveredReason", row.reason),
            detail=row.detail,
            created_time=row.created_time.isoformat(),
        )
        for row in newest_first[:EXAMPLES_LIMIT]
    ]
    return UncoveredWeekly(weeks=stats, total=sum(item.total for item in stats), examples=examples)


def _iso_key(value: date | datetime) -> tuple[int, int]:
    """ISO year and week: across a year boundary these are not the calendar year of ``value``."""
    iso = value.isocalendar()
    return iso.year, iso.week


def _by_reason(counts: Counter[str]) -> dict[UncoveredReason, int]:
    """The breakdown names every recordable reason, counted or not."""
    return {cast("UncoveredReason", reason): counts[reason] for reason in UNCOVERED_REASONS}


def _week_label(iso_key: tuple[int, int]) -> str:
    iso_year, iso_week = iso_key
    return f"{iso_year:04d}-W{iso_week:02d}"


def _week_monday(value: date | datetime) -> date:
    """The Monday of the ISO week ``value`` falls in."""
    iso = value.isocalendar()
    return date.fromisocalendar(iso.year, iso.week, 1)


__all__ = [
    "UNCOVERED_REASONS",
    "record_uncovered_question",
    "strip_verbatim",
    "weekly_uncovered_questions",
]
