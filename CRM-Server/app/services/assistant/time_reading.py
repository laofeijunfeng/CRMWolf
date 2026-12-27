"""Time evidence of a logged communication: the model reads the three times once, the server verifies and computes.

The reading (``ActivityReading``) names when the communication happened, when the salesperson acts next and
what the customer promised, each with the quoted phrase and its calendar parts. This module turns it into the
stored evidence the card and the gates read: every phrase must be in the source, the calendar is run here, and
a time that cannot pin a day is marked so the owner is asked instead of guessed.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm import READING_INPUT_LIMIT
from app.services.assistant.llm_contracts import ActivityReading, TimeRole, TimeSlotReading
from app.services.assistant.temporal_evidence import (
    ActionStatus,
    StoredAction,
    StoredMention,
    StoredTimeKind,
    TemporalContractError,
    TemporalFields,
    _action_for,
    _bundle,
    _computed_to_dict,
    _stored_action,
    _stored_mention,
    _write_bundle,
    compute_temporal,
    project_draft,
    temporal_waiting,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.assistant.action_evidence import SourceSegment
    from app.services.assistant.intake import KindStructurer

# Where the reading waits on the draft between the step that reads it and the step that structures the content.
READING_KEY = "time_reading"
# A follow-up or a promise dated more than this far before the record is a misread, not a date to show.
_STALE_AFTER = timedelta(days=30)
# A typed time the owner may enter instead of a sentence: an ISO date, or an ISO date with a clock.
_TYPED_TIME = re.compile(r"^(\d{4}-\d{1,2}-\d{1,2})(?:[T ](\d{1,2}:\d{2}))?$")
# A four-digit year number in a quoted phrase: a check that the phrase states a year, not a reading of it.
_YEAR_IN_TEXT = re.compile(r"(?<!\d)(?:19|20|21)\d{2}(?!\d)")
_PAST_ROLE: TimeRole = "COMMUNICATION_TIME"
_OWNER_ROLE = Literal["SALES", "CUSTOMER"]


def stored_kind(slot: TimeSlotReading) -> StoredTimeKind:
    """Which calendar reading the slot states, in the stored vocabulary."""

    if slot.segment is not None:
        return "MONTH_SEGMENT"
    if slot.month is not None and slot.day is None and slot.day_offset is None:
        return "FULL_MONTH"
    if slot.day is not None and slot.month is not None:
        return "EXPLICIT_DATE" if slot.year is not None else "MONTH_DAY"
    if slot.day is not None and slot.month_offset is not None:
        return "RELATIVE_MONTH"
    if slot.week_offset is not None and slot.weekday is not None:
        return "RELATIVE_WEEKDAY"
    if slot.day_offset is not None:
        return "RELATIVE_DAY"
    return "UNKNOWN"


def reading_fields(slot: TimeSlotReading) -> TemporalFields:
    """The slot as the calendar reads it. A month with no day is the whole month, not a day of it."""

    whole_month = slot.segment is None and slot.month is not None and slot.day is None and slot.day_offset is None
    segment: Literal["EARLY", "MID", "LATE", "WHOLE_MONTH"] | None = "WHOLE_MONTH" if whole_month else slot.segment
    return TemporalFields(
        year=slot.year,
        year_offset=slot.year_offset,
        month=slot.month,
        month_offset=slot.month_offset,
        day=slot.day,
        week_offset=slot.week_offset,
        weekday=slot.weekday,
        day_offset=slot.day_offset,
        vague=slot.vague,
        segment=segment,
        clock=slot.clock.strip() if slot.clock else None,
    )


def _resolve(slot: TimeSlotReading, role: TimeRole, anchor: datetime) -> dict[str, Any]:
    """The stored resolution of one slot; a vague or stale time stays unresolved so the owner is asked."""

    if slot.vague:
        return {"resolution_status": "UNRESOLVED", "granularity": "UNKNOWN", "ambiguity_reason": "DATE"}
    computed = compute_temporal(reading_fields(slot), anchor, already_happened=role == _PAST_ROLE)
    resolved = dict(_computed_to_dict(computed, None, anchor))
    resolved_at = resolved.get("resolved_at")
    # A date far in the past is a misread unless the phrase itself states a year: the model also fills ``year``
    # when it infers one, and an inferred year is exactly where such a misread shows.
    if (
        role != _PAST_ROLE
        and isinstance(resolved_at, datetime)
        and anchor.date() - resolved_at.date() > _STALE_AFTER
        and not _YEAR_IN_TEXT.search(slot.raw_text)
    ):
        return {"resolution_status": "UNRESOLVED", "granularity": "UNKNOWN", "ambiguity_reason": "DATE"}
    return resolved


def _ranges(records: list[SourceSegment]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    offset = 0
    for record in records:
        spans.append((offset, offset + len(record.text)))
        offset += len(record.text) + 1  # records are joined with one newline
    return spans


def _locate(
    source_text: str,
    ranges: list[tuple[int, int]],
    quote: str,
    used: set[tuple[int, int]],
    *,
    within: int | None = None,
) -> tuple[int, int, int] | None:
    """(record, start, end) of the first unused occurrence of ``quote`` inside one record.

    When the phrase occurs once and an earlier slot already took it, the occurrence is shared: the same words
    in one sentence can name both when the talk happened and what is done next; taking it twice is not a
    misread, and the quote is still in the source.
    """

    shared: tuple[int, int, int] | None = None
    start = source_text.find(quote)
    while start != -1:
        end = start + len(quote)
        indexes = [within] if within is not None else range(len(ranges))
        index = next((i for i in indexes if ranges[i][0] <= start and end <= ranges[i][1]), None)
        if index is not None:
            if (start, end) not in used:
                return index, start, end
            if shared is None:
                shared = (index, start, end)
        start = source_text.find(quote, start + 1)
    return shared


def _slot_reading(
    slot: TimeSlotReading,
    role: TimeRole,
    records: list[SourceSegment],
    source_text: str,
    ranges: list[tuple[int, int]],
    used: set[tuple[int, int]],
) -> tuple[StoredMention, StoredAction | None]:
    text = slot.raw_text.strip()
    found = _locate(source_text, ranges, text, used)
    if found is None:
        # The model rewrote the sentence: the time is kept as something to ask about, never taken as a date.
        record = records[-1]
        local_start = local_end = 0
        resolved = {"resolution_status": "UNRESOLVED", "granularity": "UNKNOWN", "ambiguity_reason": "QUOTE"}
    else:
        index, start, end = found
        record = records[index]
        used.add((start, end))
        local_start, local_end = start - ranges[index][0], end - ranges[index][0]
        resolved = _resolve(slot, role, record.recorded_at)
    # A phrase one slot took and another reused is two mentions: the role is part of what identifies one.
    identity = f"{record.segment_id}:{local_start}:{local_end}:{text}:{role}"
    mention_id = "tm_" + sha256(identity.encode()).hexdigest()[:16]
    owner_role: _OWNER_ROLE | None = (
        None if role == _PAST_ROLE else "SALES" if role == "SALES_FOLLOW_UP" else "CUSTOMER"
    )
    action: StoredAction | None = None
    if owner_role is not None:
        action_text = slot.action_text.strip() or text
        quote, quote_start, quote_end = text, local_start, local_end
        if found is not None and action_text != text:
            # The action's own words when they are in the same record: the quote covers the action and its time.
            action_hit = _locate(source_text, ranges, action_text, used, within=found[0])
            if action_hit is not None:
                used.add((action_hit[1], action_hit[2]))
                quote_start = min(found[1], action_hit[1]) - ranges[found[0]][0]
                quote_end = max(found[2], action_hit[2]) - ranges[found[0]][0]
                quote = record.text[quote_start:quote_end]
        status: ActionStatus = "PLANNED" if owner_role == "SALES" else "COMMITTED"
        identity = f"{record.segment_id}:{owner_role}:{action_text}:{quote_start}:{quote_end}"
        action = StoredAction(
            action_id="act_" + sha256(identity.encode()).hexdigest()[:16],
            owner_role=owner_role,
            owner_text=(slot.owner_text or "").strip(),
            action_text=action_text,
            temporal_mention_id=mention_id,
            source_segment_id=record.segment_id,
            evidence_quote=quote,
            quote_start=quote_start,
            quote_end=quote_end,
            action_status=status,
        )
    mention = StoredMention(
        mention_id=mention_id,
        raw_text=text,
        source_segment_id=record.segment_id,
        quote_start=local_start,
        quote_end=local_end,
        kind=stored_kind(slot),
        role=role,
        owner=(slot.owner_text or "").strip(),
        action_id=action.action_id if action is not None else None,
        confidence=1.0,
        anchor_at=record.recorded_at,
        communication_time=role == _PAST_ROLE,
        source_quotes=(
            []
            if found is None
            else [reading_fields(slot)]
        ),
    ).model_copy(update=resolved)
    return mention, action


def build_reading_evidence(
    draft: TaskDraft, reading: ActivityReading, *, source_text: str
) -> tuple[list[StoredMention], list[StoredAction]]:
    """The stored mentions and actions of one reading, each quote bound to the record that contains it."""

    records = draft.source_records
    if not records:
        return [], []
    ranges = _ranges(records)
    used: set[tuple[int, int]] = set()
    slots: list[tuple[TimeSlotReading, TimeRole]] = [
        (reading.communication_time, "COMMUNICATION_TIME"),
        (reading.next_follow_time, "SALES_FOLLOW_UP"),
        *((item, "CUSTOMER_COMMITMENT") for item in reading.customer_commitment_time),
    ]
    mentions: list[StoredMention] = []
    actions: list[StoredAction] = []
    for slot, role in slots:
        if not slot.raw_text.strip():
            continue
        mention, action = _slot_reading(slot, role, records, source_text, ranges, used)
        mentions.append(mention)
        if action is not None:
            actions.append(action)
    return mentions, actions


def _source_key(text: str) -> str:
    """The key of the text the model actually read: the opening of the source, bounded like the model input."""

    return sha256(text[:READING_INPUT_LIMIT].encode()).hexdigest()


def remember_reading(draft: TaskDraft, reading: ActivityReading, text: str) -> None:
    """Keep the reading on the draft together with the text it was made from.

    The step that reads the communication and the step that structures its content may sit in different turns
    (a kind or customer question in between); the structuring step reuses this reading when its text is the one
    read, and reads again when the sources grew since.
    """

    draft.content_json[READING_KEY] = {"source": _source_key(text), "reading": reading.model_dump(mode="json")}


def stored_reading(draft: TaskDraft, text: str) -> ActivityReading | None:
    """The reading kept on the draft when it was made from exactly ``text``; None otherwise."""

    raw = draft.content_json.get(READING_KEY)
    if not isinstance(raw, dict) or raw.get("source") != _source_key(text):
        return None
    try:
        return ActivityReading.model_validate(raw.get("reading"))
    except ValidationError:
        return None


def _where(mention: StoredMention) -> tuple[str, int, int]:
    return mention.source_segment_id, mention.quote_start, mention.quote_end


def _fold(
    previous: tuple[list[StoredMention], list[StoredAction]] | None,
    mentions: list[StoredMention],
    actions: list[StoredAction],
) -> tuple[list[StoredMention], list[StoredAction]]:
    """Fold a whole-source reading into the stored evidence.

    The reading is what the source says now, so an un-answered time it no longer sees is retired. What the
    owner answered stays as it is: the reading's mention of the answered time, of the phrase that was asked
    about, or of an answered action is dropped, so a later supplement never asks the same question again.
    """

    if previous is None:
        return mentions, actions
    old_mentions = [_stored_mention(item) for item in previous[0]]
    old_actions = [_stored_action(item) for item in previous[1]]
    known = {item.mention_id: item for item in old_mentions}
    # An answered time is one the owner settled with a date; an answer that only added another vague phrase
    # is still an open question and is replaced by the next reading like any other time.
    # A date the owner ruled out is settled the same way: the question does not come back.
    answered = [
        item
        for item in old_mentions
        if item.state == "ACTIVE"
        and item.correction_of
        and (
            (item.resolution_status == "RESOLVED" and item.resolved_at is not None)
            or item.resolution_status == "EXPLICITLY_NONE"
        )
    ]
    answered_slots = {(item.source_segment_id, item.role) for item in answered}
    asked_phrases = {_where(known[item.correction_of]) for item in answered if item.correction_of in known}
    answered_ids = {item.mention_id for item in answered}
    answered_actions = {item.action_id for item in answered} - {None}
    dropped = {
        item.mention_id
        for item in mentions
        if item.mention_id in answered_ids
        or item.action_id in answered_actions
        or _where(item) in asked_phrases
        or (item.source_segment_id, item.role) in answered_slots
    }
    fresh = [item for item in mentions if item.mention_id not in dropped]
    fresh_actions = [item for item in actions if item.temporal_mention_id not in dropped]
    fresh_ids = {item.mention_id for item in fresh}
    fresh_roles = {item.role for item in fresh}
    fresh_action_ids = {item.action_id for item in fresh_actions}
    kept: list[StoredMention] = []
    retired: set[str] = set()
    for item in old_mentions:
        if item.mention_id in fresh_ids:
            continue
        if item.state == "ACTIVE" and item.correction_of is None and item.role in fresh_roles:
            item.state = "SUPERSEDED"
            retired.add(item.mention_id)
        elif item.state == "ACTIVE" and any(
            item.action_id and item.action_id == new.action_id for new in fresh
        ):
            item.state = "SUPERSEDED"
        kept.append(item)
    kept_actions: list[StoredAction] = []
    for old_action in old_actions:
        if old_action.action_id in fresh_action_ids and old_action.action_id not in answered_actions:
            continue
        if (
            old_action.state == "ACTIVE"
            and old_action.temporal_mention_id in retired
            and old_action.action_id not in answered_actions
        ):
            old_action.state = "SUPERSEDED"
        kept_actions.append(old_action)
    return [*kept, *fresh], [*kept_actions, *fresh_actions]



def attach_reading_evidence(draft: TaskDraft, reading: ActivityReading, *, source_text: str) -> None:
    """Bind the reading to the source records and refresh the card's slots from it."""

    mentions, actions = build_reading_evidence(draft, reading, source_text=source_text)
    merged_mentions, merged_actions = _fold(_bundle(draft), mentions, actions)
    _write_bundle(draft, merged_mentions, merged_actions)
    project_draft(draft)


def typed_time(text: str) -> tuple[datetime, Literal["DATE", "DATETIME"]] | None:
    """A date typed as ISO (``2026-12-30`` or ``2026-12-30 15:00``): (the moment, DATE or DATETIME)."""

    match = _TYPED_TIME.fullmatch(text.strip())
    if match is None:
        return None
    try:
        day = date.fromisoformat(match.group(1))
        clock = time.fromisoformat(match.group(2)) if match.group(2) else None
    except ValueError:
        return None
    moment = datetime.combine(day, clock) if clock is not None else datetime.combine(day, time.min)
    return moment, "DATETIME" if clock is not None else "DATE"


def typed_time_slot(text: str) -> TimeSlotReading | None:
    """The owner typed a date instead of a sentence: read it as typed, with no model call."""

    typed = typed_time(text)
    if typed is None:
        return None
    moment, granularity = typed
    return TimeSlotReading(
        raw_text=text.strip(),
        year=moment.year,
        month=moment.month,
        day=moment.day,
        clock=moment.strftime("%H:%M") if granularity == "DATETIME" else None,
        action_text="",
    )


def asked_slot(reading: ActivityReading, role: TimeRole, answer_text: str) -> TimeSlotReading | None:
    """The time the reading gives for the role the question was about, when its words are in the answer."""

    slots: list[TimeSlotReading]
    if role == "SALES_FOLLOW_UP":
        slots = [reading.next_follow_time]
    elif role == "CUSTOMER_COMMITMENT":
        slots = list(reading.customer_commitment_time)
    else:
        slots = [reading.communication_time]
    return next((item for item in slots if item.raw_text.strip() and item.raw_text.strip() in answer_text), None)


def is_bare_time_answer(text: str, slot: TimeSlotReading) -> bool:
    """Whether the reply said nothing but the time: then it adds no fact and needs no re-organizing."""

    return all(
        unicodedata.category(char)[0] in {"P", "Z"} for char in text.replace(slot.raw_text.strip(), "")
    )


async def read_time_answer(
    db: Session,
    structurer: KindStructurer | None,
    draft: TaskDraft,
    *,
    team_id: int,
    target_id: str,
    question: str,
    text: str,
) -> tuple[str | None, TimeSlotReading | None]:
    """Fill the time the owner was asked about: (the gap when the answer gave no date, the time it gave).

    A typed ISO date is taken as it is. Anything else is read by the model as an answer to the question, and
    the time it gives for the asked role is bound to the answer record; the phrase must be in the answer.
    """

    answer = draft.source_records[-1]
    slot = typed_time_slot(text)
    if slot is None:
        if structurer is None:
            return _keep_asking(draft, target_id, "UNRECOGNIZED"), None
        reading = await structurer.read(db, team_id=team_id, user_text=text, question=question)
        role = _asked_role(draft, target_id)
        slot = asked_slot(reading, role, answer.text) if role is not None else None
        if slot is None and role is not None and reading.undated:
            # The owner says the date is not fixed: that settles the question without a date.
            return _apply_undated_answer(draft, target_id=target_id), None
    if slot is None:
        return _keep_asking(draft, target_id, "UNRECOGNIZED"), None
    return _apply_time_answer(draft, slot, target_id=target_id, answer=answer), slot


def _apply_undated_answer(draft: TaskDraft, *, target_id: str) -> str | None:
    """The owner says the asked date is not fixed: the time is kept as said, with no date, and stops blocking."""

    previous = _bundle(draft)
    spec = temporal_waiting(draft)
    if previous is None or spec is None or spec.get("mention_id") != target_id:
        raise TemporalContractError("temporal answer does not match the current wait")
    stored = [_stored_mention(item) for item in previous[0]]
    bound = [_stored_action(item) for item in previous[1]]
    target = next((item for item in stored if item.mention_id == target_id and item.state == "ACTIVE"), None)
    if target is None:
        raise TemporalContractError("temporal answer target is no longer active")
    settled = target.model_copy(
        update={
            "mention_id": "tm_" + sha256(f"undated:{target_id}".encode()).hexdigest()[:16],
            "resolution_status": "EXPLICITLY_NONE",
            "resolved_at": None,
            "ambiguity_reason": None,
            "answer_gap": None,
            "correction_of": target_id,
            "confidence": 1.0,
        }
    )
    for item in stored:
        if item.mention_id == target_id:
            item.state = "SUPERSEDED"
    for action in bound:
        if action.action_id == settled.action_id:
            action.temporal_mention_id = settled.mention_id
            action.revision += 1
    _write_bundle(draft, [*stored, settled], bound)
    if target.role == "SALES_FOLLOW_UP":
        draft.next_follow_time = DraftField(status="EXPLICITLY_NONE", value=target.raw_text)
    project_draft(draft)
    return None


def _asked_role(draft: TaskDraft, target_id: str) -> TimeRole | None:
    previous = _bundle(draft)
    if previous is None:
        raise TemporalContractError("temporal answer without evidence")
    target = next(
        (
            _stored_mention(item)
            for item in previous[0]
            if _stored_mention(item).mention_id == target_id and _stored_mention(item).state == "ACTIVE"
        ),
        None,
    )
    return target.role if target is not None else None


def _keep_asking(draft: TaskDraft, target_id: str, gap: str) -> str:
    """The answer gave nothing usable: the question stays, worded for the gap."""

    previous = _bundle(draft)
    assert previous is not None
    stored = [_stored_mention(item) for item in previous[0]]
    bound = [_stored_action(item) for item in previous[1]]
    target = next((item for item in stored if item.mention_id == target_id and item.state == "ACTIVE"), None)
    if target is None:
        raise TemporalContractError("temporal answer target is no longer active")
    target.answer_gap = gap
    _write_bundle(draft, stored, bound)
    project_draft(draft)
    return gap


def _apply_time_answer(draft: TaskDraft, slot: TimeSlotReading, *, target_id: str, answer: SourceSegment) -> str | None:
    previous = _bundle(draft)
    spec = temporal_waiting(draft)
    if previous is None or spec is None or spec.get("mention_id") != target_id:
        raise TemporalContractError("temporal answer does not match the current wait")
    stored = [_stored_mention(item) for item in previous[0]]
    bound = [_stored_action(item) for item in previous[1]]
    target = next((item for item in stored if item.mention_id == target_id and item.state == "ACTIVE"), None)
    if target is None:
        raise TemporalContractError("temporal answer target is no longer active")
    action = _action_for(target, bound)
    if action is None or action.state != "ACTIVE":
        raise TemporalContractError("temporal answer has no current action")

    raw = slot.raw_text.strip()
    start = answer.text.find(raw)
    end = start + len(raw)
    fields = reading_fields(slot)
    # The owner's own answer is taken even when it lies in the past: the stale-date guard is for misread source.
    resolved = dict(_computed_to_dict(compute_temporal(fields, answer.recorded_at), None, answer.recorded_at))
    mention_id = "tm_" + sha256(f"{answer.segment_id}:{start}:{end}:{raw}:{target.role}".encode()).hexdigest()[:16]
    mention = StoredMention(
        mention_id=mention_id,
        raw_text=raw,
        source_segment_id=answer.segment_id,
        quote_start=start,
        quote_end=end,
        kind=stored_kind(slot),
        role=target.role,
        owner=target.owner or (slot.owner_text or "").strip(),
        action_id=action.action_id,
        confidence=1.0,
        anchor_at=answer.recorded_at,
        communication_time=False,
        correction_of=target_id,
        source_quotes=[fields],
    ).model_copy(update=resolved)
    settled = mention.resolution_status == "RESOLVED" and mention.resolved_at is not None
    gap = None
    if not settled:
        mention.answer_gap = "INVALID_DATE" if mention.ambiguity_reason == "INVALID_DATE" else "DATE"
        gap = mention.answer_gap
    kept = [item for item in stored if item.mention_id != mention_id]
    for item in kept:
        if item.state == "ACTIVE" and item.action_id == action.action_id:
            item.state = "SUPERSEDED"
    stored = [*kept, mention]
    action.temporal_mention_id = mention_id
    action.revision += 1
    if settled:
        _redate(draft, action, target.raw_text, raw)
        if target.role == "SALES_FOLLOW_UP":
            draft.next_follow_time = DraftField(status="ACCEPTED", value=raw)
    _write_bundle(draft, stored, bound)
    project_draft(draft)
    return gap


def _redate(draft: TaskDraft, action: StoredAction, old: str, new: str) -> None:
    """The action and the next step said the time in the old words: say it in the answered ones."""

    if not old or old == new:
        return
    action.action_text = action.action_text.replace(old, new)
    value = draft.next_action.value or ""
    if old in value:
        draft.next_action = draft.next_action.model_copy(update={"value": value.replace(old, new)})
    summary = draft.content_json.get("next_action")
    if isinstance(summary, str) and old in summary:
        draft.content_json["next_action"] = summary.replace(old, new)
