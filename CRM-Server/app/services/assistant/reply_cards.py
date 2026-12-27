"""Explicit server-side reply card categories and anti-plain-text fallback guard.

Business replies in ``/assistant`` must declare their semantic ``ReplyCategory`` at the
producer rather than letting ``ui_projection`` infer tone/title from prose or task presence.
Only an explicit ``"chitchat"`` category may render as a plain ``TextBlock``.
"""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from collections.abc import Iterator

ReplyCategory = Literal[
    "cancelled",
    "unclear_intent",
    "needs_info",
    "confirm_reminder",
    "query_refusal",
    "cannot_handle",
    "saved",
    "existing_record",
    "chitchat",
]

VALID_REPLY_CATEGORIES: frozenset[str] = frozenset(get_args(ReplyCategory))

NoticeTone = Literal["info", "success", "warning"]


@dataclass(frozen=True)
class ReplyCardSpec:
    title: str
    tone: NoticeTone
    strip_prefixes: tuple[str, ...] = ()


REPLY_CARD_SPECS: dict[str, ReplyCardSpec] = {
    "cancelled": ReplyCardSpec(title="已取消", tone="info"),
    "unclear_intent": ReplyCardSpec(
        title="没太明白要做什么",
        tone="info",
        strip_prefixes=("没太明白要做什么。", "没太明白要做什么，"),
    ),
    "needs_info": ReplyCardSpec(title="需要补充信息", tone="info"),
    "confirm_reminder": ReplyCardSpec(title="请在卡片上确认", tone="info"),
    "query_refusal": ReplyCardSpec(
        title="销售助手不做查询",
        tone="warning",
        strip_prefixes=("销售助手不做查询，", "销售助手不做查询。"),
    ),
    "cannot_handle": ReplyCardSpec(title="无法处理", tone="warning"),
    "saved": ReplyCardSpec(title="已保存", tone="success"),
    # The owner chose an existing record over a new one (CRM-296): nothing was written, nothing was refused.
    "existing_record": ReplyCardSpec(title="已有这条记录", tone="info"),
}

FALLBACK_REPLY_CARD_SPEC = REPLY_CARD_SPECS["needs_info"]


class UnmappedBusinessReplyError(AssertionError):
    """Raised in strict/test mode when a business reply reaches projection without a category.

    Inherits ``AssertionError`` (not ``ValueError``) so ``project_assistant_message`` and
    ``finalize_assistant_ui`` cannot silently catch and mask it as a generic failure envelope.
    """


_STRICT_GUARD_OVERRIDE: ContextVar[bool | None] = ContextVar("assistant_strict_reply_guard", default=None)


def is_strict_reply_guard_enabled() -> bool:
    override = _STRICT_GUARD_OVERRIDE.get()
    if override is not None:
        return override
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


@contextmanager
def override_strict_reply_guard(enabled: bool) -> Iterator[None]:
    """Temporarily toggle the strict unmapped-reply guard (primarily for production-fallback tests)."""
    token = _STRICT_GUARD_OVERRIDE.set(enabled)
    try:
        yield
    finally:
        _STRICT_GUARD_OVERRIDE.reset(token)


def parse_reply_category(raw: object) -> ReplyCategory | None:
    """Validate a stored reply category from JSON; unknown/legacy values become ``None``."""
    if isinstance(raw, str) and raw in VALID_REPLY_CATEGORIES:
        return raw  # type: ignore[return-value]
    return None


def dedupe_reply_text(spec: ReplyCardSpec, text: str) -> str:
    """Remove a leading sentence that merely repeats the card title; never yield an empty body."""
    for prefix in spec.strip_prefixes:
        if text.startswith(prefix):
            trimmed = text[len(prefix):].lstrip()
            if trimmed:
                return trimmed
    return text
