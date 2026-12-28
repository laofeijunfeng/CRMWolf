# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.
"""Unified Data Dashboards orchestration service (CRM-313).

Enforces:
- Multi-tenant isolation by ``team_id`` on every read/write/share/pin/template operation.
- Q1=A: all logged-in team members access dashboards; team-wide default sharing (``team_access``)
  and ``share_to_team`` chart templates are restricted to ``team_owner`` / ``sales_director``
  (ADR 0009 template_key check).
- Q4=A: 4 system preset dashboards are read-only protected (``effective_access == "view"``);
  users copy/save-as to create editable boards.
- Per-user pin / unpin / reorder via ``crm_dashboard_user_pins`` with ``is_pinned`` history.
- Delegates all aggregation, drilldown, and CSV export to ``DashboardQueryEngine``.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any, Literal

from fastapi import HTTPException, status

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
from app.crud.dashboard import dashboard_crud
from app.crud.permission import permission_crud
from app.crud.role import role_crud
from app.models.dashboard import (
    ChartTemplate,
    ChartTemplateScope,
    Dashboard,
    DashboardShare,
    DashboardTeamAccess,
    DashboardUserPin,
    DashboardWidget,
    DashboardWidgetKind,
)
from app.models.product import Product
from app.models.role import Role
from app.models.team import Team, UserTeam
from app.models.user import User
from app.models.user_role import UserRole
from app.permissions.catalog import SALES_DIRECTOR, TEAM_OWNER
from app.schemas.dashboard import (
    ChartTemplateCategoryCount,
    ChartTemplateCreateRequest,
    ChartTemplateItemResponse,
    ChartTemplateListResponse,
    DashboardAIGenerateRequest,
    DashboardAIGenerateResponse,
    DashboardChartType,
    DashboardCreateRequest,
    DashboardDetailResponse,
    DashboardDrilldownRequest,
    DashboardDrilldownResponse,
    DashboardEffectiveAccess,
    DashboardGlobalFilters,
    DashboardLayoutUpdateRequest,
    DashboardListResponse,
    DashboardMemberOption,
    DashboardMetadataResponse,
    DashboardOptionItem,
    DashboardPinOrderRequest,
    DashboardQueryRequest,
    DashboardQueryResponse,
    DashboardRefreshCheckRequest,
    DashboardRefreshCheckResponse,
    DashboardShareMemberItem,
    DashboardSharesResponse,
    DashboardSharesUpdateRequest,
    DashboardSummaryResponse,
    DashboardTeamAccessLevel,
    DashboardUpdateRequest,
    DashboardWidgetConfig,
    DashboardWidgetCopyRequest,
    DashboardWidgetCreateRequest,
    DashboardWidgetResponse,
    DashboardWidgetUpdateRequest,
)
from app.schemas.dashboard import (
    DashboardWidgetKind as DashboardWidgetKindLiteral,
)
from app.services.dashboard.presets import (
    PRESET_BY_KEY,
    SYSTEM_CHART_TEMPLATES,
    SYSTEM_PRESET_DASHBOARDS,
    TEMPLATE_CATEGORIES,
)
from app.services.dashboard.query_engine import DATE_PRESET_OPTIONS, dashboard_query_engine
from app.utils.time import business_now

_MANAGER_TEMPLATE_KEYS: frozenset[str] = frozenset({TEAM_OWNER, SALES_DIRECTOR})
_ACCESS_RANK: dict[str, int] = {
    "none": 0,
    "view": 1,
    "edit": 2,
    "manage": 3,
}
_RANK_TO_ACCESS: dict[int, DashboardEffectiveAccess] = {
    1: "view",
    2: "edit",
    3: "manage",
}


class DashboardService:
    # ------------------------------------------------------------------ Permissions & Team context

    def can_manage_team_dashboards(self, db: Session, user_id: int, team_id: int) -> bool:
        keys = role_crud.user_template_keys(db, user_id, team_id)
        return bool(keys & _MANAGER_TEMPLATE_KEYS)

    def _permission_codes(self, db: Session, user_id: int, team_id: int) -> frozenset[str]:
        return frozenset(p.code for p in permission_crud.get_user_permissions(db, user_id, team_id))

    def _team_context(self, db: Session, team_id: int) -> tuple[str, int | None, dict[int, dict[str, Any]]]:
        team = db.query(Team).filter(Team.id == team_id).first()
        team_name = team.name if team else "当前团队"
        team_owner_id = team.owner_id if team else None

        member_rows = (
            db.query(User.id, User.name, User.email)
            .join(UserTeam, UserTeam.user_id == User.id)
            .filter(UserTeam.team_id == team_id)
            .order_by(User.id.asc())
            .all()
        )
        role_rows = (
            db.query(UserRole.user_id, Role.name)
            .join(Role, Role.id == UserRole.role_id)
            .filter(Role.team_id == team_id)
            .all()
        )
        roles_by_user: dict[int, list[str]] = defaultdict(list)
        for uid, rname in role_rows:
            if rname and rname not in roles_by_user[int(uid)]:
                roles_by_user[int(uid)].append(str(rname))

        members: dict[int, dict[str, Any]] = {}
        for uid, uname, uemail in member_rows:
            uid_int = int(uid)
            members[uid_int] = {
                "id": uid_int,
                "name": str(uname or uemail or f"成员#{uid_int}"),
                "email": str(uemail) if uemail else None,
                "role_names": roles_by_user.get(uid_int, []),
            }
        return team_name, team_owner_id, members

    # ------------------------------------------------------------------ Presets & User Default Pins

    def ensure_team_presets(self, db: Session, team_id: int, actor_user_id: int) -> list[Dashboard]:
        existing = dashboard_crud.list_system_presets(db, team_id)
        existing_by_key = {d.preset_key: d for d in existing if d.preset_key}
        missing = [spec for spec in SYSTEM_PRESET_DASHBOARDS if spec.preset_key not in existing_by_key]
        outdated = [
            (existing_by_key[spec.preset_key], spec)
            for spec in SYSTEM_PRESET_DASHBOARDS
            if spec.preset_key in existing_by_key
            and existing_by_key[spec.preset_key].is_system_preset
            and (existing_by_key[spec.preset_key].preset_revision or 1) < spec.revision
        ]
        if not missing and not outdated:
            return existing

        team = db.query(Team).filter(Team.id == team_id).first()
        preset_owner_id = int(team.owner_id) if team and team.owner_id else actor_user_id

        for spec in missing:
            board = Dashboard(
                team_id=team_id,
                name=spec.name,
                description=spec.description,
                is_system_preset=True,
                preset_key=spec.preset_key,
                preset_revision=spec.revision,
                team_access=DashboardTeamAccess.VIEW,
                owner_id=preset_owner_id,
                default_filters_json={},
                version=1,
            )
            db.add(board)
            db.flush()
            for w in spec.widgets:
                db.add(
                    DashboardWidget(
                        team_id=team_id,
                        dashboard_id=board.id,
                        title=w.title,
                        widget_kind=w.widget_kind,
                        chart_type=w.chart_type,
                        config_json=w.config.model_dump(mode="json"),
                        row_index=w.row_index,
                        col_order=w.col_order,
                        col_span=w.col_span,
                        source_template_key=w.source_template_key,
                        created_by=preset_owner_id,
                    )
                )

        for board, spec in outdated:
            board.name = spec.name
            board.description = spec.description
            board.preset_revision = spec.revision
            board.version = (board.version or 1) + 1
            board.updated_time = business_now()
            db.query(DashboardWidget).filter(
                DashboardWidget.team_id == team_id,
                DashboardWidget.dashboard_id == board.id,
            ).delete(synchronize_session=False)
            for w in spec.widgets:
                db.add(
                    DashboardWidget(
                        team_id=team_id,
                        dashboard_id=board.id,
                        title=w.title,
                        widget_kind=w.widget_kind,
                        chart_type=w.chart_type,
                        config_json=w.config.model_dump(mode="json"),
                        row_index=w.row_index,
                        col_order=w.col_order,
                        col_span=w.col_span,
                        source_template_key=w.source_template_key,
                        created_by=preset_owner_id,
                    )
                )
        db.commit()
        return dashboard_crud.list_system_presets(db, team_id)

    def _ensure_user_default_pins(
        self, db: Session, team_id: int, user_id: int, presets: list[Dashboard]
    ) -> None:
        if dashboard_crud.user_has_pin_history(db, team_id, user_id):
            return
        preset_by_key = {d.preset_key: d for d in presets if d.preset_key}
        order = 0
        for spec in SYSTEM_PRESET_DASHBOARDS:
            if not spec.default_pinned:
                continue
            board = preset_by_key.get(spec.preset_key)
            if board is None:
                continue
            db.add(
                DashboardUserPin(
                    team_id=team_id,
                    user_id=user_id,
                    dashboard_id=board.id,
                    sort_order=order,
                    is_pinned=True,
                )
            )
            order += 1
        if order > 0:
            db.commit()

    # ------------------------------------------------------------------ Access Control

    def _effective_access(self, dashboard: Dashboard, user_id: int) -> DashboardEffectiveAccess | None:
        if dashboard.is_system_preset:
            return "view"
        if dashboard.owner_id == user_id:
            return "manage"
        rank = _ACCESS_RANK.get(dashboard.team_access or DashboardTeamAccess.NONE, 0)
        for share in dashboard.shares:
            if share.user_id == user_id:
                rank = max(rank, _ACCESS_RANK.get(share.access_level, 0))
        return _RANK_TO_ACCESS.get(rank)

    def _require_dashboard(
        self,
        db: Session,
        team_id: int,
        user_id: int,
        public_id: str,
        *,
        min_access: DashboardEffectiveAccess = "view",
    ) -> tuple[Dashboard, DashboardEffectiveAccess]:
        dashboard = dashboard_crud.get_by_public_id(db, team_id, public_id)
        if dashboard is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="看板不存在或无权访问")
        access = self._effective_access(dashboard, user_id)
        if access is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="看板不存在或无权访问")
        if _ACCESS_RANK[access] < _ACCESS_RANK[min_access]:
            if dashboard.is_system_preset:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="系统预置看板为只读保护，请复制为新看板后再编辑",
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前仅可查看该看板，无权进行此操作",
            )
        return dashboard, access

    # ------------------------------------------------------------------ Serialization

    @staticmethod
    def _parse_filters(raw: dict[str, Any] | None) -> DashboardGlobalFilters:
        if not raw:
            return DashboardGlobalFilters()
        try:
            return DashboardGlobalFilters.model_validate(raw)
        except Exception:
            return DashboardGlobalFilters()

    @staticmethod
    def _parse_widget_config(raw: dict[str, Any]) -> DashboardWidgetConfig:
        return DashboardWidgetConfig.model_validate(raw)

    def _to_widget_response(self, widget: DashboardWidget) -> DashboardWidgetResponse:
        config = self._parse_widget_config(widget.config_json)
        kind: DashboardWidgetKindLiteral = (
            "kpi" if widget.widget_kind == DashboardWidgetKind.KPI else "chart"
        )
        chart_type: DashboardChartType = config.chart_type
        return DashboardWidgetResponse(
            public_id=widget.public_id,
            title=widget.title,
            widget_kind=kind,
            chart_type=chart_type,
            config=config,
            row_index=widget.row_index,
            col_order=widget.col_order,
            col_span=widget.col_span,
            height_px=widget.height_px,
            source_template_key=widget.source_template_key,
            created_time=widget.created_time,
            updated_time=widget.updated_time,
        )

    @staticmethod
    def _share_summary(dashboard: Dashboard) -> str:
        if dashboard.is_system_preset:
            return "系统预置 · 全员可见"
        explicit_count = len(dashboard.shares)
        if dashboard.team_access == DashboardTeamAccess.EDIT:
            return f"全团队可编辑{f' · 另含 {explicit_count} 人' if explicit_count else ''}"
        if dashboard.team_access == DashboardTeamAccess.VIEW:
            return f"全团队可见{f' · 另含 {explicit_count} 人' if explicit_count else ''}"
        if explicit_count > 0:
            return f"已共享给 {explicit_count} 位成员"
        return "仅自己可见"

    def _to_summary(
        self,
        dashboard: Dashboard,
        *,
        user_id: int,
        access: DashboardEffectiveAccess,
        pin_map: dict[int, int],
        members: dict[int, dict[str, Any]],
    ) -> DashboardSummaryResponse:
        owner_info = members.get(dashboard.owner_id)
        owner_name = (
            "系统预置"
            if dashboard.is_system_preset
            else (owner_info["name"] if owner_info else f"成员#{dashboard.owner_id}")
        )
        sorted_widgets = sorted(dashboard.widgets, key=lambda w: (w.row_index, w.col_order, w.id))
        preview_types: list[DashboardChartType] = []
        for w in sorted_widgets[:6]:
            ct = (
                w.chart_type
                if w.chart_type in ("kpi", "bar", "line", "donut", "horizontal_bar", "funnel")
                else "bar"
            )
            preview_types.append(ct)  # type: ignore[arg-type]
        team_access: DashboardTeamAccessLevel = (
            dashboard.team_access  # type: ignore[assignment]
            if dashboard.team_access in ("none", "view", "edit")
            else "none"
        )
        pin_order = pin_map.get(dashboard.id)
        return DashboardSummaryResponse(
            public_id=dashboard.public_id,
            name=dashboard.name,
            description=dashboard.description,
            is_system_preset=bool(dashboard.is_system_preset),
            preset_key=dashboard.preset_key,
            team_access=team_access,
            owner_id=dashboard.owner_id,
            owner_name=owner_name,
            is_owner=(not dashboard.is_system_preset and dashboard.owner_id == user_id),
            effective_access=access,
            is_pinned=pin_order is not None,
            pin_order=pin_order,
            widget_count=len(sorted_widgets),
            share_summary=self._share_summary(dashboard),
            preview_chart_types=preview_types,
            default_filters=self._parse_filters(dashboard.default_filters_json),
            version=dashboard.version,
            created_time=dashboard.created_time,
            updated_time=dashboard.updated_time,
        )

    def _to_detail(
        self,
        dashboard: Dashboard,
        *,
        user_id: int,
        access: DashboardEffectiveAccess,
        pin_map: dict[int, int],
        members: dict[int, dict[str, Any]],
    ) -> DashboardDetailResponse:
        summary = self._to_summary(
            dashboard, user_id=user_id, access=access, pin_map=pin_map, members=members
        )
        sorted_widgets = sorted(dashboard.widgets, key=lambda w: (w.row_index, w.col_order, w.id))
        return DashboardDetailResponse(
            **summary.model_dump(),
            widgets=[self._to_widget_response(w) for w in sorted_widgets],
        )

    # ------------------------------------------------------------------ Metadata

    def get_metadata(self, db: Session, *, team_id: int, user_id: int) -> DashboardMetadataResponse:
        perms = self._permission_codes(db, user_id, team_id)
        team_name, _, members_map = self._team_context(db, team_id)
        objects = dashboard_query_engine.build_object_metadata(db, team_id, user_id, perms)

        members = [
            DashboardMemberOption(
                id=str(m["id"]),
                name=m["name"],
                email=m["email"],
                role_names=m["role_names"],
                is_me=(m["id"] == user_id),
            )
            for m in members_map.values()
        ]
        # Put current user first for quick selection in filter bar
        members.sort(key=lambda item: (0 if item.is_me else 1, item.name))

        product_rows = (
            db.query(Product.public_id, Product.name)
            .filter(Product.team_id == team_id, Product.is_active.is_(True))
            .order_by(Product.name.asc(), Product.id.asc())
            .all()
        )
        products = [DashboardOptionItem(value=str(pid), label=str(pname)) for pid, pname in product_rows]
        date_presets = [DashboardOptionItem(value=k, label=lbl) for k, lbl in DATE_PRESET_OPTIONS]

        return DashboardMetadataResponse(
            can_manage_team_dashboards=self.can_manage_team_dashboards(db, user_id, team_id),
            team_name=team_name,
            objects=objects,
            members=members,
            products=products,
            date_presets=date_presets,
        )

    # ------------------------------------------------------------------ Dashboard CRUD

    def list_dashboards(self, db: Session, *, team_id: int, user_id: int) -> DashboardListResponse:
        presets = self.ensure_team_presets(db, team_id, user_id)
        self._ensure_user_default_pins(db, team_id, user_id, presets)

        _, _, members = self._team_context(db, team_id)
        active_pins = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        pin_map = {p.dashboard_id: idx for idx, p in enumerate(active_pins)}

        dashboards = dashboard_crud.list_visible_for_user(db, team_id, user_id)
        preset_order = {spec.preset_key: idx for idx, spec in enumerate(SYSTEM_PRESET_DASHBOARDS)}

        summaries: list[DashboardSummaryResponse] = []
        by_id: dict[int, DashboardSummaryResponse] = {}
        for d in dashboards:
            access = self._effective_access(d, user_id)
            if access is None:
                continue
            item = self._to_summary(d, user_id=user_id, access=access, pin_map=pin_map, members=members)
            summaries.append(item)
            by_id[d.id] = item

        # Order items: pinned first (in pin order), then user-owned/shared by updated_time, then presets in spec order
        summaries.sort(
            key=lambda s: (
                0 if s.is_pinned else (1 if not s.is_system_preset else 2),
                s.pin_order if s.pin_order is not None else 9999,
                preset_order.get(s.preset_key or "", 999) if s.is_system_preset else 0,
                -s.updated_time.timestamp(),
            )
        )
        pinned = [by_id[p.dashboard_id] for p in active_pins if p.dashboard_id in by_id]
        return DashboardListResponse(
            pinned=pinned,
            items=summaries,
            can_manage_team_dashboards=self.can_manage_team_dashboards(db, user_id, team_id),
        )

    def get_dashboard(
        self, db: Session, *, team_id: int, user_id: int, public_id: str
    ) -> DashboardDetailResponse:
        self.ensure_team_presets(db, team_id, user_id)
        dashboard, access = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        _, _, members = self._team_context(db, team_id)
        active_pins = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        pin_map = {p.dashboard_id: idx for idx, p in enumerate(active_pins)}
        return self._to_detail(dashboard, user_id=user_id, access=access, pin_map=pin_map, members=members)

    def create_dashboard(
        self, db: Session, *, team_id: int, user_id: int, req: DashboardCreateRequest
    ) -> DashboardDetailResponse:
        self.ensure_team_presets(db, team_id, user_id)
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="看板名称不能为空")

        source_board: Dashboard | None = None
        if req.source_dashboard_id:
            source_board, _ = self._require_dashboard(
                db, team_id, user_id, req.source_dashboard_id, min_access="view"
            )
        elif req.source_preset_key:
            if req.source_preset_key not in PRESET_BY_KEY:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="系统预置看板不存在")
            source_board = dashboard_crud.get_by_preset_key(db, team_id, req.source_preset_key)

        default_filters_dict: dict[str, Any]
        if req.default_filters is not None:
            default_filters_dict = req.default_filters.model_dump(mode="json")
        elif source_board is not None and source_board.default_filters_json:
            default_filters_dict = dict(source_board.default_filters_json)
        else:
            default_filters_dict = {}

        description = (
            req.description.strip()
            if req.description is not None
            else (source_board.description if source_board else None)
        )

        board = Dashboard(
            team_id=team_id,
            name=name,
            description=description or None,
            is_system_preset=False,
            preset_key=None,
            team_access=DashboardTeamAccess.NONE,
            owner_id=user_id,
            default_filters_json=default_filters_dict,
            version=1,
        )
        db.add(board)
        db.flush()

        if source_board is not None:
            src_widgets = sorted(source_board.widgets, key=lambda w: (w.row_index, w.col_order, w.id))
            for w in src_widgets:
                db.add(
                    DashboardWidget(
                        team_id=team_id,
                        dashboard_id=board.id,
                        title=w.title,
                        widget_kind=w.widget_kind,
                        chart_type=w.chart_type,
                        config_json=dict(w.config_json),
                        row_index=w.row_index,
                        col_order=w.col_order,
                        col_span=w.col_span,
                        height_px=w.height_px,
                        source_template_key=w.source_template_key,
                        created_by=user_id,
                    )
                )

        if req.pin:
            presets = dashboard_crud.list_system_presets(db, team_id)
            self._ensure_user_default_pins(db, team_id, user_id, presets)
            db.add(
                DashboardUserPin(
                    team_id=team_id,
                    user_id=user_id,
                    dashboard_id=board.id,
                    sort_order=dashboard_crud.next_pin_order(db, team_id, user_id),
                    is_pinned=True,
                )
            )

        db.commit()
        refreshed = dashboard_crud.get_by_public_id(db, team_id, board.public_id)
        assert refreshed is not None
        _, _, members = self._team_context(db, team_id)
        active_pins = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        pin_map = {p.dashboard_id: idx for idx, p in enumerate(active_pins)}
        return self._to_detail(refreshed, user_id=user_id, access="manage", pin_map=pin_map, members=members)

    def update_dashboard(
        self, db: Session, *, team_id: int, user_id: int, public_id: str, req: DashboardUpdateRequest
    ) -> DashboardDetailResponse:
        dashboard, access = self._require_dashboard(db, team_id, user_id, public_id, min_access="edit")
        if req.name is not None:
            cleaned = req.name.strip()
            if not cleaned:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="看板名称不能为空")
            dashboard.name = cleaned
        if req.description is not None:
            dashboard.description = req.description.strip() or None
        if req.default_filters is not None:
            dashboard.default_filters_json = req.default_filters.model_dump(mode="json")
        dashboard.version += 1
        dashboard.updated_time = business_now()
        db.commit()

        refreshed = dashboard_crud.get_by_public_id(db, team_id, public_id)
        assert refreshed is not None
        _, _, members = self._team_context(db, team_id)
        active_pins = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        pin_map = {p.dashboard_id: idx for idx, p in enumerate(active_pins)}
        return self._to_detail(refreshed, user_id=user_id, access=access, pin_map=pin_map, members=members)

    def delete_dashboard(self, db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="manage")
        if dashboard.is_system_preset:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="系统预置看板不可删除",
            )
        dashboard_crud.soft_delete_dashboard(db, dashboard)
        db.commit()

    # ------------------------------------------------------------------ Pins

    def pin_dashboard(self, db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
        presets = self.ensure_team_presets(db, team_id, user_id)
        self._ensure_user_default_pins(db, team_id, user_id, presets)
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        existing = dashboard_crud.get_user_pin(db, team_id, user_id, dashboard.id)
        if existing is not None:
            if not existing.is_pinned:
                existing.is_pinned = True
                existing.sort_order = dashboard_crud.next_pin_order(db, team_id, user_id)
                db.commit()
            return
        db.add(
            DashboardUserPin(
                team_id=team_id,
                user_id=user_id,
                dashboard_id=dashboard.id,
                sort_order=dashboard_crud.next_pin_order(db, team_id, user_id),
                is_pinned=True,
            )
        )
        db.commit()

    def unpin_dashboard(self, db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
        presets = self.ensure_team_presets(db, team_id, user_id)
        self._ensure_user_default_pins(db, team_id, user_id, presets)
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        existing = dashboard_crud.get_user_pin(db, team_id, user_id, dashboard.id)
        if existing is None:
            db.add(
                DashboardUserPin(
                    team_id=team_id,
                    user_id=user_id,
                    dashboard_id=dashboard.id,
                    sort_order=0,
                    is_pinned=False,
                )
            )
            db.commit()
            return
        if existing.is_pinned:
            existing.is_pinned = False
            db.commit()

    def reorder_pins(
        self, db: Session, *, team_id: int, user_id: int, req: DashboardPinOrderRequest
    ) -> list[str]:
        presets = self.ensure_team_presets(db, team_id, user_id)
        self._ensure_user_default_pins(db, team_id, user_id, presets)
        ordered_ids: list[str] = []
        seen_board_ids: set[int] = set()
        for idx, pub_id in enumerate(req.dashboard_ids):
            board = dashboard_crud.get_by_public_id(db, team_id, pub_id)
            if board is None or self._effective_access(board, user_id) is None:
                continue
            if board.id in seen_board_ids:
                continue
            seen_board_ids.add(board.id)
            pin = dashboard_crud.get_user_pin(db, team_id, user_id, board.id)
            if pin is None:
                db.add(
                    DashboardUserPin(
                        team_id=team_id,
                        user_id=user_id,
                        dashboard_id=board.id,
                        sort_order=idx,
                        is_pinned=True,
                    )
                )
            else:
                pin.is_pinned = True
                pin.sort_order = idx
            ordered_ids.append(board.public_id)

        # Preserve any currently pinned boards omitted from request at the end
        remaining = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        next_idx = len(ordered_ids)
        for p in remaining:
            if p.dashboard_id not in seen_board_ids:
                p.sort_order = next_idx
                next_idx += 1
        db.commit()
        return ordered_ids

    # ------------------------------------------------------------------ Sharing

    def get_shares(
        self, db: Session, *, team_id: int, user_id: int, public_id: str
    ) -> DashboardSharesResponse:
        dashboard, access = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        team_name, _, members_map = self._team_context(db, team_id)
        can_manage_shares = (not dashboard.is_system_preset) and access == "manage"
        can_manage_team = can_manage_shares and self.can_manage_team_dashboards(db, user_id, team_id)

        member_items: list[DashboardShareMemberItem] = []
        if not dashboard.is_system_preset:
            owner_info = members_map.get(dashboard.owner_id)
            member_items.append(
                DashboardShareMemberItem(
                    user_id=dashboard.owner_id,
                    name=owner_info["name"] if owner_info else f"成员#{dashboard.owner_id}",
                    email=owner_info["email"] if owner_info else None,
                    role_names=owner_info["role_names"] if owner_info else [],
                    access_level="manage",
                    is_owner=True,
                )
            )
            for share in dashboard.shares:
                if share.user_id == dashboard.owner_id:
                    continue
                minfo = members_map.get(share.user_id)
                if minfo is None:
                    continue
                lvl = (
                    share.access_level
                    if share.access_level in ("view", "edit", "manage")
                    else "view"
                )
                member_items.append(
                    DashboardShareMemberItem(
                        user_id=share.user_id,
                        name=minfo["name"],
                        email=minfo["email"],
                        role_names=minfo["role_names"],
                        access_level=lvl,  # type: ignore[arg-type]
                        is_owner=False,
                    )
                )

        team_access: DashboardTeamAccessLevel = (
            dashboard.team_access  # type: ignore[assignment]
            if dashboard.team_access in ("none", "view", "edit")
            else "none"
        )
        return DashboardSharesResponse(
            dashboard_id=dashboard.public_id,
            dashboard_name=dashboard.name,
            is_system_preset=bool(dashboard.is_system_preset),
            can_manage_shares=can_manage_shares,
            can_manage_team_access=can_manage_team,
            team_name=team_name,
            team_access=team_access,
            members=member_items,
        )

    def update_shares(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        req: DashboardSharesUpdateRequest,
    ) -> DashboardSharesResponse:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="manage")
        if dashboard.is_system_preset:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="系统预置看板默认对全团队只读开放，不支持修改共享设置",
            )

        if req.team_access is not None and req.team_access != dashboard.team_access:
            if not self.can_manage_team_dashboards(db, user_id, team_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="仅团队负责人或销售总监可修改全团队默认权限",
                )
            dashboard.team_access = req.team_access

        if req.members is not None:
            _, _, members_map = self._team_context(db, team_id)
            desired_ids: set[int] = set()
            for entry in req.members:
                if entry.user_id == dashboard.owner_id:
                    continue
                if entry.user_id not in members_map:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="所选成员不属于当前团队",
                    )
                existing = dashboard_crud.get_share(db, team_id, dashboard.id, entry.user_id)
                if entry.access_level == "none":
                    if existing is not None:
                        db.delete(existing)
                    continue
                desired_ids.add(entry.user_id)
                if existing is not None:
                    existing.access_level = entry.access_level
                    existing.granted_by = user_id
                    existing.updated_time = business_now()
                else:
                    db.add(
                        DashboardShare(
                            team_id=team_id,
                            dashboard_id=dashboard.id,
                            user_id=entry.user_id,
                            access_level=entry.access_level,
                            granted_by=user_id,
                        )
                    )
            # PUT semantics: remove any existing member share omitted from the submitted roster
            for existing_share in dashboard_crud.list_shares(db, team_id, dashboard.id):
                if existing_share.user_id != dashboard.owner_id and existing_share.user_id not in desired_ids:
                    db.delete(existing_share)
        dashboard.updated_time = business_now()
        db.commit()
        return self.get_shares(db, team_id=team_id, user_id=user_id, public_id=public_id)

    # ------------------------------------------------------------------ Widgets & Layout

    @staticmethod
    def _normalize_row_spans(row_widgets: list[DashboardWidget]) -> None:
        n = len(row_widgets)
        if n == 0:
            return
        total = sum(max(3, min(12, int(w.col_span))) for w in row_widgets)
        if total == 12:
            for idx, w in enumerate(row_widgets):
                w.col_order = idx
                w.col_span = max(3, min(12, int(w.col_span)))
            return
        base = 12 // n
        rem = 12 - base * n
        for idx, w in enumerate(row_widgets):
            w.col_order = idx
            w.col_span = max(3, base + (1 if idx < rem else 0))

    def _normalize_board_rows(self, widgets: list[DashboardWidget]) -> None:
        grouped: dict[int, list[DashboardWidget]] = defaultdict(list)
        for w in widgets:
            grouped[w.row_index].append(w)
        new_row_idx = 0
        for old_row in sorted(grouped.keys()):
            items = sorted(grouped[old_row], key=lambda item: (item.col_order, item.id or 0))
            if not items:
                continue
            # Split rows exceeding 4 items (KPI) or 3 items (charts) cleanly
            is_kpi_row = all(w.widget_kind == DashboardWidgetKind.KPI for w in items)
            max_per_row = 4 if is_kpi_row else 3
            for start in range(0, len(items), max_per_row):
                chunk = items[start : start + max_per_row]
                for w in chunk:
                    w.row_index = new_row_idx
                self._normalize_row_spans(chunk)
                new_row_idx += 1

    def _place_new_widget(
        self,
        existing_widgets: list[DashboardWidget],
        *,
        widget_kind: str,
        requested_row: int | None,
        requested_order: int | None,
        requested_span: int | None,
    ) -> tuple[int, int, int]:
        if requested_row is not None:
            same_row = [w for w in existing_widgets if w.row_index == requested_row]
            order = requested_order if requested_order is not None else len(same_row)
            span = requested_span if requested_span is not None else (3 if widget_kind == "kpi" else 6)
            return requested_row, order, max(3, min(12, span))

        if not existing_widgets:
            return 0, 0, requested_span if requested_span is not None else 12

        rows_map: dict[int, list[DashboardWidget]] = defaultdict(list)
        for w in existing_widgets:
            rows_map[w.row_index].append(w)

        if widget_kind == DashboardWidgetKind.KPI:
            # Join the last KPI-only row with room (< 4 KPI cards) and rebalance equal spans
            for r_idx in sorted(rows_map.keys(), reverse=True):
                row_items = rows_map[r_idx]
                if all(w.widget_kind == DashboardWidgetKind.KPI for w in row_items) and len(row_items) < 4:
                    new_count = len(row_items) + 1
                    equal_span = 12 // new_count
                    rem = 12 - equal_span * new_count
                    for idx, w in enumerate(sorted(row_items, key=lambda x: (x.col_order, x.id))):
                        w.col_order = idx
                        w.col_span = equal_span + (1 if idx < rem else 0)
                    return r_idx, len(row_items), equal_span

        max_row = max(rows_map.keys())
        return max_row + 1, 0, requested_span if requested_span is not None else 12

    def create_widget(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        req: DashboardWidgetCreateRequest,
    ) -> DashboardWidgetResponse:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="edit")
        title = req.title.strip()
        if not title:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="图表标题不能为空")

        chart_type = req.chart_type or req.config.chart_type
        config = req.config.model_copy(update={"chart_type": chart_type})
        widget_kind = req.widget_kind or (
            DashboardWidgetKind.KPI if chart_type == "kpi" else DashboardWidgetKind.CHART
        )

        row_index, col_order, col_span = self._place_new_widget(
            list(dashboard.widgets),
            widget_kind=widget_kind,
            requested_row=req.row_index,
            requested_order=req.col_order,
            requested_span=req.col_span,
        )
        widget = DashboardWidget(
            team_id=team_id,
            dashboard_id=dashboard.id,
            title=title,
            widget_kind=widget_kind,
            chart_type=chart_type,
            config_json=config.model_dump(mode="json"),
            row_index=row_index,
            col_order=col_order,
            col_span=col_span,
            height_px=req.height_px,
            source_template_key=req.source_template_key,
            created_by=user_id,
        )
        db.add(widget)
        db.flush()
        all_widgets = [*dashboard.widgets, widget] if widget not in dashboard.widgets else list(dashboard.widgets)
        self._normalize_board_rows(all_widgets)
        dashboard.version += 1
        dashboard.updated_time = business_now()
        db.commit()
        db.refresh(widget)
        return self._to_widget_response(widget)

    def update_widget(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        widget_id: str,
        req: DashboardWidgetUpdateRequest,
    ) -> DashboardWidgetResponse:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="edit")
        widget = dashboard_crud.get_widget_by_public_id(db, team_id, dashboard.id, widget_id)
        if widget is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="图表卡片不存在")

        if req.title is not None:
            cleaned = req.title.strip()
            if not cleaned:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="图表标题不能为空")
            widget.title = cleaned

        if req.config is not None:
            chart_type = req.chart_type or req.config.chart_type
            cfg = req.config.model_copy(update={"chart_type": chart_type})
            widget.config_json = cfg.model_dump(mode="json")
            widget.chart_type = chart_type
            widget.widget_kind = req.widget_kind or (
                DashboardWidgetKind.KPI if chart_type == "kpi" else DashboardWidgetKind.CHART
            )
        elif req.chart_type is not None:
            cfg = self._parse_widget_config(widget.config_json).model_copy(
                update={"chart_type": req.chart_type}
            )
            widget.config_json = cfg.model_dump(mode="json")
            widget.chart_type = req.chart_type
            widget.widget_kind = req.widget_kind or (
                DashboardWidgetKind.KPI if req.chart_type == "kpi" else DashboardWidgetKind.CHART
            )
        elif req.widget_kind is not None:
            widget.widget_kind = req.widget_kind

        if req.col_span is not None:
            widget.col_span = req.col_span
        if req.height_px is not None:
            widget.height_px = req.height_px

        widget.updated_time = business_now()
        dashboard.version += 1
        dashboard.updated_time = business_now()
        db.commit()
        db.refresh(widget)
        return self._to_widget_response(widget)

    def delete_widget(
        self, db: Session, *, team_id: int, user_id: int, public_id: str, widget_id: str
    ) -> None:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="edit")
        widget = dashboard_crud.get_widget_by_public_id(db, team_id, dashboard.id, widget_id)
        if widget is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="图表卡片不存在")
        remaining = [w for w in dashboard.widgets if w.id != widget.id]
        db.delete(widget)
        db.flush()
        self._normalize_board_rows(remaining)
        dashboard.version += 1
        dashboard.updated_time = business_now()
        db.commit()

    def copy_widget(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        widget_id: str,
        req: DashboardWidgetCopyRequest,
    ) -> DashboardWidgetResponse:
        src_board, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        src_widget = dashboard_crud.get_widget_by_public_id(db, team_id, src_board.id, widget_id)
        if src_widget is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="源图表卡片不存在")

        target_pub_id = req.target_dashboard_id or public_id
        same_board = target_pub_id == public_id
        target_board, _ = self._require_dashboard(db, team_id, user_id, target_pub_id, min_access="edit")

        title = (
            req.title.strip()
            if req.title and req.title.strip()
            else (f"{src_widget.title}（副本）" if same_board else src_widget.title)
        )
        row_index, col_order, col_span = self._place_new_widget(
            list(target_board.widgets),
            widget_kind=src_widget.widget_kind,
            requested_row=None,
            requested_order=None,
            requested_span=None,
        )
        clone = DashboardWidget(
            team_id=team_id,
            dashboard_id=target_board.id,
            title=title[:120],
            widget_kind=src_widget.widget_kind,
            chart_type=src_widget.chart_type,
            config_json=dict(src_widget.config_json),
            row_index=row_index,
            col_order=col_order,
            col_span=col_span,
            height_px=src_widget.height_px,
            source_template_key=src_widget.source_template_key,
            created_by=user_id,
        )
        db.add(clone)
        db.flush()
        all_target_widgets = (
            [*target_board.widgets, clone] if clone not in target_board.widgets else list(target_board.widgets)
        )
        self._normalize_board_rows(all_target_widgets)
        target_board.version += 1
        target_board.updated_time = business_now()
        db.commit()
        db.refresh(clone)
        return self._to_widget_response(clone)

    def update_layout(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        req: DashboardLayoutUpdateRequest,
    ) -> DashboardDetailResponse:
        dashboard, access = self._require_dashboard(db, team_id, user_id, public_id, min_access="edit")
        if req.version is not None and req.version != dashboard.version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="看板布局已被其他成员更新，请刷新后重试",
            )

        widgets_by_pub = {w.public_id: w for w in dashboard.widgets}
        for item in req.items:
            w = widgets_by_pub.get(item.public_id)
            if w is None:
                continue
            w.row_index = item.row_index
            w.col_order = item.col_order
            w.col_span = max(3, min(12, item.col_span))
            w.updated_time = business_now()

        self._normalize_board_rows(list(dashboard.widgets))
        dashboard.version += 1
        dashboard.updated_time = business_now()
        db.commit()

        refreshed = dashboard_crud.get_by_public_id(db, team_id, public_id)
        assert refreshed is not None
        _, _, members = self._team_context(db, team_id)
        active_pins = dashboard_crud.list_user_pins(db, team_id, user_id, active_only=True)
        pin_map = {p.dashboard_id: idx for idx, p in enumerate(active_pins)}
        return self._to_detail(refreshed, user_id=user_id, access=access, pin_map=pin_map, members=members)

    # ------------------------------------------------------------------ Query, Refresh & Drilldown

    def query_widget(
        self, db: Session, *, team_id: int, user_id: int, req: DashboardQueryRequest
    ) -> DashboardQueryResponse:
        if req.dashboard_id:
            self._require_dashboard(db, team_id, user_id, req.dashboard_id, min_access="view")
        perms = self._permission_codes(db, user_id, team_id)
        return dashboard_query_engine.execute_query(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=perms,
            config=req.config,
            global_filters=req.global_filters,
        )

    async def ai_generate_chart(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        req: DashboardAIGenerateRequest,
    ) -> DashboardAIGenerateResponse:
        from app.services.dashboard.ai_generator import generate_dashboard_chart_from_prompt

        if req.dashboard_id:
            self._require_dashboard(db, team_id, user_id, req.dashboard_id, min_access="view")
        perms = self._permission_codes(db, user_id, team_id)
        return await generate_dashboard_chart_from_prompt(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=perms,
            prompt=req.prompt,
        )

    def check_refresh(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str,
        req: DashboardRefreshCheckRequest,
    ) -> DashboardRefreshCheckResponse:
        dashboard, _ = self._require_dashboard(db, team_id, user_id, public_id, min_access="view")
        perms = self._permission_codes(db, user_id, team_id)
        changed: list[str] = []
        for widget in dashboard.widgets:
            known = req.known_fingerprints.get(widget.public_id)
            if known is None:
                continue
            cfg = self._parse_widget_config(widget.config_json)
            res = dashboard_query_engine.execute_query(
                db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=perms,
                config=cfg,
                global_filters=req.global_filters,
            )
            if res.fingerprint and res.fingerprint != known:
                changed.append(widget.public_id)
        return DashboardRefreshCheckResponse(has_updates=bool(changed), changed_widget_ids=changed)

    def drilldown(
        self, db: Session, *, team_id: int, user_id: int, req: DashboardDrilldownRequest
    ) -> DashboardDrilldownResponse:
        perms = self._permission_codes(db, user_id, team_id)
        try:
            return dashboard_query_engine.execute_drilldown(
                db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=perms,
                req=req,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    def export_drilldown_csv(
        self, db: Session, *, team_id: int, user_id: int, req: DashboardDrilldownRequest
    ) -> tuple[str, bytes]:
        perms = self._permission_codes(db, user_id, team_id)
        try:
            return dashboard_query_engine.export_drilldown_csv(
                db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=perms,
                req=req,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    # ------------------------------------------------------------------ Chart Templates

    def list_templates(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        category: str | None = None,
        q: str | None = None,
        object_key: str | None = None,
    ) -> ChartTemplateListResponse:
        perms = self._permission_codes(db, user_id, team_id)
        can_manage_team = self.can_manage_team_dashboards(db, user_id, team_id)
        _, _, members = self._team_context(db, team_id)

        meta_objects = dashboard_query_engine.build_object_metadata(db, team_id, user_id, perms)
        viewable_objects = {obj.key for obj in meta_objects if obj.can_view}

        all_items: list[tuple[ChartTemplateItemResponse, bool]] = []
        for spec in SYSTEM_CHART_TEMPLATES:
            if spec.config.object_key not in viewable_objects:
                continue
            item = ChartTemplateItemResponse(
                public_id=spec.key,
                key=spec.key,
                name=spec.name,
                description=spec.description,
                category=spec.category,
                scope="system",
                chart_type=spec.chart_type,
                widget_kind=spec.widget_kind,
                config=spec.config,
                owner_name="系统模板",
                can_delete=False,
            )
            all_items.append((item, spec.recommended))

        custom_rows = dashboard_crud.list_templates_for_user(db, team_id, user_id)
        for row in custom_rows:
            cfg = self._parse_widget_config(row.config_json)
            if cfg.object_key not in viewable_objects:
                continue
            scope_lit: Literal["team", "personal"] = "team" if row.scope == ChartTemplateScope.TEAM else "personal"
            owner_info = members.get(row.owner_id)
            can_del = row.owner_id == user_id or (scope_lit == "team" and can_manage_team)
            kind: DashboardWidgetKindLiteral = "kpi" if cfg.chart_type == "kpi" else "chart"
            item = ChartTemplateItemResponse(
                public_id=row.public_id,
                key=row.public_id,
                name=row.name,
                description=row.description or "",
                category="team" if scope_lit == "team" else "personal",
                scope=scope_lit,
                chart_type=cfg.chart_type,
                widget_kind=kind,
                config=cfg,
                owner_name=owner_info["name"] if owner_info else None,
                can_delete=can_del,
            )
            all_items.append((item, False))

        # Apply search & object filter before computing category counts?
        # Keep category counts across all viewable templates so sidebar badges stay stable.
        counts: dict[str, int] = {k: 0 for k, _ in TEMPLATE_CATEGORIES}
        for item, is_rec in all_items:
            if item.scope == "system":
                if is_rec:
                    counts["recommended"] += 1
                if item.category in counts:
                    counts[item.category] += 1
            elif item.scope == "team":
                counts["team"] += 1
            else:
                counts["personal"] += 1

        keyword = (q or "").strip().lower()
        filtered: list[ChartTemplateItemResponse] = []
        for item, is_rec in all_items:
            if object_key and item.config.object_key != object_key:
                continue
            if category and category != "all":
                if category == "recommended":
                    if not (item.scope == "system" and is_rec):
                        continue
                elif category == "team":
                    if item.scope != "team":
                        continue
                elif category == "personal":
                    if item.scope != "personal":
                        continue
                elif item.category != category:
                    continue
            if keyword:
                haystack = f"{item.name} {item.description} {item.config.object_key}".lower()
                if keyword not in haystack:
                    continue
            filtered.append(item)

        categories = [
            ChartTemplateCategoryCount(key=k, label=lbl, count=counts.get(k, 0))
            for k, lbl in TEMPLATE_CATEGORIES
        ]
        return ChartTemplateListResponse(
            categories=categories,
            items=filtered,
            can_share_team_template=can_manage_team,
        )

    def create_template(
        self, db: Session, *, team_id: int, user_id: int, req: ChartTemplateCreateRequest
    ) -> ChartTemplateItemResponse:
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="模板名称不能为空")
        if req.share_to_team and not self.can_manage_team_dashboards(db, user_id, team_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅团队负责人或销售总监可将模板共享为团队模板",
            )
        scope = ChartTemplateScope.TEAM if req.share_to_team else ChartTemplateScope.PERSONAL
        row = ChartTemplate(
            team_id=team_id,
            name=name,
            description=(req.description or "").strip() or None,
            category=req.category or "custom",
            scope=scope,
            chart_type=req.config.chart_type,
            config_json=req.config.model_dump(mode="json"),
            owner_id=user_id,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        _, _, members = self._team_context(db, team_id)
        owner_info = members.get(user_id)
        kind: DashboardWidgetKindLiteral = "kpi" if req.config.chart_type == "kpi" else "chart"
        return ChartTemplateItemResponse(
            public_id=row.public_id,
            key=row.public_id,
            name=row.name,
            description=row.description or "",
            category="team" if scope == ChartTemplateScope.TEAM else "personal",
            scope="team" if scope == ChartTemplateScope.TEAM else "personal",
            chart_type=req.config.chart_type,
            widget_kind=kind,
            config=req.config,
            owner_name=owner_info["name"] if owner_info else None,
            can_delete=True,
        )

    def delete_template(self, db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
        row = dashboard_crud.get_template_by_public_id(db, team_id, public_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模板不存在")
        can_manage_team = self.can_manage_team_dashboards(db, user_id, team_id)
        if row.owner_id != user_id and not (row.scope == ChartTemplateScope.TEAM and can_manage_team):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权删除该图表模板")
        row.deleted_at = business_now()
        db.commit()


dashboard_service = DashboardService()
