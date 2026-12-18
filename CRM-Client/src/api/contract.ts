import request from '@/utils/request'
import type { PaginatedResponse } from '@/types/pagination'
import { OptionalNullableStringSchema, OptionalStringFromNullableSchema } from '@/schemas/common'
import { z } from 'zod'
import { postListExport, type ListExportPayload } from '@/api/listExport'

export type ContractExportTab = 'all' | 'DRAFT' | 'PENDING_REVIEW' | 'SIGNED' | 'REVOKED'

export type LicenseType = 'SUBSCRIPTION' | 'PERPETUAL'
export type PurchaseType = 'NEW' | 'RENEWAL' | 'EXPANSION'

export type ContractStatus = 'DRAFT' | 'PENDING_REVIEW' | 'SIGNED' | 'EFFECTIVE' | 'EXPIRED' | 'TERMINATED' | 'REVOKED'
export type ApprovalPhase = 'draft' | 'pending_review' | 'approved' | 'rejected'

export interface ContractCreate {
  contract_name: string
  customer_id: string
  opportunity_id: string
  signing_contact_id: number
  user_count: number
  total_amount: number
  license_type: LicenseType
  subscription_years?: number | null
  signing_date?: string | null
  effective_date?: string | null
  owner_id?: string | null
}

export interface ContractCreateWithFile {
  data: ContractCreate
  file: File
}

export interface ContractUpdate {
  contract_name?: string | null
  signing_contact_id?: number | null
  user_count?: number | null
  total_amount?: number | null
  license_type?: LicenseType | null
  subscription_years?: number | null
  signing_date?: string | null
  effective_date?: string | null
}

export interface ContractListResponse {
  id: number
  contract_number: string
  contract_name: string
  customer_id: string
  /** 交易主体客户对外ID；未设置或无权查看时为 null */
  trade_party_customer_id?: string | null
  /** 已设置交易主体但当前用户无权查看该客户 */
  trade_party_hidden?: boolean
  /** 交易主体名称；未设置或无权查看时为 null */
  trade_party_name?: string | null
  customer_name?: string
  opportunity_id: string | null
  opportunity_name?: string
  purchase_type?: PurchaseType | null
  signing_contact_id: number
  user_count: number
  total_amount: string
  license_type: LicenseType
  subscription_years: number | null
  license_authorized_users?: number | null
  license_expiry_date?: string | null
  license_is_permanent?: boolean
  standard_unit_price: string
  status: ContractStatus
  approval_phase?: ApprovalPhase | null | undefined
  signing_date: string | null
  effective_date: string | null
  expiry_date: string | null
  revoked_at?: string | null
  owner_id: string
  creator_id: string
  created_time: string
  last_modified_time: string
  customer_info?: CustomerBasicInfo | null
  opportunity_info?: OpportunityBasicInfo | null
  signing_contact_info?: ContactBasicInfo
  owner_info?: CreatorBasicInfo | null
  creator_info?: CreatorBasicInfo | null
  contract_file_path?: string | null
  contract_file_name?: string | null
  contract_file_size?: number | null
  contract_file_mime_type?: string | null
}

export interface CreatorBasicInfo {
  id: string
  name: string
  avatar_url?: string
}

export interface OwnerFilterOption {
  id: string
  name: string
  is_me: boolean
}

export interface OwnerFilterOptionsResponse {
  data: OwnerFilterOption[]
}

export interface CustomerBasicInfo {
  id: string
  public_id?: string
  account_name: string
}

export interface OpportunityBasicInfo {
  id: string
  opportunity_name: string
}

export interface ContactBasicInfo {
  id: number
  name: string
  mobile?: string
  position?: string | null
}

export interface ContractTradePartyBilling {
  default_invoice_title: string | null
  taxpayer_id: string | null
  bank_name: string | null
  bank_account: string | null
  default_payer_name: string | null
}

export interface ContractChangeCreate {
  new_amount: string
  reason: string
}

export const ContractChangeResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_id: z.number().int().positive(),
  creator_id: z.string(),
  change_items: z.array(z.object({
    key: z.literal('contract_amount'),
    old_value: z.string(),
    new_value: z.string()
  })).min(1),
  reason: z.string(),
  approval_phase: z.enum(['draft', 'pending_review', 'approved', 'rejected']),
  attachment_name: z.string().nullable(),
  attachment_size: z.number().int().nonnegative().nullable(),
  attachment_mime_type: z.string().nullable(),
  created_time: z.string(),
  updated_time: z.string()
})

export const ContractFinancialSnapshotSchema = z.object({
  paid_amount: z.string(),
  invoiced_amount: z.string(),
  planned_amount: z.string(),
  floor_amount: z.string()
})

export type ContractChangeResponse = z.infer<typeof ContractChangeResponseSchema>
export type ContractFinancialSnapshot = z.infer<typeof ContractFinancialSnapshotSchema>

export interface ContractRevokeCreate {
  reason: string
}

export const ContractRevokeFulfillmentSnapshotSchema = z.object({
  payment_record_count: z.number().int().nonnegative().default(0),
  invoice_count: z.number().int().nonnegative().default(0),
  license_count: z.number().int().nonnegative().default(0),
  pending_change_count: z.number().int().nonnegative().default(0),
  pending_revoke_count: z.number().int().nonnegative().default(0),
  pending_payment_plan_count: z.number().int().nonnegative().default(0),
})

export const ContractRevokeResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_id: z.number().int().positive(),
  creator_id: z.string(),
  reason: z.string(),
  approval_phase: z.enum(['draft', 'pending_review', 'approved', 'rejected']),
  fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.optional(),
  attachment_name: z.string().nullable(),
  attachment_size: z.number().int().nonnegative().nullable(),
  attachment_mime_type: z.string().nullable(),
  applied_at: z.string().nullable().optional(),
  created_time: z.string(),
  updated_time: z.string(),
})

export type ContractRevokeFulfillmentSnapshot = z.infer<typeof ContractRevokeFulfillmentSnapshotSchema>
export type ContractRevokeResponse = z.infer<typeof ContractRevokeResponseSchema>

export interface ContractResponse {
  id: number
  contract_number: string
  contract_name: string
  customer_id: string
  /** 交易主体客户对外ID；未设置或无权查看时为 null */
  trade_party_customer_id?: string | null
  /** 已设置交易主体但当前用户无权查看该客户 */
  trade_party_hidden?: boolean
  /** 交易主体名称；未设置或无权查看时为 null */
  trade_party_name?: string | null
  trade_party_info?: CustomerBasicInfo | null
  trade_party_billing?: ContractTradePartyBilling | null
  opportunity_id: string | null
  /** 所属业务旅程（v2 抬头链接）；详情接口返回，未归属旅程或不可见时为空 */
  deal_journey_public_id?: string | null
  deal_journey_name?: string | null
  deal_journey_customer_public_id?: string | null
  deal_journey_customer_name?: string | null
  signing_contact_id: number
  user_count: number
  total_amount: string
  license_type: LicenseType
  subscription_years: number | null
  standard_unit_price: string
  status: ContractStatus
  approval_phase?: ApprovalPhase | null | undefined
  signing_date: string | null
  effective_date: string | null
  expiry_date: string | null
  revoked_at?: string | null
  owner_id: string
  creator_id: string
  created_time: string
  last_modified_time: string
  customer_info?: CustomerBasicInfo | null
  opportunity_info?: OpportunityBasicInfo | null
  contact_info?: ContactBasicInfo
  owner_info?: CreatorBasicInfo | null
  creator_info?: CreatorBasicInfo | null
  contract_file_path?: string | null
  contract_file_name?: string | null
  contract_file_size?: number | null
  contract_file_mime_type?: string | null
  contacts?: {
    id: number
    name: string
    mobile: string
  }[]
  can_request_change?: boolean
  change_disabled_reason?: string | null
  pending_change?: ContractChangeResponse | null
  change_history?: ContractChangeResponse[]
  financial_snapshot?: ContractFinancialSnapshot
  can_request_revoke?: boolean
  revoke_disabled_reason?: string | null
  pending_revoke?: ContractRevokeResponse | null
  revoke_history?: ContractRevokeResponse[]
  revoke_fulfillment_snapshot?: ContractRevokeFulfillmentSnapshot | null
}

export interface ContractQueryParams {
  filters?: string
  sorts?: string
  skip?: number
  limit?: number
  customer_id?: string | null
  status?: string | null
  status_exclude?: string | null
  license_type?: string | null
  license_type_exclude?: string | null
  purchase_type?: string | null
  purchase_type_exclude?: string | null
  subscription_years?: number | null
  subscription_years_exclude?: number | null
  license_authorized_users?: number | null
  license_authorized_users_exclude?: number | null
  standard_unit_price?: number | null
  standard_unit_price_exclude?: number | null
  contract_number?: string | null
  keyword?: string | null
  search?: string | null
  customer_keyword?: string | null
  opportunity_keyword?: string | null
  owner_id?: string | null  // 新增：负责人ID筛选（用于「我的合同」）
  owner_id_exclude?: string | null
  signing_date_start?: string
  signing_date_end?: string
  effective_date_start?: string
  effective_date_end?: string
  expiry_date_start?: string
  expiry_date_end?: string
  license_expiry_date_start?: string
  license_expiry_date_end?: string
  order_by?: string
  order_dir?: 'asc' | 'desc'
}

export interface ContractFromOpportunityParams {
  contract_name: string
  signing_contact_id: number
  file: File
}

const AmountStringSchema = z.union([z.string(), z.number()]).transform(String)

const CreatorBasicInfoSchema = z.object({
  id: z.string(),
  name: z.string(),
  avatar_url: OptionalNullableStringSchema
})

const CustomerBasicInfoSchema = z.object({
  id: z.string(),
  public_id: z.string().optional(),
  account_name: z.string()
})

const OpportunityBasicInfoSchema = z.object({
  id: z.string(),
  opportunity_name: z.string()
})

const ContactBasicInfoSchema = z.object({
  id: z.number(),
  name: z.string(),
  mobile: z.string().optional(),
  position: OptionalNullableStringSchema
})

const ContractStatusSchema = z.enum(['DRAFT', 'PENDING_REVIEW', 'SIGNED', 'EFFECTIVE', 'EXPIRED', 'TERMINATED', 'REVOKED'])

const ContractListItemSchema = z.object({
  id: z.number(),
  contract_number: z.string(),
  contract_name: z.string(),
  customer_id: z.string(),
  customer_name: OptionalStringFromNullableSchema,
  trade_party_customer_id: z.string().nullable().optional(),
  trade_party_hidden: z.boolean().optional(),
  trade_party_name: z.string().nullable().optional(),
  opportunity_id: z.string().nullable(),
  opportunity_name: OptionalStringFromNullableSchema,
  purchase_type: z.enum(['NEW', 'RENEWAL', 'EXPANSION']).nullable().optional(),
  signing_contact_id: z.number(),
  user_count: z.number(),
  total_amount: AmountStringSchema,
  license_type: z.enum(['SUBSCRIPTION', 'PERPETUAL']),
  subscription_years: z.number().nullable(),
  license_authorized_users: z.number().nullable().optional(),
  license_expiry_date: z.string().nullable().optional(),
  license_is_permanent: z.boolean().optional(),
  standard_unit_price: AmountStringSchema,
  status: ContractStatusSchema,
  approval_phase: z.enum(['draft', 'pending_review', 'approved', 'rejected']).nullable().optional(),
  signing_date: z.string().nullable(),
  effective_date: z.string().nullable(),
  expiry_date: z.string().nullable(),
  revoked_at: z.string().nullable().optional(),
  owner_id: z.string(),
  creator_id: z.string(),
  created_time: z.string(),
  last_modified_time: z.string(),
  customer_info: CustomerBasicInfoSchema.nullable().optional(),
  opportunity_info: OpportunityBasicInfoSchema.nullable().optional(),
  signing_contact_info: ContactBasicInfoSchema.optional(),
  owner_info: CreatorBasicInfoSchema.nullable().optional(),
  creator_info: CreatorBasicInfoSchema.nullable().optional(),
  contract_file_path: OptionalNullableStringSchema,
  contract_file_name: OptionalNullableStringSchema,
  contract_file_size: z.number().nullable().optional(),
  contract_file_mime_type: OptionalNullableStringSchema
})

const ContractResponseSchema = ContractListItemSchema.extend({
  can_request_change: z.boolean().optional(),
  change_disabled_reason: z.string().nullable().optional(),
  pending_change: ContractChangeResponseSchema.nullable().optional(),
  change_history: z.array(ContractChangeResponseSchema).optional(),
  financial_snapshot: ContractFinancialSnapshotSchema.optional(),
  can_request_revoke: z.boolean().optional(),
  revoke_disabled_reason: z.string().nullable().optional(),
  pending_revoke: ContractRevokeResponseSchema.nullable().optional(),
  revoke_history: z.array(ContractRevokeResponseSchema).optional(),
  revoke_fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.nullable().optional(),
  contact_info: ContactBasicInfoSchema.optional(),
  contacts: z.array(z.object({
    id: z.number(),
    name: z.string(),
    mobile: z.string()
  })).optional(),
  trade_party_info: CustomerBasicInfoSchema.nullable().optional(),
  trade_party_billing: z.object({
    default_invoice_title: z.string().nullable(),
    taxpayer_id: z.string().nullable(),
    bank_name: z.string().nullable(),
    bank_account: z.string().nullable(),
    default_payer_name: z.string().nullable()
  }).nullable().optional(),
  deal_journey_public_id: z.string().nullable().optional(),
  deal_journey_name: z.string().nullable().optional(),
  deal_journey_customer_public_id: z.string().nullable().optional(),
  deal_journey_customer_name: z.string().nullable().optional()
})

const ContractDetailResponseSchema = ContractResponseSchema.extend({
  can_request_change: z.boolean(),
  change_disabled_reason: z.string().nullable(),
  pending_change: ContractChangeResponseSchema.nullable(),
  change_history: z.array(ContractChangeResponseSchema),
  financial_snapshot: ContractFinancialSnapshotSchema,
  can_request_revoke: z.boolean().optional(),
  revoke_disabled_reason: z.string().nullable().optional(),
  pending_revoke: ContractRevokeResponseSchema.nullable().optional(),
  revoke_history: z.array(ContractRevokeResponseSchema).optional(),
  revoke_fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.nullable().optional(),
})

const PaginatedContractListResponseSchema = z.object({
  items: z.array(ContractListItemSchema),
  total: z.number(),
  page: z.number(),
  page_size: z.number(),
  total_pages: z.number()
})

const ContractListApiResponseSchema = z.union([
  z.array(ContractListItemSchema),
  PaginatedContractListResponseSchema
])

const ContractChartPreviewSchema = z.object({
  id: z.number(),
  name: z.string(),
  customer_name: z.string().nullable().optional(),
  owner_name: z.string().nullable().optional(),
  amount: z.number(),
  signing_date: z.string().nullable().optional(),
})

const ContractChartBucketSchema = z.object({
  key: z.string(),
  label: z.string(),
  count: z.number(),
  amount: z.number(),
  ratio: z.number(),
  amount_ratio: z.number(),
  preview: z.array(ContractChartPreviewSchema),
  preview_total: z.number(),
})

const ContractChartCardSchema = z.object({
  key: z.enum(['license_type', 'purchase_type', 'amount_band', 'signing_month']),
  title: z.string(),
  description: z.string(),
  buckets: z.array(ContractChartBucketSchema),
})

const ContractChartResponseSchema = z.object({
  population: z.number(),
  total_amount: z.number(),
  cards: z.array(ContractChartCardSchema),
})

const ContractChartBucketContractsSchema = z.object({
  chart: z.string(),
  bucket: z.string(),
  total: z.number(),
  contracts: z.array(ContractChartPreviewSchema),
})

export type ContractChartPreview = z.infer<typeof ContractChartPreviewSchema>
export type ContractChartBucket = z.infer<typeof ContractChartBucketSchema>
export type ContractChartCard = z.infer<typeof ContractChartCardSchema>
export type ContractChartResponse = z.infer<typeof ContractChartResponseSchema>
export type ContractChartBucketContracts = z.infer<typeof ContractChartBucketContractsSchema>
export type ContractChartParams = Omit<ContractQueryParams, 'skip' | 'limit'> & { chart?: string, bucket?: string, skip?: number, limit?: number }

const OwnerFilterOptionSchema = z.object({
  id: z.string(),
  name: z.string(),
  is_me: z.boolean()
})

const OwnerFilterOptionsResponseSchema = z.object({
  data: z.array(OwnerFilterOptionSchema)
})

export const contractApi = {
  exportContracts: (payload: ListExportPayload<ContractExportTab>): Promise<Blob> =>
    postListExport('/v1/contracts/export', payload),

  createContract: async (payload: ContractCreateWithFile): Promise<ContractResponse> => {
    const formData = new FormData()
    formData.append('contract_payload', JSON.stringify(payload.data))
    formData.append('file', payload.file)

    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.post('/v1/contracts/', formData)
    return ContractResponseSchema.parse(response) as ContractResponse
  },

  getContracts: async (params?: ContractQueryParams): Promise<ContractListResponse[] | PaginatedResponse<ContractListResponse>> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get('/v1/contracts/', { params })
    return ContractListApiResponseSchema.parse(response) as ContractListResponse[] | PaginatedResponse<ContractListResponse>
  },

  getContractChart: async (params: Omit<ContractQueryParams, 'skip' | 'limit'>): Promise<ContractChartResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get('/v1/contracts/chart', { params })
    return ContractChartResponseSchema.parse(response)
  },

  getContractChartBucket: async (params: ContractChartParams): Promise<ContractChartBucketContracts> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get('/v1/contracts/chart/contracts', { params })
    return ContractChartBucketContractsSchema.parse(response)
  },

  getContract: async (contractId: number): Promise<ContractResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/${contractId}`)
    return ContractDetailResponseSchema.parse(response) as ContractResponse
  },

  createContractChange: async (contractId: number, data: ContractChangeCreate, file?: File): Promise<ContractChangeResponse> => {
    const formData = new FormData()
    formData.append('change_payload', JSON.stringify(data))
    if (file !== undefined) formData.append('file', file)
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.post(`/v1/contracts/${contractId}/changes`, formData)
    return ContractChangeResponseSchema.parse(response)
  },

  getContractChanges: async (contractId: number): Promise<ContractChangeResponse[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/${contractId}/changes`)
    return z.array(ContractChangeResponseSchema).parse(response)
  },

  getPendingContractChange: async (contractId: number): Promise<ContractChangeResponse | null> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/${contractId}/changes/pending`)
    return ContractChangeResponseSchema.nullable().parse(response)
  },

  createContractRevoke: async (contractId: number, data: ContractRevokeCreate, file?: File): Promise<ContractRevokeResponse> => {
    const formData = new FormData()
    formData.append('revoke_payload', JSON.stringify(data))
    if (file !== undefined) formData.append('file', file)
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.post(`/v1/contracts/${contractId}/revokes`, formData)
    return ContractRevokeResponseSchema.parse(response)
  },

  getContractRevokes: async (contractId: number): Promise<ContractRevokeResponse[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/${contractId}/revokes`)
    return z.array(ContractRevokeResponseSchema).parse(response)
  },

  getPendingContractRevoke: async (contractId: number): Promise<ContractRevokeResponse | null> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/${contractId}/revokes/pending`)
    return ContractRevokeResponseSchema.nullable().parse(response)
  },

  updateContract: async (contractId: number, data: ContractUpdate): Promise<ContractResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.put(`/v1/contracts/${contractId}`, data)
    return ContractResponseSchema.parse(response) as ContractResponse
  },

  deleteContract: async (contractId: number): Promise<{ message: string }> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.delete(`/v1/contracts/${contractId}`)
    return z.object({ message: z.string() }).parse(response)
  },

  createContractFromOpportunity: async (opportunityId: string, params: ContractFromOpportunityParams): Promise<ContractResponse> => {
    const formData = new FormData()
    formData.append('contract_name', params.contract_name)
    formData.append('signing_contact_id', String(params.signing_contact_id))
    formData.append('file', params.file)

    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.post(`/v1/contracts/from-opportunity/${opportunityId}`, formData)
    return ContractResponseSchema.parse(response) as ContractResponse
  },

  getContractByOpportunity: async (opportunityId: string): Promise<ContractListResponse | null> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/contracts/opportunity/${opportunityId}`, {
      skipErrorNotification: true
    })
    return z.union([ContractListItemSchema, z.null()]).parse(response) as ContractListResponse | null
  },

  getCustomerContracts: async (customerId: string, params?: { skip?: number; limit?: number }): Promise<ContractListResponse[]> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get(`/v1/customers/${customerId}/contracts`, { params })
    return z.array(ContractListItemSchema).parse(response) as ContractListResponse[]
  },

  getOwnerFilterOptions: async (): Promise<OwnerFilterOptionsResponse> => {
    // eslint-disable-next-line crmwolf/require-zod-schema
    const response: unknown = await request.get('/v1/filter-options/owners', { params: { resource: 'contract' } })
    return OwnerFilterOptionsResponseSchema.parse(response) as OwnerFilterOptionsResponse
  }
}

export default contractApi
