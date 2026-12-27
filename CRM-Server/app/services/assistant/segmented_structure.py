# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.
"""Organize a transcript over 20k characters in segments and merge the parts (CRM-167).

Each segment is one model call whose result is logged on the task before the next
call, so a recovered or reprocessed attempt resumes at the first missing segment.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import TYPE_CHECKING, TypeVar

from app.models.assistant import AssistantAction
from app.services.assistant.failure_contract import (
    AssistantFailureCode,
    attempt_budget_remaining,
)
from app.services.assistant.llm_contracts import StructureDraftResult
from app.services.assistant.model_transport import AssistantLLMError
from app.services.assistant.task_state import TaskUpdate, apply_task_update
from app.services.customer_activity_ai.schemas import (
    ActivityContent,
    ActivityParticipants,
    normalize_legacy_activity_content,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.services.assistant.events import ProgressReporter, TurnStage
    from app.services.assistant.intake import KindStructurer

# One model call reads at most this much user text; longer input is organized in segments.
SINGLE_CALL_LIMIT = 20_000
SEGMENT_SIZE = 6_000
# Paragraph, line, then sentence ends; a speaker turn in a transcript starts on a new line.
_BOUNDARIES = ("\n\n", "\n", "。", "\uff01", "\uff1f", ". ")
_SEGMENT_ACTION = "structure_segment"
MAX_CONCURRENT_SEGMENTS = 3
_MIN_SEGMENT_BUDGET_SECONDS = 1.0
_MIN_RETRY_BUDGET_SECONDS = 10.0

T = TypeVar("T")


def split_transcript(text: str, size: int = SEGMENT_SIZE) -> list[tuple[int, str]]:
    """(offset, chunk) pairs that concatenate back to ``text`` exactly.

    A chunk ends at the last boundary in the second half of its window, or is cut hard.
    """

    if len(text) <= SINGLE_CALL_LIMIT:
        return [(0, text)]
    chunks: list[tuple[int, str]] = []
    start = 0
    while len(text) - start > size:
        window = text[start : start + size]
        cut = size
        for mark in _BOUNDARIES:
            at = window.rfind(mark)
            if at >= size // 2:
                cut = at + len(mark)
                break
        chunks.append((start, window[:cut]))
        start += cut
    chunks.append((start, text[start:]))
    return chunks


def _union(groups: Iterable[list[T]]) -> list[T]:
    merged: list[T] = []
    for items in groups:
        merged.extend(item for item in items if item not in merged)
    return merged


def _first(values: Iterable[str]) -> str:
    return next((value for value in values if value.strip()), "")


def _last(values: Iterable[str]) -> str:
    return _first(reversed(list(values)))


def _activity(part: StructureDraftResult) -> ActivityContent:
    if part.content_json is not None:
        return ActivityContent.model_validate(normalize_legacy_activity_content(part.content_json))
    return ActivityContent(
        content=part.content,
        participants=ActivityParticipants(),
        action_items=[],
        risks=[],
        next_action=part.next_action,
        next_follow_time_text=part.next_follow_time_text,
        next_action_absence_reason="",
    )


def merge_structured(kind: str, parts: list[tuple[int, StructureDraftResult]]) -> StructureDraftResult:
    """Deterministic merge: facts accumulate in order and the last next step wins."""

    del kind
    results = [part for _, part in parts]
    activities = [_activity(part) for part in results]
    next_action = _last(item.next_action for item in activities)
    activity = ActivityContent(
        content="\n".join(item.content for item in activities if item.content.strip()),
        participants=ActivityParticipants(
            internal=_union(item.participants.internal for item in activities),
            customer=_union(item.participants.customer for item in activities),
        ),
        action_items=_union(item.action_items for item in activities),
        risks=_union(item.risks for item in activities),
        next_action=next_action,
        next_follow_time_text=_last(item.next_follow_time_text for item in activities),
        next_action_absence_reason="" if next_action else _last(
            item.next_action_absence_reason for item in activities
        ),
    )
    content = activity.content
    content_json = activity.model_dump(mode="json")
    return StructureDraftResult(
        kind_confirmed=results[0].kind_confirmed,
        content=content,
        customer_name=_first(part.customer_name for part in results),
        next_action=activity.next_action or _last(part.next_action for part in results),
        next_follow_time_text=activity.next_follow_time_text or _last(part.next_follow_time_text for part in results),
        meeting_subject=_first(part.meeting_subject for part in results),
        participants="\u3001".join(_union([part.participants] for part in results if part.participants.strip())),
        content_json=content_json,
        # Action refs are only unique inside one call.
        actions=[
            action.model_copy(
                update={
                    "quote_start": None if action.quote_start is None else action.quote_start + offset,
                    "quote_end": None if action.quote_end is None else action.quote_end + offset,
                    "action_ref": f"s{index}-{action.action_ref}"[:64],
                }
            )
            for index, (offset, part) in enumerate(parts, start=1)
            for action in part.actions
        ],
        structuring_model=_first(part.structuring_model for part in results),
    )


def _saved_parts(db: Session, task: AssistantTask, key: str) -> dict[int, StructureDraftResult]:
    """Parts logged for this exact input since the last organize that was applied to the draft."""

    rows = (
        db.query(AssistantAction)
        .filter(
            AssistantAction.task_id == task.id,
            AssistantAction.team_id == task.team_id,
            AssistantAction.action.in_((_SEGMENT_ACTION, "structure_draft")),
        )
        .order_by(AssistantAction.id)
        .all()
    )
    parts: dict[int, StructureDraftResult] = {}
    for row in rows:
        if row.action == "structure_draft":
            if row.result_json.get("accepted") is True:
                parts = {}
        elif row.input_json.get("key") == key and isinstance(index := row.input_json.get("index"), int):
            parts[index] = StructureDraftResult.model_validate(row.result_json)
    return parts


async def _structure_segment(
    db: Session,
    task: AssistantTask,
    structurer: KindStructurer,
    *,
    kind: str,
    chunk: str,
    reporter: ProgressReporter,
    stage: TurnStage | None,
    segment: tuple[int, int],
) -> StructureDraftResult:
    """Read one segment within the remaining attempt budget; retry once on timeout if budget allows."""

    remaining = attempt_budget_remaining()
    if remaining is not None and remaining <= _MIN_SEGMENT_BUDGET_SECONDS:
        raise AssistantLLMError("会议纪要整理：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
    try:
        return await structurer.structure(db, team_id=task.team_id, kind=kind, user_text=chunk)
    except AssistantLLMError as exc:
        if exc.code is not AssistantFailureCode.UPSTREAM_TIMEOUT:
            raise
        retry_remaining = attempt_budget_remaining()
        if retry_remaining is not None and retry_remaining <= _MIN_RETRY_BUDGET_SECONDS:
            raise
    # A fresh report moves the overdue-turn sweeper's anchor (turns.close_overdue_turn) with the retry window.
    reporter.stage_start(stage, segment=segment)
    return await structurer.structure(db, team_id=task.team_id, kind=kind, user_text=chunk)


async def structure_in_segments(
    db: Session,
    task: AssistantTask,
    structurer: KindStructurer,
    *,
    kind: str,
    text: str,
    reporter: ProgressReporter,
    stage: TurnStage | None,
) -> StructureDraftResult:
    """Organize missing segments in parallel (bounded concurrency), persist sequentially, and merge in order."""

    chunks = split_transcript(text)
    key = hashlib.sha256(f"{kind}\n{text}".encode()).hexdigest()
    saved = _saved_parts(db, task, key)
    total = len(chunks)
    missing = [
        (index, chunk)
        for index, (_offset, chunk) in enumerate(chunks, start=1)
        if index not in saved
    ]
    completed: dict[int, StructureDraftResult] = {}
    first_error: BaseException | None = None
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_SEGMENTS)

    async def _run_one(index: int, chunk: str) -> None:
        nonlocal first_error
        async with semaphore:
            if first_error is not None:
                return
            segment = (index, total)
            reporter.stage_start(stage, segment=segment)
            started = time.monotonic()
            try:
                part = await _structure_segment(
                    db,
                    task,
                    structurer,
                    kind=kind,
                    chunk=chunk,
                    reporter=reporter,
                    stage=stage,
                    segment=segment,
                )
            except Exception as exc:
                reporter.stage_failed(stage, segment=segment)
                if first_error is None:
                    first_error = exc
                return
            reporter.stage_done(stage, ms=int((time.monotonic() - started) * 1000), segment=segment)
            completed[index] = part

    if missing:
        await asyncio.gather(*(_run_one(index, chunk) for index, chunk in missing))
        # Persist completed segments sequentially on the caller's Session before raising any error,
        # so resumed runs skip already-structured segments without concurrent Session mutation.
        for index in sorted(completed):
            apply_task_update(
                db,
                task,
                TaskUpdate(
                    action_actor="SYSTEM",
                    action_name=_SEGMENT_ACTION,
                    action_input={"key": key, "index": index, "total": total},
                    action_result=completed[index].model_dump(mode="json"),
                ),
            )
            db.commit()
        if first_error is not None:
            raise first_error

    merged_parts: list[tuple[int, StructureDraftResult]] = [
        (offset, saved[index] if index in saved else completed[index])
        for index, (offset, _chunk) in enumerate(chunks, start=1)
    ]
    return merge_structured(kind, merged_parts)
