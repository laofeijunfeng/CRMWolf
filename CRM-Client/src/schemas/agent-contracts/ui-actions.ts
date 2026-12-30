import { z } from 'zod'

export const AgentErrorCodeSchema = z.enum([
  'ROUTE_AMBIGUOUS',
  'ENTITY_AMBIGUOUS',
  'QUERY_INVALID',
  'QUERY_UNSUPPORTED',
  'QUERY_EMPTY',
  'PERMISSION_DENIED',
  'QUERY_LIMIT_EXCEEDED',
  'UPSTREAM_TIMEOUT',
    'UPSTREAM_UNAVAILABLE',
  'CHECKPOINT_UNAVAILABLE',
  'MODEL_OUTPUT_INVALID',
  'RESULT_SET_EXPIRED',
  'ACTION_ALREADY_CONSUMED',
  'ACTION_EXPIRED',
  'ACTION_INVALID',
  'TURN_IN_PROGRESS',
  'IDEMPOTENCY_KEY_REUSED',
  'INTERNAL_ERROR',
  'AI_UNAVAILABLE',
  'QUALITY_NOT_PASSED',
  'CUSTOMER_NOT_FOUND',
  'CRM_WRITE_REJECTED',
  'UNKNOWN_ACTION_NOMINATED',
  'UNKNOWN_COMMIT_RESULT',
  'CONFIGURATION_ERROR',
  'REQUEST_PROTOCOL_ERROR',
  'AUTHENTICATION_ERROR',
  'STATE_CONFLICT',
  'RETRYABLE_DEPENDENCY_FAILURE',
  'STRUCTURING_UNAVAILABLE',
  'QUALITY_GATE_UNAVAILABLE'
])

const RawAgentUIValueSchema = z.object({
  kind: z.enum(['text', 'number', 'money', 'date', 'datetime', 'boolean', 'status', 'link']),
  value: z.union([z.string(), z.number(), z.boolean(), z.null()]),
  display: z.string().max(10000).nullable().optional(),
  currency: z.string().length(3).nullable().optional()
}).strict()

export const AgentUIValueSchema = RawAgentUIValueSchema.superRefine((item, context) => {
  const value = item.value
  if ((item.kind === 'number' || item.kind === 'money') && value !== null && typeof value !== 'number') {
    context.addIssue({ code: z.ZodIssueCode.custom, message: `${item.kind} value must be numeric`, path: ['value'] })
  } else if (item.kind === 'boolean' && value !== null && typeof value !== 'boolean') {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'boolean value must be boolean', path: ['value'] })
  } else if (!['number', 'money', 'boolean'].includes(item.kind) && value !== null && typeof value !== 'string') {
    context.addIssue({ code: z.ZodIssueCode.custom, message: `${item.kind} value must be a string`, path: ['value'] })
  }
  if (item.currency != null && item.kind !== 'money') {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'currency is only valid for money values', path: ['currency'] })
  }
})

const ActionBaseShape = {
  action_id: z.string().min(1).max(128),
  label: z.string().min(1).max(200)
}

export const OpenEntityActionSchema = z.object({ ...ActionBaseShape, type: z.literal('open_entity') }).strict()
export const RefinementPatchOpSchema = z.object({
  op: z.enum(['set', 'remove']),
  target: z.enum(['filter', 'dimension', 'time_window', 'metric']),
  key: z.string().min(1).max(128),
  display: z.string().min(1).max(200)
}).strict()

export const RefinementPatchSchema = z.object({
  ops: z.array(RefinementPatchOpSchema).min(1).max(8)
}).strict()

export const QueryRefinementActionSchema = z.object({
  ...ActionBaseShape,
  type: z.literal('query_refinement'),
  refinement_patch: RefinementPatchSchema.nullable().optional()
}).strict()
export const StartWorkflowActionSchema = z.object({ ...ActionBaseShape, type: z.literal('start_workflow') }).strict()
export const SubmitInteractionActionSchema = z.object({ ...ActionBaseShape, type: z.literal('submit_interaction') }).strict()
/** Sign again the confirmation card a permission change retired; the host sends `reopen_confirmation`. */
export const ReopenConfirmationActionSchema = z.object({ ...ActionBaseShape, type: z.literal('reopen_confirmation') }).strict()
export const RetryActionSchema = z.object({ ...ActionBaseShape, type: z.literal('retry') }).strict()
/** `write` marks a question that records or changes something; clicking it still ends at a confirmation card. */
export const AskQuestionActionSchema = z.object({ ...ActionBaseShape, type: z.literal('ask_question'), write: z.boolean().optional() }).strict()
export const ReanswerActionSchema = z.object({
  ...ActionBaseShape,
  type: z.literal('reanswer'),
  mode: z.enum(['again', 'detailed', 'brief'])
}).strict()
export const RequestMetricRegistrationActionSchema = z.object({
  ...ActionBaseShape,
  type: z.literal('request_metric_registration')
}).strict()
export const FocusTaskActionSchema = z.object({ ...ActionBaseShape, type: z.literal('focus_task') }).strict()
export const OpenPageActionSchema = z.object({
  ...ActionBaseShape,
  type: z.literal('open_page'),
  page: z.enum(['ai_config', 'customer_activities']),
  customer_public_id: z.string().min(1).max(64).nullable().optional(),
}).strict()

export const AgentUIActionSchema = z.discriminatedUnion('type', [
  OpenEntityActionSchema,
  QueryRefinementActionSchema,
  StartWorkflowActionSchema,
  SubmitInteractionActionSchema,
  RetryActionSchema,
  AskQuestionActionSchema,
  ReanswerActionSchema,
  RequestMetricRegistrationActionSchema,
  FocusTaskActionSchema,
  ReopenConfirmationActionSchema,
  OpenPageActionSchema
])

export type AgentUIValue = z.infer<typeof AgentUIValueSchema>
export type RefinementPatchOp = z.infer<typeof RefinementPatchOpSchema>
export type RefinementPatch = z.infer<typeof RefinementPatchSchema>
export type AgentUIAction = z.infer<typeof AgentUIActionSchema>
