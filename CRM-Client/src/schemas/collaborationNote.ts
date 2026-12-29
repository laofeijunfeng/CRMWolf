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
