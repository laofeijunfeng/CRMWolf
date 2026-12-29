import { z } from 'zod'

export const CollaborationNoteEntityTypeSchema = z.enum([
  'CUSTOMER',
  'OPPORTUNITY',
  'DEAL_JOURNEY',
  'CONTRACT',
])
export type CollaborationNoteEntityType = z.infer<typeof CollaborationNoteEntityTypeSchema>

export const CollaborationNoteScopeTypeSchema = z.enum(['CUSTOMER', 'DEAL_JOURNEY'])
export type CollaborationNoteScopeType = z.infer<typeof CollaborationNoteScopeTypeSchema>

export const CollaborationNoteSourceTypeSchema = z.enum([
  'MANUAL',
  'AI_AUTO',
  'AI_MANUAL',
  'RESTORE',
])
export type CollaborationNoteSourceType = z.infer<typeof CollaborationNoteSourceTypeSchema>

export const CollaborationNoteRefineStatusSchema = z.enum([
  'IDLE',
  'PENDING',
  'RUNNING',
  'FAILED',
])
export type CollaborationNoteRefineStatus = z.infer<typeof CollaborationNoteRefineStatusSchema>

export const CollaborationNoteContextSummarySchema = z.object({
  activity_count: z.number().int().nonnegative().default(0),
  journey_count: z.number().int().nonnegative().default(0),
  discussion_count: z.number().int().nonnegative().default(0),
  absorbed_legacy_deal_note_count: z.number().int().nonnegative().default(0),
  absorbed_manual_version: z.number().int().positive().nullable().optional().default(null),
})
export type CollaborationNoteContextSummary = z.infer<typeof CollaborationNoteContextSummarySchema>

export const CollaborationNoteUserSummarySchema = z.object({
  id: z.number().int(),
  name: z.string(),
  avatar_url: z.string().nullable().optional().default(null),
  role_label: z.string().optional().default(''),
})
export type CollaborationNoteUserSummary = z.infer<typeof CollaborationNoteUserSummarySchema>

export const RecentFormalActivityItemSchema = z.object({
  id: z.number().int(),
  activity_kind: z.string(),
  activity_kind_label: z.string(),
  title: z.string(),
  summary: z.string(),
  full_content: z.string(),
  effectiveness_score: z.number().int().nullable().optional().default(null),
  occurred_at: z.string(),
  owner_name: z.string().nullable().optional().default(null),
  scope: z.enum(['journey', 'customer']),
  scope_label: z.string(),
})
export type RecentFormalActivityItem = z.infer<typeof RecentFormalActivityItemSchema>

export const CollaborationNoteResponseSchema = z.object({
  available: z.boolean(),
  unavailable_reason: z.string().nullable().optional().default(null),
  exists: z.boolean(),
  public_id: z.string().nullable().optional().default(null),
  scope_type: CollaborationNoteScopeTypeSchema,
  scope_label: z.string(),
  scope_badge: z.string(),
  shared_scope_label: z.string(),
  entity_type: CollaborationNoteEntityTypeSchema,
  entity_id: z.string(),
  customer_public_id: z.string(),
  customer_name: z.string(),
  deal_journey_public_id: z.string().nullable().optional().default(null),
  deal_journey_name: z.string().nullable().optional().default(null),
  primary_opportunity_number: z.string().nullable().optional().default(null),
  title: z.string(),
  content: z.string(),
  excerpt: z.string(),
  version: z.number().int().nonnegative(),
  can_edit: z.boolean(),
  readonly_reason: z.string().nullable().optional().default(null),
  created_by: CollaborationNoteUserSummarySchema.nullable().optional().default(null),
  updated_by: CollaborationNoteUserSummarySchema.nullable().optional().default(null),
  created_time: z.string().nullable().optional().default(null),
  updated_time: z.string().nullable().optional().default(null),
  recent_activities: z.array(RecentFormalActivityItemSchema).optional().default([]),
  last_source_type: CollaborationNoteSourceTypeSchema.nullable().optional().default(null),
  last_trigger_summary: z.string().nullable().optional().default(null),
  context_summary: CollaborationNoteContextSummarySchema.nullable().optional().default(null),
  version_count: z.number().int().nonnegative().optional().default(0),
  can_refine: z.boolean().optional().default(false),
  can_restore: z.boolean().optional().default(false),
  has_refine_context: z.boolean().optional().default(false),
  refine_status: CollaborationNoteRefineStatusSchema.optional().default('IDLE'),
  refine_trigger_reason: z.string().nullable().optional().default(null),
  refine_error: z.string().nullable().optional().default(null),
  refine_updated_at: z.string().nullable().optional().default(null),
})
export type CollaborationNoteResponse = z.infer<typeof CollaborationNoteResponseSchema>

export const CustomerDealNoteSummaryItemSchema = z.object({
  public_id: z.string(),
  deal_journey_public_id: z.string(),
  deal_journey_name: z.string(),
  journey_stage_key: z.string(),
  journey_stage_label: z.string(),
  journey_status: z.string(),
  primary_opportunity_number: z.string().nullable().optional().default(null),
  title: z.string(),
  excerpt: z.string(),
  version: z.number().int().positive(),
  can_edit: z.boolean(),
  updated_by: CollaborationNoteUserSummarySchema.nullable().optional().default(null),
  updated_time: z.string(),
})
export type CustomerDealNoteSummaryItem = z.infer<typeof CustomerDealNoteSummaryItemSchema>

export const CustomerCollaborationOverviewResponseSchema = z.object({
  customer_public_id: z.string(),
  customer_name: z.string(),
  customer_note: CollaborationNoteResponseSchema,
  deal_notes: z.array(CustomerDealNoteSummaryItemSchema),
  existing_note_count: z.number().int().nonnegative(),
})
export type CustomerCollaborationOverviewResponse = z.infer<
  typeof CustomerCollaborationOverviewResponseSchema
>

export const CollaborationNoteConflictDetailSchema = z.object({
  code: z.literal('NOTE_VERSION_CONFLICT'),
  message: z.string(),
  latest_note: CollaborationNoteResponseSchema,
})
export type CollaborationNoteConflictDetail = z.infer<typeof CollaborationNoteConflictDetailSchema>

export const CollaborationNoteVersionSummarySchema = z.object({
  public_id: z.string(),
  version: z.number().int().positive(),
  title: z.string(),
  source_type: CollaborationNoteSourceTypeSchema,
  source_label: z.string(),
  trigger_summary: z.string().nullable().optional().default(null),
  change_summary: z.string().nullable().optional().default(null),
  restored_from_version: z.number().int().positive().nullable().optional().default(null),
  actor: CollaborationNoteUserSummarySchema.nullable().optional().default(null),
  created_time: z.string(),
  is_current: z.boolean(),
})
export type CollaborationNoteVersionSummary = z.infer<typeof CollaborationNoteVersionSummarySchema>

export const CollaborationNoteVersionListResponseSchema = z.object({
  note_public_id: z.string().nullable().optional().default(null),
  current_version: z.number().int().nonnegative(),
  total: z.number().int().nonnegative(),
  can_restore: z.boolean(),
  items: z.array(CollaborationNoteVersionSummarySchema),
})
export type CollaborationNoteVersionListResponse = z.infer<
  typeof CollaborationNoteVersionListResponseSchema
>

export const CollaborationNoteVersionDetailResponseSchema = CollaborationNoteVersionSummarySchema.extend({
  content: z.string(),
  context_summary: CollaborationNoteContextSummarySchema.nullable().optional().default(null),
  can_restore: z.boolean(),
})
export type CollaborationNoteVersionDetailResponse = z.infer<
  typeof CollaborationNoteVersionDetailResponseSchema
>
