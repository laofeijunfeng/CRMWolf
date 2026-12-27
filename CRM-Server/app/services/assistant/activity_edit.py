"""Typed amendments to a frozen activity, without mutating its source evidence."""

# ruff: noqa: RUF001 -- Chinese user-facing copy, docstrings and comments use native punctuation.
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import ValidationError

from app.services.assistant.activity_channel import FOLLOW_UP_KINDS, MEETING_KINDS, kind_label
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.temporal_evidence import StoredMention, resolved_sales_follow_up
from app.utils.time import business_now, business_today, to_business_naive

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

EDITABLE_ACTIVITY_FIELDS = frozenset(
    {
        "communication_time",
        "channel_kind",
        "participants",
        "summary",
        "next_action",
        "next_follow_time",
    }
)
# One user-facing name per editable field; validation copy never shows the internal key.
EDITABLE_ACTIVITY_FIELD_LABELS = {
    "communication_time": "沟通时间",
    "channel_kind": "沟通方式",
    "participants": "联系人",
    "summary": "摘要",
    "next_action": "下一步",
    "next_follow_time": "下次跟进时间",
}

# Names a model is likely to use for the same draft field (the wait context lists the canonical keys; this
# is the safety net for a nomination that used the column name or the label instead).
EDITABLE_ACTIVITY_FIELD_ALIASES = {
    "occurred_at": "communication_time",
    "activity_time": "communication_time",
    "communication_date": "communication_time",
    "沟通时间": "communication_time",
    "沟通日期": "communication_time",
    "日期": "communication_time",
    "时间": "communication_time",
    "channel": "channel_kind",
    "activity_kind": "channel_kind",
    "活动类型": "channel_kind",
    "类型": "channel_kind",
    "沟通方式": "channel_kind",
    "contact": "participants",
    "contacts": "participants",
    "contact_name": "participants",
    "participant": "participants",
    "联系人": "participants",
    "参与人": "participants",
    "参会人": "participants",
    "next_follow_at": "next_follow_time",
    "next_follow_date": "next_follow_time",
    "下次跟进时间": "next_follow_time",
    "下次跟进": "next_follow_time",
    "跟进时间": "next_follow_time",
    "摘要": "summary",
    "跟进摘要": "summary",
    "内容": "summary",
    "下一步": "next_action",
    "下一步计划": "next_action",
}


def normalize_editable_field(field: str) -> str:
    """Map a nominated field name onto the whitelist key, or return it unchanged."""

    return EDITABLE_ACTIVITY_FIELD_ALIASES.get(field.strip(), field.strip())


_TIME_FIELDS = {"communication_time", "next_follow_time"}
_TIME_KEY = "activity_edit_times"
_GROUPS = ("internal", "customer")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ISO_DATETIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?:Z|[+-][0-9]{2}:[0-9]{2})?")
EditGranularity = Literal["DATE", "DATETIME", "UNKNOWN"]
EditTime = tuple[datetime | None, EditGranularity]


class ActivityEditValidationError(ValueError):
    """A typed edit was not valid for the requested editable field."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


def _bundle(content_json: Mapping[str, object]) -> dict[str, object] | None:
    value = content_json.get("temporal_evidence")
    return value if isinstance(value, dict) and value.get("version") == "temporal-evidence-v1" else None


def _meeting(draft: TaskDraft) -> bool:
    return draft.channel_kind in MEETING_KINDS or "key_minutes" in draft.content_json


_CHANNEL_KIND_SHORT_ALIASES: dict[str, str] = {
    "电话": "PHONE_FOLLOW_UP",
    "电话沟通": "PHONE_FOLLOW_UP",
    "微信": "WECHAT_FOLLOW_UP",
    "微信沟通": "WECHAT_FOLLOW_UP",
    "企业微信": "WECHAT_FOLLOW_UP",
    "邮件": "EMAIL_FOLLOW_UP",
    "邮件沟通": "EMAIL_FOLLOW_UP",
    "拜访": "VISIT_FOLLOW_UP",
    "上门拜访": "VISIT_FOLLOW_UP",
    "客户拜访": "VISIT_FOLLOW_UP",
    "面谈": "VISIT_FOLLOW_UP",
    "其他": "OTHER_FOLLOW_UP",
    "线上会议": "ONLINE_MEETING",
    "视频会议": "ONLINE_MEETING",
    "远程会议": "ONLINE_MEETING",
    "线下会议": "OFFLINE_MEETING",
    "现场会议": "OFFLINE_MEETING",
}


def _channel_kind_id(text: str, options: tuple[str, ...]) -> str | None:
    """The option the value names: by its id, card label, or registered short alias within ``options``."""

    wanted = text.strip()
    direct = next((kind for kind in options if wanted in {kind, kind_label(kind)}), None)
    if direct is not None:
        return direct
    aliased = _CHANNEL_KIND_SHORT_ALIASES.get(wanted)
    return aliased if aliased in options else None


def editable_activity_channel_options(draft: TaskDraft) -> tuple[str, ...]:
    """Channel edits cannot cross the meeting/follow-up structure boundary."""
    family = MEETING_KINDS if _meeting(draft) else FOLLOW_UP_KINDS
    issued = tuple(kind for kind in draft.channel_options if kind in family)
    return issued or family


def edited_activity_summary(content_json: Mapping[str, object]) -> str | None:
    """The user-authored summary replaces the generated headline, not meeting minutes."""
    value = content_json.get("activity_edit_summary")
    return value if isinstance(value, str) and value else None


def activity_edit_time(content_json: Mapping[str, object], field: str) -> EditTime | None:
    """Return an explicit date/datetime, an explicit clear, or no user override."""
    times = content_json.get(_TIME_KEY)
    value = times.get(field) if isinstance(times, dict) else None
    if not isinstance(value, dict) or value.get("source") != "USER":
        return None
    raw = value.get("resolved_at")
    granularity = value.get("granularity")
    if raw is None and granularity == "UNKNOWN":
        return None, "UNKNOWN"
    if not isinstance(raw, str) or granularity not in ("DATE", "DATETIME"):
        return None
    try:
        return datetime.fromisoformat(raw), granularity
    except ValueError:
        return None


def _resolved_time(at: datetime | None, granularity: str) -> EditTime | None:
    if at is None:
        return None
    if granularity == "DATE":
        return datetime.combine(at.date(), datetime.min.time()), "DATE"
    if granularity == "DATETIME":
        return at, "DATETIME"
    return None


def communication_time_evidence(content_json: Mapping[str, object]) -> EditTime | None:
    """Return the active temporal evidence without applying a user override."""
    bundle = _bundle(content_json)
    if bundle is None:
        return None
    mentions = bundle.get("mentions")
    if isinstance(mentions, list):
        for raw in mentions:
            try:
                mention = StoredMention.model_validate(raw)
            except ValidationError:
                continue
            if (
                mention.communication_time
                and mention.state == "ACTIVE"
                and (resolved_mention := _resolved_time(mention.resolved_at, mention.granularity)) is not None
            ):
                return _occurrence_daytime(mention, resolved_mention)
    return None


def _occurrence_daytime(mention: StoredMention, value: EditTime) -> EditTime:
    """A same-day occurrence (read as so many days from today) is today's report time, never midnight."""

    at, granularity = value
    read_today = any(quote.day_offset == 0 for quote in mention.source_quotes)
    if at is None or granularity != "DATE" or at.date() != business_now().date() or not read_today:
        return value
    return business_now().replace(second=0, microsecond=0), "DATETIME"


def resolved_communication_time(content_json: Mapping[str, object]) -> EditTime | None:
    """Return the user override or the active communication-time evidence."""
    override = activity_edit_time(content_json, "communication_time")
    return override if override is not None else communication_time_evidence(content_json)


def persisted_communication_time(content_json: Mapping[str, object]) -> EditTime | None:
    """Return the occurrence time, restoring evidence after an explicit clear."""
    override = activity_edit_time(content_json, "communication_time")
    if override is not None and override[0] is not None:
        return override
    return communication_time_evidence(content_json)


def _evidence_time(draft: TaskDraft, field: str) -> EditTime | None:
    if field == "communication_time":
        return resolved_communication_time(draft.content_json)
    override = activity_edit_time(draft.content_json, field)
    if override is not None:
        return override
    bundle = _bundle(draft.content_json)
    if bundle is None:
        return None
    if field == "next_follow_time":
        resolved, granularity = resolved_sales_follow_up(draft)
        return _resolved_time(resolved, granularity)
    return None


def _time_value(draft: TaskDraft, field: str) -> str | None:
    temporal = _evidence_time(draft, field)
    if temporal is not None:
        at, granularity = temporal
        if at is None:
            return None
        return at.date().isoformat() if granularity == "DATE" else at.isoformat(timespec="auto")
    return draft.next_follow_time.value if field == "next_follow_time" else None


def editable_activity_fields(draft: TaskDraft) -> dict[str, JsonValue]:
    """Project only editable values; ``None`` means no current value to correct."""
    contacts = draft.content_json.get("participants")
    participants: dict[str, JsonValue] | None = None
    if isinstance(contacts, dict):
        participants = {}
        for group in _GROUPS:
            names = contacts.get(group)
            participants[group] = [name for name in names if isinstance(name, str)] if isinstance(names, list) else []
    from app.services.customer_activity_meeting_markdown import (
        build_meeting_markdown_summary,
        strip_internal_action_ids,
    )

    summary = edited_activity_summary(draft.content_json)
    if summary is None:
        head = draft.content_json.get("content")
        if isinstance(head, str) and head.strip():
            summary = head.strip()[:4000]
        elif _meeting(draft):
            source_fallback = "\n".join(draft.source_segments) or (draft.content.value or "")
            summary = build_meeting_markdown_summary(draft.content_json, source_fallback) or draft.content.value
        else:
            summary = draft.content.value
    if isinstance(summary, str):
        summary = strip_internal_action_ids(summary) or None
    channel = draft.channel_kind
    return {
        "communication_time": _time_value(draft, "communication_time"),
        "channel_kind": channel if draft.channel_status != "required" else None,
        "participants": participants if participants and any(participants.values()) else None,
        "summary": summary,
        "next_action": (
            (strip_internal_action_ids(draft.next_action.value) or None)
            if draft.next_action.status != "EXPLICITLY_NONE" and isinstance(draft.next_action.value, str)
            else (draft.next_action.value if draft.next_action.status != "EXPLICITLY_NONE" else None)
        ),
        "next_follow_time": _time_value(draft, "next_follow_time"),
    }


def _text(field: str, value: object, limit: int, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ActivityEditValidationError(field, "请输入文字。")
    text = value.strip()
    if not text and not optional:
        raise ActivityEditValidationError(field, "此项不能为空。")
    if len(text) > limit:
        raise ActivityEditValidationError(field, f"此项不能超过 {limit} 个字符。")
    return text or None


_CONTACT_SPLIT = re.compile(r"[、,，；;\n]+")
_CONTACT_SEGMENT_SPLIT = re.compile(r"[;；\n]+")
_CONTACT_GROUP_PREFIX = re.compile(r"^(我方|内部|客户方|客户)[:：]\s*(.*)$")


def _clean_contact_names(field: str, names: list[object]) -> list[str]:
    if len(names) > 50:
        raise ActivityEditValidationError(field, "联系人必须为姓名列表，每组最多 50 人。")
    clean_names: list[str] = []
    for name in names:
        text = _text(field, name, 100)
        if text is not None and text not in clean_names:
            clean_names.append(text)
    return clean_names


def _contacts_from_text(
    text: str, *, existing: Mapping[str, object] | None = None
) -> dict[str, list[str]] | None:
    field = "participants"
    stripped = text.strip()
    if not stripped:
        return None
    base: dict[str, list[str]] = {group: [] for group in _GROUPS}
    if isinstance(existing, dict):
        for group in _GROUPS:
            prev = existing.get(group)
            if isinstance(prev, list):
                base[group] = [name for name in prev if isinstance(name, str) and name.strip()]
    segments = [seg.strip() for seg in _CONTACT_SEGMENT_SPLIT.split(stripped) if seg.strip()]
    labeled = [match for seg in segments if (match := _CONTACT_GROUP_PREFIX.match(seg)) is not None]
    if labeled and len(labeled) == len(segments):
        result = {group: list(base[group]) for group in _GROUPS}
        for match in labeled:
            group = "internal" if match.group(1) in {"我方", "内部"} else "customer"
            raw_names: list[object] = [part.strip() for part in _CONTACT_SPLIT.split(match.group(2)) if part.strip()]
            result[group] = _clean_contact_names(field, raw_names)
        return result if any(result.values()) else None
    raw_names = [part.strip() for part in _CONTACT_SPLIT.split(stripped) if part.strip()]
    customer_names = _clean_contact_names(field, raw_names)
    result = {"internal": list(base["internal"]), "customer": customer_names}
    return result if any(result.values()) else None


def _contacts(
    value: object, *, existing: Mapping[str, object] | None = None
) -> dict[str, list[str]] | None:
    if value is None:
        return None
    field = "participants"
    if isinstance(value, str):
        return _contacts_from_text(value, existing=existing)
    if not isinstance(value, dict) or set(value) - set(_GROUPS):
        raise ActivityEditValidationError(field, "仅可提交我方和客户方联系人。")
    result: dict[str, list[str]] = {}
    for group in _GROUPS:
        names = value.get(group, [])
        if not isinstance(names, list):
            raise ActivityEditValidationError(field, "联系人必须为姓名列表，每组最多 50 人。")
        result[group] = _clean_contact_names(field, names)
    return result if any(result.values()) else None


_CN_WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_REL_DAY_RE = re.compile(r"^(前天|昨天|昨日|今天|今日|明天|明日|后天)(.*)$")
_WEEKDAY_RE = re.compile(r"^(上|下|本|这)?(?:周|星期)([一二三四五六日天])(.*)$")
_MD_DATE_RE = re.compile(r"^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号](.*)$")
_CLOCK_RE = re.compile(
    r"^\s*(?:(上午|早上|早晨|清晨|中午|下午|傍晚|晚上))?\s*"
    r"(?:(\d{1,2}):(\d{2})|(\d{1,2}|[一二两三四五六七八九十]{1,3})[点时](?:(半)|(\d{1,2}|[一二三四五六七八九十]{1,3})分?)?)\s*$"
)


def _parse_cn_int(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if token.startswith("十") and len(token) == 2 and token[1] in _CN_DIGITS:
        return 10 + _CN_DIGITS[token[1]]
    if token.endswith("十") and len(token) == 2 and token[0] in _CN_DIGITS:
        return _CN_DIGITS[token[0]] * 10
    if len(token) == 3 and token[1] == "十" and token[0] in _CN_DIGITS and token[2] in _CN_DIGITS:
        return _CN_DIGITS[token[0]] * 10 + _CN_DIGITS[token[2]]
    return _CN_DIGITS.get(token)


def _parse_clock_suffix(suffix: str) -> tuple[time | None, bool]:
    rest = suffix.strip()
    if not rest:
        return None, True
    m = _CLOCK_RE.match(rest)
    if m is None:
        return None, False
    period, hh_col, mm_col, hh_cn, half, mm_cn = m.groups()
    if hh_col is not None:
        hour, minute = int(hh_col), int(mm_col)
    else:
        hour = _parse_cn_int(hh_cn or "")
        if hour is None:
            return None, False
        if half:
            minute = 30
        elif mm_cn:
            parsed_min = _parse_cn_int(mm_cn)
            if parsed_min is None:
                return None, False
            minute = parsed_min
        else:
            minute = 0
    if (period in {"下午", "傍晚", "晚上"} and 1 <= hour <= 11) or (period == "中午" and 1 <= hour <= 5):
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None, False
    return time(hour, minute), True


def resolve_natural_date_edit(field: str, text: str, *, anchor: date | None = None) -> EditTime | None:
    """Deterministically resolve unambiguous Chinese date/time edit phrases via calendar math."""
    today = anchor or business_today()
    raw = text.strip()
    target_date: date | None = None
    rest = ""

    rel = _REL_DAY_RE.match(raw)
    if rel is not None:
        offsets = {"前天": -2, "昨天": -1, "昨日": -1, "今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2}
        target_date = today + timedelta(days=offsets[rel.group(1)])
        rest = rel.group(2)
    else:
        wk = _WEEKDAY_RE.match(raw)
        if wk is not None:
            prefix, wd_char, rest = wk.groups()
            target_wd = _CN_WEEKDAYS[wd_char]
            monday = today - timedelta(days=today.weekday())
            if prefix == "上":
                target_date = monday - timedelta(days=7) + timedelta(days=target_wd)
            elif prefix == "下":
                target_date = monday + timedelta(days=7) + timedelta(days=target_wd)
            elif prefix in {"本", "这"}:
                target_date = monday + timedelta(days=target_wd)
            elif field == "communication_time":
                # Past/current event: pick most recent occurrence of that weekday <= today.
                delta = (today.weekday() - target_wd) % 7
                target_date = today - timedelta(days=delta)
            else:
                # Future follow-up: pick next occurrence >= today (if today, +7 if same weekday? keep >= today).
                delta = (target_wd - today.weekday()) % 7
                target_date = today + timedelta(days=delta)
        else:
            md = _MD_DATE_RE.match(raw)
            if md is not None:
                yr_s, mo_s, dy_s, rest = md.groups()
                year = int(yr_s) if yr_s else today.year
                try:
                    target_date = date(year, int(mo_s), int(dy_s))
                except ValueError:
                    return None

    if target_date is None:
        return None
    parsed_clock, ok = _parse_clock_suffix(rest)
    if not ok:
        return None
    if parsed_clock is not None:
        return datetime.combine(target_date, parsed_clock), "DATETIME"
    return datetime.combine(target_date, time.min), "DATE"


def _parse_time(field: str, text: str) -> EditTime:
    """Parse an ISO date/date-time or unambiguous Chinese calendar phrase deterministically."""
    try:
        if _ISO_DATE.fullmatch(text):
            return datetime.combine(date.fromisoformat(text), time.min), "DATE"
        if _ISO_DATETIME.fullmatch(text):
            return to_business_naive(datetime.fromisoformat(text.replace("Z", "+00:00"))), "DATETIME"
    except ValueError:
        raise ActivityEditValidationError(field, "请输入有效的日期或日期时间。") from None
    natural = resolve_natural_date_edit(field, text)
    if natural is not None:
        return natural
    raise ActivityEditValidationError(field, "请输入有效的日期或日期时间。")

def _set_time(draft: TaskDraft, field: str, raw: str | None, value: EditTime) -> None:
    old_times = draft.content_json.get(_TIME_KEY)
    times = dict(old_times) if isinstance(old_times, dict) else {}
    at, granularity = value
    times[field] = {
        "value": raw,
        "resolved_at": at.isoformat() if at is not None else None,
        "granularity": granularity,
        "source": "USER",
    }
    draft.content_json[_TIME_KEY] = times
    if field == "next_follow_time":
        draft.next_follow_time = _accepted(raw)
        draft.content_json["next_follow_time_text"] = raw or ""


def _accepted(value: str | None) -> DraftField:
    return DraftField(status="ACCEPTED" if value is not None else "EXPLICITLY_NONE", value=value)


def apply_activity_edits(draft: TaskDraft, values: Mapping[str, object]) -> tuple[TaskDraft, bool]:
    """Validate the whitelist atomically and copy only materially changed fields."""
    before = editable_activity_fields(draft)
    candidate: TaskDraft | None = None
    for field, raw in values.items():
        field = normalize_editable_field(field)
        if field not in EDITABLE_ACTIVITY_FIELDS:
            editable = "、".join(EDITABLE_ACTIVITY_FIELD_LABELS.values())
            raise ActivityEditValidationError(str(field), f"此项不能在这里修改。可以改：{editable}。")
        old = before[field]
        if field in _TIME_FIELDS:
            text = _text(field, raw, 200, optional=True)
            # Old cards may hold an already accepted phrase rather than an ISO date.
            if text == old:
                continue
            time_value = _parse_time(field, text) if text is not None else (None, "UNKNOWN")
            if time_value == _evidence_time(draft, field):
                continue
            candidate = candidate if candidate is not None else draft.model_copy(deep=True)
            _set_time(candidate, field, text, time_value)
        elif field == "participants":
            contacts = _contacts(raw, existing=old if isinstance(old, dict) else None)
            if contacts == old:
                continue
            candidate = candidate if candidate is not None else draft.model_copy(deep=True)
            candidate.content_json[field] = contacts or {group: [] for group in _GROUPS}
            candidate.participants = _accepted(
                "；".join(
                    f"{label}：{'、'.join(contacts[group])}"
                    for group, label in zip(
                        _GROUPS,
                        ("我方", "客户方"),
                        strict=True,
                    )
                    if contacts[group]
                )
                if contacts is not None
                else None
            )
        else:
            limit = {"summary": 4000, "next_action": 4000, "channel_kind": 32}[field]
            text = _text(field, raw, limit, optional=field in {"channel_kind", "next_action"})
            if text == old:
                continue
            if field == "channel_kind":
                options = editable_activity_channel_options(draft)
                # 「沟通方式改成电话跟进」 names the kind the way the card labels it, not by its id.
                chosen = _channel_kind_id(text, options) if text is not None else None
                if chosen is None:
                    raise ActivityEditValidationError(field, "请选择同类活动的沟通方式。")
                candidate = candidate if candidate is not None else draft.model_copy(deep=True)
                candidate.channel_kind = chosen
                candidate.channel_status = "selected" if old is None else "revised"
                candidate.channel_source = "user"
                candidate.channel_status_label = "已手动修正"
                candidate.channel_source_text = f"你修改为：{kind_label(chosen)}"
                candidate.channel_options = list(editable_activity_channel_options(draft))
            elif field == "summary":
                from app.services.customer_activity_ai.schemas import normalize_legacy_activity_content
                from app.services.customer_activity_meeting_markdown import strip_internal_action_ids

                cleaned_summary = strip_internal_action_ids(text)
                if not cleaned_summary:
                    raise ActivityEditValidationError(field, "此项不能为空。")
                candidate = candidate if candidate is not None else draft.model_copy(deep=True)
                candidate.content_json = normalize_legacy_activity_content(candidate.content_json)
                candidate.content = _accepted(cleaned_summary)
                candidate.content_json["activity_edit_summary"] = cleaned_summary
                candidate.content_json["content"] = cleaned_summary
            else:
                from app.services.customer_activity_ai.schemas import normalize_legacy_activity_content
                from app.services.customer_activity_meeting_markdown import strip_internal_action_ids

                cleaned_next_action = strip_internal_action_ids(text) or None if isinstance(text, str) else text
                candidate = candidate if candidate is not None else draft.model_copy(deep=True)
                candidate.content_json = normalize_legacy_activity_content(candidate.content_json)
                candidate.next_action = _accepted(cleaned_next_action)
                candidate.content_json["next_action"] = cleaned_next_action or ""
                if cleaned_next_action and "next_action_absence_reason" in candidate.content_json:
                    candidate.content_json["next_action_absence_reason"] = ""
    return (candidate, True) if candidate is not None else (draft, False)
