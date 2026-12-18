/**
 * Zod Schema - Contract Types
 *
 * @description 合同类型 Schema，映射后端 schemas/contract.py
 */

import { z } from 'zod'
import {
  BusinessDateStringSchema,
  BusinessDateTimeStringSchema,
  UserInfoSchema,
  PaginatedResponseSchema,
  OptionalStringFromNullableSchema
} from './common'

// ===== 合同状态枚举 =====
export const ContractStatusSchema = z.enum([
  'DRAFT',          // 草稿
  'PENDING_APPROVAL', // 待审批
  'APPROVED',       // 已审批
  'REJECTED',       // 已拒绝
  'EXECUTING',      // 执行中
  'COMPLETED',      // 已完成
  'TERMINATED',     // 已终止
  'REVOKED'         // 已撤销
])

export const ContractStatusMap: Record<string, string> = {
  'DRAFT': '草稿',
  'PENDING_APPROVAL': '待审批',
  'APPROVED': '已审批',
  'REJECTED': '已拒绝',
  'EXECUTING': '执行中',
  'COMPLETED': '已完成',
  'TERMINATED': '已终止',
  'REVOKED': '已撤销'
}

// ===== 合同基础类型 =====
export const ContractResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_number: z.string().min(1).max(100),
  contract_name: z.string().min(1).max(255),
  customer_id: z.string().min(1),
  opportunity_id: z.string().nullable(),
  deal_journey_public_id: z.string().nullable().optional(),
  deal_journey_name: z.string().nullable().optional(),
  deal_journey_customer_public_id: z.string().nullable().optional(),
  deal_journey_customer_name: z.string().nullable().optional(),
  contract_amount: z.number().positive(),
  signed_date: BusinessDateStringSchema.nullable(),
  start_date: BusinessDateStringSchema.nullable(),
  end_date: BusinessDateStringSchema.nullable(),
  status: ContractStatusSchema,
  owner_id: z.string().nullable(),
  remark: z.string().nullable(),
  creator_id: z.string(),
  created_time: BusinessDateTimeStringSchema,
  last_modified_time: BusinessDateTimeStringSchema,
  version: z.number().int().nonnegative()
})

export type ContractResponse = z.infer<typeof ContractResponseSchema>

// ===== 合同列表响应 =====
export const ContractListResponseSchema = PaginatedResponseSchema(
  ContractResponseSchema.extend({
    owner_info: UserInfoSchema.nullable(),
    customer_name: OptionalStringFromNullableSchema,
    approved_amount: z.number().nullable()
  })
)

export type ContractListResponse = z.infer<typeof ContractListResponseSchema>

// ===== 合同创建请求 =====
export const ContractCreateSchema = z.object({
  contract_name: z.string().min(1).max(255),
  customer_id: z.string().min(1),
  opportunity_id: z.string().optional(),
  contract_amount: z.number().positive(),
  signed_date: BusinessDateStringSchema.optional(),
  start_date: BusinessDateStringSchema.optional(),
  end_date: BusinessDateStringSchema.optional(),
  remark: z.string().optional()
})

export type ContractCreate = z.infer<typeof ContractCreateSchema>

// ===== 合同更新请求 =====
export const ContractUpdateSchema = ContractCreateSchema.partial()

export type ContractUpdate = z.infer<typeof ContractUpdateSchema>

// ===== 合同审批请求 =====
export const ContractApprovalRequestSchema = z.object({
  action: z.enum(['approve', 'reject']),
  comment: z.string().optional()
})

export type ContractApprovalRequest = z.infer<typeof ContractApprovalRequestSchema>
