/**
 * Zod Schema - Customer Types
 *
 * @description 客户类型 Schema，映射后端 schemas/customer.py
 */

import { z } from 'zod'
import {
  UserInfoSchema,
  CustomerStatusSchema,
  PaginatedResponseSchema,
  OptionalStringFromNullableSchema
} from './common'
import { AcquisitionSourceInfoSchema } from './acquisition-source'

// ===== 行业信息 Schema =====
export const CustomerIndustryInfoSchema = z.object({
  code: z.string(),
  name: z.string(),
  primary_code: z.string().nullable().optional(),
  primary_name: z.string().nullable().optional(),
  secondary_name: z.string().nullable().optional()
})

export type CustomerIndustryInfo = z.infer<typeof CustomerIndustryInfoSchema>

// ===== 采购方式信息 Schema =====
export const ProcurementMethodInfoSchema = z.object({
  id: z.number().int(),
  code: z.string(),
  name: z.string(),
  is_active: z.number()
})

export type ProcurementMethodInfo = z.infer<typeof ProcurementMethodInfoSchema>

export const CustomerAnalysisFieldsSchema = z.object({
  // 触达热度 (7)
  last_touchpoint_at: z.string().nullable().optional(),
  days_since_last_touchpoint: z.number().int().nullable().optional(),
  last_touchpoint_kind: z.string().nullable().optional(),
  touchpoint_count_30d: z.number().int().nullable().optional(),
  last_touchpoint_summary: z.string().nullable().optional(),
  avg_activity_score_30d: z.number().nullable().optional(),
  has_overdue_followup: z.string().nullable().optional(),
  // 授权与续费 (2)
  days_until_license_expiry: z.number().int().nullable().optional(),
  deployment_count: z.number().int().nullable().optional(),
  // 商机转化 (5)
  open_opportunity_count: z.number().int().nullable().optional(),
  open_opportunity_amount: z.number().nullable().optional(),
  highest_opportunity_stage: z.string().nullable().optional(),
  won_opportunity_count: z.number().int().nullable().optional(),
  lost_opportunity_count: z.number().int().nullable().optional(),
  // 合同与回款 (7)
  total_contract_amount: z.number().nullable().optional(),
  contract_count: z.number().int().nullable().optional(),
  last_contract_signed_date: z.string().nullable().optional(),
  total_paid_amount: z.number().nullable().optional(),
  pending_payment_amount: z.number().nullable().optional(),
  overdue_payment_amount: z.number().nullable().optional(),
  payment_health_status: z.string().nullable().optional(),
  // 关系覆盖 (2)
  contact_count: z.number().int().nullable().optional(),
  has_decision_maker: z.string().nullable().optional(),
})

// ===== 客户基础类型 =====
export const CustomerResponseSchema = z.object({
  id: z.string().min(1),
  public_id: z.string().min(1),
  account_name: z.string().min(1).max(255),
  industry: z.string().max(100).nullable(),
  city: z.string().min(1).max(100),
  address: z.string().max(500).nullable(),
  company_scale: z.string().max(50).nullable(),
  source: z.string().max(100).nullable(),
  source_info: AcquisitionSourceInfoSchema.nullable().optional(),
  product_public_id: z.string().nullable().optional(),
  product_name: z.string().nullable().optional(),
  products: z.array(z.object({ public_id: z.string(), name: z.string() })).optional().default([]),
  status: CustomerStatusSchema,
  owner_id: z.string().nullable(),
  source_lead_id: z.string().nullable(),
  default_procurement_method_id: z.number().int().nullable(),
  return_reason: z.string().nullable(),
  returned_time: z.string().nullable(), // 放宽日期格式验证
  creator_id: z.string(),
  created_time: z.string(), // 放宽日期格式验证
  last_modified_time: z.string(), // 放宽日期格式验证
  version: z.number().int().nonnegative(),
  license_expiry_date: z.string().nullable().optional(),
  license_is_permanent: z.boolean().default(false),
  license_authorized_users: z.number().int().nullable().optional(),
  license_type: z.string().nullable().optional(),
}).merge(CustomerAnalysisFieldsSchema)

export type CustomerResponse = z.infer<typeof CustomerResponseSchema>

// ===== 每个产品的当前授权（CRM-298，后端已按紧急度排好序）=====
export const CustomerRenewalOpportunitySchema = z.object({
  id: z.string(),
  name: z.string(),
  stage_name: z.string().nullable()
})

export const CustomerLicenseItemSchema = z.object({
  product_public_id: z.string().nullable().optional(),
  product_name: z.string().nullable().optional(),
  license_type: z.string().nullable().optional(),
  is_permanent: z.boolean().optional().default(false),
  expiry_date: z.string().nullable().optional(),
  authorized_users: z.number().int().nullable().optional(),
  issued_on: z.string().nullable().optional(),
  source: z.string().nullable().optional(),
  application_count: z.number().int().optional().default(0)
})

export const CustomerDetailLicenseItemSchema = CustomerLicenseItemSchema.extend({
  deployment_name: z.string().nullable().optional(),
  product_is_active: z.boolean().optional().default(true),
  renewal_opportunity: CustomerRenewalOpportunitySchema.nullable().optional()
})

export type CustomerLicenseItem = z.infer<typeof CustomerLicenseItemSchema>
export type CustomerDetailLicenseItem = z.infer<typeof CustomerDetailLicenseItemSchema>

const customerLicensesFields = {
  licenses: z.array(CustomerLicenseItemSchema).optional().default([]),
  product_names: z.array(z.string()).optional().default([])
}

// ===== 客户列表响应 =====
export const CustomerListResponseSchema = PaginatedResponseSchema(
  CustomerResponseSchema.extend({
    ...customerLicensesFields,
    industry_info: CustomerIndustryInfoSchema.nullable().optional(),
    owner_info: UserInfoSchema.nullable(),
    collaborator_infos: z.array(UserInfoSchema).default([]),
    creator_info: UserInfoSchema.nullable(),
    default_procurement_method_info: ProcurementMethodInfoSchema.nullable().optional(),
    primary_contact_name: z.string().nullable().optional(),
    primary_contact_mobile: z.string().nullable().optional(),
  })
)

export type CustomerListResponse = z.infer<typeof CustomerListResponseSchema>

// ===== 客户默认商机信息 =====
export const CustomerDefaultOpportunitySchema = z.object({
  total_amount: z.number().nullable(),
  user_count: z.number().int().nullable(),
  license_type: z.string().nullable(),
  subscription_years: z.number().int().nullable(),
  purchase_type: z.string().nullable(),
  expected_closing_date: z.string().nullable(),
  procurement_method_id: z.number().int().nullable()
})

export type CustomerDefaultOpportunity = z.infer<typeof CustomerDefaultOpportunitySchema>

// ===== 客户详情响应 =====
// 完整映射后端 CustomerDetailResponse (CRM-Server/app/schemas/customer.py:279-316)
export const CustomerDetailResponseSchema = CustomerResponseSchema.extend({
  licenses: z.array(CustomerDetailLicenseItemSchema).optional().default([]),
  product_names: z.array(z.string()).optional().default([]),
  // 关联信息
  industry_info: CustomerIndustryInfoSchema.nullable().optional(),
  owner_info: UserInfoSchema.nullable(),
  creator_info: UserInfoSchema.nullable(),
  default_procurement_method_info: ProcurementMethodInfoSchema.nullable().optional(),
  default_opportunity: CustomerDefaultOpportunitySchema.nullable().optional(),
  // 联系人列表（完整字段）
  contacts: z.array(z.object({
    id: z.number().int(),
    customer_id: z.string(),
    name: z.string(),
    gender: z.number().int().nullable().optional(),
    position: z.string().nullable(),
    is_decision_maker: z.boolean().optional(),
    mobile: z.string(),
    email: z.string().nullable(),
    wechat_id: z.string().nullable().optional(),
    remark: z.string().nullable().optional(),
    reports_to: z.number().int().nullable().optional(),
    is_primary: z.boolean(),
    created_time: z.string()
  })),
  customer_intelligence_has_inputs: z.boolean().optional(),
  // 输单原因
  loss_reason: z.string().nullable()
})

export type CustomerDetailResponse = z.infer<typeof CustomerDetailResponseSchema>

// ===== 客户创建/更新请求 =====
export const CustomerLicenseTypeSchema = z.enum(['TRIAL', 'OFFICIAL'])
export type CustomerLicenseType = z.infer<typeof CustomerLicenseTypeSchema>

export const CustomerLifecycleStatusSchema = z.union([z.literal(0), z.literal(1)])
export type CustomerLifecycleStatus = z.infer<typeof CustomerLifecycleStatusSchema>

export const CustomerCreateSchema = z.object({
  account_name: z.string().min(1).max(255),
  industry: z.string().max(100).optional(),
  city: z.string().min(1).max(100),
  address: z.string().max(500).optional(),
  company_scale: z.string().max(50).optional(),
  source: z.string().max(100).optional(),
  source_public_id: z.string().min(1).optional(),
  owner_id: z.string().optional(),
  default_procurement_method_id: z.number().int().optional(),
  status: CustomerLifecycleStatusSchema.optional(),
  license_type: CustomerLicenseTypeSchema.nullable().optional(),
  license_expiry_date: z.string().nullable().optional(),
  license_is_permanent: z.boolean().nullable().optional()
})

export type CustomerCreate = z.infer<typeof CustomerCreateSchema>

export const CustomerUpdateSchema = CustomerCreateSchema.partial().extend({
  industry: z.string().max(100).nullable().optional()
})

export type CustomerUpdate = z.infer<typeof CustomerUpdateSchema>

// ===== 线索转换响应 =====
const ConvertResultDataSchema = z.object({
  lead_id: z.string().min(1),
  converted_lead_id: z.string().min(1),
  customer_id: z.string().min(1),
  customer_public_id: z.string().min(1),
  contact_id: z.number().int().positive(),
  contact_public_id: z.string().nullable().optional(),
  message: z.string(),
  created_customer: z.boolean(),
  created_contact: z.boolean(),
  inherited_fields: z.array(z.string()).default([]),
  source_relation: z.record(z.unknown()).default({}),
  warnings: z.array(z.string()).default([])
})

export const ConvertResponseSchema = z.object({
  operation_id: z.string().min(1).optional(),
  status: z.enum(['PENDING', 'SUCCEEDED', 'FAILED', 'UNKNOWN', 'CONFLICT', 'PARTIAL']).optional(),
  // Legacy top-level fields remain available during the API migration.
  customer_id: z.string().min(1).optional(),
  contact_id: z.number().int().positive().optional(),
  message: z.string().optional(),
  data: ConvertResultDataSchema.nullable().optional(),
  resource: z.record(z.unknown()).nullable().optional(),
  effects: z.array(z.record(z.unknown())).default([]),
  next_actions: z.array(z.record(z.unknown())).default([]),
  retryable: z.boolean().default(false),
  queryable: z.boolean().default(true),
  error: z.record(z.unknown()).nullable().optional(),
  correlation_id: z.string().nullable().optional()
})

export type ConvertResponse = z.infer<typeof ConvertResponseSchema>

// ===== 客户移交结果 =====
export const CustomerAssignmentObjectSchema = z.object({
  public_id: z.string().min(1),
  object_type: z.enum(['opportunity', 'contract']),
  status: z.string(),
  detail: z.string().nullable().optional()
})

export const CustomerAssignmentResultSchema = z.object({
  customer: CustomerResponseSchema,
  previous_owner_id: z.string().nullable().optional(),
  new_owner_id: z.string().nullable().optional(),
  transfer_scope: z.enum(['customer_only', 'customer_and_opportunities', 'customer_opportunities_and_contracts']),
  transferred_opportunities: z.number().int().nonnegative(),
  transferred_contracts: z.number().int().nonnegative(),
  updated_objects: z.array(CustomerAssignmentObjectSchema).default([]),
  skipped_objects: z.array(CustomerAssignmentObjectSchema).default([]),
  message: z.string()
})

export const CustomerAssignmentPreviewResponseSchema = z.object({
  customer_id: z.string().min(1),
  customer_version: z.number().int().nonnegative(),
  transfer_scope: z.enum(['customer_only', 'customer_and_opportunities', 'customer_opportunities_and_contracts']),
  opportunity_count: z.number().int().nonnegative(),
  contract_count: z.number().int().nonnegative(),
  locked_contract_count: z.number().int().nonnegative(),
  locked_contracts: z.array(CustomerAssignmentObjectSchema).default([])
})

export type CustomerAssignmentResult = z.infer<typeof CustomerAssignmentResultSchema>
export type CustomerAssignmentPreviewResponse = z.infer<typeof CustomerAssignmentPreviewResponseSchema>

// ===== 客户退回响应 =====
export const CustomerReturnResponseSchema = z.object({
  customer_id: z.string().min(1),
  previous_owner: z.string(),
  returned_time: z.string(),
  return_reason: z.string(),
  message: z.string()
})

export type CustomerReturnResponse = z.infer<typeof CustomerReturnResponseSchema>

const NullableEmailSchema = z.preprocess(
  (value) => typeof value === 'string' && value.trim() === '' ? null : value,
  z.string().email().nullable()
)

// ===== 联系人响应 =====
export const ContactResponseSchema = z.object({
  id: z.number().int().positive(),
  customer_id: z.string().min(1),
  name: z.string().min(1),
  gender: z.number().int().nullable(),
  position: z.string().nullable(),
  is_decision_maker: z.boolean(),
  mobile: z.string().min(1),
  email: NullableEmailSchema,
  wechat_id: z.string().nullable(),
  remark: z.string().nullable(),
  reports_to: z.number().int().nullable(),
  is_primary: z.boolean(),
  created_time: z.string()
})

export type ContactResponse = z.infer<typeof ContactResponseSchema>

// ===== 客户统计 =====
export const CustomerStatisticsSchema = z.object({
  total_customers: z.number().int().nonnegative(),
  by_status: z.array(z.object({
    status: z.number().int(),
    count: z.number().int().nonnegative()
  })),
  by_industry: z.array(z.object({
    industry: z.string().nullable(),
    count: z.number().int().nonnegative()
  })),
  by_city: z.array(z.object({
    city: z.string(),
    count: z.number().int().nonnegative()
  }))
})

export type CustomerStatistics = z.infer<typeof CustomerStatisticsSchema>

// ===== 客户趋势 =====
export const CustomerTrendSchema = z.object({
  date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
  count: z.number().int().nonnegative()
})

export type CustomerTrend = z.infer<typeof CustomerTrendSchema>

export const CustomerChartPreviewSchema = z.object({
  id: z.string().min(1),
  name: z.string().min(1),
  owner_name: z.string().nullable()
})

export const CustomerChartKeySchema = z.enum([
  'status',
  'license',
  'scale',
  'industry',
  'city',
  'created_month',
  'untouched_days',
  'touchpoint_freq_30d',
  'followup_compliance',
  'opportunity_coverage',
  'open_opportunity_stage',
  'license_renewal_window',
  'ltv_tier',
  'payment_health',
])
export type CustomerChartKey = z.infer<typeof CustomerChartKeySchema>

export const CustomerChartBucketSchema = z.object({
  key: z.string().min(1),
  label: z.string().min(1),
  count: z.number().int().nonnegative(),
  ratio: z.number().int().min(0).max(100),
  preview: z.array(CustomerChartPreviewSchema),
  preview_total: z.number().int().nonnegative(),
  amount: z.number().nullable().optional(),
})

export const CustomerChartCardSchema = z.object({
  key: CustomerChartKeySchema,
  title: z.string().min(1),
  description: z.string().min(1),
  buckets: z.array(CustomerChartBucketSchema)
})

export const CustomerChartResponseSchema = z.object({
  population: z.number().int().nonnegative(),
  cards: z.array(CustomerChartCardSchema).length(14)
})

export const CustomerChartBucketCustomersSchema = z.object({
  chart: CustomerChartKeySchema,
  bucket: z.string().min(1),
  total: z.number().int().nonnegative(),
  customers: z.array(CustomerChartPreviewSchema)
})

export type CustomerChartPreview = z.infer<typeof CustomerChartPreviewSchema>
export type CustomerChartBucket = z.infer<typeof CustomerChartBucketSchema>
export type CustomerChartCard = z.infer<typeof CustomerChartCardSchema>
export type CustomerChartResponse = z.infer<typeof CustomerChartResponseSchema>
export type CustomerChartBucketCustomers = z.infer<typeof CustomerChartBucketCustomersSchema>

// ===== 所有者筛选选项 =====
export const OwnerFilterOptionSchema = z.object({
  owner_id: z.string().min(1),
  owner_name: z.string().min(1),
  is_me: z.boolean()
})

export type OwnerFilterOption = z.infer<typeof OwnerFilterOptionSchema>

// ===== 行业选项 =====
export const CustomerIndustryOptionSchema = z.object({
  value: z.string().min(1),
  label: z.string().min(1)
})

export type CustomerIndustryOption = z.infer<typeof CustomerIndustryOptionSchema>

export const CustomerIndustryHierarchyChildSchema = z.object({
  code: z.string().min(1),
  name: z.string().min(1)
})

export const CustomerIndustryHierarchyGroupSchema = z.object({
  name: z.string().min(1),
  children: z.array(CustomerIndustryHierarchyChildSchema)
})

export const CustomerIndustryHierarchySchema = z.record(CustomerIndustryHierarchyGroupSchema)

export type CustomerIndustryHierarchy = z.infer<typeof CustomerIndustryHierarchySchema>

// ===== 合同列表响应 =====
export const ContractListResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_number: z.string().min(1),
  contract_name: z.string().min(1),
  customer_id: z.string().min(1),
  opportunity_id: z.string().nullable(),
  signing_contact_id: z.number().int().nullable(),
  user_count: z.number().int().nonnegative(),
  total_amount: z.string(),
  license_type: z.string(),
  license_type_name: z.string().optional(),
  subscription_years: z.number().int().nullable(),
  standard_unit_price: z.string(),
  status: z.string(),
  status_info: z.object({
    name: z.string()
  }).optional(),
  signing_date: z.string().nullable(),
  effective_date: z.string().nullable(),
  expiry_date: z.string().nullable(),
  created_time: z.string(),
  last_modified_time: z.string(),
  customer_name: OptionalStringFromNullableSchema,
  opportunity_name: OptionalStringFromNullableSchema,
  owner_info: z.object({
    id: z.number().int(),
    name: z.string(),
    feishu_open_id: OptionalStringFromNullableSchema
  }).optional()
})

export type ContractListResponse = z.infer<typeof ContractListResponseSchema>

// ===== 付款计划响应 =====
export const PaymentPlanResponseSchema = z.object({
  id: z.number().int().positive(),
  stage_name: z.string().min(1),
  planned_amount: z.number().nonnegative(),
  due_date: z.string(),
  notes: z.string().nullable(),
  contract_id: z.number().int().positive(),
  status: z.string(),
  created_time: z.string(),
  last_modified_time: z.string(),
  paid_amount: z.number().nonnegative().nullable(),
  remaining_amount: z.number().nonnegative().nullable(),
  contract_name: OptionalStringFromNullableSchema,
  customer_name: OptionalStringFromNullableSchema,
  opportunity_name: OptionalStringFromNullableSchema
})

export type PaymentPlanResponse = z.infer<typeof PaymentPlanResponseSchema>

// ===== 发票申请响应 =====
export const InvoiceApplicationResponseSchema = z.object({
  id: z.number().int().positive(),
  application_number: z.string().min(1),
  customer_id: z.string().min(1),
  contract_id: z.number().int().positive(),
  opportunity_id: z.string().min(1),
  payment_plan_id: z.number().int().positive(),
  invoice_title_id: z.number().int().positive(),
  invoice_amount: z.string(),
  invoice_type: z.string(),
  payment_record_id: z.number().int().nullable(),
  status: z.string(),
  approval_status: z.string(),
  rejection_reason: z.string().nullable(),
  applicant_id: z.string(),
  created_time: z.string(),
  last_modified_time: z.string(),
  contract_name: OptionalStringFromNullableSchema,
  contract_number: OptionalStringFromNullableSchema,
  stage_name: OptionalStringFromNullableSchema,
  planned_amount: z.number().optional(),
  applicant_name: OptionalStringFromNullableSchema
})

export type InvoiceApplicationResponse = z.infer<typeof InvoiceApplicationResponseSchema>

// ===== 客户双向关联 =====
export const CustomerRelationTypeSchema = z.enum([
  'GROUP_SUBSIDIARY',
  'SIBLING',
  'REFERRAL',
  'ENTITY_CHANGE',
  'OTHER',
])

export type CustomerRelationType = z.infer<typeof CustomerRelationTypeSchema>

export const CustomerRelationDirectionSchema = z.enum([
  'PARENT_GROUP',
  'SUBSIDIARY',
  'SIBLING',
  'REFERRER',
  'REFERRED',
  'OLD_ENTITY',
  'NEW_ENTITY',
  'OTHER',
])

export type CustomerRelationDirection = z.infer<typeof CustomerRelationDirectionSchema>

export const RelatedCustomerSummarySchema = z.object({
  id: z.string().min(1),
  public_id: z.string().min(1),
  account_name: z.string().min(1),
  city: z.string().default(''),
  derived_status: z.string(),
  derived_status_label: z.string(),
  license_type: z.string().nullable().optional(),
  license_expiry_date: z.string().nullable().optional(),
  license_is_permanent: z.boolean().default(false),
  license_status: z.string(),
  /** 共几个产品（含还没有授权的产品） */
  license_product_count: z.number().int().optional().default(0)
})

export type RelatedCustomerSummary = z.infer<typeof RelatedCustomerSummarySchema>

export const CustomerRelationResponseSchema = z.object({
  id: z.number().int().positive(),
  relation_type: CustomerRelationTypeSchema,
  direction: CustomerRelationDirectionSchema,
  remark: z.string().nullable().optional(),
  created_time: z.string(),
  updated_time: z.string(),
  related_customer: RelatedCustomerSummarySchema,
})

export type CustomerRelationResponse = z.infer<typeof CustomerRelationResponseSchema>

export const CustomerRelationListSchema = z.array(CustomerRelationResponseSchema)
export const RelatedCustomerSummaryListSchema = z.array(RelatedCustomerSummarySchema)

// ===== 客户交易主体 =====
export const TradePartyResponseSchema = z.object({
  id: z.number().int().positive(),
  is_default: z.boolean(),
  invoice_title_count: z.number().int().nonnegative(),
  trade_party: RelatedCustomerSummarySchema,
  created_time: z.string(),
  updated_time: z.string()
})

export type TradePartyResponse = z.infer<typeof TradePartyResponseSchema>

export const TradePartyListSchema = z.array(TradePartyResponseSchema)

export const TradePartyCandidateSchema = z.object({
  customer: RelatedCustomerSummarySchema,
  invoice_title_count: z.number().int().nonnegative(),
  relation_direction: CustomerRelationDirectionSchema.nullable()
})

export type TradePartyCandidate = z.infer<typeof TradePartyCandidateSchema>

export const TradePartyCandidateListSchema = z.array(TradePartyCandidateSchema)
