"""Uncovered questions the sales assistant could not answer (CRM-295, CRM-307): tagged backlog and weekly report."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.time import business_now

UNCOVERED_OPEN = "OPEN"
UNCOVERED_IN_PROGRESS = "IN_PROGRESS"
UNCOVERED_RESOLVED = "RESOLVED"
UNCOVERED_DISMISSED = "DISMISSED"
UNCOVERED_STATUSES: tuple[str, ...] = (
    UNCOVERED_OPEN,
    UNCOVERED_IN_PROGRESS,
    UNCOVERED_RESOLVED,
    UNCOVERED_DISMISSED,
)


class AssistantUncoveredQuestion(Base):
    """A ``cannot_answer`` record for gap tracking and admin resolution; never stores the member's question."""

    __tablename__ = "crm_assistant_uncovered_questions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entry_public_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags_json: Mapped[dict[str, list[str]] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=UNCOVERED_OPEN)
    resolution_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolution_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolution_case: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    handler_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    updated_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (
        UniqueConstraint("team_id", "entry_public_id", name="uq_assistant_uncovered_entry"),
        Index("idx_assistant_uncovered_team_time", "team_id", "created_time"),
        Index("idx_assistant_uncovered_team_status_time", "team_id", "status", "created_time"),
    )
