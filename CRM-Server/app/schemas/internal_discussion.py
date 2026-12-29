"""Pydantic schemas for CRM-324 internal discussions, mention candidates, inbox, and redacted threads."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves model annotations at runtime.
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DiscussionEntityType = Literal["CUSTOMER", "OPPORTUNITY", "DEAL_JOURNEY", "CONTRACT", "CUSTOMER_ACTIVITY"]
DiscussionScopeFilter = Literal["all", "journey", "opportunity", "contract"]
DiscussionNotificationTypeLiteral = Literal["MENTION", "REPLY"]
DiscussionAccessMode = Literal["full", "redacted"]
MentionAccessLevelTag = Literal["authorized", "team_wide", "unauthorized"]


class DiscussionUserSummary(BaseModel):
    id: int
    name: str
    avatar_url: str | None = None
    role_label: str = ""


class DiscussionMentionRef(BaseModel):
    user_id: int
    name: str


class DiscussionSourceBadge(BaseModel):
    entity_type: DiscussionEntityType
    entity_id: str
    label: str
    short_label: str


class DiscussionOpenTarget(BaseModel):
    entity_type: DiscussionEntityType
    customer_public_id: str | None = None
    opportunity_public_id: str | None = None
    journey_public_id: str | None = None
    contract_id: int | None = None
    activity_id: int | None = None


class DiscussionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_id: str
    parent_public_id: str | None = None
    entity_type: DiscussionEntityType
    entity_id: str
    customer_public_id: str
    deal_journey_public_id: str | None = None
    source_activity_id: int | None = None
    source_badge: DiscussionSourceBadge | None = None
    author: DiscussionUserSummary
    content: str
    mentions: list[DiscussionMentionRef] = Field(default_factory=list)
    is_deleted: bool = False
    is_edited: bool = False
    can_edit: bool = False
    can_delete: bool = False
    created_time: datetime
    edited_at: datetime | None = None
    replies: list[DiscussionItem] = Field(default_factory=list)


class AttachableTargetItem(BaseModel):
    entity_type: DiscussionEntityType
    entity_id: str
    label: str
    short_label: str


class DiscussionScopeCounts(BaseModel):
    all: int = 0
    journey: int = 0
    opportunity: int = 0
    contract: int = 0


class DiscussionListResponse(BaseModel):
    entity_type: DiscussionEntityType
    entity_id: str
    customer_public_id: str
    customer_name: str
    scope: DiscussionScopeFilter = "all"
    available_scopes: list[DiscussionScopeFilter] = Field(default_factory=list)
    counts: DiscussionScopeCounts = Field(default_factory=DiscussionScopeCounts)
    total_count: int = 0
    can_manage_customer_members: bool = False
    attachable_targets: list[AttachableTargetItem] = Field(default_factory=list)
    items: list[DiscussionItem] = Field(default_factory=list)


class MentionCandidateItem(BaseModel):
    user_id: int
    name: str
    avatar_url: str | None = None
    role_subtitle: str
    access_tag: MentionAccessLevelTag
    access_label: str
    has_entity_access: bool
    is_customer_owner: bool = False
    is_customer_member: bool = False
    can_be_granted_collaborator: bool = False


class MentionCandidatesResponse(BaseModel):
    entity_type: DiscussionEntityType
    entity_id: str
    customer_public_id: str
    customer_name: str
    can_grant_collaborator: bool
    customer_team: list[MentionCandidateItem] = Field(default_factory=list)
    authorized_team: list[MentionCandidateItem] = Field(default_factory=list)
    unauthorized_team: list[MentionCandidateItem] = Field(default_factory=list)


class DiscussionCreateRequest(BaseModel):
    entity_type: DiscussionEntityType
    entity_id: str = Field(..., min_length=1, max_length=64)
    content: str = Field(..., min_length=1, max_length=2000)
    parent_public_id: str | None = Field(default=None, max_length=64)
    mentioned_user_ids: list[int] = Field(default_factory=list)
    grant_collaborator_user_ids: list[int] = Field(default_factory=list)

    @field_validator("content")
    @classmethod
    def _strip_content(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("讨论内容不能为空")
        return trimmed


class DiscussionCreateResponse(BaseModel):
    item: DiscussionItem
    granted_collaborator_user_ids: list[int] = Field(default_factory=list)


class DiscussionUpdateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    mentioned_user_ids: list[int] | None = None

    @field_validator("content")
    @classmethod
    def _strip_content(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("讨论内容不能为空")
        return trimmed


class DiscussionDeleteResponse(BaseModel):
    public_id: str
    mode: Literal["removed", "placeholder"]


class DiscussionInboxItem(BaseModel):
    notification_public_id: str
    discussion_public_id: str
    root_discussion_public_id: str
    source_kind: Literal["DISCUSSION", "ACTIVITY_COMMENT", "ACTIVITY_MENTION"] = "DISCUSSION"
    source_activity_id: int | None = None
    notification_type: DiscussionNotificationTypeLiteral
    access_mode: DiscussionAccessMode
    actor: DiscussionUserSummary
    content_preview: str
    is_deleted: bool = False
    customer_name: str
    entity_type: DiscussionEntityType
    entity_type_label: str
    source_badge: str
    action_label: str
    is_read: bool
    created_time: datetime
    open_target: DiscussionOpenTarget | None = None


class DiscussionInboxListResponse(BaseModel):
    unread_count: int
    total_count: int
    items: list[DiscussionInboxItem] = Field(default_factory=list)


class DiscussionUnreadCountResponse(BaseModel):
    unread_count: int


class DiscussionMarkReadResponse(BaseModel):
    updated: bool
    unread_count: int


class DiscussionMarkAllReadResponse(BaseModel):
    updated_count: int
    unread_count: int


class RedactedDiscussionEntry(BaseModel):
    public_id: str
    parent_public_id: str | None = None
    author: DiscussionUserSummary
    content: str
    mentions: list[DiscussionMentionRef] = Field(default_factory=list)
    is_deleted: bool = False
    is_edited: bool = False
    can_edit: bool = False
    can_delete: bool = False
    created_time: datetime
    edited_at: datetime | None = None


class RedactedMentionCandidate(BaseModel):
    user_id: int
    name: str
    avatar_url: str | None = None
    role_subtitle: str


class RedactedDiscussionThreadResponse(BaseModel):
    root_discussion_public_id: str
    target_discussion_public_id: str
    customer_name: str
    entity_type: DiscussionEntityType
    entity_type_label: str
    scope_notice: str
    root: RedactedDiscussionEntry
    replies: list[RedactedDiscussionEntry] = Field(default_factory=list)
    mention_candidates: list[RedactedMentionCandidate] = Field(default_factory=list)


class DiscussionResolveResponse(BaseModel):
    access_mode: DiscussionAccessMode
    discussion_public_id: str
    root_discussion_public_id: str
    customer_name: str
    entity_type: DiscussionEntityType
    entity_type_label: str
    open_target: DiscussionOpenTarget | None = None
    redacted_thread: RedactedDiscussionThreadResponse | None = None


class RedactedReplyCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    mentioned_user_ids: list[int] = Field(default_factory=list)

    @field_validator("content")
    @classmethod
    def _strip_content(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("回复内容不能为空")
        return trimmed


class RedactedReplyCreateResponse(BaseModel):
    reply: RedactedDiscussionEntry
    thread: RedactedDiscussionThreadResponse


DiscussionItem.model_rebuild()
