"""Team-scoped CRUD layer for Data Dashboards, widgets, shares, pins, and chart templates."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.dashboard import (
    ChartTemplate,
    ChartTemplateScope,
    Dashboard,
    DashboardShare,
    DashboardTeamAccess,
    DashboardUserPin,
    DashboardWidget,
)
from app.utils.time import business_now


class DashboardCRUD:
    def list_visible_for_user(self, db: Session, team_id: int, user_id: int) -> list[Dashboard]:
        shared_ids = select(DashboardShare.dashboard_id).where(
            DashboardShare.team_id == team_id,
            DashboardShare.user_id == user_id,
        )
        return (
            db.query(Dashboard)
            .options(selectinload(Dashboard.widgets), selectinload(Dashboard.shares))
            .filter(
                Dashboard.team_id == team_id,
                Dashboard.deleted_at.is_(None),
                or_(
                    Dashboard.is_system_preset.is_(True),
                    Dashboard.owner_id == user_id,
                    Dashboard.team_access != DashboardTeamAccess.NONE,
                    Dashboard.id.in_(shared_ids),
                ),
            )
            .order_by(Dashboard.is_system_preset.desc(), Dashboard.updated_time.desc(), Dashboard.id.asc())
            .all()
        )

    def get_by_public_id(self, db: Session, team_id: int, public_id: str) -> Dashboard | None:
        return (
            db.query(Dashboard)
            .options(selectinload(Dashboard.widgets), selectinload(Dashboard.shares))
            .filter(
                Dashboard.team_id == team_id,
                Dashboard.public_id == public_id,
                Dashboard.deleted_at.is_(None),
            )
            .first()
        )

    def get_by_preset_key(self, db: Session, team_id: int, preset_key: str) -> Dashboard | None:
        return (
            db.query(Dashboard)
            .options(selectinload(Dashboard.widgets), selectinload(Dashboard.shares))
            .filter(
                Dashboard.team_id == team_id,
                Dashboard.is_system_preset.is_(True),
                Dashboard.preset_key == preset_key,
                Dashboard.deleted_at.is_(None),
            )
            .first()
        )

    def list_system_presets(self, db: Session, team_id: int) -> list[Dashboard]:
        return (
            db.query(Dashboard)
            .options(selectinload(Dashboard.widgets))
            .filter(
                Dashboard.team_id == team_id,
                Dashboard.is_system_preset.is_(True),
                Dashboard.deleted_at.is_(None),
            )
            .order_by(Dashboard.id.asc())
            .all()
        )

    def list_user_pins(
        self, db: Session, team_id: int, user_id: int, *, active_only: bool = True
    ) -> list[DashboardUserPin]:
        q = db.query(DashboardUserPin).filter(
            DashboardUserPin.team_id == team_id,
            DashboardUserPin.user_id == user_id,
        )
        if active_only:
            q = q.filter(DashboardUserPin.is_pinned.is_(True))
        return q.order_by(DashboardUserPin.sort_order.asc(), DashboardUserPin.id.asc()).all()

    def user_has_pin_history(self, db: Session, team_id: int, user_id: int) -> bool:
        return (
            db.query(DashboardUserPin.id)
            .filter(DashboardUserPin.team_id == team_id, DashboardUserPin.user_id == user_id)
            .first()
            is not None
        )

    def get_user_pin(
        self, db: Session, team_id: int, user_id: int, dashboard_id: int
    ) -> DashboardUserPin | None:
        return (
            db.query(DashboardUserPin)
            .filter(
                DashboardUserPin.team_id == team_id,
                DashboardUserPin.user_id == user_id,
                DashboardUserPin.dashboard_id == dashboard_id,
            )
            .first()
        )

    def next_pin_order(self, db: Session, team_id: int, user_id: int) -> int:
        max_order = (
            db.query(func.max(DashboardUserPin.sort_order))
            .filter(DashboardUserPin.team_id == team_id, DashboardUserPin.user_id == user_id)
            .scalar()
        )
        return 0 if max_order is None else int(max_order) + 1

    def get_widget_by_public_id(
        self, db: Session, team_id: int, dashboard_id: int, widget_public_id: str
    ) -> DashboardWidget | None:
        return (
            db.query(DashboardWidget)
            .filter(
                DashboardWidget.team_id == team_id,
                DashboardWidget.dashboard_id == dashboard_id,
                DashboardWidget.public_id == widget_public_id,
            )
            .first()
        )

    def get_share(
        self, db: Session, team_id: int, dashboard_id: int, user_id: int
    ) -> DashboardShare | None:
        return (
            db.query(DashboardShare)
            .filter(
                DashboardShare.team_id == team_id,
                DashboardShare.dashboard_id == dashboard_id,
                DashboardShare.user_id == user_id,
            )
            .first()
        )

    def list_shares(self, db: Session, team_id: int, dashboard_id: int) -> list[DashboardShare]:
        return (
            db.query(DashboardShare)
            .filter(DashboardShare.team_id == team_id, DashboardShare.dashboard_id == dashboard_id)
            .order_by(DashboardShare.id.asc())
            .all()
        )

    def soft_delete_dashboard(self, db: Session, dashboard: Dashboard) -> None:
        dashboard.deleted_at = business_now()
        db.query(DashboardUserPin).filter(
            DashboardUserPin.team_id == dashboard.team_id,
            DashboardUserPin.dashboard_id == dashboard.id,
        ).delete(synchronize_session=False)
        db.flush()

    def list_templates_for_user(self, db: Session, team_id: int, user_id: int) -> list[ChartTemplate]:
        return (
            db.query(ChartTemplate)
            .filter(
                ChartTemplate.team_id == team_id,
                ChartTemplate.deleted_at.is_(None),
                or_(
                    ChartTemplate.scope == ChartTemplateScope.TEAM,
                    ChartTemplate.owner_id == user_id,
                ),
            )
            .order_by(ChartTemplate.updated_time.desc(), ChartTemplate.id.desc())
            .all()
        )

    def get_template_by_public_id(
        self, db: Session, team_id: int, public_id: str
    ) -> ChartTemplate | None:
        return (
            db.query(ChartTemplate)
            .filter(
                ChartTemplate.team_id == team_id,
                ChartTemplate.public_id == public_id,
                ChartTemplate.deleted_at.is_(None),
            )
            .first()
        )


dashboard_crud = DashboardCRUD()
