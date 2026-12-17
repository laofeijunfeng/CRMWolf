import { z } from 'zod'

export const MetricRequestViewSchema = z.object({
  public_id: z.string().min(1),
  title: z.string().min(1),
  definition_text: z.string().min(1),
  resource: z.string().min(1),
  status: z.enum(['PENDING', 'APPROVED', 'REJECTED']),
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

export const MetricRequestDecisionSchema = z.object({
  note: z.string().max(2000).default('')
}).strict()
