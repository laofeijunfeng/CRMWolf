"""One-sentence activity summary: normalization of AI output and display fallback (CRM-262)."""

from __future__ import annotations

import re

from app.services.agent.ui.markdown import project_agent_markdown_to_plain_text
from app.services.customer_activity_meeting_markdown import strip_internal_action_ids

BRIEF_SUMMARY_MAX_CHARS = 50
_ELLIPSIS = "…"
_WHITESPACE_RE = re.compile(r"\s+")
_HEADING_LINE_RE = re.compile(r"(?m)^[ \t]{0,3}#{1,6}(?:[ \t]+[^\n]*)?$")
# Sentence terminators: CJK full stop / fullwidth ! ? (U+3002, U+FF01, U+FF1F) and ASCII ! ?.
_SENTENCE_RE = re.compile(r"[^\u3002\uff01\uff1f!?\n]+[\u3002\uff01\uff1f!?]?")


def _clip(text: str) -> str:
    if len(text) <= BRIEF_SUMMARY_MAX_CHARS:
        return text
    return text[:BRIEF_SUMMARY_MAX_CHARS].rstrip() + _ELLIPSIS


def normalize_brief_summary(value: str | None) -> str | None:
    """Collapse whitespace, drop internal action IDs, clip to 50 chars; empty → None."""

    cleaned = _WHITESPACE_RE.sub(" ", strip_internal_action_ids(value)).strip()
    return _clip(cleaned) if cleaned else None


def _first_sentence(markdown: str | None) -> str | None:
    if not markdown or not markdown.strip():
        return None
    plain = project_agent_markdown_to_plain_text(_HEADING_LINE_RE.sub("", strip_internal_action_ids(markdown)))
    for match in _SENTENCE_RE.finditer(plain):
        sentence = _WHITESPACE_RE.sub(" ", match.group(0)).strip()
        if sentence:
            return sentence
    return None


def display_summary(brief_summary: str | None, summary: str | None, source_content: str | None) -> str:
    """Collapsed-card line: stored brief summary, else first sentence of summary, else of source."""

    stored = normalize_brief_summary(brief_summary)
    if stored:
        return stored
    sentence = _first_sentence(summary) or _first_sentence(source_content)
    return _clip(sentence) if sentence else ""
