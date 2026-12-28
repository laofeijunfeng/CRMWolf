import request from '@/utils/request'
import {
  CommandExecutionResponseSchema,
  createCommandRequestOptions,
  parseCommandExecutionResponse,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import { z } from 'zod'
import { postListExport, type ListExportPayload } from '@/api/listExport'
import type { PaginatedResponse } from '@/types/pagination'
import { logger } from '@/utils/logger'
import type { AcquisitionSourceInfo } from '@/schemas/acquisition-source'
import type { BatchItemRef } from '@/schemas/batchAction'
import type { CustomerDetailLicenseItem, CustomerLicenseItem } from '@/utils/licenseStatus'
import {
  ConvertResponseSchema,
  CustomerResponseSchema,
  CustomerDetailResponseSchema,
  ContactResponseSchema,
  CustomerStatisticsSchema,
  CustomerAssignmentPreviewResponseSchema,
  CustomerIndustryHierarchySchema,
  CustomerRelationResponseSchema,
  CustomerRelationListSchema,
  RelatedCustomerSummaryListSchema,
  TradePartyCandidateListSchema,
  TradePartyListSchema,
  TradePartyResponseSchema,
} from '@/schemas/customer'
import type {
  CustomerIndustryHierarchy,
  CustomerRelationDirection,
  CustomerRelationResponse,
  CustomerRelationType,
  RelatedCustomerSummary,
  TradePartyCandidate,
  TradePartyResponse,
} from '@/schemas/customer'

/**
 * 验证 API 响应数据
 *
 * @description 包装 request 方法并使用 Zod Schema 校验响应数据
 * 此辅助函数内部调用 request 方法，Zod 校验由调用方按需传入 schema 参数处理
 */
const api = {
  get: <T>(url: string, config?: Record<string, unknown>, schema?: z.ZodType): Promise<T> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response = request.get<T>(url, config)
    return schema
      ? response.then(data => {
          try {
            return schema.parse(data) as T
          } catch (error) {
            logger.error('[CustomerAPI]', 'Zod 验证失败', { url, error })
            throw error
          }
        })
      : response
  },
  post: <T>(url: string, data?: unknown, config?: Record<string, unknown>, schema?: z.ZodType): Promise<T> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response = request.post<T>(url, data, config)
    return schema
      ? response.then(d => {
          try {
            return schema.parse(d) as T
          } catch (error) {
            logger.error('[CustomerAPI]', 'Zod 验证失败', { url, error })
            throw error
          }
        })
      : response
  },
  put: <T>(url: string, data?: unknown, config?: Record<string, unknown>, schema?: z.ZodType): Promise<T> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response = request.put<T>(url, data, config)
    return schema
      ? response.then(d => {
          try {
            return schema.parse(d) as T
          } catch (error) {
            logger.error('[CustomerAPI]', 'Zod 验证失败', { url, error })
            throw error
          }
        })
      : response
  },
  delete: <T>(url: string, config?: Record<string, unknown>, schema?: z.ZodType): Promise<T> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response = request.delete<T>(url, config)
    return schema
      ? response.then(d => {
          try {
            return schema.parse(d) as T
          } catch (error) {
            logger.error('[CustomerAPI]', 'Zod 验证失败', { url, error })
            throw error
          }
        })
      : response
  },
  patch: <T>(url: string, data?: unknown, config?: Record<string, unknown>, schema?: z.ZodType): Promise<T> => {
    const response = request.patch<T>(url, data, config)
    return schema
      ? response.then(d => {
          try {
            return schema.parse(d) as T
          } catch (error) {
            logger.error('[CustomerAPI]', 'Zod 验证失败', { url, error })
            throw error
          }
        })
      : response
  }
}

export interface CustomerIndustryOption {
  value: string
  label: string
}

export interface ConvertLeadToCustomer {
  lead_id: string
  account_name?: string | null
  address?: string | null
  default_procurement_method_id?: number | null
  contact_name?: string | null
  contact_phone?: string | null
  industry?: string | null
  product_public_id?: string | null
}

export interface ConvertResponse {
  operation_id?: string
  status?: 'PENDING' | 'SUCCEEDED' | 'FAILED' | 'UNKNOWN' | 'CONFLICT' | 'PARTIAL'
  customer_id?: string
  contact_id?: number
  message?: string
  data?: Record<string, unknown> | null
  effects?: Record<string, unknown>[]
  next_actions?: Record<string, unknown>[]
  retryable?: boolean
  queryable?: boolean
  error?: Record<string, unknown> | null
  correlation_id?: string | null
}

export type { AcquisitionSourceInfo }

export type CustomerLifecycleStatus = 0 | 1
export type CustomerLicenseType = 'TRIAL' | 'OFFICIAL'
export interface CustomerCreate {
  account_name: string
  city: string
  address?: string | null
  industry?: string | null
  company_scale?: string | null
  source_public_id?: string | null
  product_public_id: string
  default_procurement_method_id?: number | null
  status?: CustomerLifecycleStatus
  license_type?: CustomerLicenseType | null
  license_expiry_date?: string | null
  license_is_permanent?: boolean | null
  license_authorized_users?: number | null
  /** 手填授权的产品 */
  license_product_public_id?: string | null
  primary_contact?: ContactCreate | null
}

export interface CustomerUpdate {
  expected_version?: number | null
  account_name?: string | null
  city?: string | null
  address?: string | null
  industry?: string | null
  company_scale?: string | null
  source_public_id?: string | null
  default_procurement_method_id?: number | null
  status?: CustomerLifecycleStatus
  license_type?: CustomerLicenseType | null
  license_expiry_date?: string | null
  license_is_permanent?: boolean | null
  license_authorized_users?: number | null
  /** 手填授权的产品；不传表示沿用当前手填授权的产品 */
  license_product_public_id?: string | null
  product_public_id?: string | null
}

export interface CustomerLifecycleStatusUpdate {
  status: 0 | 1
  expected_version: number
}

export interface CustomerLicenseSnapshotUpdate {
  expected_version: number
  license_type: 'TRIAL' | 'OFFICIAL' | null
  license_expiry_date: string | null
  license_is_permanent?: boolean | null
}

export type CustomerStatus = 0 | 1 | 2 | 3

export interface CustomerStatusUpdate {
  status: CustomerStatus
}

export interface UserBasicInfo {
  id: number
  name: string
  feishu_open_id: string
}

export interface ProcurementMethodInfo {
  id: number
  code: string
  name: string
  is_active: number
}

export interface CustomerIndustryInfo {
  code: string
  name: string  // 完整路径名称，如 "金融/证券"
  primary_code?: string | null  // 一级行业编码
  primary_name?: string | null  // 一级行业名称
  secondary_name?: string | null  // 二级行业名称（如果是二级行业）
}

export interface CustomerAnalysisFields {
  // 触达热度 (7)
  last_touchpoint_at?: string | null
  days_since_last_touchpoint?: number | null
  last_touchpoint_kind?: string | null
  touchpoint_count_30d?: number | null
  last_touchpoint_summary?: string | null
  avg_activity_score_30d?: number | null
  has_overdue_followup?: string | null
  // 授权与续费 (2)
  days_until_license_expiry?: number | null
  deployment_count?: number | null
  // 商机转化 (5)
  open_opportunity_count?: number | null
  open_opportunity_amount?: number | null
  highest_opportunity_stage?: string | null
  won_opportunity_count?: number | null
  lost_opportunity_count?: number | null
  // 合同与回款 (7)
  total_contract_amount?: number | null
  contract_count?: number | null
  last_contract_signed_date?: string | null
  total_paid_amount?: number | null
  pending_payment_amount?: number | null
  overdue_payment_amount?: number | null
  payment_health_status?: string | null
  // 关系覆盖 (2)
  contact_count?: number | null
  has_decision_maker?: string | null
}

export interface CustomerResponse extends CustomerAnalysisFields {
  id: string
  public_id: string
  account_name: string
  industry: string | null
  industry_info?: CustomerIndustryInfo | null
  city: string
  address: string | null
  company_scale: string | null
  source: string | null
  source_info?: AcquisitionSourceInfo | null
  status: CustomerStatus
  owner_id: string | null
  source_lead_id: string | null
  default_procurement_method_id: number | null
  default_procurement_method_info?: ProcurementMethodInfo | null
  loss_reason: string | null
  return_reason: string | null
  returned_time: string | null
  creator_id: string
  created_time: string
  last_modified_time: string
  version: number
  license_expiry_date: string | null
  license_is_permanent: boolean
  license_authorized_users: number | null
  license_type: string | null
  owner_info?: UserBasicInfo
  collaborator_infos?: UserBasicInfo[]
  creator_info?: UserBasicInfo
  product_public_id?: string | null
  product_name?: string | null
  primary_contact_name?: string | null
  primary_contact_mobile?: string | null
  products?: { public_id: string; name: string }[]
  /** 每个产品的当前授权，后端已按紧急度排好序 */
  licenses?: CustomerLicenseItem[] | CustomerDetailLicenseItem[]
  /** 全部产品名，按产品固定顺序 */
  product_names?: string[]
  derived_status?: string | null
  derived_status_label?: string | null
  derived_stage_hint?: string | null
  current_user_access_level?: string | null
}

export interface ContactResponse {
  id: number
  customer_id: string
  name: string
  gender: number | null
  position: string | null
  is_decision_maker: boolean
  mobile: string
  email: string | null
  wechat_id: string | null
  remark: string | null
  reports_to: number | null
  is_primary: boolean
  created_time: string
}

export interface CustomerDefaultOpportunity {
  total_amount: number | null
  user_count: number | null
  license_type: string | null
  subscription_years: number | null
  purchase_type: string | null
  expected_closing_date: string | null
  procurement_method_id: number | null
}

export interface CustomerDetailResponse extends CustomerAnalysisFields {
  id: string
  public_id: string
  account_name: string
  industry: string | null
  industry_info?: CustomerIndustryInfo | null
  city: string
  address: string | null
  company_scale: string | null
  source: string | null
  source_info?: AcquisitionSourceInfo | null
  status: CustomerStatus
  owner_id: string
  source_lead_id: string | null
  default_procurement_method_id: number | null
  default_procurement_method_info?: ProcurementMethodInfo | null
  loss_reason: string | null
  return_reason: string | null
  returned_time: string | null
  default_opportunity?: CustomerDefaultOpportunity | null
  creator_id: string
  created_time: string
  last_modified_time: string
  version: number
  license_expiry_date: string | null
  license_is_permanent: boolean
  license_authorized_users: number | null
  license_type: string | null
  contacts: ContactResponse[]
  owner_info?: UserBasicInfo
  creator_info?: UserBasicInfo
  customer_intelligence_has_inputs?: boolean
  product_public_id?: string | null
  product_name?: string | null
  products?: { public_id: string; name: string }[]
  /** 每个产品的当前授权，后端已按紧急度排好序 */
  licenses?: CustomerDetailLicenseItem[]
  /** 全部产品名，按产品固定顺序 */
  product_names?: string[]
}

export interface ContactCreate {
  name: string
  gender: string
  position: string
  is_decision_maker?: boolean
  mobile: string
  email?: string | null
  wechat_id?: string | null
  remark?: string | null
  reports_to?: number | null
}

export interface ContactUpdate {
  name?: string | null
  gender?: string | null
  position?: string | null
  is_decision_maker?: boolean | null
  mobile?: string | null
  email?: string | null
  wechat_id?: string | null
  remark?: string | null
  reports_to?: number | null
}

export interface CustomerStatistics {
  total_customers: number
  by_status: {
    status: number
    count: number
  }[]
  by_industry: {
    industry: string | null
    count: number
  }[]
  by_city: {
    city: string
    count: number
  }[]
}

export interface CustomerTrend {
  date: string
  count: number
}

export interface CustomerQueryParams {
  skip?: number
  limit?: number
  filters?: string
  sorts?: string
  status?: string
  status_exclude?: string
  industry?: string
  industry_exclude?: string
  city?: string
  source_public_id?: string
  source_public_id_exclude?: string
  company_scale?: string
  company_scale_exclude?: string
  owner_id?: string
  owner_id_exclude?: string
  keyword?: string
  search?: string
  created_time_start?: string
  created_time_end?: string
  order_by?: string
  scope?: 'collaborated' | 'accessible' | 'public' | 'owned_or_collaborated'

}

export type ReturnReasonEnum = '丢单' | '无意向' | '信息错误' | '长期未跟进' | '预算不足' | '其他'

export interface CustomerReturnRequest {
  return_reason: ReturnReasonEnum
  detailed_reason: string
  expected_version?: number
}

export interface CustomerReturnResponse {
  customer_id: string
  previous_owner: string
  returned_time: string
  return_reason: string
  message: string
}

export interface CustomerClaimRequest {
  owner_id: string
  expected_version?: number
}

export type CustomerOpportunityTransferScope = 'none' | 'following' | 'all'

export type CustomerTransferScope =
  | 'customer_only'
  | 'customer_and_opportunities'
  | 'customer_opportunities_and_contracts'

export interface CustomerAssignRequest {
  owner_id: string
  opportunity_transfer_scope?: CustomerOpportunityTransferScope
  transfer_scope?: CustomerTransferScope
  expected_version?: number
  reason?: string
  remark?: string
}

export interface CustomerAssignResponse {
  customer: CustomerResponse
  transferred_opportunities: number
  transferred_contracts: number
  message: string
}

export interface CustomerLoseRequest {
  loss_reason: string
}

export interface OwnerFilterOption {
  id: string
  name: string
  is_me: boolean
}

export interface OwnerFilterOptionsResponse {
  data: OwnerFilterOption[]
}

export type CustomerMemberRole = 'SALES' | 'PRESALES' | 'DELIVERY' | 'SUPPORT' | 'OTHER'
export type CustomerMemberAccessLevel = 'VIEW' | 'FOLLOW_UP' | 'EDIT'

export interface CustomerMemberUserInfo {
  id: string
  name: string
  avatar_url?: string | null
}

export interface CustomerMemberResponse {
  id: number
  customer_id: string
  user_id: string
  member_role: CustomerMemberRole
  access_level: CustomerMemberAccessLevel
  remark?: string | null
  created_by: string
  created_time: string
  updated_time: string
  user_info?: CustomerMemberUserInfo | null
  can_manage: boolean
}

export interface CustomerMemberCandidate {
  id: string
  name: string
  avatar_url?: string | null
  roles: string[]
  already_member: boolean
}

export interface CustomerMemberPayload {
  user_id?: string
  member_role: CustomerMemberRole
  access_level: CustomerMemberAccessLevel
  remark?: string | null
}

export type {
  CustomerRelationDirection,
  CustomerRelationResponse,
  CustomerRelationType,
  RelatedCustomerSummary,
  TradePartyCandidate,
  TradePartyResponse,
}

export interface CustomerRelationCreatePayload {
  related_customer_id: string
  direction: CustomerRelationDirection
  remark?: string | null
}

export interface CustomerRelationUpdatePayload {
  remark?: string | null
}

export interface TradePartyCreatePayload {
  trade_party_customer_id: string
  is_default?: boolean
}

export interface CustomerCreatePrefill {
  account_name?: string
  city?: string
  product_public_id?: string
  industry?: string
}

export type CustomerExportTab = 'all' | 'collaborated' | 'public'

export interface PublicCustomerQueryParams {
  skip?: number
  limit?: number
  filters?: string
  sorts?: string
  status?: CustomerStatus
  city?: string
  keyword?: string
  search?: string
  order_by?: string
  order_dir?: 'asc' | 'desc'
}

export interface ContractListResponse {
  id: number
  contract_number: string
  contract_name: string
  customer_id: string
  opportunity_id: string | null
  signing_contact_id: number | null
  user_count: number
  total_amount: string
  license_type: string
  license_type_name?: string
  subscription_years: number | null
  standard_unit_price: string
  status: string
  approval_phase?: string | null
  status_info?: {
    name: string
  }
  signing_date: string | null
  effective_date: string | null
  expiry_date: string | null
  created_time: string
  last_modified_time: string
  customer_name?: string
  opportunity_name?: string
  owner_info?: UserBasicInfo
}

export interface PaymentPlanResponse {
  id: number
  stage_name: string
  planned_amount: number
  due_date: string
  notes: string | null
  contract_id: number
  status: string
  created_time: string
  last_modified_time: string
  paid_amount: number | null
  remaining_amount: number | null
  contract_name?: string
  customer_name?: string
  opportunity_name?: string
}

export interface InvoiceApplicationResponse {
  id: number
  application_number: string
  customer_id: string
  contract_id: number
  opportunity_id: number
  payment_plan_id: number
  invoice_title_id: number
  invoice_amount: string
  invoice_type: string
  payment_record_id: number | null
  status: string
  approval_phase?: string | null
  approval_status: string
  rejection_reason: string | null
  applicant_id: string
  created_time: string
  last_modified_time: string
  contract_name?: string
  contract_number?: string
  stage_name?: string
  planned_amount?: number
  applicant_name?: string
}

const customerApi = {
  convertLeadToCustomer: (
    data: ConvertLeadToCustomer,
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<ConvertResponse> =>
    api.post('/v1/customers/convert-from-lead', data, commandOptions, ConvertResponseSchema),

  /** 新建客户走命令契约：带操作号，断网或超时后按操作号查结果，不重复建。 */
  createCustomer: (data: CustomerCreate, commandOptions: CommandRequestOptions): Promise<CommandExecutionResponse> =>
    api.post('/v1/customers/', data, commandOptions, CommandExecutionResponseSchema),

  getCustomers: (params?: CustomerQueryParams): Promise<CustomerResponse[] | PaginatedResponse<CustomerResponse>> =>
    api.get<CustomerResponse[] | PaginatedResponse<CustomerResponse>>('/v1/customers/', { params }),

  exportCustomers: (payload: ListExportPayload<CustomerExportTab>): Promise<Blob> =>
    postListExport('/v1/customers/export', payload),

  getCustomerDetail: (customerId: string): Promise<CustomerDetailResponse> =>
    api.get('/v1/customers/' + customerId, undefined, CustomerDetailResponseSchema),

  regenerateCustomerIntelligence: (customerId: string, scope: 'full' | 'partial' = 'full'): Promise<{ message: string }> =>
    api.post('/v1/customers/' + customerId + '/regenerate-intelligence', { scope }),

  updateCustomer: (customerId: string, data: CustomerUpdate): Promise<CustomerResponse> =>
    api.put('/v1/customers/' + customerId, data, undefined, CustomerResponseSchema),

  updateCustomerStatus: (customerId: string, data: CustomerStatusUpdate): Promise<CustomerResponse> =>
    api.patch('/v1/customers/' + customerId + '/status', data, undefined, CustomerResponseSchema),
  updateCustomerLifecycleStatus: (customerId: string, data: CustomerLifecycleStatusUpdate): Promise<CustomerResponse> =>
    api.patch('/v1/customers/' + customerId + '/lifecycle-status', data, undefined, CustomerResponseSchema),

  updateCustomerLicenseSnapshot: (customerId: string, data: CustomerLicenseSnapshotUpdate): Promise<CustomerResponse> =>
    api.patch('/v1/customers/' + customerId + '/license-snapshot', data, undefined, CustomerResponseSchema),

  markAsLost: (customerId: string, data: CustomerLoseRequest): Promise<CustomerResponse> =>
    api.patch('/v1/customers/' + customerId + '/lose', data, undefined, CustomerResponseSchema),

  deleteCustomer: (customerId: string): Promise<{ message: string }> =>
    api.delete('/v1/customers/' + customerId),

  returnToPool: (
    customerId: string,
    data: CustomerReturnRequest,
    commandOptions: CommandRequestOptions = data.expected_version === undefined
      ? createCommandRequestOptions()
      : createCommandRequestOptions({ expectedVersion: data.expected_version }),
  ): Promise<CommandExecutionResponse> =>
    api.post('/v1/customers/' + customerId + '/return-to-pool', data, commandOptions, CommandExecutionResponseSchema),

  claimCustomer: (
    customerId: string,
    data: CustomerClaimRequest,
    commandOptions: CommandRequestOptions = data.expected_version === undefined
      ? createCommandRequestOptions()
      : createCommandRequestOptions({ expectedVersion: data.expected_version }),
  ): Promise<CommandExecutionResponse> =>
    api.post('/v1/customers/' + customerId + '/claim', data, commandOptions, CommandExecutionResponseSchema),

  assignCustomer: (
    customerId: string,
    data: CustomerAssignRequest,
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> =>
    api.post('/v1/customers/' + customerId + '/assign', data, commandOptions, CommandExecutionResponseSchema),
  batchAssignCustomers: (
    data: {
      items: BatchItemRef[]
      owner_id: string
      transfer_scope?: CustomerTransferScope
      opportunity_transfer_scope?: 'none' | 'following' | 'all'
      reason?: string | null
      remark?: string | null
    },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/customers/batch/assign', data, commandOptions).then(parseCommandExecutionResponse)
  },

  batchReturnCustomersToPool: (
    data: {
      items: BatchItemRef[]
      return_reason: ReturnReasonEnum
      detailed_reason?: string | null
    },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/customers/batch/return-to-pool', data, commandOptions).then(parseCommandExecutionResponse)
  },

  batchClaimCustomers: (
    data: {
      items: BatchItemRef[]
    },
    commandOptions: CommandRequestOptions = createCommandRequestOptions(),
  ): Promise<CommandExecutionResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed via parseCommandExecutionResponse
    return request.post('/v1/customers/batch/claim', data, commandOptions).then(parseCommandExecutionResponse)
  },

  getAssignmentPreview: (
    customerId: string,
    transferScope: CustomerTransferScope,
  ): Promise<import('@/schemas/customer').CustomerAssignmentPreviewResponse> =>
    api.get(
      '/v1/customers/' + customerId + '/assignment-preview',
      { params: { transfer_scope: transferScope } },
      CustomerAssignmentPreviewResponseSchema,
    ),

  getPublicCustomers: (params?: PublicCustomerQueryParams): Promise<CustomerResponse[] | PaginatedResponse<CustomerResponse>> =>
    api.get<CustomerResponse[] | PaginatedResponse<CustomerResponse>>('/v1/customers/public/list', { params }),

  getOwnerFilterOptions: (): Promise<OwnerFilterOptionsResponse> =>
    api.get<OwnerFilterOptionsResponse>('/v1/filter-options/owners', { params: { resource: 'customer' } }),

  getCustomerMembers: (customerId: string): Promise<CustomerMemberResponse[]> =>
    api.get<CustomerMemberResponse[]>('/v1/customers/' + customerId + '/members'),

  getCustomerMemberCandidates: (customerId: string): Promise<CustomerMemberCandidate[]> =>
    api.get<CustomerMemberCandidate[]>('/v1/customers/' + customerId + '/member-candidates'),

  addCustomerMember: (customerId: string, data: CustomerMemberPayload): Promise<CustomerMemberResponse> =>
    api.post<CustomerMemberResponse>('/v1/customers/' + customerId + '/members', data),

  updateCustomerMember: (customerId: string, memberId: number, data: CustomerMemberPayload): Promise<CustomerMemberResponse> =>
    api.put<CustomerMemberResponse>('/v1/customers/' + customerId + '/members/' + memberId, data),

  removeCustomerMember: (customerId: string, memberId: number): Promise<{ message: string }> =>
    api.delete<{ message: string }>('/v1/customers/' + customerId + '/members/' + memberId),

  getCustomerRelations: (customerId: string): Promise<CustomerRelationResponse[]> =>
    api.get<CustomerRelationResponse[]>(
      '/v1/customers/' + customerId + '/relations',
      undefined,
      CustomerRelationListSchema,
    ),

  searchRelationCandidates: (
    customerId: string,
    params?: { q?: string; limit?: number },
  ): Promise<RelatedCustomerSummary[]> =>
    api.get<RelatedCustomerSummary[]>(
      '/v1/customers/' + customerId + '/relation-candidates',
      { params },
      RelatedCustomerSummaryListSchema,
    ),

  createCustomerRelation: (
    customerId: string,
    data: CustomerRelationCreatePayload,
  ): Promise<CustomerRelationResponse> =>
    api.post<CustomerRelationResponse>(
      '/v1/customers/' + customerId + '/relations',
      data,
      undefined,
      CustomerRelationResponseSchema,
    ),

  updateCustomerRelation: (
    customerId: string,
    relationId: number,
    data: CustomerRelationUpdatePayload,
  ): Promise<CustomerRelationResponse> =>
    api.put<CustomerRelationResponse>(
      '/v1/customers/' + customerId + '/relations/' + relationId,
      data,
      undefined,
      CustomerRelationResponseSchema,
    ),

  deleteCustomerRelation: (customerId: string, relationId: number): Promise<{ message: string }> =>
    api.delete<{ message: string }>('/v1/customers/' + customerId + '/relations/' + relationId),

  getCustomerTradeParties: (customerId: string): Promise<TradePartyResponse[]> =>
    api.get<TradePartyResponse[]>(
      '/v1/customers/' + customerId + '/trade-parties',
      undefined,
      TradePartyListSchema,
    ),

  searchTradePartyCandidates: (
    customerId: string,
    params?: { q?: string; limit?: number },
  ): Promise<TradePartyCandidate[]> =>
    api.get<TradePartyCandidate[]>(
      '/v1/customers/' + customerId + '/trade-party-candidates',
      { params },
      TradePartyCandidateListSchema,
    ),

  addCustomerTradeParty: (
    customerId: string,
    data: TradePartyCreatePayload,
  ): Promise<TradePartyResponse> =>
    api.post<TradePartyResponse>(
      '/v1/customers/' + customerId + '/trade-parties',
      data,
      undefined,
      TradePartyResponseSchema,
    ),

  setDefaultTradeParty: (customerId: string, tradePartyId: number): Promise<TradePartyResponse> =>
    api.patch<TradePartyResponse>(
      '/v1/customers/' + customerId + '/trade-parties/' + tradePartyId + '/set-default',
      undefined,
      undefined,
      TradePartyResponseSchema,
    ),

  removeCustomerTradeParty: (customerId: string, tradePartyId: number): Promise<{ message: string }> =>
    api.delete<{ message: string }>('/v1/customers/' + customerId + '/trade-parties/' + tradePartyId),

  getIndustryOptions: (): Promise<CustomerIndustryOption[]> =>
    api.get<CustomerIndustryOption[]>('/v1/customers/industries'),
  getIndustryHierarchy: (): Promise<CustomerIndustryHierarchy> =>
    api.get('/v1/industries/hierarchy', undefined, CustomerIndustryHierarchySchema),

  createContact: (customerId: string, data: ContactCreate): Promise<ContactResponse> =>
    api.post('/v1/customers/' + customerId + '/contacts', data, undefined, ContactResponseSchema),

  getContacts: (customerId: string): Promise<ContactResponse[]> =>
    api.get<ContactResponse[]>('/v1/customers/' + customerId + '/contacts'),

  updateContact: (contactId: number, data: ContactUpdate): Promise<ContactResponse> =>
    api.put('/v1/customers/contacts/' + contactId, data, undefined, ContactResponseSchema),

  setPrimaryContact: (contactId: number): Promise<ContactResponse> =>
    api.patch('/v1/customers/contacts/' + contactId + '/set-primary', undefined, undefined, ContactResponseSchema),

  deleteContact: (contactId: number): Promise<{ message: string }> =>
    api.delete('/v1/customers/contacts/' + contactId),

  getStatistics: (): Promise<CustomerStatistics> =>
    api.get('/v1/customers/statistics/summary', undefined, CustomerStatisticsSchema),

  getTrend: (days = 30): Promise<CustomerTrend[]> =>
    api.get<CustomerTrend[]>('/v1/customers/statistics/trend', { params: { days } }),

  getContracts: (customerId: string, params?: { status?: string | null; skip?: number; limit?: number }): Promise<ContractListResponse[]> =>
    api.get<ContractListResponse[]>('/v1/customers/' + customerId + '/contracts', { params }),

  getPaymentPlans: (customerId: string, params?: { status?: string | null; skip?: number; limit?: number }): Promise<PaymentPlanResponse[]> =>
    api.get<PaymentPlanResponse[]>('/v1/customers/' + customerId + '/payment-plans', { params }),

  getInvoices: (customerId: string, params?: { status?: string | null; skip?: number; limit?: number }): Promise<InvoiceApplicationResponse[]> =>
    api.get<InvoiceApplicationResponse[]>('/v1/customers/' + customerId + '/invoices', { params })
}

export default customerApi
