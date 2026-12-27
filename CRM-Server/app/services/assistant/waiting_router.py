"""Deterministic Layer-1 pre-loop guard for active confirmation cards.

The single retained natural-language pre-loop rule in Sales Assistant 3.5:
sending a bare verbal confirmation ("确认"/"好的"/...) while a confirmation card is active
re-shows the button card without invoking the LLM and never commits to CRM.
"""

# ruff: noqa: RUF001 -- Chinese user-facing confirmation words use native punctuation.
from __future__ import annotations

from typing import Literal

BARE_CONFIRMATION_TEXT: frozenset[str] = frozenset(
    {
        "确认",
        "确定",
        "好的",
        "好",
        "是",
        "对",
        "可以",
        "没问题",
        "同意",
        "确认写入",
        "确认提交",
        "确认保存",
        "确认新建",
        "确认记录",
        "提交",
        "写入",
        "保存",
    }
)
_CONFIRMATION_WAIT_TYPES: frozenset[str] = frozenset({"CONFIRMATION", "CONFIRMATION_EDIT", "ENTITY_FORM"})


def normalize_wait_text(text: str) -> str:
    """Strip surrounding whitespace and trailing Chinese/ASCII confirmation punctuation."""

    return text.strip().strip("。！!，, ")


def is_bare_confirmation(text: str) -> bool:
    """Whether ``text`` is a bare verbal confirmation (never consent to write)."""

    return normalize_wait_text(text) in BARE_CONFIRMATION_TEXT


def pre_loop_confirmation_guard(waiting_type: str | None, text: str) -> Literal["reshow_card"] | None:
    """Short-circuit bare confirmation text on any active confirmation card before calling the LLM."""

    if waiting_type in _CONFIRMATION_WAIT_TYPES and is_bare_confirmation(text):
        return "reshow_card"
    return None


def confirmation_guard_hint(waiting_type: str | None) -> str:
    """Concise reminder when the user sends a verbal confirmation instead of clicking the card button."""

    if waiting_type == "ENTITY_FORM":
        return "请点击卡片上的「提交」按钮完成保存。"
    return "请点击卡片上的「确认写入」按钮完成保存。"


__all__ = [
    "BARE_CONFIRMATION_TEXT",
    "confirmation_guard_hint",
    "is_bare_confirmation",
    "normalize_wait_text",
    "pre_loop_confirmation_guard",
]
