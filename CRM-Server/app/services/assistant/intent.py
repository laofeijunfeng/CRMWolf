"""Shared non-write copy suffix helper for assistant responses."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

NOT_WRITTEN_SUFFIX = "这次没有写入。"


def not_written(message: str) -> str:
    """Every write-side reply that wrote nothing ends with the same suffix; callers never hand-write it."""

    body = message.strip()
    if body.endswith(NOT_WRITTEN_SUFFIX):
        return body
    if body.endswith(("？", "?")):
        return f"{body}{NOT_WRITTEN_SUFFIX}"
    return f"{body.rstrip('。；;，, ')}；{NOT_WRITTEN_SUFFIX}"
