# ruff: noqa: RUF001 -- Chinese OpenAPI summaries and parameter descriptions.
"""FastAPI router for CRM-329 unified AI customer long-term notes & version history."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session  # noqa: TC002 -- FastAPI resolves dependency types at runtime.

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.user import User  # noqa: TC001 -- FastAPI resolves dependency types at runtime.
from app.schemas.collaboration_note import (
    CollaborationNoteEntityType,
    CollaborationNoteRefineRequest,
    CollaborationNoteResponse,
    CollaborationNoteRestoreRequest,
    CollaborationNoteSaveRequest,
    CollaborationNoteVersionDetailResponse,
    CollaborationNoteVersionListResponse,
    CustomerCollaborationOverviewResponse,
)
from app.services.collaboration_note_service import collaboration_note_service

router = APIRouter(prefix="/v1/collaboration-notes", tags=["协作笔记"])


@router.get("", response_model=CollaborationNoteResponse, summary="获取全客户唯一「客户长期笔记」")
def get_collaboration_note(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[CollaborationNoteEntityType, Query(description="单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="单据标识")],
    include_recent_activities: Annotated[
        bool,
        Query(description="是否顺带返回左侧对照只读的最近正式客户跟进"),
    ] = False,
) -> CollaborationNoteResponse:
    return collaboration_note_service.get_note(
        db,
        team_id=team_id,
        current_user=current_user,
        entity_type=entity_type,
        entity_id=entity_id,
        include_recent_activities=include_recent_activities,
    )


@router.get(
    "/customer/{customer_public_id}/overview",
    response_model=CustomerCollaborationOverviewResponse,
    summary="获取客户长期笔记总览（单笔记收口兼容入口）",
)
def get_customer_collaboration_overview(
    customer_public_id: str,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CustomerCollaborationOverviewResponse:
    return collaboration_note_service.get_customer_overview(
        db,
        team_id=team_id,
        current_user=current_user,
        customer_public_id=customer_public_id,
    )


@router.put("", response_model=CollaborationNoteResponse, summary="手动微调并保存客户长期笔记（含乐观锁与快照）")
def save_collaboration_note(
    payload: CollaborationNoteSaveRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CollaborationNoteResponse:
    return collaboration_note_service.save_note(
        db,
        team_id=team_id,
        current_user=current_user,
        payload=payload,
    )


@router.post("/refine", response_model=CollaborationNoteResponse, summary="手动触发立即重新提炼或重试客户长期笔记")
def trigger_collaboration_note_refine(
    payload: CollaborationNoteRefineRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CollaborationNoteResponse:
    return collaboration_note_service.trigger_refine(
        db,
        team_id=team_id,
        current_user=current_user,
        payload=payload,
    )


@router.get(
    "/versions",
    response_model=CollaborationNoteVersionListResponse,
    summary="分页获取客户长期笔记历史版本快照列表",
)
def list_collaboration_note_versions(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[CollaborationNoteEntityType, Query(description="单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="单据标识")],
    limit: Annotated[int, Query(ge=1, le=50, description="分页条数")] = 20,
    offset: Annotated[int, Query(ge=0, description="分页偏移")] = 0,
) -> CollaborationNoteVersionListResponse:
    return collaboration_note_service.list_versions(
        db,
        team_id=team_id,
        current_user=current_user,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/versions/{version_public_id}",
    response_model=CollaborationNoteVersionDetailResponse,
    summary="查看指定历史版本快照全文（只读预览）",
)
def get_collaboration_note_version_detail(
    version_public_id: str,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[CollaborationNoteEntityType, Query(description="单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="单据标识")],
) -> CollaborationNoteVersionDetailResponse:
    return collaboration_note_service.get_version_detail(
        db,
        team_id=team_id,
        current_user=current_user,
        version_public_id=version_public_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )


@router.post(
    "/versions/{version_public_id}/restore",
    response_model=CollaborationNoteResponse,
    summary="一键恢复指定历史版本（生成递增新版本）",
)
def restore_collaboration_note_version(
    version_public_id: str,
    payload: CollaborationNoteRestoreRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CollaborationNoteResponse:
    return collaboration_note_service.restore_version(
        db,
        team_id=team_id,
        current_user=current_user,
        version_public_id=version_public_id,
        payload=payload,
    )
