# ruff: noqa: RUF001 -- Chinese OpenAPI descriptions and labels.
"""FastAPI router for global quick search, on-demand activity search, and recent views (CRM-316)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session  # noqa: TC002 -- FastAPI resolves dependency types at runtime.

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.user import User  # noqa: TC001 -- FastAPI resolves dependency types at runtime.
from app.schemas.global_search import (
    ActivitySearchResponse,
    QuickSearchResponse,
    RecentViewsResponse,
    RecordRecentViewRequest,
    RecordRecentViewResponse,
    SearchFilterType,
)
from app.services.global_search import global_search_service

router = APIRouter(prefix="/v1/search", tags=["全站搜索"])


@router.get("/quick", response_model=QuickSearchResponse, summary="全站快捷搜索（第一层实时检索）")
def quick_search(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str, Query(max_length=120, description="搜索关键词、手机号、单据编号或拼音/首字母")] = "",
    type: Annotated[SearchFilterType, Query(description="单据分类过滤")] = "all",
    limit: Annotated[
        int | None, Query(ge=1, le=50, description="每类返回上限（all 默认 5，单分类默认 20）")
    ] = None,
) -> QuickSearchResponse:
    return global_search_service.quick_search(
        db,
        team_id=team_id,
        current_user=current_user,
        query=q,
        entity_type=type,
        limit=limit,
    )


@router.get("/activities", response_model=ActivitySearchResponse, summary="跟进内容按需混合检索（第二层）")
def search_activities(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str, Query(min_length=1, max_length=200, description="自然语言或空格多词搜索")],
    limit: Annotated[int, Query(ge=1, le=50, description="返回条数上限")] = 20,
) -> ActivitySearchResponse:
    return global_search_service.search_activities(
        db,
        team_id=team_id,
        current_user=current_user,
        query=q,
        limit=limit,
    )


@router.get("/recent", response_model=RecentViewsResponse, summary="获取当前用户最近查看记录")
def list_recent_views(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=20, description="返回条数上限")] = 8,
) -> RecentViewsResponse:
    return global_search_service.list_recent_views(
        db,
        team_id=team_id,
        current_user=current_user,
        limit=limit,
    )


@router.post("/recent", response_model=RecordRecentViewResponse, summary="上报最近查看单据")
def record_recent_view(
    payload: RecordRecentViewRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RecordRecentViewResponse:
    recorded = global_search_service.record_recent_view(
        db,
        team_id=team_id,
        current_user=current_user,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
    )
    return RecordRecentViewResponse(recorded=recorded)
