import { z } from 'zod'

export const MetricRequestStatusSchema = z.enum(['PENDING', 'APPROVED', 'REJECTED', 'RETIRED'])
export type MetricRequestStatus = z.infer<typeof MetricRequestStatusSchema>

export const MetricRequestViewSchema = z.object({
  public_id: z.string().min(1),
  title: z.string().min(1),
  /** 一句能读懂的口径：对象 · 指标 · 门槛。 */
  definition_text: z.string().min(1),
  resource: z.string().min(1),
  status: MetricRequestStatusSchema,
  threshold_field: z.string().nullable().optional(),
  threshold_value: z.string().nullable().optional(),
  admin_note: z.string().nullable().optional(),
  created_time: z.string().min(1),
  updated_time: z.string().min(1)
}).strict()

export type MetricRequestView = z.infer<typeof MetricRequestViewSchema>

export const MetricRequestCreateSchema = z.object({
  entry_id: z.string().min(1),
  action_id: z.string().min(1),
  client_request_id: z.string().min(8)
}).strict()

/** 管理员处理申请时写的原因：不通过必填，停用必填，通过可空。 */
export const METRIC_REQUEST_NOTE_MAX_LENGTH = 500

export const MetricRequestDecisionSchema = z.object({
  note: z.string().max(METRIC_REQUEST_NOTE_MAX_LENGTH).default('')
}).strict()
