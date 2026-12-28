import request from '@/utils/request'
import {
  CommandExecutionResponseSchema,
  createCommandRequestOptions,
  parseCommandExecutionResponse,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import type { BatchItemRef } from '@/schemas/batchAction'
import { postListExport, type ListExportPayload } from '@/api/listExport'
import type { AcquisitionSourceInfo } from '@/schemas/acquisition-source'
import type { PaginatedResponse } from '@/types/pagination'
export type { AcquisitionSourceInfo }

export interface OwnerInfo {
  id: string
  name: string
  avatar_url: string
}

export interface Lead {
  id: string
  public_id: string
  lead_name: string
  source: string
  source_info?: AcquisitionSourceInfo | null
  city: string
  contact_name: string
  contact_phone: string
  company_scale?: string
  product_public_id?: string | null
  product_name?: string | null
  products?: { public_id: string; name: string }[]
  owner_id?: string
  owner_info?: OwnerInfo
  status: number
  pool_id?: number
  creator_id: string
  created_time: string
  last_modified_time: string
  version: number
}

export interface LeadDetail {
  id: string
  public_id: string
  lead_name: string
  source: string
  source_info?: AcquisitionSourceInfo | null
  city: string
  contact_name: string
  contact_phone: string
  company_scale?: string
  product_public_id?: string | null
  product_name?: string | null
  products?: { public_id: string; name: string }[]
  owner_id?: string
  owner_info?: OwnerInfo
  status: number
  pool_id?: number
  creator_id: string
  creator_info?: OwnerInfo
  created_time: string
  last_modified_time: string
  version: number
  follow_ups: LeadFollowUp[]
}

export interface LeadCreate {
  lead_name: string
  source_public_id: string
  city: string
  contact_name: string
  contact_phone: string
  company_scale?: string
  product_public_id: string
}

export interface LeadUpdate {
  lead_name?: string
  source_public_id?: string
  city?: string
  contact_name?: string
  contact_phone?: string
  company_scale?: string
  product_public_id?: string
  status?: number
  expected_version?: number | null
}

export interface LeadListParams {
  skip?: number
  limit?: number
  keyword?: string
  search?: string
  filters?: string | null
  sorts?: string
  status?: number
  source?: string
  city?: string
  owner_id?: string
  order_by?: string
  order_dir?: 'asc' | 'desc'
}

export interface LeadFollowUp {
  id: number
  lead_id: string
  content: string
  method: string
  next_follow_time?: string
  next_action?: string
  creator_id: string
  creator_info?: OwnerInfo
  created_time: string
}

export interface LeadFollowUpCreate {
  content: string
  method: string
  next_follow_time?: string | null
  next_action?: string | null
}

export interface LeadAssignRequest {
  owner_id: string
}

export interface LeadBatchImportRequest {
  leads: LeadCreate[]
}

export interface LeadBatchImportResponse {
  success_count: number
  failed_count: number
  errors?: string[]
}

export interface LeadConversionItem {
  source: string
  total: number
  converted: number
  conversion_rate: number
}

export interface LeadTrendItem {
  date: string
  count: number
}

export interface LeadMarkInvalidRequest {
  reason: string
}

export interface LeadOwnerFilterOption {
  id: string
  name: string
  is_me: boolean
}

export interface LeadOwnerFilterOptionsResponse {
  data: LeadOwnerFilterOption[]
}

export type LeadExportTab = 'all' | 'public'

export const leadApi = {
  exportLeads: (payload: ListExportPayload<LeadExportTab>): Promise<Blob> =>
    postListExport('/v1/leads/export', payload),
  /** 新建线索走命令契约：带操作号，断网或超时后按操作号查结果，不重复建。 */
  createLead: (data: LeadCreate, commandOptions: CommandRequestOptions): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    return request.post('/v1/leads/', data, commandOptions).then((value) => CommandExecutionResponseSchema.parse(value))
  },

  batchImport: (data: LeadBatchImportRequest): Promise<LeadBatchImportResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<LeadBatchImportResponse>('/v1/leads/batch-import', data)
  },

  getLeadList: (params: LeadListParams): Promise<Lead[] | PaginatedResponse<Lead>> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<Lead[] | PaginatedResponse<Lead>>('/v1/leads/', { params })
  },

  getLeadDetail: (id: string): Promise<LeadDetail> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<LeadDetail>(`/v1/leads/${id}`)
  },

  updateLead: (id: string, data: LeadUpdate): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.put<Lead>(`/v1/leads/${id}`, data)
  },

  deleteLead: (id: string): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.delete<Lead>(`/v1/leads/${id}`)
  },

  claimLead: (id: string): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<Lead>(`/v1/leads/${id}/claim`)
  },

  assignLead: (id: string, data: LeadAssignRequest): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<Lead>(`/v1/leads/${id}/assign`, data)
  },

  returnLead: (id: string): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<Lead>(`/v1/leads/${id}/return`)
  },
  batchAssignLeads: (
    data: { items: BatchItemRef[]; owner_id: string },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/leads/batch/assign', data, commandOptions).then(parseCommandExecutionResponse)
  },

  batchReturnLeads: (
    data: { items: BatchItemRef[] },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/leads/batch/return', data, commandOptions).then(parseCommandExecutionResponse)
  },

  batchClaimLeads: (
    data: { items: BatchItemRef[] },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/leads/batch/claim', data, commandOptions).then(parseCommandExecutionResponse)
  },


  getFollowUps: (id: string, params?: { skip?: number; limit?: number }): Promise<LeadFollowUp[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<LeadFollowUp[]>(`/v1/leads/${id}/follow-ups`, { params })
  },

  addFollowUp: (id: string, data: LeadFollowUpCreate): Promise<LeadFollowUp> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<LeadFollowUp>(`/v1/leads/${id}/follow-ups`, data)
  },

  deleteFollowUp: (leadId: string, followUpId: number): Promise<unknown> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.delete(`/v1/leads/${leadId}/follow-ups/${followUpId}`)
  },

  markInvalid: (id: string, data: LeadMarkInvalidRequest): Promise<Lead> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.post<Lead>(`/v1/leads/${id}/mark-invalid`, data)
  },

  getPublicLeads: (params?: Pick<LeadListParams, 'skip' | 'limit' | 'filters' | 'sorts'>): Promise<Lead[] | PaginatedResponse<Lead>> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<Lead[] | PaginatedResponse<Lead>>('/v1/leads/public/list', { params })
  },

  getOwnerFilterOptions: (): Promise<LeadOwnerFilterOptionsResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<LeadOwnerFilterOptionsResponse>('/v1/filter-options/owners', { params: { resource: 'lead' } })
  },

  getStatistics: (): Promise<unknown> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get('/v1/leads/statistics')
  },

  getTrend: (days?: number): Promise<LeadTrendItem[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<LeadTrendItem[]>('/v1/analytics/leads/trend', { params: { days } })
  },

  getConversion: (): Promise<LeadConversionItem[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    return request.get<LeadConversionItem[]>('/v1/analytics/leads/conversion')
  }
}
