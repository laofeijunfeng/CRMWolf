"""Async entry adapter: run coordinator steps that need LLM calls.

The coordinator stays sync for pure state routing; reading a communication (its kind and its three times)
and structuring its content are the only async steps, invoked through this module so tests can fake them
without event-loop plumbing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from app.services.assistant.llm import AssistantLLM, AssistantLLMError

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.assistant.llm_contracts import ActivityReading, StructureDraftResult


class KindStructurer(Protocol):
    async def read(
        self, db: Session, *, team_id: int, user_text: str, question: str | None = None
    ) -> ActivityReading: ...

    async def structure(
        self, db: Session, *, team_id: int, kind: str, user_text: str
    ) -> StructureDraftResult: ...


class RealKindStructurer:
    """Production adapter over the neutral structured model client."""

    def __init__(self, llm: AssistantLLM | None = None) -> None:
        self.llm = llm or AssistantLLM()

    async def read(
        self, db: Session, *, team_id: int, user_text: str, question: str | None = None
    ) -> ActivityReading:
        return await self.llm.read_activity(db, team_id=team_id, user_text=user_text, question=question)

    async def structure(
        self, db: Session, *, team_id: int, kind: str, user_text: str
    ) -> StructureDraftResult:
        return await self.llm.structure_draft(db, team_id=team_id, kind=kind, user_text=user_text)


__all__ = ["AssistantLLMError", "KindStructurer", "RealKindStructurer"]
