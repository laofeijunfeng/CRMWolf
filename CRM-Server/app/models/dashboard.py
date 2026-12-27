# ruff: noqa: RUF001 -- Chinese column comments use native punctuation.
"""Unified Data Dashboard models (CRM-313/314): boards, widgets, shares, pins, templates, snapshots, transitions."""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003
from decimal import Decimal  # noqa: TC003
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

_SQLITE_BIGINT = BigInteger().with_variant(Integer, "sqlite")


class DashboardTeamAccess:
    NONE = "none"
    VIEW = "view"
    EDIT = "edit"


class DashboardShareAccess:
    VIEW = "view"
    EDIT = "edit"
    MANAGE = "manage"


class DashboardWidgetKind:
    KPI = "kpi"
    CHART = "chart"


class DashboardChartType:
    KPI = "kpi"
    BAR = "bar"
    LINE = "line"
    DONUT = "donut"
    HORIZONTAL_BAR = "horizontal_bar"

    FUNNEL = "funnel"


class DashboardSnapshotRunStatus:
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"

class ChartTemplateScope:
    PERSONAL = "personal"
    TEAM = "team"


class Dashboard(Base):
    __tablename__ = "crm_dashboards"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("dsh"),
        comment="对外看板ID",
    )
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="看板名称")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="看板说明")
    is_system_preset: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否系统预置原版"
    )
    preset_key: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="系统预置标识：executive/sales_process/my_workspace/finance"
    )
    preset_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1", comment="系统预置版本号"
    )
    team_access: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DashboardTeamAccess.NONE, comment="全团队默认权限：none/view/edit"
    )
    owner_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="创建人用户ID")
    default_filters_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="默认全局筛选配置"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="乐观锁版本号")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="软删除时间")

    widgets: Mapped[list[DashboardWidget]] = relationship(
        "DashboardWidget",
        back_populates="dashboard",
        cascade="all, delete-orphan",
        order_by="(DashboardWidget.row_index, DashboardWidget.col_order, DashboardWidget.id)",
    )
    shares: Mapped[list[DashboardShare]] = relationship(
        "DashboardShare",
        back_populates="dashboard",
        cascade="all, delete-orphan",
    )
    pins: Mapped[list[DashboardUserPin]] = relationship(
        "DashboardUserPin",
        back_populates="dashboard",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("idx_crm_dashboards_team_deleted", "team_id", "deleted_at"),
        Index("idx_crm_dashboards_team_owner", "team_id", "owner_id"),
        Index("idx_crm_dashboards_team_preset", "team_id", "preset_key"),
        {"comment": "数据看板主表"},
    )


class DashboardWidget(Base):
    __tablename__ = "crm_dashboard_widgets"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("wdg"),
        comment="对外卡片ID",
    )
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    dashboard_id: Mapped[int] = mapped_column(
        _SQLITE_BIGINT,
        ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属看板ID",
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False, comment="图表标题")
    widget_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DashboardWidgetKind.CHART, comment="卡片类型：kpi/chart"
    )
    chart_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default=DashboardChartType.BAR, comment="图表形态"
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, comment="图表查询与展示配置")
    row_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="行号")
    col_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="行内序号")
    col_span: Mapped[int] = mapped_column(Integer, nullable=False, default=6, comment="12栅格列宽")
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="卡片高度")
    source_template_key: Mapped[str | None] = mapped_column(
        String(80), nullable=True, comment="来源模板标识"
    )
    created_by: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, comment="创建人ID")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    dashboard: Mapped[Dashboard] = relationship("Dashboard", back_populates="widgets")

    __table_args__ = (
        Index("idx_crm_dashboard_widgets_board_pos", "dashboard_id", "row_index", "col_order"),
        Index("idx_crm_dashboard_widgets_team", "team_id"),
        {"comment": "数据看板图表卡片表"},
    )


class DashboardShare(Base):
    __tablename__ = "crm_dashboard_shares"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    dashboard_id: Mapped[int] = mapped_column(
        _SQLITE_BIGINT,
        ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="看板ID",
    )
    user_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="被共享同事ID")
    access_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DashboardShareAccess.VIEW, comment="权限档位：view/edit/manage"
    )
    granted_by: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, comment="授权人ID")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    dashboard: Mapped[Dashboard] = relationship("Dashboard", back_populates="shares")

    __table_args__ = (
        UniqueConstraint("team_id", "dashboard_id", "user_id", name="uq_crm_dashboard_share_member"),
        Index("idx_crm_dashboard_shares_team_user", "team_id", "user_id"),
        {"comment": "数据看板点对点共享权限表"},
    )


class DashboardUserPin(Base):
    __tablename__ = "crm_dashboard_user_pins"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    user_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="用户ID")
    dashboard_id: Mapped[int] = mapped_column(
        _SQLITE_BIGINT,
        ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="看板ID",
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="置顶顺序")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否置顶")

    dashboard: Mapped[Dashboard] = relationship("Dashboard", back_populates="pins")

    __table_args__ = (
        UniqueConstraint("team_id", "user_id", "dashboard_id", name="uq_crm_dashboard_user_pin"),
        Index("idx_crm_dashboard_pins_team_user_order", "team_id", "user_id", "sort_order"),
        {"comment": "用户置顶数据看板顺序表"},
    )


class ChartTemplate(Base):
    __tablename__ = "crm_chart_templates"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("ctp"),
        comment="对外模板ID",
    )
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="模板名称")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="模板副标")
    category: Mapped[str] = mapped_column(
        String(40), nullable=False, default="custom", comment="分类标识"
    )
    scope: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ChartTemplateScope.PERSONAL, comment="作用域：personal/team"
    )
    chart_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default=DashboardChartType.BAR, comment="图表形态"
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, comment="图表配置")
    owner_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="创建人ID")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="软删除时间")

    __table_args__ = (
        Index("idx_crm_chart_templates_team_scope", "team_id", "scope", "deleted_at"),
        Index("idx_crm_chart_templates_team_owner", "team_id", "owner_id", "deleted_at"),
        {"comment": "用户与团队图表模板表"},
    )


class DashboardDailySnapshot(Base):
    __tablename__ = "crm_dashboard_daily_snapshots"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    object_key: Mapped[str] = mapped_column(String(32), nullable=False, comment="业务对象标识")
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, comment="留底业务日期(Asia/Shanghai)")
    record_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, comment="业务记录主键ID")
    record_public_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="业务记录对外ID")
    record_name: Mapped[str] = mapped_column(String(255), nullable=False, comment="记录标题")
    customer_id: Mapped[int | None] = mapped_column(_SQLITE_BIGINT, nullable=True, comment="关联客户ID")
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当时负责人ID")
    product_id: Mapped[int | None] = mapped_column(_SQLITE_BIGINT, nullable=True, comment="当时主产品ID")
    status_key: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当时状态键")
    status_label: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当时状态展示名")
    stage_key: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当时阶段键")
    stage_label: Mapped[str | None] = mapped_column(String(120), nullable=True, comment="当时阶段展示名")
    primary_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True, comment="当时核心金额")
    secondary_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True, comment="当时次要金额")
    attributes_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, comment="当时可筛选属性快照")
    captured_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, comment="留底采集时间"
    )

    __table_args__ = (
        UniqueConstraint(
            "team_id",
            "object_key",
            "snapshot_date",
            "record_id",
            name="uq_dash_daily_snap_row",
        ),
        Index("idx_dash_daily_snap_status", "team_id", "object_key", "snapshot_date", "status_key"),
        Index("idx_dash_daily_snap_owner", "team_id", "object_key", "snapshot_date", "owner_id"),
        Index("idx_dash_daily_snap_product", "team_id", "object_key", "snapshot_date", "product_id"),
        {"comment": "数据看板每日记录级历史快照表"},
    )


class DashboardSnapshotRun(Base):
    __tablename__ = "crm_dashboard_snapshot_runs"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    object_key: Mapped[str] = mapped_column(String(32), nullable=False, comment="业务对象标识")
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, comment="留底业务日期")
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=DashboardSnapshotRunStatus.RUNNING,
        comment="批次状态：running/completed/failed",
    )
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="留底记录数")
    started_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, comment="批次开始时间"
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="批次完成时间")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")

    __table_args__ = (
        UniqueConstraint("team_id", "object_key", "snapshot_date", name="uq_dash_snap_run"),
        Index("idx_dash_snap_run_team_obj_status", "team_id", "object_key", "status", "snapshot_date"),
        {"comment": "数据看板每日留底执行批次表"},
    )


class DashboardStatusTransition(Base):
    __tablename__ = "crm_dashboard_status_transitions"

    id: Mapped[int] = mapped_column(_SQLITE_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, index=True, comment="团队ID")
    object_key: Mapped[str] = mapped_column(String(32), nullable=False, comment="业务对象标识")
    field_key: Mapped[str] = mapped_column(String(32), nullable=False, default="status", comment="状态字段名")
    record_id: Mapped[int] = mapped_column(_SQLITE_BIGINT, nullable=False, comment="业务记录主键ID")
    from_value: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="变更前状态值")
    to_value: Mapped[str] = mapped_column(String(64), nullable=False, comment="变更后状态值")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, comment="状态变更时间"
    )
    operator_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="操作人ID")

    __table_args__ = (
        Index(
            "idx_dash_status_trans_team_obj_time",
            "team_id",
            "object_key",
            "field_key",
            "occurred_at",
        ),
        Index(
            "idx_dash_status_trans_record",
            "team_id",
            "object_key",
            "record_id",
            "occurred_at",
        ),
        {"comment": "数据看板非商机对象状态流转日志表"},
    )
