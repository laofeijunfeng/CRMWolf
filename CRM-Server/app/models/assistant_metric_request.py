"""Team-scoped metric registration requests submitted from the assistant (CRM-293)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now


class AssistantMetricRequest(Base):
    __tablename__ = "crm_assistant_metric_requests"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: generate_public_id("amr"), nullable=False
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    definition_text: Mapped[str] = mapped_column(Text, nullable=False)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    query_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    threshold_field: Mapped[str | None] = mapped_column(String(64), nullable=True)
    threshold_value: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_entry_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    admin_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    admin_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_time: Mapped[datetime] = mapped_column(DateTime, default=business_now, nullable=False)
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, default=business_now, onupdate=business_now, nullable=False
    )
    __table_args__ = (
        UniqueConstraint("team_id", "source_entry_id", "action_id", name="uq_metric_request_action"),
        Index("idx_metric_request_team_status", "team_id", "status", "id"),
        Index("idx_metric_request_user", "team_id", "user_id", "id"),
    )
