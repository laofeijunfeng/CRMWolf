"""Standalone idempotency model for confirmed AI-assisted CRM writes.

Maps to the existing ``crm_agent_idempotency_keys`` table (retained by ADR-0007).
"""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
)

from app.core.database import Base
from app.utils.time import business_now


class AgentIdempotencyStatus:
    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    AMBIGUOUS = "AMBIGUOUS"


class AgentIdempotencyKey(Base):
    """Idempotency record for confirmed AI-assisted CRM write actions."""

    __tablename__ = "crm_agent_idempotency_keys"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    team_id = Column(BigInteger, nullable=False, index=True, comment="团队ID")
    user_id = Column(BigInteger, nullable=False, index=True, comment="系统用户ID")
    session_id = Column(
        BigInteger,
        nullable=True,
        index=True,
        comment="Agent会话ID",
    )
    action_key = Column(String(160), nullable=False, comment="幂等动作键")
    status = Column(
        String(20),
        nullable=False,
        default=AgentIdempotencyStatus.PENDING,
        index=True,
        comment="幂等状态",
    )
    request_hash = Column(String(64), nullable=True, comment="请求内容Hash")
    result_json = Column(JSON, nullable=True, comment="执行结果快照")
    error_message = Column(Text, nullable=True, comment="错误信息")
    created_time = Column(DateTime, nullable=False, default=business_now, index=True, comment="创建时间")
    last_modified_time = Column(
        DateTime,
        nullable=False,
        default=business_now,
        onupdate=business_now,
        comment="最后修改时间",
    )

    __table_args__ = (
        UniqueConstraint("team_id", "user_id", "action_key", name="uk_agent_idempotency_team_user_action"),
        Index("idx_agent_idempotency_session", "session_id"),
        Index("idx_agent_idempotency_team_user_status", "team_id", "user_id", "status"),
        {"comment": "CRM AI Agent幂等键表"},
    )
