import request from '@/utils/request'
import {
  ActivitySearchResponseSchema,
  QuickSearchResponseSchema,
  RecentViewsResponseSchema,
  RecordRecentViewResponseSchema,
  type ActivitySearchResponse,
  type QuickSearchResponse,
  type RecentEntityType,
  type RecentViewsResponse,
  type RecordRecentViewResponse,
  type SearchFilterType,
} from '@/schemas/globalSearch'

export type {
  ActivityMatchSource,
  ActivitySearchItem,
  ActivitySearchResponse,
  HighlightRange,
  OpenTargetType,
  QuickSearchCounts,
  QuickSearchGroup,
  QuickSearchItem,
  QuickSearchResponse,
  RecentEntityType,
  RecentOpenTargetType,
  RecentViewItem,
  RecentViewsResponse,
  SearchBadge,
  SearchBadgeTone,
  SearchEntityType,
  SearchFilterType,
  SubtitleSegment,
} from '@/schemas/globalSearch'

export interface QuickSearchParams {
  q: string
  type?: SearchFilterType
  limit?: number
  signal?: AbortSignal
}

export interface ActivitySearchParams {
  q: string
  limit?: number
  signal?: AbortSignal
}

export const globalSearchApi = {
  quickSearch: async (params: QuickSearchParams): Promise<QuickSearchResponse> => {
    return QuickSearchResponseSchema.parse(
      await request.get('/v1/search/quick', {
        params: {
          q: params.q,
          type: params.type ?? 'all',
          ...(params.limit !== undefined ? { limit: params.limit } : {}),
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  searchActivities: async (params: ActivitySearchParams): Promise<ActivitySearchResponse> => {
    return ActivitySearchResponseSchema.parse(
      await request.get('/v1/search/activities', {
        params: {
          q: params.q,
          ...(params.limit !== undefined ? { limit: params.limit } : {}),
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  listRecentViews: async (limit = 8, signal?: AbortSignal): Promise<RecentViewsResponse> => {
    return RecentViewsResponseSchema.parse(
      await request.get('/v1/search/recent', {
        params: { limit },
        ...(signal !== undefined ? { signal } : {}),
      }),
    )
  },

  recordRecentView: async (
    entityType: RecentEntityType,
    entityId: string,
  ): Promise<RecordRecentViewResponse> => {
    return RecordRecentViewResponseSchema.parse(
      await request.post('/v1/search/recent', {
        entity_type: entityType,
        entity_id: entityId,
      }),
    )
  },
}
