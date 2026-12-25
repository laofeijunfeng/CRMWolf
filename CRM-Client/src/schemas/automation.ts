import { z } from 'zod'

export const AutomationUserRefSchema = z.object({
  id: z.string(),
  name: z.string(),
})

export const AutomationRoleRefSchema = z.object({
  id: z.string(),
  name: z.string(),
  code: z.string().nullable().optional(),
})

export const AutomationRecipientsSchema = z.object({
  users: z.array(AutomationUserRefSchema),
  roles: z.array(AutomationRoleRefSchema),
})

export const AutomationConditionSchema = z.object({
  object_type: z.string().optional(),
  field: z.string(),
  operator: z.string(),
  value: z.unknown().optional(),
})

export const AutomationTriggerSchema = z.object({
  kind: z.enum(['schedule', 'event', 'manual']),
  frequency: z.enum(['daily', 'weekly']).optional(),
  weekday: z.number().optional(),
  time: z.string().optional(),
  event_types: z.array(z.string()).optional(),
})

export const AutomationStepConfigSchema = z.object({
  key: z.string(),
  kind: z.enum(['fixed_notify', 'agent']),
  title: z.string(),
  message_template: z.string().optional(),
  goal: z.string().optional(),
  tools: z.array(z.string()).optional(),
  output_type: z.string().optional(),
  max_steps: z.number().optional(),
  cost_limit: z.number().optional(),
})

export const AutomationConfigSchema = z.object({
  schema_version: z.number().optional(),
  object_type: z.string(),
  trigger: AutomationTriggerSchema,
  conditions: z.array(AutomationConditionSchema).default([]),
  steps: z.array(AutomationStepConfigSchema).default([]),
  recipients: z.array(z.string()).default([]),
  confirmers: z.array(z.string()).default([]),
  allowed_writes: z.array(z.string()).default([]),
  legacy: z.record(z.string(), z.unknown()).optional(),
}).passthrough()

export const AutomationTemplateSchema = z.object({
  key: z.string(),
  category: z.enum(['business', 'base']).or(z.string()),
  name: z.string(),
  summary: z.string(),
  trigger_summary: z.string(),
  action_summary: z.string(),
  default_name: z.string(),
  default_config: AutomationConfigSchema,
})

export const AutomationCatalogOptionSchema = z.object({
  value: z.union([z.string(), z.number()]),
  label: z.string(),
})

export const AutomationCatalogFieldSchema = z.object({
  value: z.string(),
  label: z.string(),
  kind: z.string().optional(),
  operators: z.array(AutomationCatalogOptionSchema),
  options: z.array(AutomationCatalogOptionSchema).optional(),
})

export const AutomationCatalogObjectSchema = z.object({
  object_type: z.string(),
  label: z.string(),
  fields: z.array(AutomationCatalogFieldSchema),
  template_vars: z.array(z.string()).optional(),
})

export const AutomationCatalogActionSchema = z.object({
  key: z.string(),
  label: z.string(),
  level: z.enum(['auto', 'confirm', 'disallowed']),
  description: z.string().optional(),
})

export const AutomationCatalogSchema = z.object({
  objects: z.array(AutomationCatalogObjectSchema),
  events: z.array(z.object({ key: z.string(), label: z.string(), object_type: z.string().optional() })),
  tools: z.array(z.object({ key: z.string(), label: z.string(), description: z.string().optional() })),
  recipients: z.array(z.object({ value: z.string(), label: z.string() })),
  actions: z.object({
    auto: z.array(AutomationCatalogActionSchema),
    confirm: z.array(AutomationCatalogActionSchema),
    disallowed: z.array(AutomationCatalogActionSchema),
  }),
  schedule_times: z.array(z.string()),
  weekdays: z.array(z.object({ value: z.number(), label: z.string() })),
})

export const AutomationLastRunSummarySchema = z.object({
  public_id: z.string(),
  status: z.string(),
  trigger_source: z.string(),
  dry_run: z.boolean(),
  summary_text: z.string().nullable().optional(),
  notified_count: z.number().default(0),
  pending_confirmations_count: z.number().default(0),
  elapsed_ms: z.number().nullable().optional(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
  created_time: z.string(),
})

export const AutomationListItemSchema = z.object({
  id: z.number(),
  public_id: z.string(),
  code: z.string(),
  name: z.string(),
  sentence: z.string(),
  kind: z.string(),
  template_key: z.string(),
  status: z.string(),
  enabled: z.boolean(),
  owner: AutomationUserRefSchema,
  created_by: AutomationUserRefSchema,
  trigger_kind: z.string(),
  current_version: z.number(),
  draft_revision: z.number(),
  has_unpublished_changes: z.boolean(),
  pause_reason: z.string().nullable().optional(),
  last_run: AutomationLastRunSummarySchema.nullable().optional(),
  created_time: z.string(),
  updated_time: z.string(),
})

export const AutomationVersionViewSchema = z.object({
  id: z.number(),
  version: z.number(),
  name: z.string(),
  sentence: z.string(),
  config_json: AutomationConfigSchema,
  published_by: AutomationUserRefSchema,
  published_at: z.string(),
})

export const AutomationDetailSchema = AutomationListItemSchema.extend({
  draft_config: AutomationConfigSchema,
  published_config: AutomationConfigSchema.nullable().optional(),
  versions: z.array(AutomationVersionViewSchema).default([]),
})

export const AutomationRunStepSchema = z.object({
  step_index: z.number(),
  step_key: z.string(),
  step_kind: z.string(),
  title: z.string(),
  status: z.string(),
  input_json: z.record(z.string(), z.unknown()).nullable().optional(),
  output_json: z.record(z.string(), z.unknown()).nullable().optional(),
  error_message: z.string().nullable().optional(),
  elapsed_ms: z.number().nullable().optional(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
})

export const AutomationEvidenceSchema = z.object({
  source_type: z.string().optional(),
  record_id: z.string().optional(),
  title: z.string().optional(),
  detail: z.string().optional(),
}).passthrough()

export const AutomationConfirmationSchema = z.object({
  public_id: z.string(),
  automation_public_id: z.string().nullable().optional(),
  automation_name: z.string().nullable().optional(),
  run_public_id: z.string().nullable().optional(),
  write_key: z.string(),
  action_label: z.string(),
  target_type: z.string(),
  target_id: z.number(),
  target_public_id: z.string().nullable().optional(),
  target_name: z.string(),
  status: z.string(),
  version: z.number(),
  payload: z.record(z.string(), z.unknown()),
  evidence: z.array(AutomationEvidenceSchema).default([]),
  confirmer_tokens: z.array(z.string()).default([]),
  confirmer_users: z.array(AutomationUserRefSchema).default([]),
  expires_at: z.string(),
  confirmed_by: AutomationUserRefSchema.nullable().optional(),
  confirmed_at: z.string().nullable().optional(),
  receipt: z.record(z.string(), z.unknown()).nullable().optional(),
  error_message: z.string().nullable().optional(),
  can_confirm: z.boolean().nullable().optional(),
  denial_reason: z.string().nullable().optional(),
  created_time: z.string(),
})

export const AutomationRunErrorSchema = z.object({
  code: z.string(),
  message: z.string(),
  retryable: z.boolean(),
  suggestion: z.string().nullable().optional(),
  attempt_count: z.number(),
})

export const AutomationRunListItemSchema = z.object({
  public_id: z.string(),
  automation_id: z.number(),
  automation_public_id: z.string(),
  version_number: z.number(),
  trigger_source: z.string(),
  dry_run: z.boolean(),
  object_type: z.string().nullable().optional(),
  object_id: z.string().nullable().optional(),
  object_public_id: z.string().nullable().optional(),
  object_name: z.string().nullable().optional(),
  status: z.string(),
  summary_text: z.string().nullable().optional(),
  notified_count: z.number().default(0),
  pending_confirmations_count: z.number().default(0),
  step_count: z.number().default(0),
  estimated_cost: z.string().default('0.0000'),
  cost_is_estimated: z.boolean().default(true),
  elapsed_ms: z.number().nullable().optional(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
  created_time: z.string(),
})

export const AutomationRunsListSchema = z.object({
  items: z.array(AutomationRunListItemSchema),
  total_formal_runs: z.number(),
})

export const AutomationRunDetailSchema = AutomationRunListItemSchema.extend({
  automation_name: z.string(),
  prompt_tokens: z.number().default(0),
  completion_tokens: z.number().default(0),
  error: AutomationRunErrorSchema.nullable().optional(),
  conclusion: z.string().nullable().optional(),
  draft_summary: z.string().nullable().optional(),
  evidence: z.array(AutomationEvidenceSchema).default([]),
  links: z.array(z.object({ type: z.string(), label: z.string(), path: z.string() })).default([]),
  steps: z.array(AutomationRunStepSchema).default([]),
  confirmations: z.array(AutomationConfirmationSchema).default([]),
})

export type AutomationUserRef = z.infer<typeof AutomationUserRefSchema>
export type AutomationRoleRef = z.infer<typeof AutomationRoleRefSchema>
export type AutomationRecipients = z.infer<typeof AutomationRecipientsSchema>
export type AutomationCondition = z.infer<typeof AutomationConditionSchema>
export type AutomationTrigger = z.infer<typeof AutomationTriggerSchema>
export type AutomationStepConfig = z.infer<typeof AutomationStepConfigSchema>
export type AutomationConfig = z.infer<typeof AutomationConfigSchema>
export type AutomationTemplate = z.infer<typeof AutomationTemplateSchema>
export type AutomationCatalogObject = z.infer<typeof AutomationCatalogObjectSchema>
export type AutomationCatalogField = z.infer<typeof AutomationCatalogFieldSchema>
export type AutomationCatalogAction = z.infer<typeof AutomationCatalogActionSchema>
export type AutomationCatalog = z.infer<typeof AutomationCatalogSchema>
export type AutomationLastRunSummary = z.infer<typeof AutomationLastRunSummarySchema>
export type AutomationListItem = z.infer<typeof AutomationListItemSchema>
export type AutomationVersionView = z.infer<typeof AutomationVersionViewSchema>
export type AutomationDetail = z.infer<typeof AutomationDetailSchema>
export type AutomationRunStep = z.infer<typeof AutomationRunStepSchema>
export type AutomationEvidence = z.infer<typeof AutomationEvidenceSchema>
export type AutomationConfirmation = z.infer<typeof AutomationConfirmationSchema>
export type AutomationRunError = z.infer<typeof AutomationRunErrorSchema>
export type AutomationRunListItem = z.infer<typeof AutomationRunListItemSchema>
export type AutomationRunsList = z.infer<typeof AutomationRunsListSchema>
export type AutomationRunDetail = z.infer<typeof AutomationRunDetailSchema>
