/* eslint-disable crmwolf/require-zod-schema */
import { z } from 'zod'
import request from '@/utils/request'
import {
  CampaignBatchAddResponseSchema,
  CampaignCandidateEntitiesResponseSchema,
  CampaignListCellPatchResponseSchema,
  CampaignListCollectionSchema,
  CampaignListCreateResponseSchema,
  CampaignListItemsResponseSchema,
  CampaignListSchema,
  CampaignTemplateSchema,
  EntityCampaignBacklinksResponseSchema,
  type CampaignBatchAddResponse,
  type CampaignCandidateEntitiesResponse,
  type CampaignColumnInput,
  type CampaignEntityType,
  type CampaignList,
  type CampaignListCellPatchResponse,
  type CampaignListCollection,
  type CampaignListCreateResponse,
  type CampaignListItemsResponse,
  type CampaignScope,
  type CampaignStatus,
  type CampaignTemplate,
  type EntityCampaignBacklinksResponse,
} from '@/schemas/campaignList'

export type {
  CampaignBatchAddResponse,
  CampaignCandidateEntitiesResponse,
  CampaignColumnInput,
  CampaignEntityType,
  CampaignList,
  CampaignListCellPatchResponse,
  CampaignListCollection,
  CampaignListCreateResponse,
  CampaignListItemsResponse,
  CampaignScope,
  CampaignStatus,
  CampaignTemplate,
  EntityCampaignBacklinksResponse,
}

export interface CampaignListCreatePayload {
  name: string
  description?: string | null
  entity_type: CampaignEntityType
  scope: CampaignScope
  template_key?: string | null
  columns?: CampaignColumnInput[] | null
  initial_entity_ids?: string[] | null
}

export interface CampaignListUpdatePayload {
  name?: string
  description?: string | null
  scope?: CampaignScope
  columns?: CampaignColumnInput[]
}

export interface CampaignListItemsQuery {
  page?: number
  page_size?: number
  search?: string | undefined
  column_filters?: Record<string, string> | undefined
  focus_entity_id?: string | null | undefined
  auto_locate_focus?: boolean | undefined
}

export interface CampaignListExportPayload {
  fields?: string[] | undefined
  search?: string | null | undefined
  column_filters?: Record<string, string> | null | undefined
}

export const campaignListApi = {
  async listTemplates(): Promise<CampaignTemplate[]> {
    const data = await request.get<unknown>('/v1/campaign-lists/templates')
    return z.array(CampaignTemplateSchema).parse(data)
  },

  async list(params?: {
    status?: CampaignStatus
    entity_type?: CampaignEntityType
  }): Promise<CampaignListCollection> {
    const data = await request.get<unknown>('/v1/campaign-lists', { params })
    return CampaignListCollectionSchema.parse(data)
  },

  async create(payload: CampaignListCreatePayload): Promise<CampaignListCreateResponse> {
    const data = await request.post<unknown>('/v1/campaign-lists', payload)
    return CampaignListCreateResponseSchema.parse(data)
  },

  async update(listId: string, payload: CampaignListUpdatePayload): Promise<CampaignList> {
    const data = await request.patch<unknown>(`/v1/campaign-lists/${encodeURIComponent(listId)}`, payload)
    return CampaignListSchema.parse(data)
  },

  async archive(listId: string): Promise<CampaignList> {
    const data = await request.post<unknown>(`/v1/campaign-lists/${encodeURIComponent(listId)}/archive`)
    return CampaignListSchema.parse(data)
  },

  async restore(listId: string): Promise<CampaignList> {
    const data = await request.post<unknown>(`/v1/campaign-lists/${encodeURIComponent(listId)}/restore`)
    return CampaignListSchema.parse(data)
  },

  async remove(listId: string): Promise<void> {
    await request.delete(`/v1/campaign-lists/${encodeURIComponent(listId)}`)
  },

  async listItems(listId: string, query?: CampaignListItemsQuery): Promise<CampaignListItemsResponse> {
    const params: Record<string, unknown> = {
      page: query?.page ?? 1,
      page_size: query?.page_size ?? 20,
    }
    if (query?.search !== undefined && query.search.trim() !== '') {
      params['search'] = query.search.trim()
    }
    if (query?.column_filters && Object.keys(query.column_filters).length > 0) {
      params['column_filters'] = JSON.stringify(query.column_filters)
    }
    if (query?.focus_entity_id !== undefined && query.focus_entity_id !== null && query.focus_entity_id !== '') {
      params['focus_entity_id'] = query.focus_entity_id
      params['auto_locate_focus'] = query.auto_locate_focus ?? true
    }
    const data = await request.get<unknown>(`/v1/campaign-lists/${encodeURIComponent(listId)}/items`, { params })
    return CampaignListItemsResponseSchema.parse(data)
  },

  async batchAddItems(listId: string, entityIds: string[]): Promise<CampaignBatchAddResponse> {
    const data = await request.post<unknown>(
      `/v1/campaign-lists/${encodeURIComponent(listId)}/items/batch`,
      { entity_ids: entityIds },
    )
    return CampaignBatchAddResponseSchema.parse(data)
  },

  async patchItemCell(
    listId: string,
    itemId: string,
    columnKey: string,
    value: string | null,
    filterContext?: {
      search?: string | null | undefined
      column_filters?: Record<string, string> | null | undefined
    },
  ): Promise<CampaignListCellPatchResponse> {
    const body: Record<string, unknown> = { column_key: columnKey, value }
    if (filterContext?.search !== undefined && filterContext.search !== null && filterContext.search.trim() !== '') {
      body['search'] = filterContext.search.trim()
    }
    if (filterContext?.column_filters && Object.keys(filterContext.column_filters).length > 0) {
      body['column_filters'] = filterContext.column_filters
    }
    const data = await request.patch<unknown>(
      `/v1/campaign-lists/${encodeURIComponent(listId)}/items/${encodeURIComponent(itemId)}/cells`,
      body,
    )
    return CampaignListCellPatchResponseSchema.parse(data)
  },

  async removeItem(listId: string, itemId: string): Promise<void> {
    await request.delete(
      `/v1/campaign-lists/${encodeURIComponent(listId)}/items/${encodeURIComponent(itemId)}`,
    )
  },

  async getEntityBacklinks(
    entityType: CampaignEntityType,
    entityId: string,
  ): Promise<EntityCampaignBacklinksResponse> {
    const data = await request.get<unknown>('/v1/campaign-lists/entity-backlinks', {
      params: { entity_type: entityType, entity_id: entityId },
    })
    return EntityCampaignBacklinksResponseSchema.parse(data)
  },

  async searchCandidateEntities(
    listId: string,
    params?: { search?: string | undefined; limit?: number | undefined },
  ): Promise<CampaignCandidateEntitiesResponse> {
    const queryParams: Record<string, unknown> = {}
    if (params?.search !== undefined && params.search.trim() !== '') {
      queryParams['search'] = params.search.trim()
    }
    if (params?.limit !== undefined) {
      queryParams['limit'] = params.limit
    }
    const data = await request.get<unknown>(
      `/v1/campaign-lists/${encodeURIComponent(listId)}/candidate-entities`,
      { params: queryParams },
    )
    return CampaignCandidateEntitiesResponseSchema.parse(data)
  },

  async exportItems(listId: string, payload: CampaignListExportPayload): Promise<Blob> {
    return request.post<Blob>(`/v1/campaign-lists/${encodeURIComponent(listId)}/export`, payload, {
      responseType: 'blob',
    })
  },
}
