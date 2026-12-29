import request from '@/utils/request'
import {
  DiscussionCreateResponseSchema,
  DiscussionDeleteResponseSchema,
  DiscussionInboxListResponseSchema,
  DiscussionItemSchema,
  DiscussionListResponseSchema,
  DiscussionMarkAllReadResponseSchema,
  DiscussionMarkReadResponseSchema,
  DiscussionResolveResponseSchema,
  DiscussionUnreadCountResponseSchema,
  MentionCandidatesResponseSchema,
  RedactedReplyCreateResponseSchema,
  type DiscussionCreateResponse,
  type DiscussionDeleteResponse,
  type DiscussionEntityType,
  type DiscussionInboxListResponse,
  type DiscussionItem,
  type DiscussionListResponse,
  type DiscussionMarkAllReadResponse,
  type DiscussionMarkReadResponse,
  type DiscussionResolveResponse,
  type DiscussionScopeFilter,
  type DiscussionUnreadCountResponse,
  type MentionCandidatesResponse,
  type RedactedReplyCreateResponse,
} from '@/schemas/internalDiscussion'

export type {
  AttachableTargetItem,
  DiscussionAccessMode,
  DiscussionCreateResponse,
  DiscussionDeleteResponse,
  DiscussionEntityType,
  DiscussionInboxItem,
  DiscussionInboxListResponse,
  DiscussionItem,
  DiscussionListResponse,
  DiscussionMarkAllReadResponse,
  DiscussionMarkReadResponse,
  DiscussionMentionRef,
  DiscussionNotificationType,
  DiscussionOpenTarget,
  DiscussionResolveResponse,
  DiscussionScopeCounts,
  DiscussionScopeFilter,
  DiscussionSourceBadge,
  DiscussionUnreadCountResponse,
  DiscussionUserSummary,
  MentionAccessTag,
  MentionCandidateItem,
  MentionCandidatesResponse,
  RedactedDiscussionEntry,
  RedactedDiscussionThreadResponse,
  RedactedMentionCandidate,
  RedactedReplyCreateResponse,
} from '@/schemas/internalDiscussion'

export interface ListDiscussionsParams {
  entityType: DiscussionEntityType
  entityId: string
  scope?: DiscussionScopeFilter
  signal?: AbortSignal
}

export interface ListMentionCandidatesParams {
  entityType: DiscussionEntityType
  entityId: string
  q?: string
  signal?: AbortSignal
}

export interface CreateDiscussionPayload {
  entity_type: DiscussionEntityType
  entity_id: string
  content: string
  parent_public_id?: string | null
  mentioned_user_ids?: number[]
  grant_collaborator_user_ids?: number[]
}

export interface UpdateDiscussionPayload {
  content: string
  mentioned_user_ids?: number[]
}

export interface CreateRedactedReplyPayload {
  content: string
  mentioned_user_ids?: number[]
}

export const internalDiscussionApi = {
  list: async (params: ListDiscussionsParams): Promise<DiscussionListResponse> => {
    return DiscussionListResponseSchema.parse(
      await request.get('/v1/discussions', {
        params: {
          entity_type: params.entityType,
          entity_id: params.entityId,
          scope: params.scope ?? 'all',
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  listMentionCandidates: async (
    params: ListMentionCandidatesParams,
  ): Promise<MentionCandidatesResponse> => {
    return MentionCandidatesResponseSchema.parse(
      await request.get('/v1/discussions/mention-candidates', {
        params: {
          entity_type: params.entityType,
          entity_id: params.entityId,
          ...(params.q !== undefined && params.q !== '' ? { q: params.q } : {}),
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  create: async (payload: CreateDiscussionPayload): Promise<DiscussionCreateResponse> => {
    return DiscussionCreateResponseSchema.parse(
      await request.post('/v1/discussions', {
        entity_type: payload.entity_type,
        entity_id: payload.entity_id,
        content: payload.content,
        parent_public_id: payload.parent_public_id ?? null,
        mentioned_user_ids: payload.mentioned_user_ids ?? [],
        grant_collaborator_user_ids: payload.grant_collaborator_user_ids ?? [],
      }),
    )
  },

  update: async (
    publicId: string,
    payload: UpdateDiscussionPayload,
  ): Promise<DiscussionItem> => {
    return DiscussionItemSchema.parse(
      await request.patch(`/v1/discussions/${encodeURIComponent(publicId)}`, payload),
    )
  },

  remove: async (publicId: string): Promise<DiscussionDeleteResponse> => {
    return DiscussionDeleteResponseSchema.parse(
      await request.delete(`/v1/discussions/${encodeURIComponent(publicId)}`),
    )
  },

  listInbox: async (
    filter: 'unread' | 'all' = 'unread',
    limit = 30,
    offset = 0,
  ): Promise<DiscussionInboxListResponse> => {
    return DiscussionInboxListResponseSchema.parse(
      await request.get('/v1/discussions/inbox', {
        params: { filter, limit, offset },
      }),
    )
  },

  getUnreadCount: async (): Promise<DiscussionUnreadCountResponse> => {
    return DiscussionUnreadCountResponseSchema.parse(
      await request.get('/v1/discussions/inbox/unread-count'),
    )
  },

  markRead: async (notificationPublicId: string): Promise<DiscussionMarkReadResponse> => {
    return DiscussionMarkReadResponseSchema.parse(
      await request.post(`/v1/discussions/inbox/${encodeURIComponent(notificationPublicId)}/read`),
    )
  },

  markAllRead: async (): Promise<DiscussionMarkAllReadResponse> => {
    return DiscussionMarkAllReadResponseSchema.parse(
      await request.post('/v1/discussions/inbox/read-all'),
    )
  },

  resolve: async (publicId: string, markRead = false): Promise<DiscussionResolveResponse> => {
    return DiscussionResolveResponseSchema.parse(
      await request.get(`/v1/discussions/${encodeURIComponent(publicId)}/resolve`, {
        params: { mark_read: markRead },
      }),
    )
  },

  createRedactedReply: async (
    publicId: string,
    payload: CreateRedactedReplyPayload,
  ): Promise<RedactedReplyCreateResponse> => {
    return RedactedReplyCreateResponseSchema.parse(
      await request.post(`/v1/discussions/${encodeURIComponent(publicId)}/redacted-reply`, {
        content: payload.content,
        mentioned_user_ids: payload.mentioned_user_ids ?? [],
      }),
    )
  },
}
