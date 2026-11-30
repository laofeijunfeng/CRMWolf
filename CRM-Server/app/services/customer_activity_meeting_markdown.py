"""Deterministic structured Markdown builder and sanitizer for meeting activities (CRM-198)."""

from __future__ import annotations

import re
from collections.abc import Mapping

_ACTION_ID_CORE = r"(?<![A-Za-z0-9_])act_[0-9a-fA-F]{6,}(?![A-Za-z0-9_])"
_BRACKETED_ACTION_ID_RE = re.compile(rf"[（(\[【][ \t]*{_ACTION_ID_CORE}[ \t]*[）)\]】]")
_TRAILING_SEP_ACTION_ID_RE = re.compile(rf"{_ACTION_ID_CORE}[ \t]*[：:；;，,、|/][ \t]*")
_LEADING_SEP_ACTION_ID_RE = re.compile(rf"[ \t]*[：:；;，,、|/][ \t]*{_ACTION_ID_CORE}")
_BARE_ACTION_ID_RE = re.compile(_ACTION_ID_CORE)
_MARKDOWN_LINE_RE = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s+)", re.MULTILINE)

_SHORT_MEETING_MAX_CHARS = 80
_SHORT_MEETING_MAX_MINUTES = 2


def strip_internal_action_ids(text: str | None) -> str:
    """Remove internal action tracking IDs (e.g. ``act_7920528c3ef90b77``) from user-facing text."""

    if not text:
        return ""
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
    if "act_" not in normalized:
        return normalized
    cleaned = _BRACKETED_ACTION_ID_RE.sub("", normalized)
    cleaned = _TRAILING_SEP_ACTION_ID_RE.sub("", cleaned)
    cleaned = _LEADING_SEP_ACTION_ID_RE.sub("", cleaned)
    cleaned = _BARE_ACTION_ID_RE.sub("", cleaned)
    lines: list[str] = []
    for line in cleaned.split("\n"):
        # Preserve leading indentation for nested Markdown lists; collapse stray inner runs.
        stripped_leading = line.lstrip(" ")
        indent = line[: len(line) - len(stripped_leading)]
        collapsed = re.sub(r"[ \t]{2,}", " ", stripped_leading).rstrip(" \t")
        lines.append(f"{indent}{collapsed}" if collapsed else "")
    return "\n".join(lines).strip()


def _clean_str(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return strip_internal_action_ids(value).strip()


def _clean_str_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for entry in value:
        if isinstance(entry, str):
            text = _clean_str(entry)
            if text:
                items.append(text)
    return items


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        key = item.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(key)
    return result


def format_meeting_participants(content_json: Mapping[str, object] | None) -> str | None:
    """Format meeting participants into a compact single-line summary."""

    if not isinstance(content_json, Mapping):
        return None
    participants = content_json.get("participants")
    if not isinstance(participants, Mapping):
        return None
    parts: list[str] = []
    for key, label in (("internal", "我方"), ("customer", "客户方")):
        names = _dedupe_preserve_order(_clean_str_list(participants.get(key)))
        if names:
            parts.append(f"{label}：{'、'.join(names)}")
    return "；".join(parts) or None


def format_meeting_action_item(item: object) -> str:
    """Format one meeting action item using an explicit field whitelist (never item_id/action_id)."""

    if isinstance(item, str):
        return _clean_str(item)
    if not isinstance(item, Mapping):
        return ""
    action = _clean_str(item.get("action"))
    if not action:
        return ""
    owner = _clean_str(item.get("owner"))
    due_date = _clean_str(item.get("due_date"))
    if owner and due_date:
        return f"**{owner}**（{due_date}）：{action}"
    if owner:
        return f"**{owner}**：{action}"
    if due_date:
        return f"{action}（{due_date}）"
    return action


def _format_qa_items(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for entry in value:
        if isinstance(entry, str):
            text = _clean_str(entry)
            if text:
                result.append(text)
            continue
        if not isinstance(entry, Mapping):
            continue
        question = _clean_str(entry.get("question"))
        answer = _clean_str(entry.get("answer"))
        if question and answer:
            result.append(f"**问**：{question} / **答**：{answer}")
        elif question:
            result.append(f"**问**：{question}")
        elif answer:
            result.append(f"**答**：{answer}")
    return _dedupe_preserve_order(result)


def has_structured_meeting_content(content_json: Mapping[str, object] | None) -> bool:
    """Return True when ``content_json`` holds structured meeting facts that can render deterministically."""

    if not isinstance(content_json, Mapping):
        return False
    if format_meeting_participants(content_json):
        return True
    if _clean_str(content_json.get("meeting_background")):
        return True
    for list_key in (
        "key_minutes",
        "requirements",
        "concerns_or_objections",
        "risks",
        "decisions_or_commitments",
    ):
        if _clean_str_list(content_json.get(list_key)):
            return True
    if _format_qa_items(content_json.get("qa_items")):
        return True
    raw_actions = content_json.get("action_items")
    if isinstance(raw_actions, list) and any(format_meeting_action_item(item) for item in raw_actions):
        return True
    return False


def _count_meeting_sections(content_json: Mapping[str, object]) -> tuple[int, int]:
    """Return (non_empty_section_count, total_fact_items)."""

    section_count = 0
    item_count = 0

    minute_items = len(_clean_str_list(content_json.get("key_minutes"))) + (
        1 if _clean_str(content_json.get("meeting_background")) else 0
    )
    if minute_items:
        section_count += 1
        item_count += minute_items

    for key in ("requirements", "decisions_or_commitments"):
        count = len(_clean_str_list(content_json.get(key)))
        if count:
            section_count += 1
            item_count += count

    qa_count = len(_format_qa_items(content_json.get("qa_items")))
    if qa_count:
        section_count += 1
        item_count += qa_count

    risk_count = len(
        _dedupe_preserve_order(
            _clean_str_list(content_json.get("risks"))
            + _clean_str_list(content_json.get("concerns_or_objections"))
        )
    )
    if risk_count:
        section_count += 1
        item_count += risk_count

    raw_actions = content_json.get("action_items")
    action_count = (
        len([fmt for fmt in (format_meeting_action_item(i) for i in raw_actions) if fmt])
        if isinstance(raw_actions, list)
        else 0
    )
    if action_count:
        section_count += 1
        item_count += action_count

    return section_count, item_count


def is_degraded_meeting_summary(
    summary: str | None,
    content_json: Mapping[str, object] | None,
) -> bool:
    """Detect whether a meeting summary degraded to empty or single-line text despite rich structured facts."""

    cleaned = strip_internal_action_ids(summary).strip()
    if not cleaned:
        return True
    if not isinstance(content_json, Mapping):
        return False
    if "\n" in cleaned:
        return False
    section_count, item_count = _count_meeting_sections(content_json)
    return section_count >= 2 or item_count >= 2


def build_meeting_markdown_summary(
    content_json: Mapping[str, object] | None,
    source_content: str = "",
    *,
    include_participants: bool = True,
    max_length: int = 4000,
) -> str:
    """Render structured meeting facts into clean, section-on-demand Markdown without internal IDs."""

    if not isinstance(content_json, Mapping):
        return strip_internal_action_ids(source_content).strip()[:max_length]

    participants_line = format_meeting_participants(content_json) if include_participants else None
    background = _clean_str(content_json.get("meeting_background"))
    key_minutes = _dedupe_preserve_order(_clean_str_list(content_json.get("key_minutes")))
    requirements = _dedupe_preserve_order(_clean_str_list(content_json.get("requirements")))
    qa_items = _format_qa_items(content_json.get("qa_items"))
    decisions = _dedupe_preserve_order(_clean_str_list(content_json.get("decisions_or_commitments")))
    risks = _dedupe_preserve_order(
        _clean_str_list(content_json.get("risks"))
        + _clean_str_list(content_json.get("concerns_or_objections"))
    )
    raw_actions = content_json.get("action_items")
    action_items = (
        _dedupe_preserve_order([fmt for fmt in (format_meeting_action_item(i) for i in raw_actions) if fmt])
        if isinstance(raw_actions, list)
        else []
    )

    has_secondary_sections = bool(background or requirements or qa_items or decisions or risks or action_items)
    if (
        not has_secondary_sections
        and key_minutes
        and len(key_minutes) <= _SHORT_MEETING_MAX_MINUTES
        and sum(len(item) for item in key_minutes) <= _SHORT_MEETING_MAX_CHARS
        and not any(_MARKDOWN_LINE_RE.search(item) for item in key_minutes)
    ):
        parts: list[str] = []
        if participants_line:
            parts.append(f"**参会人员**：{participants_line}")
        parts.append("\n".join(key_minutes))
        return strip_internal_action_ids("\n\n".join(parts))[:max_length]

    blocks: list[str] = []
    if participants_line:
        blocks.append(f"**参会人员**：{participants_line}")

    minute_bullets: list[str] = []
    if background:
        minute_bullets.append(f"- **会议背景**：{background}")
    minute_bullets.extend(f"- {minute}" for minute in key_minutes)
    if minute_bullets:
        blocks.append("### 会议要点\n" + "\n".join(minute_bullets))

    if requirements:
        blocks.append("### 客户诉求\n" + "\n".join(f"- {item}" for item in requirements))

    if qa_items:
        blocks.append("### 关键问答\n" + "\n".join(f"- {item}" for item in qa_items))

    if decisions:
        blocks.append("### 核心结论\n" + "\n".join(f"- {item}" for item in decisions))

    if risks:
        blocks.append("### 风险与关注点\n" + "\n".join(f"- {item}" for item in risks))

    if action_items:
        blocks.append("### 行动计划\n" + "\n".join(f"- {item}" for item in action_items))

    if blocks:
        return strip_internal_action_ids("\n\n".join(blocks))[:max_length]

    subject = _clean_str(content_json.get("meeting_subject"))
    fallback = _clean_str(source_content) or subject
    return strip_internal_action_ids(fallback)[:max_length]
