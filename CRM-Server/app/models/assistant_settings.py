"""Assistant settings (CRM-294): per-member preferences, saved questions and feedback, team conventions."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now


def _long_text() -> Text:
    """MySQL TEXT stops at 64 KB, about 21k Chinese characters; MEDIUMTEXT holds 16 MB."""
    return Text().with_variant(mysql.MEDIUMTEXT, "mysql")


class AssistantUserPreference(Base):
    """One row per member. Preferences shape wording and default meanings; they never widen permissions."""

    __tablename__ = "crm_assistant_user_preferences"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role_text: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    answer_style_text: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # [{ambiguity_key, value}]; every pair must name a registered ambiguity candidate.
    default_meanings: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    feedback_sharing: Mapped[str] = mapped_column(String(16), nullable=False, default="ask")
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    last_modified_time: Mapped[datetime] = mapped_column(
        DateTime, default=business_now, onupdate=business_now, nullable=False
    )
    __table_args__ = (UniqueConstraint("team_id", "user_id", name="uq_assistant_user_preference_owner"),)


class AssistantTeamConvention(Base):
    """Team-wide guidance (always applied) or knowledge (looked up by title).

    Status is derived, never stored: no published body means ``draft``; otherwise ``published`` or ``disabled``.
    """

    __tablename__ = "crm_assistant_team_conventions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: generate_public_id("atc"), nullable=False
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    draft_body: Mapped[str] = mapped_column(_long_text(), nullable=False)
    published_body: Mapped[str | None] = mapped_column(_long_text(), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Optimistic-lock version; every write compares the version its caller read.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    last_modified_time: Mapped[datetime] = mapped_column(
        DateTime, default=business_now, onupdate=business_now, nullable=False
    )


class AssistantSavedQuestion(Base):
    """A member's own saved question; choosing it fills the input box and sends nothing by itself."""

    __tablename__ = "crm_assistant_saved_questions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: generate_public_id("asq"), nullable=False
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Idempotency key of the create request, scoped to one member.
    client_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(60), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    last_modified_time: Mapped[datetime] = mapped_column(
        DateTime, default=business_now, onupdate=business_now, nullable=False
    )
    __table_args__ = (Index("idx_assistant_saved_question_owner", "team_id", "user_id", "last_modified_time"),)


class AssistantEntryFeedback(Base):
    """One rating per member per read-only answer; ``shared`` is frozen at the time of the rating."""

    __tablename__ = "crm_assistant_entry_feedback"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entry_public_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "entry_public_id", name="uq_assistant_entry_feedback_entry"),)
