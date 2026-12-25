import { z } from 'zod'
import { AssistantTagSetSchema } from '@/schemas/assistantTrace'

export const UncoveredReasonSchema = z.enum([
  'not_in_crm',
  'unsupported_combination',
  'permission_denied',
  'not_found',
  'out_of_scope'
])
export type UncoveredReason = z.infer<typeof UncoveredReasonSchema>

export const UncoveredStatusSchema = z.enum(['OPEN', 'IN_PROGRESS', 'RESOLVED', 'DISMISSED'])
export type UncoveredStatus = z.infer<typeof UncoveredStatusSchema>

export const UncoveredResolutionKindSchema = z.enum(['registry', 'query'])
export type UncoveredResolutionKind = z.infer<typeof UncoveredResolutionKindSchema>

export const UNCOVERED_NOTE_MAX_LENGTH = 1000
export const UNCOVERED_REF_MAX_LENGTH = 128

export const UncoveredViewSchema = z.object({
  id: z.number().int(),
  entry_public_id: z.string().min(1),
  week: z.string().min(1),
  reason: UncoveredReasonSchema,
  detail: z.string(),
  tags: AssistantTagSetSchema,
  status: UncoveredStatusSchema,
  resolution_kind: UncoveredResolutionKindSchema.nullable().optional(),
  resolution_ref: z.string().nullable().optional(),
  resolution_case: z.string().nullable().optional(),
  resolution_note: z.string().nullable().optional(),
  handler_user_id: z.number().int().nullable().optional(),
  created_time: z.string().min(1),
  updated_time: z.string().nullable().optional(),
  resolved_time: z.string().nullable().optional()
}).strict()
export type UncoveredView = z.infer<typeof UncoveredViewSchema>

export const UncoveredListResponseSchema = z.object({
  items: z.array(UncoveredViewSchema),
  total: z.number().int().nonnegative()
}).strict()
export type UncoveredListResponse = z.infer<typeof UncoveredListResponseSchema>

export const UncoveredTransitionRequestSchema = z.object({
  status: z.enum(['IN_PROGRESS', 'RESOLVED', 'DISMISSED']),
  resolution_kind: UncoveredResolutionKindSchema.nullable().optional(),
  resolution_ref: z.string().max(UNCOVERED_REF_MAX_LENGTH).nullable().optional(),
  resolution_case: z.string().max(UNCOVERED_REF_MAX_LENGTH).nullable().optional(),
  note: z.string().max(UNCOVERED_NOTE_MAX_LENGTH).default('')
}).strict()
export type UncoveredTransitionRequest = z.infer<typeof UncoveredTransitionRequestSchema>

export const UncoveredWeekStatsSchema = z.object({
  week: z.string().min(1),
  week_start: z.string().min(1),
  total: z.number().int().nonnegative(),
  by_reason: z.record(UncoveredReasonSchema, z.number().int().nonnegative()),
  by_status: z.record(UncoveredStatusSchema, z.number().int().nonnegative()),
  resolved: z.number().int().nonnegative()
}).strict()
export type UncoveredWeekStats = z.infer<typeof UncoveredWeekStatsSchema>

export const UncoveredExampleSchema = z.object({
  id: z.number().int(),
  week: z.string().min(1),
  reason: UncoveredReasonSchema,
  detail: z.string(),
  status: UncoveredStatusSchema,
  tags: AssistantTagSetSchema,
  resolution_kind: UncoveredResolutionKindSchema.nullable().optional(),
  resolution_ref: z.string().nullable().optional(),
  resolution_case: z.string().nullable().optional(),
  created_time: z.string().min(1)
}).strict()
export type UncoveredExample = z.infer<typeof UncoveredExampleSchema>

export const UncoveredWeeklySchema = z.object({
  weeks: z.array(UncoveredWeekStatsSchema),
  total: z.number().int().nonnegative(),
  examples: z.array(UncoveredExampleSchema)
}).strict()
export type UncoveredWeekly = z.infer<typeof UncoveredWeeklySchema>
