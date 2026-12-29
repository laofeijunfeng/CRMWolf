# ruff: noqa: RUF001 -- Chinese OpenAPI summaries and parameter descriptions.
"""FastAPI router for CRM-325 two-layer collaboration notes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session  # noqa: TC002 -- FastAPI resolves dependency types at runtime.

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.user import User  # noqa: TC001 -- FastAPI resolves dependency types at runtime.
from app.schemas.collaboration_note import (
    CollaborationNoteEntityType,
    CollaborationNoteResponse,
    CollaborationNoteSaveRequest,
    CustomerCollaborationOverviewResponse,
)
from app.services.collaboration_note_service import collaboration_note_service

router = APIRouter(prefix="/v1/collaboration-notes", tags=["协作笔记"])


@router.get("", response_model=CollaborationNoteResponse, summary="获取单据协作笔记（客户长期笔记 / 大单协作笔记）")
def get_collaboration_note(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[CollaborationNoteEntityType, Query(description="单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="单据标识")],
    include_recent_activities: Annotated[
        bool,
        Query(description="是否顺带返回左侧对照只读的最近正式客户跟进（仅旅程/商机生效）"),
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
    summary="获取客户「内部协作」页签笔记总览（客户长期笔记 + 名下大单协作笔记）",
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


@router.put("", response_model=CollaborationNoteResponse, summary="保存或修订协作笔记（带乐观锁防并发覆盖）")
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
