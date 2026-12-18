"""Uncovered questions the sales assistant could not answer (CRM-295): one record per entry, for the weekly report."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.

from sqlalchemy import BigInteger, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.time import business_now


class AssistantUncoveredQuestion(Base):
    """A ``cannot_answer`` whose reason names a capability gap; statistics only, never read by the loop.

    The entry is referenced by its public id alone so the record outlives a deleted conversation. It holds what the
    model said was missing, never the member's question.
    """

    __tablename__ = "crm_assistant_uncovered_questions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entry_public_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    __table_args__ = (
        UniqueConstraint("team_id", "entry_public_id", name="uq_assistant_uncovered_entry"),
        Index("idx_assistant_uncovered_team_time", "team_id", "created_time"),
    )
