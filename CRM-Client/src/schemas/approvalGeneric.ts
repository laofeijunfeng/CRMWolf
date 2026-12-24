import { AcquisitionSourceInfoSchema } from './acquisition-source'
import { CustomerIndustryInfoSchema } from './customer'
/**
 * Zod Schema - 通用审批（Generic Approval）类型
 *
 * @description 映射后端通用审批端点 `app/api/approvals.py` 的
 * `_serialize_generic_approval` 输出与 `app/schemas/approval_generic.py` 的
 * 请求/响应模型。覆盖 CONTRACT / CONTRACT_CHANGE / PAYMENT / INVOICE / INVOICE_REISSUE / LICENSE / OPPORTUNITY 业务单据。
 *
 * 字段命名沿后端 snake_case 约定（与既有 schemas/lead.ts、common.ts 一致）。
 * datetime 字段使用 `z.string().min(1)` 而非 `.datetime()`：后端 SQLAlchemy
 * `DateTime`（无 tzinfo）经 FastAPI 序列化为 `2026-07-01T10:00:00`（无 Z 后缀），
 * `z.string().datetime()` 强制要求 RFC 3339 时区段会拒绝真实响应。
 */

import { z } from 'zod'

// ===== 业务单据类型（A1 BusinessType） =====
export const EntityTypeSchema = z.enum(['CONTRACT', 'CONTRACT_CHANGE', 'CONTRACT_REVOKE', 'PAYMENT', 'INVOICE', 'INVOICE_REISSUE', 'LICENSE', 'OPPORTUNITY'])
export type EntityType = z.infer<typeof EntityTypeSchema>

export const ContractChangeItemSchema = z.object({
  key: z.literal('contract_amount'),
  old_value: z.string(),
  new_value: z.string()
})
export type ContractChangeItem = z.infer<typeof ContractChangeItemSchema>

export const ContractFinancialSnapshotSchema = z.object({
  paid_amount: z.string(),
  invoiced_amount: z.string(),
  planned_amount: z.string(),
  floor_amount: z.string()
})
export type ContractFinancialSnapshot = z.infer<typeof ContractFinancialSnapshotSchema>

export const ContractRevokeFulfillmentSnapshotSchema = z.object({
  payment_record_count: z.number().int().nonnegative().default(0),
  invoice_count: z.number().int().nonnegative().default(0),
  license_count: z.number().int().nonnegative().default(0),
  pending_change_count: z.number().int().nonnegative().default(0),
  pending_revoke_count: z.number().int().nonnegative().default(0),
  pending_payment_plan_count: z.number().int().nonnegative().default(0),
})
export type ContractRevokeFulfillmentSnapshot = z.infer<typeof ContractRevokeFulfillmentSnapshotSchema>

// ===== 审批动作枚举（ApprovalActionEnum） =====
export const ApprovalActionSchema = z.enum(['APPROVE', 'REJECT', 'ROLLBACK'])
export type ApprovalAction = z.infer<typeof ApprovalActionSchema>

// ===== 审批状态枚举（ApprovalStatusEnum） =====
export const ApprovalStatusEnum = z.enum(['PENDING', 'APPROVED', 'REJECTED', 'CANCELLED'])
export type ApprovalStatus = z.infer<typeof ApprovalStatusEnum>

export const LicenseApplicationStatusSchema = z.enum(['DRAFT', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'ISSUED'])
export type LicenseApplicationStatus = z.infer<typeof LicenseApplicationStatusSchema>

// ===== 审批人状态（UserStatus，可空） =====
export const ApproverStatusSchema = z.enum(['active', 'inactive', 'suspended'])
export type ApproverStatus = z.infer<typeof ApproverStatusSchema>

// ===== 关联客户/公司基础信息 =====
export const ApprovalCustomerInfoSchema = z.object({
  id: z.string().min(1),
  public_id: z.string().min(1).optional(),
  account_name: z.string().min(1),
  industry: z.string().nullable().optional(),
  industry_info: CustomerIndustryInfoSchema.nullable().optional(),
  city: z.string().nullable().optional(),
  company_scale: z.string().nullable().optional(),
  source: z.string().nullable().optional(),
  source_info: AcquisitionSourceInfoSchema.nullable().optional(),
  status: z.number().int().nullable().optional(),
  owner_id: z.string().nullable().optional()
})
export type ApprovalCustomerInfo = z.infer<typeof ApprovalCustomerInfoSchema>

// ===== 审批记录（timeline 节点） =====
export const ApprovalRecordSchema = z.object({
  id: z.number().int().positive(),
  approval_id: z.number().int().positive(),
  node_id: z.number().int().nullable(),
  node_name: z.string().nullable(),
  approver_id: z.string().nullable(),
  approver_name: z.string().nullable(),
  approver_status: ApproverStatusSchema.nullable(),
  approver_status_display: z.string().nullable(),
  action: z.enum(['SUBMIT', 'APPROVE', 'REJECT', 'ROLLBACK']).nullable(),
  comment: z.string().nullable(),
  created_time: z.string().min(1)
})

export type ApprovalRecord = z.infer<typeof ApprovalRecordSchema>

const ApprovalInvoiceBillingSnapshotSchema = z.object({
  invoice_type: z.string().nullable().optional(),
  invoice_title_type: z.string().nullable().optional(),
  invoice_title_text: z.string().nullable().optional(),
  invoice_taxpayer_id: z.string().nullable().optional(),
  invoice_address: z.string().nullable().optional(),
  invoice_phone: z.string().nullable().optional(),
  invoice_bank_name: z.string().nullable().optional(),
  invoice_bank_account: z.string().nullable().optional(),
  invoice_amount: z.union([z.number(), z.string()]).nullable().optional()
})

// ===== 审批详情响应 =====
export const ApprovalEntityDetailSchema = z.object({
  ...ApprovalInvoiceBillingSnapshotSchema.shape,
  original_invoice: ApprovalInvoiceBillingSnapshotSchema.nullable().optional(),
  remark: z.string().nullable().optional(),
  contract_id: z.number().int().nullable().optional(),
  contract_name: z.string().nullable().optional(),
  change_items: z.array(ContractChangeItemSchema).nullable().optional(),
  reason: z.string().nullable().optional(),
  attachment_name: z.string().nullable().optional(),
  attachment_size: z.number().int().nullable().optional(),
  attachment_mime_type: z.string().nullable().optional(),
  financial_snapshot: ContractFinancialSnapshotSchema.nullable().optional(),
  contract_number: z.string().nullable().optional(),
  contract_amount: z.union([z.number(), z.string()]).nullable().optional(),
  opportunity_name: z.string().nullable().optional(),
  fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.nullable().optional(),
}).catchall(z.unknown())
export type ApprovalEntityDetail = z.infer<typeof ApprovalEntityDetailSchema>

export const ApprovalDetailSchema = z.object({
  id: z.number().int().positive(),
  business_type: EntityTypeSchema,
  business_id: z.number().int().positive(),
  original_invoice_application_id: z.number().int().positive().nullable().optional(),
  contract_id: z.number().int().nullable(),
  flow_id: z.number().int(),
  flow_name: z.string().nullable(),
  current_node_id: z.number().int().nullable(),
  current_node_name: z.string().nullable(),
  status: ApprovalStatusEnum,
  submitter_id: z.string().min(1),
  submitter_name: z.string().nullable(),  // 允许 null（发票/回款申请人无姓名字段）
  created_time: z.string().min(1),
  updated_time: z.string().min(1),
  flow_is_active: z.boolean().nullable(),
  flow_disabled_warning: z.string().nullable(),
  application_number: z.string().min(1).optional(),
  entity_name: z.string().nullable().optional(),
  entity_amount: z.number().nullable().optional(),
  product_name: z.string().nullable().optional(),
  actual_payer_name: z.string().nullable().optional(),
  customer_info: ApprovalCustomerInfoSchema.nullable().optional(),
  records: z.array(ApprovalRecordSchema),
  // 合同附件字段（仅 CONTRACT 类型）
  contract_file_path: z.string().nullable().optional(),
  contract_file_name: z.string().nullable().optional(),
  contract_file_size: z.number().nullable().optional(),
  contract_file_mime_type: z.string().nullable().optional(),
  // 合同变更附件字段（仅 CONTRACT_CHANGE 类型）
  change_items: z.array(ContractChangeItemSchema).nullable().optional(),
  reason: z.string().nullable().optional(),
  fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.nullable().optional(),
  attachment_name: z.string().nullable().optional(),
  attachment_size: z.number().int().nullable().optional(),
  attachment_mime_type: z.string().nullable().optional(),
  // Task 6: 发票文件上传字段（仅 INVOICE 类型）
  invoice_file_path: z.string().nullable().optional(),
  invoice_number: z.string().nullable().optional(),
  issued_time: z.string().nullable().optional(),
  // License 发放状态字段（仅 LICENSE 类型）
  license_status: LicenseApplicationStatusSchema.nullable().optional(),
  entity_detail: ApprovalEntityDetailSchema.optional()
})

export type ApprovalDetail = z.infer<typeof ApprovalDetailSchema>

// ===== 通用提交响应（GenericApprovalSubmitResponse） =====
export const ApprovalSubmitResponseSchema = z.object({
  approval_id: z.number().int().nonnegative(),
  status: ApprovalStatusEnum
})

export type ApprovalSubmitResponse = z.infer<typeof ApprovalSubmitResponseSchema>

// ===== 撤回响应（MessageResponse） =====
export const MessageResponseSchema = z.object({
  message: z.string().min(1)
})

export type MessageResponse = z.infer<typeof MessageResponseSchema>

// ===== 批量审批失败条目（BulkApproveFailedItem） =====
export const BulkApproveFailedItemSchema = z.object({
  id: z.number().int(),
  reason: z.string().min(1)
})

export type BulkApproveFailedItem = z.infer<typeof BulkApproveFailedItemSchema>

// ===== 批量审批汇总响应（BulkApproveResponse） =====
export const BulkApproveResponseSchema = z.object({
  success_count: z.number().int().nonnegative(),
  failed: z.array(BulkApproveFailedItemSchema)
})

export type BulkApproveResponse = z.infer<typeof BulkApproveResponseSchema>

// 审批中心按当前用户在团队中的审批关系过滤。
export const ApprovalCcMetadataSchema = z.object({
  cc_node_name: z.string().nullable().optional(),
  cc_time: z.string().nullable().optional(),
})
export const ApprovalTabSchema = z.enum(['pending', 'processed', 'submitted', 'cc'])
export type ApprovalTab = z.infer<typeof ApprovalTabSchema>

export const ApprovalListItemSchema = z.object({
  id: z.number().int().positive(),
  business_type: EntityTypeSchema,
  business_id: z.number().int().positive(),
  business_public_id: z.string().min(1).nullable().optional(),
  original_invoice_application_id: z.number().int().positive().nullable().optional(),
  application_number: z.string().min(1),
  entity_name: z.string().nullable(),
  entity_amount: z.number().nullable(),
  product_name: z.string().nullable().optional(),
  actual_payer_name: z.string().nullable().optional(),
  license_status: LicenseApplicationStatusSchema.nullable().optional(),
  customer_info: ApprovalCustomerInfoSchema.nullable().optional(),
  has_attachment: z.boolean().optional(),
  contract_file_path: z.string().nullable().optional(),
  contract_file_name: z.string().nullable().optional(),
  contract_file_size: z.number().nullable().optional(),
  contract_file_mime_type: z.string().nullable().optional(),
  change_items: z.array(ContractChangeItemSchema).nullable().optional(),
  reason: z.string().nullable().optional(),
  fulfillment_snapshot: ContractRevokeFulfillmentSnapshotSchema.nullable().optional(),
  attachment_name: z.string().nullable().optional(),
  attachment_size: z.number().int().nullable().optional(),
  attachment_mime_type: z.string().nullable().optional(),
  invoice_file_path: z.string().nullable().optional(),
  invoice_number: z.string().nullable().optional(),
  issued_time: z.string().nullable().optional(),
  submitter_id: z.string().min(1),
  submitter_name: z.string().nullable(),  // 允许 null（发票/回款申请人无姓名字段）
  status: ApprovalStatusEnum,
  created_time: z.string().min(1),
  updated_time: z.string().min(1),
  overdue_hours: z.number().nullable()
}).extend(ApprovalCcMetadataSchema.shape)
export type ApprovalListItem = z.infer<typeof ApprovalListItemSchema>

const ApprovalCcDeliverySchema = z.object({
  id: z.number().int().positive(),
  node_id: z.number().int().positive(),
  node_name: z.string().nullable(),
  created_time: z.string().min(1)
})
export type ApprovalCcDelivery = z.infer<typeof ApprovalCcDeliverySchema>
export const ApprovalCcDetailSchema = ApprovalDetailSchema.extend({
  ...ApprovalListItemSchema.shape,
  cc_deliveries: z.array(ApprovalCcDeliverySchema)
})
export type ApprovalCcDetail = z.infer<typeof ApprovalCcDetailSchema>

export const ApprovalListResponseSchema = z.object({
  items: z.array(ApprovalListItemSchema),
  total: z.number().int().nonnegative(),
  pending_count: z.number().int().nonnegative()
})
export type ApprovalListResponse = z.infer<typeof ApprovalListResponseSchema>

export const ApprovalListQuerySchema = z.object({
  filters: z.string().optional(),
  sorts: z.string().optional(),
  search: z.string().optional(),
  tab: ApprovalTabSchema,
  business_type: z.string().optional(),
  business_type_exclude: z.string().optional(),
  status: z.string().optional(),
  status_exclude: z.string().optional(),
  application_number: z.string().optional(),
  entity_name: z.string().optional(),
  submitter_name: z.string().optional(),
  entity_amount: z.number().optional(),
  created_time_start: z.string().optional(),
  created_time_end: z.string().optional(),
  page: z.number().int().positive().default(1),
  page_size: z.number().int().positive().default(20)
})
export type ApprovalListQuery = z.infer<typeof ApprovalListQuerySchema>

// ===== 发票文件上传审批响应（Task 5） =====
export const ApproveWithFileResponseSchema = z.object({
  success: z.boolean(),
  message: z.string().min(1),
  file_path: z.string().min(1),
  invoice_number: z.string().nullable(),
  new_status: z.string().min(1)
})
export type ApproveWithFileResponse = z.infer<typeof ApproveWithFileResponseSchema>
