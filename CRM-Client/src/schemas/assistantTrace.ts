import { z } from 'zod'

/** `GET /v1/assistant/conversation/entries/{entry_id}/trace`: the read-only trace of one assistant entry. */

export const AssistantTagSetSchema = z.object({
  objects: z.array(z.string()).default([]),
  fields: z.array(z.string()).default([]),
  calibers: z.array(z.string()).default([]),
  permissions: z.array(z.string()).default([])
}).strict()
export type AssistantTagSet = z.infer<typeof AssistantTagSetSchema>

const LoopTraceCallStatusSchema = z.enum(['RUNNING', 'COMPLETED', 'FAILED', 'REJECTED', 'CANCELLED'])

/** One executed tool call. A retry is a second record with the same `call_index` and `attempt = 2`. */
export const LoopTraceToolCallSchema = z.object({
  tool: z.string(),
  call_index: z.number().int(),
  attempt: z.number().int(),
  /** Truncated call JSON; model output shown as text only. */
  arguments_summary: z.string(),
  source: z.string(),
  conditions: z.array(z.string()),
  verify_route: z.string().nullable(),
  status: LoopTraceCallStatusSchema,
  elapsed_ms: z.number().int(),
  hits: z.number().int().nullable(),
  empty: z.boolean(),
  /** Legacy name: the result was truncated because it was too large. Permission clipping is `scope_clipped`. */
  clipped: z.boolean(),
  scope_clipped: z.boolean(),
  scope_clip_reason: z.string().nullable(),
  error_code: z.string().nullable(),
  error_message: z.string().nullable()
}).strict()
export type LoopTraceToolCall = z.infer<typeof LoopTraceToolCallSchema>
export type LoopTraceCallStatus = z.infer<typeof LoopTraceCallStatusSchema>

/** One nomination call on the step that made it: stage, model, wall time and result. */
export const LoopTraceModelCallSchema = z.object({
  stage: z.string(),
  model: z.string(),
  duration_ms: z.number().int(),
  result: z.enum(['success', 'error']),
  code: z.string().nullable()
}).strict()
export type LoopTraceModelCall = z.infer<typeof LoopTraceModelCallSchema>

/** One loop step as stored; older entries may hold two records with the same step number. */
export const LoopTraceStepSchema = z.object({
  step: z.number().int(),
  title: z.string(),
  status: z.enum(['PENDING', 'RUNNING', 'COMPLETED', 'WAITING', 'FAILED', 'CANCELLED', 'SKIPPED']),
  description: z.string().nullable(),
  elapsed_ms: z.number().int(),
  model_ms: z.number().int(),
  tool_ms: z.number().int(),
  rejected: z.boolean(),
  /** Why the server rejected a nomination on this step (CRM-306); null for every other step. */
  rejection_code: z.enum(['UNKNOWN_CAPABILITY', 'ROLE_DENIED', 'READ_ONLY_TURN', 'READ_BEFORE_WRITE']).nullable(),
  calls: z.array(LoopTraceToolCallSchema),
  model_calls: z.array(LoopTraceModelCallSchema)
}).strict()
export type LoopTraceStep = z.infer<typeof LoopTraceStepSchema>

// `handoff_write` stays readable for rows stored before CRM-296; no new result carries it.
const LoopTraceOutcomeSchema = z.enum([
  'answer', 'ask', 'cannot_answer', 'nominate_write', 'handoff_write', 'answer_wait', 'stopped', 'budget_exhausted', 'error'
])
const LoopTraceOutcomeReasonSchema = z.enum([
  'out_of_scope', 'not_in_crm', 'unsupported_combination', 'not_found', 'permission_denied'
])

/** The trace of an earlier attempt at the same entry, after a retry; earliest first. */
export const LoopTraceAttemptSchema = z.object({
  outcome: LoopTraceOutcomeSchema.nullable(),
  elapsed_ms: z.number().int(),
  steps: z.array(LoopTraceStepSchema)
}).strict()
export type LoopTraceAttempt = z.infer<typeof LoopTraceAttemptSchema>

export const EntryTraceSchema = z.object({
  entry_id: z.string(),
  outcome: LoopTraceOutcomeSchema.nullable(),
  outcome_reason: LoopTraceOutcomeReasonSchema.nullable(),
  created_time: z.string(),
  /** Sum of the step durations; 0 when nothing was recorded. */
  elapsed_ms: z.number().int(),
  attempts: z.number().int(),
  invalid_steps: z.number().int(),
  /** Model calls stay on the step that made them; the view does not repeat them at the top level. */
  steps: z.array(LoopTraceStepSchema),
  previous: z.array(LoopTraceAttemptSchema),
  tags: AssistantTagSetSchema.default({ objects: [], fields: [], calibers: [], permissions: [] })
}).strict()
export type EntryTrace = z.infer<typeof EntryTraceSchema>
export type LoopTraceOutcome = z.infer<typeof LoopTraceOutcomeSchema>
export type LoopTraceOutcomeReason = z.infer<typeof LoopTraceOutcomeReasonSchema>
