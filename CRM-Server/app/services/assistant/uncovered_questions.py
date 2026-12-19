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
) -> bool:
    """Record one uncovered entry inside the caller's transaction; False when nothing was written.

    Nothing is written for a reason outside ``UNCOVERED_REASONS`` (``None`` included) or for an entry the team
    already recorded.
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
        detail=detail[:DETAIL_MAX_CHARS],
    )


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


__all__ = ["UNCOVERED_REASONS", "record_uncovered_question", "weekly_uncovered_questions"]
