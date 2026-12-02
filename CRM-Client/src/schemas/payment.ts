/**
 * Zod Schema - Payment Types
 *
 * @description 回款类型 Schema，映射后端 schemas/payment.py
 */

import { z } from 'zod'
import {
  BusinessDateStringSchema,
  BusinessDateTimeStringSchema,
  PaginatedResponseSchema,
  OptionalStringFromNullableSchema
} from './common'

// ===== 回款状态枚举 =====
export const PaymentStatusSchema = z.enum([
  'PENDING',    // 待收款
  'PARTIAL',    // 部分收款
  'COMPLETED',  // 已登记
  'OVERDUE',    // 已逾期
  'INVALIDATED' // 已作废
])

export const PaymentStatusMap: Record<string, string> = {
  'PENDING': '待收款',
  'PARTIAL': '部分收款',
  'COMPLETED': '已登记',
  'OVERDUE': '已逾期',
  'INVALIDATED': '已作废'
}

// ===== 回款基础类型 =====
export const PaymentResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_id: z.number().int().positive(),
  payment_plan_id: z.number().int().nullable(),
  payment_amount: z.number().positive(),
  payment_date: BusinessDateStringSchema,
  payment_method: z.string().min(1).max(50),
  status: PaymentStatusSchema,
  remark: z.string().nullable(),
  creator_id: z.string(),
  created_time: BusinessDateTimeStringSchema,
  last_modified_time: BusinessDateTimeStringSchema,
  version: z.number().int().nonnegative()
})

export type PaymentResponse = z.infer<typeof PaymentResponseSchema>

// ===== 回款列表响应 =====
export const PaymentListResponseSchema = PaginatedResponseSchema(
  PaymentResponseSchema.extend({
    contract_number: OptionalStringFromNullableSchema,
    contract_name: OptionalStringFromNullableSchema,
    customer_name: OptionalStringFromNullableSchema
  })
)

export type PaymentListResponse = z.infer<typeof PaymentListResponseSchema>

// ===== 回款创建请求 =====
export const PaymentCreateSchema = z.object({
  contract_id: z.number().int().positive(),
  payment_plan_id: z.number().int().optional(),
  payment_amount: z.number().positive(),
  payment_date: BusinessDateStringSchema,
  payment_method: z.string().min(1).max(50),
  remark: z.string().optional()
})

export type PaymentCreate = z.infer<typeof PaymentCreateSchema>

// ===== 回款计划 =====
export const PaymentPlanResponseSchema = z.object({
  id: z.number().int().positive(),
  contract_id: z.number().int().positive(),
  plan_amount: z.number().positive(),
  plan_date: BusinessDateStringSchema,
  status: PaymentStatusSchema,
  remark: z.string().nullable()
})

export type PaymentPlanResponse = z.infer<typeof PaymentPlanResponseSchema>
