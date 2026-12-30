"""Stored time evidence of an activity draft: the calendar arithmetic, the bundle, and what the card and the gates read.

The model reads the times of a logged communication (``time_reading``); nothing here reads a sentence. A stored
mention carries the quoted phrase bound to its source record together with the calendar fields the model stated.
``compute_temporal`` turns those fields into a date; the rest projects the evidence onto the draft, the card and
the one time question the owner may be asked.
"""
# ruff: noqa: RUF001

from __future__ import annotations

import calendar
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ModelDraftAction, TimeRole  # noqa: TC001 -- pydantic annotations

if TYPE_CHECKING:
    from collections.abc import Sequence

StoredTimeKind = Literal[
    "EXPLICIT_DATE",
    "MONTH_DAY",
    "MONTH_SEGMENT",
    "FULL_MONTH",
    "RELATIVE_DAY",
    "RELATIVE_MONTH",
    "RELATIVE_WEEKDAY",
    "UNKNOWN",
]
MonthSegmentName = Literal["EARLY", "MIDDLE", "LATE"]
MentionGranularity = Literal["DATE", "DATETIME", "UNKNOWN", "MONTH_SEGMENT", "FULL_MONTH"]

PROTOCOL_VERSION = "temporal-evidence-v1"
PARSER_VERSION: Literal["assistant-date-v2"] = "assistant-date-v2"
POLICY_VERSION: Literal["bare-day-v1"] = "bare-day-v1"
Resolution = Literal["RESOLVED", "AMBIGUOUS", "UNRESOLVED", "EXPLICITLY_NONE"]
EvidenceState = Literal["ACTIVE", "SUPERSEDED", "EXPLICITLY_NONE"]
ActionStatus = Literal["PLANNED", "COMPLETED", "COMMITTED", "UNKNOWN"]
_LABEL_WHITESPACE = re.compile(r"\s+")
_STRUCTURED_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
_DIGIT = re.compile(r"\d")
_SEGMENT_MAP: dict[str, MonthSegmentName] = {"EARLY": "EARLY", "MID": "MIDDLE", "LATE": "LATE"}
_FUZZY_TIME_LABEL = "（模糊时间，未确定具体日期）"
_FULL_MONTH_LABEL = "（整月，未确定具体日期）"

logger = logging.getLogger(__name__)

_QUOTE_CHARS = frozenset("“”‘’「」『』《》\"'")
_ZERO_WIDTH_CHARS = frozenset("\u200b\u200c\u200d\ufeff")
_PUNCT_CANONICAL: dict[str, str] = {
    "，": ",",
    "、": ",",
    "。": ".",
    "：": ":",
    "；": ";",
    "？": "?",
    "！": "!",
    "（": "(",
    "【": "(",
    "〔": "(",
    "）": ")",
    "】": ")",
    "〕": ")",
    "—": "-",
    "–": "-",
    "－": "-",
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "―": "-",
    "～": "~",
    "·": ".",
    "•": ".",
    "・": ".",
}
_MIN_TOLERANT_ALNUM = 2

class TemporalContractError(ValueError):
    """Model evidence contradicted the source text or the closed vocabulary."""

    def __init__(self, message: str, *, failure_origin: str = "model_output") -> None:
        super().__init__(message)
        if failure_origin not in {"model_output", "server_contract"}:
            failure_origin = "model_output"
        self.failure_origin = failure_origin
class ActionContractError(TemporalContractError):
    """An action the model read, or its quote, is not in the source."""


def _normalize_for_quote_match(text: str, *, drop_quotes: bool = False) -> tuple[str, list[int]]:
    """Canonicalize punctuation, quotes, fullwidth ASCII, and whitespace with an index map back to ``text``."""

    norm_chars: list[str] = []
    orig_indices: list[int] = []
    for idx, ch in enumerate(text):
        if ch.isspace() or ch in _ZERO_WIDTH_CHARS:
            continue
        if ch in _QUOTE_CHARS:
            if drop_quotes:
                continue
            norm_chars.append('"')
            orig_indices.append(idx)
            continue
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            ch = chr(code - 0xFEE0)
        ch = _PUNCT_CANONICAL.get(ch, ch)
        for lowered in ch.lower():
            norm_chars.append(lowered)
            orig_indices.append(idx)
    return "".join(norm_chars), orig_indices


def _segment_index_for(
    span: tuple[int, int],
    segments: Sequence[tuple[int, int]] | None,
    within: int | None = None,
) -> int | None:
    if segments is None:
        return 0
    start, end = span
    indexes = (within,) if within is not None else range(len(segments))
    for index in indexes:
        seg_start, seg_end = segments[index]
        if seg_start <= start and end <= seg_end:
            return index
    return None


def _overlaps_taken(span: tuple[int, int], taken: Sequence[tuple[int, int]]) -> bool:
    start, end = span
    return any(start < right and left < end for left, right in taken)


def _pick_exact_span(
    text: str,
    quote: str,
    *,
    taken: Sequence[tuple[int, int]],
    segments: Sequence[tuple[int, int]] | None,
    within: int | None,
    allow_shared: bool,
) -> tuple[int, int, int] | None:
    if not quote:
        return None
    shared: tuple[int, int, int] | None = None
    start = text.find(quote)
    while start != -1:
        end = start + len(quote)
        seg_index = _segment_index_for((start, end), segments, within=within)
        if seg_index is not None:
            if not _overlaps_taken((start, end), taken):
                return seg_index, start, end
            if allow_shared and shared is None:
                shared = (seg_index, start, end)
        start = text.find(quote, start + 1)
    return shared


def locate_quote_tolerant(
    text: str,
    quote: str,
    *,
    taken: Sequence[tuple[int, int]] = (),
    segments: Sequence[tuple[int, int]] | None = None,
    within: int | None = None,
    allow_shared: bool = False,
) -> tuple[int, int, int, bool] | None:
    """Locate ``quote`` in ``text`` as ``(segment_index, orig_start, orig_end, normalized)``.

    Tries exact substring search first; if unmatched, normalizes full/halfwidth punctuation,
    quotes, and whitespace and maps back to an exact verbatim slice inside one segment.
    """

    if not text or not quote or not quote.strip():
        return None
    for candidate in (quote, quote.strip()):
        exact = _pick_exact_span(
            text,
            candidate,
            taken=taken,
            segments=segments,
            within=within,
            allow_shared=allow_shared,
        )
        if exact is not None:
            return exact[0], exact[1], exact[2], False

    for drop_quotes in (False, True):
        norm_quote, _ = _normalize_for_quote_match(quote, drop_quotes=drop_quotes)
        alnum_count = sum(1 for ch in norm_quote if ch.isalnum())
        if alnum_count < _MIN_TOLERANT_ALNUM:
            continue
        norm_text, orig_indices = _normalize_for_quote_match(text, drop_quotes=drop_quotes)
        if not norm_text:
            continue
        shared: tuple[int, int, int] | None = None
        pos = norm_text.find(norm_quote)
        q_len = len(norm_quote)
        while pos != -1:
            orig_start = orig_indices[pos]
            orig_end = orig_indices[pos + q_len - 1] + 1
            seg_index = _segment_index_for((orig_start, orig_end), segments, within=within)
            if seg_index is not None:
                if not _overlaps_taken((orig_start, orig_end), taken):
                    return seg_index, orig_start, orig_end, True
                if allow_shared and shared is None:
                    shared = (seg_index, orig_start, orig_end)
            pos = norm_text.find(norm_quote, pos + 1)
        if shared is not None:
            return shared[0], shared[1], shared[2], True
    return None


def bind_action_quotes(text: str, actions: list[ModelDraftAction]) -> list[ModelDraftAction]:
    """Resolve action quotes against ``text`` with punctuation/whitespace tolerance and Scheme A degradation.

    Exact quotes keep their verbatim span. Quotes with minor punctuation/quote/whitespace drift are aligned
    back to the exact verbatim slice of ``text``. Paraphrased quotes that still cannot be located are dropped
    individually so they never abort the whole draft or create ungrounded follow-up tasks.
    """

    taken: list[tuple[int, int]] = []
    bound: list[ModelDraftAction] = []
    normalized_hits = 0
    dropped_count = 0
    for action in actions:
        span: tuple[int, int] | None = None
        matched_text = action.evidence_quote
        if (
            action.quote_start is not None
            and action.quote_end is not None
            and 0 <= action.quote_start < action.quote_end <= len(text)
            and text[action.quote_start : action.quote_end] == action.evidence_quote
            and not _overlaps_taken((action.quote_start, action.quote_end), taken)
        ):
            span = (action.quote_start, action.quote_end)
        else:
            located = locate_quote_tolerant(text, action.evidence_quote, taken=taken)
            if located is not None:
                _, orig_start, orig_end, used_normalized = located
                span = (orig_start, orig_end)
                matched_text = text[orig_start:orig_end]
                if used_normalized:
                    normalized_hits += 1
        if span is None:
            dropped_count += 1
            continue
        taken.append(span)
        bound.append(
            action.model_copy(
                update={
                    "evidence_quote": matched_text,
                    "quote_start": span[0],
                    "quote_end": span[1],
                }
            )
        )
    if normalized_hits:
        logger.info(
            "assistant action quotes normalized: matched=%d total=%d",
            normalized_hits,
            len(actions),
        )
    if dropped_count:
        logger.warning(
            "assistant action quotes dropped (Scheme A): dropped=%d kept=%d total=%d",
            dropped_count,
            len(bound),
            len(actions),
        )
    return bound


class StoredMention(BaseModel):
    """One read time as it is stored: the quote in its source record and the calendar fields the model stated."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    mention_id: str
    raw_text: str
    source_segment_id: str
    quote_start: int
    quote_end: int
    kind: StoredTimeKind
    role: TimeRole
    owner: str = ""
    action_id: str | None = None
    year: int | None = None
    month: int | None = None
    day: int | None = None
    hour: int | None = None
    minute: int | None = None
    segment: MonthSegmentName | None = None
    granularity: MentionGranularity = "UNKNOWN"
    confidence: float = 0
    anchor_at: datetime
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    parser_version: Literal["assistant-date-v2"] = PARSER_VERSION
    policy_version: Literal["bare-day-v1"] = POLICY_VERSION
    resolution_status: Resolution = "UNRESOLVED"
    resolved_at: datetime | None = None
    ambiguity_reason: str | None = None
    correction_of: str | None = None
    state: EvidenceState = "ACTIVE"
    candidates: list[str] = Field(default_factory=list)
    source_quotes: list[TemporalFields] = Field(default_factory=list)
    communication_time: bool = False
    answer_gap: str | None = None


class StoredAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    revision: int = 1
    state: EvidenceState = "ACTIVE"
    owner_role: Literal["CUSTOMER", "SALES", "INTERNAL", "OTHER"]
    owner_text: str = ""
    action_text: str
    temporal_mention_id: str | None = None
    source_segment_id: str
    evidence_quote: str
    quote_start: int
    quote_end: int
    action_status: ActionStatus = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class TemporalFields:
    """The calendar fields of one read time, as the model stated them (or as a typed date was entered)."""

    year: int | None = None
    year_offset: int | None = None
    month: int | None = None
    month_offset: int | None = None
    day: int | None = None
    week_offset: int | None = None
    weekday: int | None = None
    day_offset: int | None = None
    vague: bool = False
    segment: Literal["EARLY", "MID", "LATE", "WHOLE_MONTH"] | None = None
    clock: str | None = None


@dataclass(frozen=True, slots=True)
class ComputedTemporal:
    """Deterministic server calendar calculation for structured temporal fields."""

    status: Literal["RESOLVED", "INVALID_DATE", "UNRESOLVED"]
    granularity: MentionGranularity = "UNKNOWN"
    resolved_date: date | None = None
    year: int | None = None
    month: int | None = None
    day: int | None = None
    segment: MonthSegmentName | None = None
    clock: tuple[int, int] | None = None
    ambiguity_reason: str | None = None


def _parse_structured_clock(raw: str | None) -> tuple[tuple[int, int] | None, bool]:
    """HH:MM as (hour, minute). A value with no digits (a period such as 「上午」) is not a clock and is dropped;
    digits that are not a valid clock are refused."""

    if raw is None:
        return None, True
    text = raw.strip()
    if not text or not _DIGIT.search(text):
        return None, True
    match = _STRUCTURED_CLOCK.fullmatch(text)
    if match is None:
        return None, False
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None, False
    return (hour, minute), True


def compute_temporal(
    mention: TemporalFields, anchor: datetime, *, already_happened: bool = False
) -> ComputedTemporal | None:
    """Single calendar computation for the model's structured reading.

    Returns a ComputedTemporal (RESOLVED, INVALID_DATE, or UNRESOLVED), or None when the model gave no structured
    reading. A month-day without a year that lies before the anchor is next year, unless the event already
    happened: a communication recorded on December 24th that happened on 「12月5号」 was this year.
    """

    parsed_clock, clock_ok = _parse_structured_clock(mention.clock)
    if not clock_ok:
        return ComputedTemporal(status="INVALID_DATE", ambiguity_reason="INVALID_DATE")
    if mention.vague:
        return ComputedTemporal(status="UNRESOLVED")
    today = anchor.date()
    if mention.segment is not None:
        if parsed_clock is not None or mention.day is not None:
            return ComputedTemporal(status="UNRESOLVED", ambiguity_reason="DATE")
        if mention.month_offset is not None:
            year, month = _shift_month(today.year, today.month, mention.month_offset)
        elif mention.month is not None:
            month = mention.month
            if not 1 <= month <= 12:
                return ComputedTemporal(status="UNRESOLVED", month=month)
            if mention.year is not None:
                year = mention.year
            elif mention.year_offset is not None:
                year = today.year + mention.year_offset
            else:
                year = today.year if month >= today.month or already_happened else today.year + 1
        else:
            # 「月底」「月初」 with no month named: the month of the record.
            year, month = today.year, today.month
        if mention.segment == "WHOLE_MONTH":
            return ComputedTemporal(status="RESOLVED", granularity="FULL_MONTH", year=year, month=month)
        return ComputedTemporal(
            status="RESOLVED",
            granularity="MONTH_SEGMENT",
            year=year,
            month=month,
            segment=_SEGMENT_MAP[mention.segment],
        )
    if mention.day_offset is not None:
        resolved_day = today + timedelta(days=mention.day_offset)
        return ComputedTemporal(
            status="RESOLVED",
            granularity="DATETIME" if parsed_clock else "DATE",
            resolved_date=resolved_day,
            year=resolved_day.year,
            month=resolved_day.month,
            day=resolved_day.day,
            clock=parsed_clock,
        )
    if mention.week_offset is not None and mention.weekday is not None:
        monday = today - timedelta(days=today.weekday())
        resolved_day = monday + timedelta(days=7 * mention.week_offset + mention.weekday - 1)
        return ComputedTemporal(
            status="RESOLVED",
            granularity="DATETIME" if parsed_clock else "DATE",
            resolved_date=resolved_day,
            year=resolved_day.year,
            month=resolved_day.month,
            day=resolved_day.day,
            clock=parsed_clock,
        )
    if mention.day is None or (mention.month is None and mention.month_offset is None):
        return None
    if mention.month_offset is not None:
        year, month = _shift_month(today.year, today.month, mention.month_offset)
    else:
        assert mention.month is not None
        month = mention.month
        if not 1 <= month <= 12:
            return ComputedTemporal(status="UNRESOLVED", month=month, day=mention.day)
        if mention.year is not None:
            year = mention.year
        elif mention.year_offset is not None:
            year = today.year + mention.year_offset
        else:
            if mention.day < 1:
                return ComputedTemporal(status="UNRESOLVED", month=month, day=mention.day)
            rolls_over = (month, mention.day) < (today.month, today.day)
            year = today.year + (1 if rolls_over and not already_happened else 0)
    if mention.day < 1:
        return ComputedTemporal(status="UNRESOLVED", year=year, month=month, day=mention.day)
    if mention.day > calendar.monthrange(year, month)[1]:
        return ComputedTemporal(
            status="INVALID_DATE",
            year=year,
            month=month,
            day=mention.day,
            ambiguity_reason="INVALID_DATE",
        )
    resolved_day = date(year, month, mention.day)
    return ComputedTemporal(
        status="RESOLVED",
        granularity="DATETIME" if parsed_clock else "DATE",
        resolved_date=resolved_day,
        year=year,
        month=month,
        day=mention.day,
        clock=parsed_clock,
    )


def _shift_month(year: int, month: int, shift: int) -> tuple[int, int]:
    index = month - 1 + shift
    return year + index // 12, index % 12 + 1


def _dated(year: int, month: int, day: int, clock: tuple[int, int] | None, anchor: datetime) -> dict[str, object]:
    del anchor
    if clock is None:
        resolved = datetime(year, month, day)
        granularity: Literal["DATE", "DATETIME"] = "DATE"
        hour = minute = None
    else:
        hour, minute = clock
        resolved = datetime(year, month, day, hour, minute)
        granularity = "DATETIME"
    return {
        "year": year,
        "month": month,
        "day": day,
        "hour": hour,
        "minute": minute,
        "resolved_at": resolved,
        "granularity": granularity,
        "resolution_status": "RESOLVED",
        "ambiguity_reason": None,
        "candidates": [],
    }


def _computed_to_dict(
    computed: ComputedTemporal | None,
    clock: tuple[int, int] | None,
    anchor: datetime,
) -> dict[str, object]:
    if computed is None:
        return {"resolution_status": "UNRESOLVED", "granularity": "UNKNOWN"}
    if computed.status == "RESOLVED":
        if computed.granularity in {"MONTH_SEGMENT", "FULL_MONTH"}:
            return {
                "year": computed.year,
                "month": computed.month,
                "day": None,
                "hour": None,
                "minute": None,
                "segment": computed.segment,
                "resolved_at": None,
                "granularity": computed.granularity,
                "resolution_status": "RESOLVED",
                "ambiguity_reason": None,
                "candidates": [],
            }
        assert computed.resolved_date is not None
        return _dated(
            computed.resolved_date.year,
            computed.resolved_date.month,
            computed.resolved_date.day,
            computed.clock or clock,
            anchor,
        )
    result: dict[str, object] = {
        "resolution_status": "UNRESOLVED",
        "ambiguity_reason": computed.ambiguity_reason,
        "granularity": "UNKNOWN",
    }
    if computed.year is not None:
        result["year"] = computed.year
    if computed.month is not None:
        result["month"] = computed.month
    if computed.day is not None:
        result["day"] = computed.day
    return result


def locate_quote(
    text: str,
    start: int | None,
    end: int | None,
    raw: str,
    segments: list[tuple[int, int]] | None,
    error: type[TemporalContractError],
    message: str,
    *,
    hint_span: tuple[int, int] | None = None,
    used: set[int] | None = None,
) -> tuple[int, int]:
    """Bind a verbatim quote to source offsets; the model's offset is only a locality hint.

    An exact slice wins. When explicit offsets are supplied, the quote binds to the
    nearest occurrence inside one source segment (absence or equidistant tie raises).
    When offsets are omitted (``None``), the server binds verbatim occurrences using
    optional action-span locality or sequential unused order.
    """

    if not raw:
        raise error(message)
    if start is not None and end is not None and 0 <= start < end <= len(text) and text[start:end] == raw:
        if used is not None:
            used.add(start)
        return start, end
    bounds = segments if segments is not None else [(0, len(text))]
    matches: list[int] = []
    found = text.find(raw)
    while found >= 0:
        if any(left <= found and found + len(raw) <= right for left, right in bounds):
            matches.append(found)
        found = text.find(raw, found + 1)
    if not matches:
        raise error(message)
    if start is not None and end is not None:
        distances = sorted((abs(pos - start), pos) for pos in matches)
        if len(distances) > 1 and distances[0][0] == distances[1][0]:
            raise error(message)
        nearest = distances[0][1]
        if used is not None:
            used.add(nearest)
        return nearest, nearest + len(raw)
    if len(matches) == 1:
        chosen = matches[0]
    else:
        pool = matches
        if hint_span is not None:
            hint_left, hint_right = hint_span
            inside = [pos for pos in pool if hint_left <= pos and pos + len(raw) <= hint_right]
            pool = inside or sorted(pool, key=lambda pos: abs(pos - hint_left))
        if used is not None:
            unused = [pos for pos in pool if pos not in used]
            chosen = unused[0] if unused else pool[0]
        else:
            chosen = pool[0]
    if used is not None:
        used.add(chosen)
    return chosen, chosen + len(raw)


def project_draft(draft: TaskDraft) -> None:
    """Refresh slots and card strings from ACTIVE evidence."""

    bundle = _bundle(draft)
    if bundle is None:
        return
    raw_mentions, raw_actions = bundle
    mentions = [_stored_mention(item) for item in raw_mentions]
    actions = [_stored_action(item) for item in raw_actions]
    commitments = []
    for mention in mentions:
        if mention.state != "ACTIVE" or mention.role != "CUSTOMER_COMMITMENT":
            continue
        action = _action_for(mention, actions)
        owner = mention.owner or (action.owner_text if action else "")
        verb = action.action_text if action else ""
        if owner and verb.startswith(owner):
            verb = verb.removeprefix(owner)
        if mention.raw_text and mention.raw_text in verb:
            text = _sentence(f"{owner}{verb}")
        elif verb and mention.raw_text and verb in mention.raw_text:
            # The quoted time phrase already names the act: 「客户承诺 12 月 30 日前给出评审结论」.
            quoted = mention.raw_text
            text = _sentence(quoted if not owner or quoted.startswith(owner) else f"{owner}{quoted}")
        else:
            # An answered commitment replaces the action's original time phrase.
            for prior in mentions:
                if prior.action_id == mention.action_id and prior.raw_text:
                    verb = verb.replace(prior.raw_text, "")
            text = _sentence(f"{owner}预计{_spoken(mention.raw_text)}{verb.removeprefix('预计')}")
        commitments.append(
            {
                "text": text,
                "mention_id": mention.mention_id,
                "resolved_on": mention.resolved_at.date().isoformat() if mention.resolved_at else None,
                "granularity": mention.granularity,
                "role": mention.role,
            }
        )
    draft.content_json["customer_commitments"] = commitments
    sales = _primary_sales(mentions, actions, _primary_action_id(draft.content_json))
    notices: list[str] = []
    sales_text = ""
    corrections = [item for item in mentions if item.state == "ACTIVE" and item.correction_of]
    for item in corrections:
        previous = next((old for old in mentions if old.mention_id == item.correction_of), None)
        if previous is not None and previous.resolved_at is not None and item.resolved_at is not None:
            notices.append(
                f"已将当前动作日期从 {previous.resolved_at.year}年{previous.resolved_at.month}月"
                f"{previous.resolved_at.day}日"
                f"改为 {item.resolved_at.year}年{item.resolved_at.month}月{item.resolved_at.day}日。"
            )
    for mention in mentions:
        if mention.state != "ACTIVE" or not mention.communication_time:
            continue
        if mention.resolved_at is not None:
            notices.append(f'沟通时间：{mention.resolved_at.date().isoformat()}（原话："{mention.raw_text}"）。')
    if sales is not None and not isinstance(sales, list):
        sales_mention, sales_action = sales
        if draft.next_action.status not in {"ACCEPTED", "EXPLICITLY_NONE"} and (
            not sales_mention or not sales_mention.correction_of
        ):
            draft.next_action = DraftField(status="CANDIDATE", value=sales_action.action_text)
            draft.content_json["next_action"] = sales_action.action_text
        if sales_mention is None:
            if not _active_resolved_sales_mentions(mentions):
                if draft.next_follow_time.status not in {"ACCEPTED", "EXPLICITLY_NONE"}:
                    draft.next_follow_time = DraftField(status="MISSING")
                draft.content_json["next_follow_time_text"] = ""
                notices.append("已识别下一步动作，但未指定跟进日期；如需记录日期，请补充日期。")
            sales_text = _sentence(f"下一步：{sales_action.action_text}")
        elif sales_mention.resolution_status == "RESOLVED" and sales_mention.resolved_at is not None:
            if draft.next_follow_time.status not in {"ACCEPTED", "EXPLICITLY_NONE"}:
                draft.next_follow_time = DraftField(status="CANDIDATE", value=sales_mention.raw_text)
            draft.content_json["next_follow_time_text"] = sales_mention.raw_text
            label = f"{sales_mention.resolved_at.month}月{sales_mention.resolved_at.day}号"
            sales_text = _sentence(f"下一步：{draft.next_action.value or sales_action.action_text}（{label}）")
            if sales_mention.granularity == "DATE":
                day = sales_mention.resolved_at.date().isoformat()
                notices.append(f"已识别下次跟进日期为{day}，未指定具体时刻。")
        else:
            draft.content_json["next_follow_time_text"] = sales_mention.raw_text
            if draft.next_follow_time.status not in {"ACCEPTED", "EXPLICITLY_NONE"}:
                draft.next_follow_time = DraftField(status="CANDIDATE", value=sales_mention.raw_text)
    elif _commitment_only(mentions, actions):
        if draft.next_action.status not in {"ACCEPTED", "EXPLICITLY_NONE"}:
            draft.next_action = DraftField(status="MISSING")
            draft.content_json["next_action"] = ""
        if draft.next_follow_time.status not in {"ACCEPTED", "EXPLICITLY_NONE"}:
            draft.next_follow_time = DraftField(status="MISSING")
        draft.content_json["next_follow_time_text"] = ""
    draft.content_json["sales_follow_up_text"] = sales_text
    draft.content_json["temporal_notices"] = notices


def temporal_waiting(draft: TaskDraft) -> dict[str, object] | None:
    """Return the single blocking, action-scoped time question, if any."""

    bundle = _bundle(draft)
    if bundle is None:
        return None
    raw_mentions, raw_actions = bundle
    mentions = [item for item in (_stored_mention(raw) for raw in raw_mentions) if item.state == "ACTIVE"]
    actions = [item for item in (_stored_action(raw) for raw in raw_actions) if item.state == "ACTIVE"]
    sales_times = [item for item in mentions if item.role == "SALES_FOLLOW_UP"]
    sales_wait = _date_wait(sales_times, actions, "SALES_FOLLOW_UP")
    if sales_wait is not None:
        return sales_wait
    sales = _primary_sales(mentions, actions, _primary_action_id(draft.content_json))
    if isinstance(sales, list):
        return {
            "reason": "PRIMARY",
            "prompt": "请确认哪一项是你的下一步。",
            "candidates": [
                {"id": f"primary:{action.action_id}", "label": _primary_label(mention, action)}
                for mention, action in sales
            ],
        }
    resolved_sales = _active_resolved_sales_mentions(mentions)
    if (
        resolved_sales
        and sales is None
        and draft.next_follow_time.status != "EXPLICITLY_NONE"
        and not (draft.next_follow_time.status == "ACCEPTED" and draft.next_follow_time.value)
    ):
        anchor_mention = resolved_sales[0]
        action = _action_for(anchor_mention, actions)
        day_text = anchor_mention.resolved_at.date().isoformat() if anchor_mention.resolved_at else ""
        return {
            "reason": "DATE",
            "mention_id": anchor_mention.mention_id,
            "business_action_id": action.action_id if action else None,
            "prompt": (
                f"已识别跟进日期“{anchor_mention.raw_text}”（{day_text}），但未确定对应下一步跟进时间，请确认或补充具体日期。"
            ),
            "candidates": [],
            "gap": "DATE",
            "time_role": "SALES_FOLLOW_UP",
        }
    # A customer commitment is a recorded fact: it gates only once every sales question is settled, and only
    # while its own date is not unique.
    commitments = [
        item for item in mentions if item.role == "CUSTOMER_COMMITMENT" and item.resolution_status != "RESOLVED"
    ]
    return _date_wait(commitments, actions, "CUSTOMER_COMMITMENT")


def waiting_anchor(draft: TaskDraft, mention_id: object) -> str | None:
    """The phrase in the source that a time question is about; None when the question names no single time."""

    bundle = _bundle(draft)
    if bundle is None or not isinstance(mention_id, str):
        return None
    for raw in bundle[0]:
        item = _stored_mention(raw)
        if item.mention_id == mention_id:
            return item.raw_text
    return None


def _date_wait(
    times: list[StoredMention], actions: list[StoredAction], role: TimeRole
) -> dict[str, object] | None:
    """The date question for one role whose time could not be pinned to a day; every prompt names that role."""

    label = "客户承诺的" if role == "CUSTOMER_COMMITMENT" else "下次跟进时间"
    gated = _action_for if role == "CUSTOMER_COMMITMENT" else _date_answer_action
    unresolved = [
        item
        for item in times
        if item.resolution_status in {"AMBIGUOUS", "UNRESOLVED"} and gated(item, actions) is not None
    ]
    if not unresolved:
        return None
    # Ask about the latest phrase of the action: an answer that was still vague becomes what is asked about.
    latest_ids = {item.action_id for item in unresolved}
    asked = next((item for item in reversed(unresolved) if item.action_id in latest_ids), unresolved[-1])
    action = gated(asked, actions)
    gap = asked.answer_gap or ("INVALID_DATE" if asked.ambiguity_reason == "INVALID_DATE" else "DATE")
    if asked.answer_gap == "INVALID_DATE":
        prompt = f"已保留原有信息，但{label}“{asked.raw_text}”不是有效日期，请补充这个动作的有效日期。"
    elif gap == "UNRECOGNIZED":
        prompt = (
            f"已保留{label}“{asked.raw_text}”及原有动作信息，但未识别到具体日期，请补充这个动作的日期；"
            "还没定的话，直说「还没定」。"
        )
    elif asked.ambiguity_reason == "INVALID_DATE":
        prompt = f"{label}“{asked.raw_text}”不是有效日期，请补充具体日期。"
    else:
        prompt = f"{label}“{asked.raw_text}”无法确定为唯一日期，请补充具体日期。"
    return {
        "reason": "DATE",
        "mention_id": asked.mention_id,
        "business_action_id": action.action_id if action else None,
        "prompt": prompt,
        "candidates": [],
        "gap": gap,
        "time_role": role,
    }


def confirmation_time_labels(content_json: dict[str, object]) -> tuple[str | None, str | None]:
    """Return confirmation-card lines. None means that row stays absent or unchanged."""

    raw = content_json.get("temporal_evidence")
    if not isinstance(raw, dict) or raw.get("version") != PROTOCOL_VERSION:
        return None, None
    mentions, actions = _read_bundle_lists(raw)
    stored_commitments = content_json.get("customer_commitments")
    stored_texts: dict[str, str] = {}
    if isinstance(stored_commitments, list):
        for item in stored_commitments:
            if isinstance(item, dict) and isinstance(item.get("mention_id"), str) and isinstance(item.get("text"), str):
                stored_texts[item["mention_id"]] = item["text"]
    lines: list[str] = []
    for mention in mentions:
        if mention.state != "ACTIVE" or mention.role != "CUSTOMER_COMMITMENT":
            continue
        action = _action_for(mention, actions)
        phrase = _card_phrase(mention.raw_text, action.action_text if action is not None else "")
        if mention.resolution_status == "EXPLICITLY_NONE":
            # Said the way the record says it (「客户下周内部评审」), with the date it does not have.
            lines.append(f"{(stored_texts.get(mention.mention_id) or phrase).rstrip('。')}（具体日期待定）")
            continue
        if _full_month_mention(mention):
            lines.append(f"{phrase}{_FULL_MONTH_LABEL}")
            continue
        if mention.granularity == "MONTH_SEGMENT":
            lines.append(f"{phrase}{_FUZZY_TIME_LABEL}")
            continue
        fallback = stored_texts.get(mention.mention_id)
        lines.append(fallback or phrase)
    customer_line = "；".join(line for line in lines if line) or None
    sales = _primary_sales(mentions, actions, _primary_action_id(content_json))
    if sales is None or isinstance(sales, list):
        return customer_line, None
    sales_mention, _sales_action = sales
    if not isinstance(sales_mention, StoredMention) or sales_mention.resolution_status != "RESOLVED":
        return customer_line, None
    if sales_mention.granularity == "DATE":
        return customer_line, sales_mention.raw_text
    if _full_month_mention(sales_mention):
        return customer_line, f"{sales_mention.raw_text}{_FULL_MONTH_LABEL}"
    if sales_mention.granularity == "MONTH_SEGMENT":
        return customer_line, f"{sales_mention.raw_text}{_FUZZY_TIME_LABEL}"
    if sales_mention.granularity == "DATETIME":
        return customer_line, sales_mention.raw_text
    return customer_line, None


def _full_month_mention(mention: StoredMention) -> bool:
    """Resolved whole-month evidence: a month with no day, resolved to no single date."""

    return (
        (mention.kind == "FULL_MONTH" or mention.granularity == "FULL_MONTH")
        and mention.resolution_status == "RESOLVED"
        and mention.resolved_at is None
        and mention.day is None
    )


def _card_phrase(raw: str, verb: str) -> str:
    if raw and verb and raw in verb:
        return verb
    if raw and verb:
        return f"{raw}{verb}"
    return verb or raw


def match_temporal_choice_id(candidates: list[dict[str, object]], text: str) -> str | None:
    """Return the one current candidate id whose label equals text, ignoring whitespace."""

    needle = _LABEL_WHITESPACE.sub("", text)
    if not needle:
        return None
    matched: list[str] = []
    for candidate in candidates:
        label = candidate.get("label")
        choice_id = candidate.get("id")
        if not isinstance(label, str) or not isinstance(choice_id, str) or not choice_id:
            continue
        if _LABEL_WHITESPACE.sub("", label) == needle:
            matched.append(choice_id)
    if len(matched) != 1:
        return None
    return matched[0]


def apply_temporal_choice(draft: TaskDraft, choice_id: str) -> None:
    """Apply the one choice the server issues (which action is the next step). Unknown ids fail closed."""

    bundle = _bundle(draft)
    if bundle is None:
        raise TemporalContractError("temporal choice without evidence")
    raw_mentions, raw_actions = bundle
    mentions = [_stored_mention(item) for item in raw_mentions]
    actions = [_stored_action(item) for item in raw_actions]
    if choice_id.startswith("primary:"):
        action_id = choice_id.removeprefix("primary:")
        if not any(item.action_id == action_id and item.state == "ACTIVE" for item in actions):
            raise TemporalContractError("unknown temporal choice")
        _write_bundle(draft, mentions, actions)
        draft.content_json["temporal_evidence"]["primary_action_id"] = action_id
        project_draft(draft)
        return


def retire_sales_follow_up(draft: TaskDraft) -> None:
    """The owner said there is no next step: the sales time stops being evidence of one."""

    bundle = _bundle(draft)
    if bundle is None:
        return
    mentions, actions = bundle
    sales = {
        action.action_id
        for action in actions
        if action.state == "ACTIVE" and action.owner_role == "SALES" and action.action_status == "PLANNED"
    }
    for action in actions:
        if action.action_id in sales:
            action.state = "EXPLICITLY_NONE"
    for mention in mentions:
        if mention.action_id in sales and mention.state == "ACTIVE":
            mention.state = "EXPLICITLY_NONE"
    _write_bundle(draft, mentions, actions)
    project_draft(draft)


def commitment_only(draft: TaskDraft) -> bool:
    bundle = _bundle(draft)
    if bundle is None:
        return False
    raw_mentions, raw_actions = bundle
    mentions = [_stored_mention(item) for item in raw_mentions]
    actions = [_stored_action(item) for item in raw_actions]
    return _commitment_only(mentions, actions)


def resolved_sales_follow_up(draft: TaskDraft) -> tuple[datetime | None, str]:
    """Canonical sales instant for confirmation. DATE stays at midnight."""

    bundle = _bundle(draft)
    if bundle is None:
        raise TemporalContractError("missing temporal evidence")
    raw_mentions, raw_actions = bundle
    mentions = [_stored_mention(item) for item in raw_mentions]
    actions = [_stored_action(item) for item in raw_actions]
    sales = _primary_sales(mentions, actions, _primary_action_id(draft.content_json))
    if sales is None or isinstance(sales, list):
        return None, "UNKNOWN"
    mention, _action = sales
    if mention is None or mention.resolved_at is None or mention.resolution_status != "RESOLVED":
        return None, "UNKNOWN"
    return mention.resolved_at, mention.granularity


def sales_evidence_overlay(draft: TaskDraft) -> dict[str, object] | None:
    """Legacy action evidence for the one resolved sales follow-up, if any."""

    bundle = _bundle(draft)
    if bundle is None:
        return None
    raw_mentions, raw_actions = bundle
    mentions = [_stored_mention(item) for item in raw_mentions]
    actions = [_stored_action(item) for item in raw_actions]
    sales = _primary_sales(mentions, actions, _primary_action_id(draft.content_json))
    if sales is None or isinstance(sales, list):
        return None
    mention, action = sales
    if mention is None or mention.resolution_status != "RESOLVED" or mention.resolved_at is None:
        return None
    if action.owner_role != "SALES":
        return None
    return {
        "action_id": action.action_id,
        "revision": action.revision,
        "state": "ACTIVE",
        "action": action.action_text,
        "owner": "我",
        "due_date": mention.raw_text,
        "segment_id": action.source_segment_id,
        "evidence_quote": action.evidence_quote,
        "quote_start": action.quote_start,
        "quote_end": action.quote_end,
        "due_at_text": mention.raw_text,
        "anchor_at": mention.anchor_at,
        "timezone": "Asia/Shanghai",
        "parser_version": PARSER_VERSION,
        "granularity": mention.granularity,
        "resolution_status": "RESOLVED",
        "due_at": mention.resolved_at,
    }


def _active_resolved_sales_mentions(mentions: list[StoredMention]) -> list[StoredMention]:
    return [
        item
        for item in mentions
        if item.state == "ACTIVE"
        and item.role == "SALES_FOLLOW_UP"
        and item.resolution_status == "RESOLVED"
        and item.resolved_at is not None
    ]
def _primary_label(mention: StoredMention | None, action: StoredAction) -> str:
    if mention is not None and mention.resolution_status == "RESOLVED" and mention.resolved_at is not None:
        return f"{action.action_text}（{mention.resolved_at.date().isoformat()}）"
    return action.action_text


def _primary_action_id(content_json: dict[str, object]) -> str | None:
    raw = content_json.get("temporal_evidence")
    return (
        raw.get("primary_action_id")
        if isinstance(raw, dict) and isinstance(raw.get("primary_action_id"), str)
        else None
    )


def _primary_sales(
    mentions: list[StoredMention], actions: list[StoredAction], primary_action_id: str | None = None
) -> tuple[StoredMention | None, StoredAction] | list[tuple[StoredMention | None, StoredAction]] | None:
    sales = [
        item
        for item in actions
        if item.state == "ACTIVE" and item.owner_role == "SALES" and item.action_status == "PLANNED"
    ]
    if not sales:
        return None
    paired = [
        (
            next(
                (item for item in mentions if item.state == "ACTIVE" and item.mention_id == action.temporal_mention_id),
                None,
            ),
            action,
        )
        for action in sales
    ]
    if primary_action_id:
        selected = next((item for item in paired if item[1].action_id == primary_action_id), None)
        if selected is not None:
            return selected
    if len(paired) == 1:
        return paired[0]
    return paired


def _commitment_only(mentions: list[StoredMention], actions: list[StoredAction]) -> bool:
    active_mentions = [item for item in mentions if item.state == "ACTIVE"]
    if not any(item.role == "CUSTOMER_COMMITMENT" for item in active_mentions):
        return False
    return _primary_sales(mentions, actions) is None


def _bundle(draft: TaskDraft) -> tuple[list[StoredMention], list[StoredAction]] | None:
    """The stored time evidence, validated.

    An item stored under an older contract no longer validates; it is skipped rather than failing the draft,
    so such a time counts as not read. No stored draft is migrated.
    """

    raw = draft.content_json.get("temporal_evidence")
    if not isinstance(raw, dict) or raw.get("version") != PROTOCOL_VERSION:
        return None
    if not isinstance(raw.get("mentions"), list) or not isinstance(raw.get("actions"), list):
        return None
    return _read_bundle_lists(raw)


def _write_bundle(draft: TaskDraft, mentions: list[StoredMention], actions: list[StoredAction]) -> None:
    primary_action_id = _primary_action_id(draft.content_json)
    draft.content_json["temporal_evidence"] = {
        "version": PROTOCOL_VERSION,
        "mentions": [item.model_dump(mode="json") for item in mentions],
        "actions": [item.model_dump(mode="json") for item in actions],
        "primary_action_id": primary_action_id,
    }


def _read_bundle_lists(raw: dict[str, object]) -> tuple[list[StoredMention], list[StoredAction]]:
    """Stored mentions and actions of a bundle, each item validated; an unreadable item is skipped."""

    raw_mentions, raw_actions = raw.get("mentions"), raw.get("actions")
    if not isinstance(raw_mentions, list) or not isinstance(raw_actions, list):
        return [], []
    mentions: list[StoredMention] = []
    for item in raw_mentions:
        try:
            mentions.append(_stored_mention(item))
        except ValidationError:
            continue
    actions: list[StoredAction] = []
    for item in raw_actions:
        try:
            actions.append(_stored_action(item))
        except ValidationError:
            continue
    return mentions, actions


def _stored_mention(item: object) -> StoredMention:
    return item if isinstance(item, StoredMention) else StoredMention.model_validate(item)


def _stored_action(item: object) -> StoredAction:
    return item if isinstance(item, StoredAction) else StoredAction.model_validate(item)


def _action_for(mention: StoredMention, actions: list[StoredAction]) -> StoredAction | None:
    return next((item for item in actions if item.action_id == mention.action_id), None)


def _date_answer_action(mention: StoredMention, actions: list[StoredAction]) -> StoredAction | None:
    """The planned sales step a date answer would replace; asking and accepting share it."""

    action = _action_for(mention, actions)
    if action is None or action.owner_role != "SALES" or action.action_status != "PLANNED":
        return None
    return action


def _spoken(raw_text: str) -> str:
    """A date the owner typed as ISO, said the way the card says dates: 2026-12-26 → 12月26日."""
    from app.services.assistant.time_reading import typed_time

    typed = typed_time(raw_text)
    if typed is None:
        return raw_text
    at, granularity = typed
    spoken = f"{at.month}月{at.day}日"
    return f"{spoken} {at:%H:%M}" if granularity == "DATETIME" else spoken


def _sentence(text: str) -> str:
    value = text.strip("。")
    return f"{value}。" if value else ""
