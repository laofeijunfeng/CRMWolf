"""Unified Data Dashboards API routes (CRM-313).

All logged-in team members can access ``/v1/dashboards``; every widget strictly enforces
its own object/field RBAC via ``DashboardQueryEngine`` (Q1=A). Team-wide default sharing
and team templates require ``team_owner`` / ``sales_director`` role (enforced in service).
"""

from __future__ import annotations

import io
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session  # noqa: TC002

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.user import User  # noqa: TC001
from app.schemas.dashboard import (
    ChartTemplateCreateRequest,
    ChartTemplateItemResponse,
    ChartTemplateListResponse,
    DashboardAIGenerateRequest,
    DashboardAIGenerateResponse,
    DashboardCreateRequest,
    DashboardDetailResponse,
    DashboardDrilldownRequest,
    DashboardDrilldownResponse,
    DashboardLayoutUpdateRequest,
    DashboardListResponse,
    DashboardMetadataResponse,
    DashboardPinOrderRequest,
    DashboardQueryRequest,
    DashboardQueryResponse,
    DashboardRefreshCheckRequest,
    DashboardRefreshCheckResponse,
    DashboardSharesResponse,
    DashboardSharesUpdateRequest,
    DashboardUpdateRequest,
    DashboardWidgetCopyRequest,
    DashboardWidgetCreateRequest,
    DashboardWidgetResponse,
    DashboardWidgetUpdateRequest,
)
from app.services.dashboard.service import dashboard_service

router = APIRouter(prefix="/v1/dashboards", tags=["数据看板"])

_team_dep = Depends(get_current_user_team)
_user_dep = Depends(get_current_active_user)
_db_dep = Depends(get_db)

PublicIdPath = Annotated[str, Path(min_length=1, max_length=64)]
CategoryQuery = Annotated[str | None, Query(max_length=40)]
SearchQuery = Annotated[str | None, Query(max_length=100)]
ObjectQuery = Annotated[str | None, Query(max_length=40)]


# ------------------------------------------------------------------ Static routes BEFORE /{public_id}


@router.get("/metadata", response_model=DashboardMetadataResponse, summary="获取数据看板语义元数据")
def get_dashboard_metadata(
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardMetadataResponse:
    return dashboard_service.get_metadata(db, team_id=team_id, user_id=current_user.id)


@router.get("/templates", response_model=ChartTemplateListResponse, summary="获取图表模板库")
def list_chart_templates(
    category: CategoryQuery = None,
    q: SearchQuery = None,
    object_key: ObjectQuery = None,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> ChartTemplateListResponse:
    return dashboard_service.list_templates(
        db,
        team_id=team_id,
        user_id=current_user.id,
        category=category,
        q=q,
        object_key=object_key,
    )


@router.post(
    "/templates",
    response_model=ChartTemplateItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="保存图表为模板",
)
def create_chart_template(
    req: ChartTemplateCreateRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> ChartTemplateItemResponse:
    return dashboard_service.create_template(db, team_id=team_id, user_id=current_user.id, req=req)


@router.delete(
    "/templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="删除自定义图表模板",
)
def delete_chart_template(
    template_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> Response:
    dashboard_service.delete_template(db, team_id=team_id, user_id=current_user.id, public_id=template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/query", response_model=DashboardQueryResponse, summary="统一图表数据查询")
def query_dashboard_widget(
    req: DashboardQueryRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardQueryResponse:
    return dashboard_service.query_widget(db, team_id=team_id, user_id=current_user.id, req=req)



@router.post(
    "/ai-generate",
    response_model=DashboardAIGenerateResponse,
    summary="自然语言一句话生成标准图表配置与预览",
)
async def ai_generate_dashboard_chart(
    req: DashboardAIGenerateRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardAIGenerateResponse:
    return await dashboard_service.ai_generate_chart(
        db, team_id=team_id, user_id=current_user.id, req=req
    )

@router.post("/drilldown", response_model=DashboardDrilldownResponse, summary="点图下钻业务明细")
def drilldown_dashboard_widget(
    req: DashboardDrilldownRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardDrilldownResponse:
    return dashboard_service.drilldown(db, team_id=team_id, user_id=current_user.id, req=req)


@router.post("/drilldown/export", summary="导出下钻明细 CSV")
def export_dashboard_drilldown_csv(
    req: DashboardDrilldownRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> StreamingResponse:
    filename, content = dashboard_service.export_drilldown_csv(
        db, team_id=team_id, user_id=current_user.id, req=req
    )
    encoded = quote(filename)
    return StreamingResponse(
        io.BytesIO(content),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"drilldown.csv\"; filename*=UTF-8''{encoded}",
        },
    )


@router.put("/pins/order", summary="更新当前用户的置顶看板顺序")
def reorder_pinned_dashboards(
    req: DashboardPinOrderRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> dict[str, list[str]]:
    ordered = dashboard_service.reorder_pins(db, team_id=team_id, user_id=current_user.id, req=req)
    return {"dashboard_ids": ordered}


# ------------------------------------------------------------------ Board CRUD, Pins, Shares, Widgets


@router.get("", response_model=DashboardListResponse, summary="获取当前用户可见的数据看板列表")
def list_dashboards(
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardListResponse:
    return dashboard_service.list_dashboards(db, team_id=team_id, user_id=current_user.id)


@router.post(
    "",
    response_model=DashboardDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="新建或复制数据看板",
)
def create_dashboard(
    req: DashboardCreateRequest,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardDetailResponse:
    return dashboard_service.create_dashboard(db, team_id=team_id, user_id=current_user.id, req=req)


@router.get("/{public_id}", response_model=DashboardDetailResponse, summary="获取数据看板详情")
def get_dashboard(
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardDetailResponse:
    return dashboard_service.get_dashboard(db, team_id=team_id, user_id=current_user.id, public_id=public_id)


@router.patch("/{public_id}", response_model=DashboardDetailResponse, summary="重命名或更新看板配置")
def update_dashboard(
    req: DashboardUpdateRequest,
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardDetailResponse:
    return dashboard_service.update_dashboard(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, req=req
    )


@router.delete(
    "/{public_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="删除数据看板",
)
def delete_dashboard(
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> Response:
    dashboard_service.delete_dashboard(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{public_id}/pin",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="置顶数据看板",
)
def pin_dashboard(
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> Response:
    dashboard_service.pin_dashboard(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{public_id}/pin",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="取消置顶数据看板",
)
def unpin_dashboard(
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> Response:
    dashboard_service.unpin_dashboard(db, team_id=team_id, user_id=current_user.id, public_id=public_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{public_id}/shares", response_model=DashboardSharesResponse, summary="获取看板共享权限")
def get_dashboard_shares(
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardSharesResponse:
    return dashboard_service.get_shares(db, team_id=team_id, user_id=current_user.id, public_id=public_id)


@router.put("/{public_id}/shares", response_model=DashboardSharesResponse, summary="更新看板共享权限")
def update_dashboard_shares(
    req: DashboardSharesUpdateRequest,
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardSharesResponse:
    return dashboard_service.update_shares(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, req=req
    )


@router.post(
    "/{public_id}/widgets",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="向看板添加图表卡片",
)
def create_dashboard_widget(
    req: DashboardWidgetCreateRequest,
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardWidgetResponse:
    return dashboard_service.create_widget(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, req=req
    )


@router.patch(
    "/{public_id}/widgets/{widget_id}",
    response_model=DashboardWidgetResponse,
    summary="更新图表卡片配置",
)
def update_dashboard_widget(
    req: DashboardWidgetUpdateRequest,
    public_id: PublicIdPath,
    widget_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardWidgetResponse:
    return dashboard_service.update_widget(
        db,
        team_id=team_id,
        user_id=current_user.id,
        public_id=public_id,
        widget_id=widget_id,
        req=req,
    )


@router.delete(
    "/{public_id}/widgets/{widget_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="删除图表卡片",
)
def delete_dashboard_widget(
    public_id: PublicIdPath,
    widget_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> Response:
    dashboard_service.delete_widget(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, widget_id=widget_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{public_id}/widgets/{widget_id}/copy",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="复制图表卡片到当前或其他看板",
)
def copy_dashboard_widget(
    req: DashboardWidgetCopyRequest,
    public_id: PublicIdPath,
    widget_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardWidgetResponse:
    return dashboard_service.copy_widget(
        db,
        team_id=team_id,
        user_id=current_user.id,
        public_id=public_id,
        widget_id=widget_id,
        req=req,
    )


@router.put(
    "/{public_id}/layout",
    response_model=DashboardDetailResponse,
    summary="保存看板栅格布局",
)
def update_dashboard_layout(
    req: DashboardLayoutUpdateRequest,
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardDetailResponse:
    return dashboard_service.update_layout(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, req=req
    )


@router.post(
    "/{public_id}/refresh-check",
    response_model=DashboardRefreshCheckResponse,
    summary="静默检查看板数据是否有更新",
)
def check_dashboard_refresh(
    req: DashboardRefreshCheckRequest,
    public_id: PublicIdPath,
    team_id: int = _team_dep,
    current_user: User = _user_dep,
    db: Session = _db_dep,
) -> DashboardRefreshCheckResponse:
    return dashboard_service.check_refresh(
        db, team_id=team_id, user_id=current_user.id, public_id=public_id, req=req
    )
