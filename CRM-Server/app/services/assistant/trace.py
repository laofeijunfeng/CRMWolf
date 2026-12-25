"""Build the「这一轮的记录」view and admin trace export from stored entries; zero model or tool calls."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError

from app.crud import assistant_conversation as crud
from app.schemas.assistant_trace import (
    LOOP_OUTCOME_REASONS,
    LOOP_OUTCOMES,
    EntryTrace,
    EntryTraceStep,
    EntryTraceToolCall,
    LoopOutcome,
    LoopOutcomeReason,
    TraceAttempt,
    TraceExportCall,
    TraceExportEntry,
    TraceExportStep,
    TracesExportResponse,
)
from app.services.assistant.loop.trace import read_stored_trace
from app.services.assistant.tagging import TagSet
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant_conversation import AssistantConversationEntry
    from app.services.assistant.loop.contracts import LoopTraceStep, LoopTraceToolCall

EXPORT_DEFAULT_DAYS = 7
EXPORT_MAX_DAYS = 90
EXPORT_LIMIT_MIN = 1
EXPORT_LIMIT_MAX = 200


def _to_entry_step(step: LoopTraceStep) -> EntryTraceStep:
    """Project a stored trace step onto the single-entry wire shape (tags omitted for strict frontend compat)."""
    return EntryTraceStep(
        step=step.step,
        title=step.title,
        status=step.status,
        description=step.description,
        elapsed_ms=step.elapsed_ms,
        model_ms=step.model_ms,
        tool_ms=step.tool_ms,
        rejected=step.rejected,
        rejection_code=step.rejection_code,
        calls=[
            EntryTraceToolCall(
                tool=call.tool,
                call_index=call.call_index,
                attempt=call.attempt,
                arguments_summary=call.arguments_summary,
                source=call.source,
                conditions=list(call.conditions),
                verify_route=call.verify_route,
                status=call.status,
                elapsed_ms=call.elapsed_ms,
                hits=call.hits,
                empty=call.empty,
                clipped=call.clipped,
                scope_clipped=call.scope_clipped,
                scope_clip_reason=call.scope_clip_reason,
                error_code=call.error_code,
                error_message=call.error_message,
            )
            for call in step.calls
        ],
        model_calls=list(step.model_calls),
    )


def build_entry_trace(entry: AssistantConversationEntry) -> EntryTrace:
    """The stored trace, validated record by record; a record that does not parse is dropped and counted."""

    command = entry.command_json if isinstance(entry.command_json, dict) else {}
    steps, invalid = read_stored_trace(command.get("loop_trace"))
    outcome = command.get("loop_outcome")
    kind = outcome.get("kind") if isinstance(outcome, dict) else None
    reason = outcome.get("reason") if isinstance(outcome, dict) else None
    stored_history = command.get("loop_trace_history")
    previous: list[TraceAttempt] = []
    for item in stored_history if isinstance(stored_history, list) else []:
        if not isinstance(item, dict):
            invalid += 1
            continue
        past, dropped = read_stored_trace(item.get("steps"))
        invalid += dropped
        raw_outcome = item.get("outcome")
        previous.append(
            TraceAttempt(
                outcome=_outcome(raw_outcome.get("kind") if isinstance(raw_outcome, dict) else None),
                elapsed_ms=sum(step.elapsed_ms for step in past),
                steps=[_to_entry_step(step) for step in past],
            )
        )
    return EntryTrace(
        entry_id=entry.public_id,
        outcome=_outcome(kind),
        outcome_reason=_reason(reason),
        created_time=entry.created_time.isoformat(),
        elapsed_ms=sum(step.elapsed_ms for step in steps),
        attempts=1 + len(previous),
        invalid_steps=invalid,
        steps=[_to_entry_step(step) for step in steps],
        previous=previous,
    )


def _parse_tags(raw: object) -> TagSet | None:
    if not isinstance(raw, dict):
        return None
    try:
        parsed = TagSet.model_validate(raw)
    except ValidationError:
        return None
    return None if parsed.is_empty else parsed


def _export_calls(calls: list[LoopTraceToolCall]) -> list[TraceExportCall]:
    final_by_index: dict[int, LoopTraceToolCall] = {}
    attempts_by_index: dict[int, int] = {}
    for call in calls:
        attempts_by_index[call.call_index] = attempts_by_index.get(call.call_index, 0) + 1
        final_by_index[call.call_index] = call
    exported: list[TraceExportCall] = []
    for idx, call in sorted(final_by_index.items()):
        exported.append(
            TraceExportCall(
                tool=call.tool,
                status=call.status,
                elapsed_ms=call.elapsed_ms,
                hits=call.hits,
                empty=call.empty,
                clipped=call.clipped,
                scope_clipped=call.scope_clipped,
                error_code=call.error_code,
                retry_count=max(0, attempts_by_index[idx] - 1),
                tags=_parse_tags(call.tags),
            )
        )
    return exported


def _encode_cursor(created_time: datetime, entry_id: int) -> str:
    return f"{created_time.isoformat()}|{entry_id}"


def _decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        raw_ts, raw_id = cursor.rsplit("|", 1)
        return datetime.fromisoformat(raw_ts), int(raw_id)
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid cursor") from exc


def export_team_traces(
    db: Session,
    *,
    team_id: int,
    since: date | None = None,
    until: date | None = None,
    limit: int = 100,
    cursor: str | None = None,
) -> TracesExportResponse:
    """Admin-only structured export of a team's stored loop traces (whitelist fields only, no user text)."""
    if not EXPORT_LIMIT_MIN <= limit <= EXPORT_LIMIT_MAX:
        raise ValueError(f"limit must be between {EXPORT_LIMIT_MIN} and {EXPORT_LIMIT_MAX}")
    today = business_now().date()
    end_date = until or today
    start_date = since or (end_date - timedelta(days=EXPORT_DEFAULT_DAYS - 1))
    if start_date > end_date:
        raise ValueError("since must be on or before until")
    if (end_date - start_date).days + 1 > EXPORT_MAX_DAYS:
        raise ValueError(f"date range cannot exceed {EXPORT_MAX_DAYS} days")

    since_dt = datetime.combine(start_date, time.min)
    until_dt = datetime.combine(end_date + timedelta(days=1), time.min)
    cursor_time: datetime | None = None
    cursor_id: int | None = None
    if cursor:
        cursor_time, cursor_id = _decode_cursor(cursor)

    rows = crud.team_entries_for_trace_export(
        db,
        team_id=team_id,
        since=since_dt,
        until=until_dt,
        limit=limit + 1,
        cursor_time=cursor_time,
        cursor_id=cursor_id,
    )
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = _encode_cursor(page[-1][2], page[-1][0]) if has_more and page else None

    items: list[TraceExportEntry] = []
    invalid_total = 0
    for _row_id, public_id, created_time, command in page:
        raw_trace = command.get("loop_trace")
        raw_outcome = command.get("loop_outcome")
        if raw_trace is None and raw_outcome is None:
            continue
        steps, invalid = read_stored_trace(raw_trace)
        invalid_total += invalid
        stored_history = command.get("loop_trace_history")
        history_count = len(stored_history) if isinstance(stored_history, list) else 0
        kind = raw_outcome.get("kind") if isinstance(raw_outcome, dict) else None
        reason = raw_outcome.get("reason") if isinstance(raw_outcome, dict) else None
        items.append(
            TraceExportEntry(
                entry_id=public_id,
                created_time=created_time.isoformat(),
                outcome=_outcome(kind),
                outcome_reason=_reason(reason),
                attempts=1 + history_count,
                elapsed_ms=sum(step.elapsed_ms for step in steps),
                invalid_steps=invalid,
                steps=[
                    TraceExportStep(
                        step=step.step,
                        title=step.title,
                        status=step.status,
                        elapsed_ms=step.elapsed_ms,
                        model_ms=step.model_ms,
                        tool_ms=step.tool_ms,
                        rejected=step.rejected,
                        rejection_code=step.rejection_code,
                        calls=_export_calls(step.calls),
                    )
                    for step in steps
                ],
            )
        )
    return TracesExportResponse(items=items, next_cursor=next_cursor, invalid_steps_dropped=invalid_total)


def _outcome(kind: object) -> LoopOutcome | None:
    # A value outside the closed set is old or unknown data; it is reported as unknown, never guessed.
    return cast("LoopOutcome", kind) if isinstance(kind, str) and kind in LOOP_OUTCOMES else None


def _reason(reason: object) -> LoopOutcomeReason | None:
    return cast("LoopOutcomeReason", reason) if isinstance(reason, str) and reason in LOOP_OUTCOME_REASONS else None


__all__ = [
    "EXPORT_DEFAULT_DAYS",
    "EXPORT_LIMIT_MAX",
    "EXPORT_LIMIT_MIN",
    "EXPORT_MAX_DAYS",
    "build_entry_trace",
    "export_team_traces",
]
