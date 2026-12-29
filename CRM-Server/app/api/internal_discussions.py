"""FastAPI router for CRM-324 internal discussions, mention candidates, inbox, and redacted replies."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session  # noqa: TC002 -- FastAPI resolves dependency types at runtime.

from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.user import User  # noqa: TC001 -- FastAPI resolves dependency types at runtime.
from app.schemas.internal_discussion import (
    DiscussionCreateRequest,
    DiscussionCreateResponse,
    DiscussionDeleteResponse,
    DiscussionEntityType,
    DiscussionInboxListResponse,
    DiscussionItem,
    DiscussionListResponse,
    DiscussionMarkAllReadResponse,
    DiscussionMarkReadResponse,
    DiscussionResolveResponse,
    DiscussionScopeFilter,
    DiscussionUnreadCountResponse,
    DiscussionUpdateRequest,
    MentionCandidatesResponse,
    RedactedReplyCreateRequest,
    RedactedReplyCreateResponse,
)
from app.services.internal_discussion_service import internal_discussion_service

router = APIRouter(prefix="/v1/discussions", tags=["内部讨论"])


@router.get("", response_model=DiscussionListResponse, summary="获取单据内部讨论列表")
def list_discussions(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[DiscussionEntityType, Query(description="单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="单据标识")],
    scope: Annotated[DiscussionScopeFilter, Query(description="业务旅程聚合筛选范围")] = "all",
) -> DiscussionListResponse:
    return internal_discussion_service.list_discussions(
        db,
        team_id=team_id,
        current_user=current_user,
        entity_type=entity_type,
        entity_id=entity_id,
        scope=scope,
    )


@router.get("/mention-candidates", response_model=MentionCandidatesResponse, summary="获取三级分组 @ 同事候选人")
def list_mention_candidates(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    entity_type: Annotated[DiscussionEntityType, Query(description="挂靠单据类型")],
    entity_id: Annotated[str, Query(min_length=1, max_length=64, description="挂靠单据标识")],
    q: Annotated[str, Query(max_length=80, description="按姓名或岗位过滤")] = "",
) -> MentionCandidatesResponse:
    return internal_discussion_service.list_mention_candidates(
        db,
        team_id=team_id,
        current_user=current_user,
        entity_type=entity_type,
        entity_id=entity_id,
        query=q,
    )


@router.post("", response_model=DiscussionCreateResponse, summary="发表单据内部讨论或单层回复")
def create_discussion(
    payload: DiscussionCreateRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionCreateResponse:
    return internal_discussion_service.create_discussion(
        db,
        team_id=team_id,
        current_user=current_user,
        payload=payload,
    )


@router.get("/inbox", response_model=DiscussionInboxListResponse, summary="获取 @我的讨论 收件箱列表")
def list_discussion_inbox(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    filter: Annotated[Literal["unread", "all"], Query(description="未读或全部")] = "unread",
    limit: Annotated[int, Query(ge=1, le=100, description="单页条数")] = 30,
    offset: Annotated[int, Query(ge=0, description="偏移量")] = 0,
) -> DiscussionInboxListResponse:
    return internal_discussion_service.list_inbox(
        db,
        team_id=team_id,
        current_user=current_user,
        filter_mode=filter,
        limit=limit,
        offset=offset,
    )


@router.get("/inbox/unread-count", response_model=DiscussionUnreadCountResponse, summary="获取 @我的讨论 未读数")
def get_discussion_unread_count(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionUnreadCountResponse:
    return internal_discussion_service.get_unread_count(
        db,
        team_id=team_id,
        current_user=current_user,
    )


@router.post("/inbox/read-all", response_model=DiscussionMarkAllReadResponse, summary="将 @我的讨论 全部标为已读")
def mark_all_discussion_inbox_read(
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionMarkAllReadResponse:
    return internal_discussion_service.mark_all_read(
        db,
        team_id=team_id,
        current_user=current_user,
    )


@router.post(
    "/inbox/{notification_public_id}/read",
    response_model=DiscussionMarkReadResponse,
    summary="将单条 @我的讨论 提醒标为已读",
)
def mark_discussion_inbox_item_read(
    notification_public_id: str,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionMarkReadResponse:
    return internal_discussion_service.mark_notification_read(
        db,
        team_id=team_id,
        current_user=current_user,
        notification_public_id=notification_public_id,
    )


@router.get(
    "/{public_id}/resolve",
    response_model=DiscussionResolveResponse,
    summary="实时鉴权解析讨论直达目标或脱敏上下文",
)
def resolve_discussion(
    public_id: str,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    mark_read: Annotated[
        bool,
        Query(description="解析时是否将提醒标为已处理(默认否, 仅回复或手动已处理扣减)"),
    ] = False,
) -> DiscussionResolveResponse:
    return internal_discussion_service.resolve_discussion(
        db,
        team_id=team_id,
        current_user=current_user,
        public_id=public_id,
        mark_read=mark_read,
    )


@router.post(
    "/{public_id}/redacted-reply",
    response_model=RedactedReplyCreateResponse,
    summary="在独立脱敏回复浮层直接回复并回写原单据讨论区",
)
def create_redacted_reply(
    public_id: str,
    payload: RedactedReplyCreateRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RedactedReplyCreateResponse:
    return internal_discussion_service.create_redacted_reply(
        db,
        team_id=team_id,
        current_user=current_user,
        public_id=public_id,
        payload=payload,
    )


@router.patch("/{public_id}", response_model=DiscussionItem, summary="编辑自己发布的内部讨论")
def update_discussion(
    public_id: str,
    payload: DiscussionUpdateRequest,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionItem:
    return internal_discussion_service.update_discussion(
        db,
        team_id=team_id,
        current_user=current_user,
        public_id=public_id,
        payload=payload,
    )


@router.delete("/{public_id}", response_model=DiscussionDeleteResponse, summary="删除自己发布的内部讨论")
def delete_discussion(
    public_id: str,
    team_id: Annotated[int, Depends(get_current_user_team)],
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DiscussionDeleteResponse:
    return internal_discussion_service.delete_discussion(
        db,
        team_id=team_id,
        current_user=current_user,
        public_id=public_id,
    )
