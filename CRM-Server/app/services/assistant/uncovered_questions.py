# ruff: noqa: RUF001 -- Chinese user-facing error messages.
"""Uncovered questions of the sales assistant loop (CRM-295, CRM-307): recording, backlog flow and weekly report."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError

from app.crud.assistant_uncovered_question import (
    get_team_row,
    insert_if_absent,
    list_team_rows,
    team_rows_since,
    transition_row,
)
from app.models.assistant_uncovered_question import (
    UNCOVERED_DISMISSED,
    UNCOVERED_IN_PROGRESS,
    UNCOVERED_OPEN,
    UNCOVERED_RESOLVED,
    UNCOVERED_STATUSES,
    AssistantUncoveredQuestion,
)
from app.schemas.assistant_uncovered import (
    UncoveredExample,
    UncoveredListResponse,
    UncoveredReason,
    UncoveredResolutionKind,
    UncoveredStatus,
    UncoveredView,
    UncoveredWeekly,
    UncoveredWeekStats,
)
from app.services.assistant.loop.contracts import UNCOVERED_REASONS as UNCOVERED_REASONS
from app.services.assistant.tagging import TagSet, validate_registry_ref
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlalchemy.orm import Session

DETAIL_MAX_CHARS = 1000
NOTE_MAX_CHARS = 1000
REF_MAX_CHARS = 128
CASE_MAX_CHARS = 128
EXAMPLES_LIMIT = 20
WEEKS_MIN, WEEKS_MAX = 1, 52
LIST_LIMIT_MIN, LIST_LIMIT_MAX = 1, 200

_ALLOWED_FROM: dict[str, tuple[str, ...]] = {
    UNCOVERED_IN_PROGRESS: (UNCOVERED_OPEN,),
    UNCOVERED_RESOLVED: (UNCOVERED_OPEN, UNCOVERED_IN_PROGRESS),
    UNCOVERED_DISMISSED: (UNCOVERED_OPEN, UNCOVERED_IN_PROGRESS),
}

_REASON_LABELS: dict[str, str] = {
    "not_in_crm": "缺少数据或字段",
    "unsupported_combination": "暂不支持组合",
    "permission_denied": "权限不足",
    "not_found": "未查到记录",
    "out_of_scope": "超出能力范围",
}


class UncoveredQuestionError(ValueError):
    """Typed domain error carrying an HTTP status code (404/409/422)."""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


def _normalize_tags(raw: TagSet | Mapping[str, object] | None) -> TagSet:
    if raw is None:
        return TagSet()
    if isinstance(raw, TagSet):
        return raw
    try:
        return TagSet.model_validate(dict(raw))
    except ValidationError:
        return TagSet()


def _row_tags(row: AssistantUncoveredQuestion) -> TagSet:
    raw = getattr(row, "tags_json", None)
    return _normalize_tags(raw if isinstance(raw, dict) else None)


def _row_status(row: AssistantUncoveredQuestion) -> UncoveredStatus:
    value = getattr(row, "status", None)
    if value in UNCOVERED_STATUSES:
        return cast("UncoveredStatus", value)
    return "OPEN"


def _to_view(row: AssistantUncoveredQuestion) -> UncoveredView:
    kind = row.resolution_kind if row.resolution_kind in {"registry", "query"} else None
    return UncoveredView(
        id=int(row.id),
        entry_public_id=row.entry_public_id,
        week=_week_label(_iso_key(row.created_time)),
        reason=cast("UncoveredReason", row.reason),
        detail=row.detail,
        tags=_row_tags(row),
        status=_row_status(row),
        resolution_kind=cast("UncoveredResolutionKind | None", kind),
        resolution_ref=row.resolution_ref,
        resolution_case=row.resolution_case,
        resolution_note=row.resolution_note,
        handler_user_id=int(row.handler_user_id) if row.handler_user_id is not None else None,
        created_time=row.created_time.isoformat(),
        updated_time=row.updated_time.isoformat() if row.updated_time is not None else None,
        resolved_time=row.resolved_time.isoformat() if row.resolved_time is not None else None,
    )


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
    tags: TagSet | Mapping[str, object] | None = None,
) -> bool:
    """Record one uncovered entry inside the caller's transaction; False when nothing was written.

    Nothing is written for a reason outside ``UNCOVERED_REASONS`` (``None`` included) or for an entry the team
    already recorded. The detail is what the model said is missing; any run of the owner's own sentence it
    quoted is replaced (ADR 0013 §6: the row never carries the user's original words).
    """
    if reason is None or reason not in UNCOVERED_REASONS:
        return False
    normalized = _normalize_tags(tags)
    tags_json = None if normalized.is_empty else normalized.model_dump(mode="json")
    return insert_if_absent(
        db,
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        entry_public_id=entry_public_id,
        reason=reason,
        detail=strip_verbatim(detail, question)[:DETAIL_MAX_CHARS],
        tags_json=tags_json,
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


def _matches_query(row: AssistantUncoveredQuestion, row_tags: TagSet, needle: str) -> bool:
    parts = (
        row.detail or "",
        _week_label(_iso_key(row.created_time)),
        row.reason or "",
        _REASON_LABELS.get(row.reason, ""),
        *row_tags.objects,
        *row_tags.fields,
        *row_tags.calibers,
        row.resolution_ref or "",
        row.resolution_case or "",
        row.resolution_note or "",
    )
    return needle in " ".join(part for part in parts if part).lower()


def list_uncovered_questions(
    db: Session,
    *,
    team_id: int,
    status: str | None = None,
    reason: str | None = None,
    object_tag: str | None = None,
    field_tag: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> UncoveredListResponse:
    """Admin backlog list with team isolation and optional status/reason/object/field/search filters."""
    if not LIST_LIMIT_MIN <= limit <= LIST_LIMIT_MAX:
        raise UncoveredQuestionError(f"limit must be between {LIST_LIMIT_MIN} and {LIST_LIMIT_MAX}", status_code=422)
    if offset < 0:
        raise UncoveredQuestionError("offset must be >= 0", status_code=422)
    if status is not None and status not in UNCOVERED_STATUSES:
        raise UncoveredQuestionError(f"unsupported status: {status}", status_code=422)
    if reason is not None and reason not in UNCOVERED_REASONS:
        raise UncoveredQuestionError(f"unsupported reason: {reason}", status_code=422)

    rows = list_team_rows(db, team_id=team_id, status=status, reason=reason)
    obj_filter = (object_tag or "").strip() or None
    fld_filter = (field_tag or "").strip() or None
    needle = (q or "").strip().lower()
    filtered: list[AssistantUncoveredQuestion] = []
    for row in rows:
        if obj_filter or fld_filter or needle:
            row_tags = _row_tags(row)
            if obj_filter and obj_filter not in row_tags.objects:
                continue
            if fld_filter and fld_filter not in row_tags.fields:
                continue
            if needle and not _matches_query(row, row_tags, needle):
                continue
        filtered.append(row)

    total = len(filtered)
    page = filtered[offset : offset + limit]
    return UncoveredListResponse(items=[_to_view(row) for row in page], total=total)


def get_uncovered_question(db: Session, *, team_id: int, question_id: int) -> UncoveredView:
    row = get_team_row(db, team_id=team_id, question_id=question_id)
    if row is None:
        raise UncoveredQuestionError("未找到这条没覆盖的问题", status_code=404)
    return _to_view(row)


def transition_uncovered_question(
    db: Session,
    *,
    team_id: int,
    question_id: int,
    admin_user_id: int,
    status: str,
    resolution_kind: str | None = None,
    resolution_ref: str | None = None,
    resolution_case: str | None = None,
    note: str = "",
) -> UncoveredView:
    """Move an uncovered question along OPEN -> IN_PROGRESS -> RESOLVED|DISMISSED with conditional update."""
    allowed_from = _ALLOWED_FROM.get(status)
    if allowed_from is None:
        raise UncoveredQuestionError(f"unsupported target status: {status}", status_code=422)

    clean_note = note.strip()[:NOTE_MAX_CHARS]
    clean_kind: str | None = None
    clean_ref: str | None = None
    clean_case: str | None = None

    if status == UNCOVERED_DISMISSED:
        if not clean_note:
            raise UncoveredQuestionError("请填写不处理原因", status_code=422)
    elif status == UNCOVERED_RESOLVED:
        if resolution_kind not in {"registry", "query"}:
            raise UncoveredQuestionError("请选择处理类型（登记项或查询能力）", status_code=422)
        clean_kind = resolution_kind
        clean_ref = (resolution_ref or "").strip()[:REF_MAX_CHARS]
        if not clean_ref:
            raise UncoveredQuestionError("请填写登记项或查询能力", status_code=422)
        if clean_kind == "registry" and not validate_registry_ref(clean_ref):
            raise UncoveredQuestionError(f"未在 CRM-305 登记中找到：{clean_ref}", status_code=422)
        raw_case = (resolution_case or "").strip()
        if not raw_case or "\n" in raw_case or "\r" in raw_case or len(raw_case) > CASE_MAX_CHARS:
            raise UncoveredQuestionError("请填写有效的回归用例名", status_code=422)
        clean_case = raw_case

    existing = get_team_row(db, team_id=team_id, question_id=question_id)
    if existing is None:
        raise UncoveredQuestionError("未找到这条没覆盖的问题", status_code=404)
    if _row_status(existing) not in allowed_from:
        raise UncoveredQuestionError("当前状态不允许这项操作，请刷新列表后重试", status_code=409)

    now = business_now()
    updated = transition_row(
        db,
        team_id=team_id,
        question_id=question_id,
        allowed_from=allowed_from,
        status=status,
        handler_user_id=admin_user_id,
        updated_time=now,
        resolution_kind=clean_kind,
        resolution_ref=clean_ref,
        resolution_case=clean_case,
        resolution_note=clean_note or None,
        resolved_time=now if status == UNCOVERED_RESOLVED else None,
    )
    if not updated:
        raise UncoveredQuestionError("状态已变更，请刷新列表后重试", status_code=409)
    db.commit()
    refreshed = get_team_row(db, team_id=team_id, question_id=question_id)
    assert refreshed is not None
    return _to_view(refreshed)


def weekly_uncovered_questions(
    db: Session,
    *,
    team_id: int,
    weeks: int = 12,
    status: str | None = None,
) -> UncoveredWeekly:
    """The team's uncovered questions counted per ISO week (Monday to Sunday, business timezone), oldest week first."""
    if not WEEKS_MIN <= weeks <= WEEKS_MAX:
        raise ValueError(f"weeks must be between {WEEKS_MIN} and {WEEKS_MAX}, got {weeks}")
    if status is not None and status not in UNCOVERED_STATUSES:
        raise UncoveredQuestionError(f"unsupported status: {status}", status_code=422)
    first_monday = _week_monday(business_now().date()) - timedelta(weeks=weeks - 1)
    rows = team_rows_since(db, team_id=team_id, since=datetime.combine(first_monday, time.min), status=status)

    rows_of_week: dict[tuple[int, int], list[AssistantUncoveredQuestion]] = {}
    for row in rows:
        rows_of_week.setdefault(_iso_key(row.created_time), []).append(row)

    stats: list[UncoveredWeekStats] = []
    in_range: list[AssistantUncoveredQuestion] = []
    for offset in range(weeks):
        monday = first_monday + timedelta(weeks=offset)
        week_rows = rows_of_week.get(_iso_key(monday), [])
        reason_counts = Counter(row.reason for row in week_rows)
        status_counts: Counter[str] = Counter(_row_status(row) for row in week_rows)
        in_range.extend(week_rows)
        stats.append(
            UncoveredWeekStats(
                week=_week_label(_iso_key(monday)),
                week_start=monday.isoformat(),
                total=len(week_rows),
                by_reason=_by_reason(reason_counts),
                by_status=_by_status(status_counts),
                resolved=status_counts[UNCOVERED_RESOLVED],
            )
        )

    newest_first = sorted(in_range, key=lambda row: (row.created_time, row.id), reverse=True)
    examples = [
        UncoveredExample(
            id=int(row.id),
            week=_week_label(_iso_key(row.created_time)),
            reason=cast("UncoveredReason", row.reason),
            detail=row.detail,
            status=_row_status(row),
            tags=_row_tags(row),
            resolution_kind=cast(
                "UncoveredResolutionKind | None",
                row.resolution_kind if row.resolution_kind in {"registry", "query"} else None,
            ),
            resolution_ref=row.resolution_ref,
            resolution_case=row.resolution_case,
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


def _by_status(counts: Counter[str]) -> dict[UncoveredStatus, int]:
    """The breakdown names every workflow status, counted or not."""
    return {cast("UncoveredStatus", item): counts[item] for item in UNCOVERED_STATUSES}


def _week_label(iso_key: tuple[int, int]) -> str:
    iso_year, iso_week = iso_key
    return f"{iso_year:04d}-W{iso_week:02d}"


def _week_monday(value: date | datetime) -> date:
    """The Monday of the ISO week ``value`` falls in."""
    iso = value.isocalendar()
    return date.fromisocalendar(iso.year, iso.week, 1)


__all__ = [
    "UNCOVERED_REASONS",
    "UncoveredQuestionError",
    "get_uncovered_question",
    "list_uncovered_questions",
    "record_uncovered_question",
    "strip_verbatim",
    "transition_uncovered_question",
    "weekly_uncovered_questions",
]
