import type { AxiosError } from 'axios'
import request from '@/utils/request'
import {
  CollaborationNoteConflictDetailSchema,
  CollaborationNoteResponseSchema,
  CollaborationNoteVersionDetailResponseSchema,
  CollaborationNoteVersionListResponseSchema,
  CustomerCollaborationOverviewResponseSchema,
  type CollaborationNoteConflictDetail,
  type CollaborationNoteEntityType,
  type CollaborationNoteResponse,
  type CollaborationNoteVersionDetailResponse,
  type CollaborationNoteVersionListResponse,
  type CustomerCollaborationOverviewResponse,
} from '@/schemas/collaborationNote'

export type {
  CollaborationNoteConflictDetail,
  CollaborationNoteContextSummary,
  CollaborationNoteEntityType,
  CollaborationNoteRefineStatus,
  CollaborationNoteResponse,
  CollaborationNoteScopeType,
  CollaborationNoteSourceType,
  CollaborationNoteUserSummary,
  CollaborationNoteVersionDetailResponse,
  CollaborationNoteVersionListResponse,
  CollaborationNoteVersionSummary,
  CustomerCollaborationOverviewResponse,
  CustomerDealNoteSummaryItem,
  RecentFormalActivityItem,
} from '@/schemas/collaborationNote'

export interface GetCollaborationNoteParams {
  entityType: CollaborationNoteEntityType
  entityId: string
  includeRecentActivities?: boolean
  signal?: AbortSignal
}

export interface SaveCollaborationNotePayload {
  entity_type: CollaborationNoteEntityType
  entity_id: string
  title: string
  content: string
  expected_version: number
}

export interface RefineCollaborationNotePayload {
  entity_type: CollaborationNoteEntityType
  entity_id: string
}

export interface ListCollaborationNoteVersionsParams {
  entityType: CollaborationNoteEntityType
  entityId: string
  limit?: number | undefined
  offset?: number | undefined
  signal?: AbortSignal | undefined
}

export interface GetCollaborationNoteVersionParams {
  versionPublicId: string
  entityType: CollaborationNoteEntityType
  entityId: string
  signal?: AbortSignal | undefined
}

export interface RestoreCollaborationNoteVersionPayload {
  versionPublicId: string
  entity_type: CollaborationNoteEntityType
  entity_id: string
  expected_version?: number | null | undefined
}

export function extractNoteConflictError(error: unknown): CollaborationNoteConflictDetail | null {
  if (typeof error !== 'object' || error === null) return null
  const axiosError = error as AxiosError<{ detail?: unknown }>
  if (axiosError.response?.status !== 409) return null
  const detail = axiosError.response.data?.detail
  const parsed = CollaborationNoteConflictDetailSchema.safeParse(detail)
  return parsed.success ? parsed.data : null
}

export const collaborationNoteApi = {
  get: async (params: GetCollaborationNoteParams): Promise<CollaborationNoteResponse> => {
    return CollaborationNoteResponseSchema.parse(
      await request.get('/v1/collaboration-notes', {
        params: {
          entity_type: params.entityType,
          entity_id: params.entityId,
          include_recent_activities: params.includeRecentActivities === true,
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  getCustomerOverview: async (
    customerPublicId: string,
    signal?: AbortSignal,
  ): Promise<CustomerCollaborationOverviewResponse> => {
    return CustomerCollaborationOverviewResponseSchema.parse(
      await request.get(
        `/v1/collaboration-notes/customer/${encodeURIComponent(customerPublicId)}/overview`,
        {
          ...(signal !== undefined ? { signal } : {}),
        },
      ),
    )
  },

  save: async (payload: SaveCollaborationNotePayload): Promise<CollaborationNoteResponse> => {
    return CollaborationNoteResponseSchema.parse(
      await request.put('/v1/collaboration-notes', payload),
    )
  },

  refine: async (payload: RefineCollaborationNotePayload): Promise<CollaborationNoteResponse> => {
    return CollaborationNoteResponseSchema.parse(
      await request.post('/v1/collaboration-notes/refine', payload),
    )
  },

  listVersions: async (
    params: ListCollaborationNoteVersionsParams,
  ): Promise<CollaborationNoteVersionListResponse> => {
    return CollaborationNoteVersionListResponseSchema.parse(
      await request.get('/v1/collaboration-notes/versions', {
        params: {
          entity_type: params.entityType,
          entity_id: params.entityId,
          limit: params.limit ?? 20,
          offset: params.offset ?? 0,
        },
        ...(params.signal !== undefined ? { signal: params.signal } : {}),
      }),
    )
  },

  getVersion: async (
    params: GetCollaborationNoteVersionParams,
  ): Promise<CollaborationNoteVersionDetailResponse> => {
    return CollaborationNoteVersionDetailResponseSchema.parse(
      await request.get(
        `/v1/collaboration-notes/versions/${encodeURIComponent(params.versionPublicId)}`,
        {
          params: {
            entity_type: params.entityType,
            entity_id: params.entityId,
          },
          ...(params.signal !== undefined ? { signal: params.signal } : {}),
        },
      ),
    )
  },

  restoreVersion: async (
    payload: RestoreCollaborationNoteVersionPayload,
  ): Promise<CollaborationNoteResponse> => {
    return CollaborationNoteResponseSchema.parse(
      await request.post(
        `/v1/collaboration-notes/versions/${encodeURIComponent(payload.versionPublicId)}/restore`,
        {
          entity_type: payload.entity_type,
          entity_id: payload.entity_id,
          ...(payload.expected_version !== undefined
            ? { expected_version: payload.expected_version }
            : {}),
        },
      ),
    )
  },
}
