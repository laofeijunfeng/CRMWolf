from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class Role(Base):
    """团队角色: 每个团队独立一份, 可由岗位模板复制或自定义 (ADR 0009)。"""

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    team_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True, comment="团队ID"
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="角色名称")
    template_key: Mapped[str | None] = mapped_column(String(50), comment="来源岗位模板; 自定义角色为空")
    template_synced_codes: Mapped[list[str] | None] = mapped_column(
        JSON, comment="已同步过的模板权限码基线; 模板新增码 = 模板当前码 - 基线"
    )
    description: Mapped[str | None] = mapped_column(Text, comment="角色描述")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )

    __table_args__ = (UniqueConstraint("team_id", "name", name="uq_roles_team_name"),)

    def __repr__(self) -> str:
        return f"<Role(id={self.id}, team_id={self.team_id}, name={self.name}, template_key={self.template_key})>"
