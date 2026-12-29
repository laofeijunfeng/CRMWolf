import type { AxiosError } from 'axios'
import request from '@/utils/request'
import {
  CollaborationNoteConflictDetailSchema,
  CollaborationNoteResponseSchema,
  CustomerCollaborationOverviewResponseSchema,
  type CollaborationNoteConflictDetail,
  type CollaborationNoteEntityType,
  type CollaborationNoteResponse,
  type CustomerCollaborationOverviewResponse,
} from '@/schemas/collaborationNote'

export type {
  CollaborationNoteConflictDetail,
  CollaborationNoteEntityType,
  CollaborationNoteResponse,
  CollaborationNoteScopeType,
  CollaborationNoteUserSummary,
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
}
