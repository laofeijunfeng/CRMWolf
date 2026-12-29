import { z } from 'zod'

export const DiscussionEntityTypeSchema = z.enum([
  'CUSTOMER',
  'OPPORTUNITY',
  'DEAL_JOURNEY',
  'CONTRACT',
  'CUSTOMER_ACTIVITY',
])
export type DiscussionEntityType = z.infer<typeof DiscussionEntityTypeSchema>

export const DiscussionScopeFilterSchema = z.enum([
  'all',
  'journey',
  'opportunity',
  'contract',
])
export type DiscussionScopeFilter = z.infer<typeof DiscussionScopeFilterSchema>

export const DiscussionNotificationTypeSchema = z.enum(['MENTION', 'REPLY'])
export type DiscussionNotificationType = z.infer<typeof DiscussionNotificationTypeSchema>

export const DiscussionAccessModeSchema = z.enum(['full', 'redacted'])
export type DiscussionAccessMode = z.infer<typeof DiscussionAccessModeSchema>

export const MentionAccessTagSchema = z.enum(['authorized', 'team_wide', 'unauthorized'])
export type MentionAccessTag = z.infer<typeof MentionAccessTagSchema>

export const DiscussionUserSummarySchema = z.object({
  id: z.number().int(),
  name: z.string(),
  avatar_url: z.string().nullable().optional(),
  role_label: z.string().default(''),
})
export type DiscussionUserSummary = z.infer<typeof DiscussionUserSummarySchema>

export const DiscussionMentionRefSchema = z.object({
  user_id: z.number().int(),
  name: z.string(),
})
export type DiscussionMentionRef = z.infer<typeof DiscussionMentionRefSchema>

export const DiscussionSourceBadgeSchema = z.object({
  entity_type: DiscussionEntityTypeSchema,
  entity_id: z.string(),
  label: z.string(),
  short_label: z.string(),
})
export type DiscussionSourceBadge = z.infer<typeof DiscussionSourceBadgeSchema>

export const DiscussionOpenTargetSchema = z.object({
  entity_type: DiscussionEntityTypeSchema,
  customer_public_id: z.string().nullable().optional(),
  opportunity_public_id: z.string().nullable().optional(),
  journey_public_id: z.string().nullable().optional(),
  contract_id: z.number().int().nullable().optional(),
  activity_id: z.number().int().nullable().optional(),
})
export type DiscussionOpenTarget = z.infer<typeof DiscussionOpenTargetSchema>

export interface DiscussionItem {
  public_id: string
  parent_public_id: string | null
  entity_type: DiscussionEntityType
  entity_id: string
  customer_public_id: string
  deal_journey_public_id: string | null
  source_activity_id?: number | null
  source_badge: DiscussionSourceBadge | null
  author: DiscussionUserSummary
  content: string
  mentions: DiscussionMentionRef[]
  is_deleted: boolean
  is_edited: boolean
  can_edit: boolean
  can_delete: boolean
  created_time: string
  edited_at: string | null
  replies: DiscussionItem[]
}

export const DiscussionItemSchema: z.ZodType<DiscussionItem, z.ZodTypeDef, unknown> = z.lazy(() =>
  z.object({
    public_id: z.string(),
    parent_public_id: z.string().nullable().default(null),
    entity_type: DiscussionEntityTypeSchema,
    entity_id: z.string(),
    customer_public_id: z.string(),
    deal_journey_public_id: z.string().nullable().default(null),
    source_activity_id: z.number().int().nullable().optional().default(null),
    source_badge: DiscussionSourceBadgeSchema.nullable().default(null),
    author: DiscussionUserSummarySchema,
    content: z.string(),
    mentions: z.array(DiscussionMentionRefSchema).default([]),
    is_deleted: z.boolean().default(false),
    is_edited: z.boolean().default(false),
    can_edit: z.boolean().default(false),
    can_delete: z.boolean().default(false),
    created_time: z.string(),
    edited_at: z.string().nullable().default(null),
    replies: z.array(DiscussionItemSchema).default([]),
  }),
)

export const AttachableTargetItemSchema = z.object({
  entity_type: DiscussionEntityTypeSchema,
  entity_id: z.string(),
  label: z.string(),
  short_label: z.string(),
})
export type AttachableTargetItem = z.infer<typeof AttachableTargetItemSchema>

export const DiscussionScopeCountsSchema = z.object({
  all: z.number().int().default(0),
  journey: z.number().int().default(0),
  opportunity: z.number().int().default(0),
  contract: z.number().int().default(0),
})
export type DiscussionScopeCounts = z.infer<typeof DiscussionScopeCountsSchema>

export const DiscussionListResponseSchema = z.object({
  entity_type: DiscussionEntityTypeSchema,
  entity_id: z.string(),
  customer_public_id: z.string(),
  customer_name: z.string(),
  scope: DiscussionScopeFilterSchema,
  available_scopes: z.array(DiscussionScopeFilterSchema),
  counts: DiscussionScopeCountsSchema,
  total_count: z.number().int(),
  can_manage_customer_members: z.boolean(),
  attachable_targets: z.array(AttachableTargetItemSchema),
  items: z.array(DiscussionItemSchema),
})
export type DiscussionListResponse = z.infer<typeof DiscussionListResponseSchema>

export const MentionCandidateItemSchema = z.object({
  user_id: z.number().int(),
  name: z.string(),
  avatar_url: z.string().nullable().optional(),
  role_subtitle: z.string(),
  access_tag: MentionAccessTagSchema,
  access_label: z.string(),
  has_entity_access: z.boolean(),
  is_customer_owner: z.boolean().default(false),
  is_customer_member: z.boolean().default(false),
  can_be_granted_collaborator: z.boolean().default(false),
})
export type MentionCandidateItem = z.infer<typeof MentionCandidateItemSchema>

export const MentionCandidatesResponseSchema = z.object({
  entity_type: DiscussionEntityTypeSchema,
  entity_id: z.string(),
  customer_public_id: z.string(),
  customer_name: z.string(),
  can_grant_collaborator: z.boolean(),
  customer_team: z.array(MentionCandidateItemSchema),
  authorized_team: z.array(MentionCandidateItemSchema),
  unauthorized_team: z.array(MentionCandidateItemSchema),
})
export type MentionCandidatesResponse = z.infer<typeof MentionCandidatesResponseSchema>

export const DiscussionCreateResponseSchema = z.object({
  item: DiscussionItemSchema,
  granted_collaborator_user_ids: z.array(z.number().int()).default([]),
})
export type DiscussionCreateResponse = z.infer<typeof DiscussionCreateResponseSchema>

export const DiscussionDeleteResponseSchema = z.object({
  public_id: z.string(),
  mode: z.enum(['removed', 'placeholder']),
})
export type DiscussionDeleteResponse = z.infer<typeof DiscussionDeleteResponseSchema>

export const DiscussionInboxItemSchema = z.object({
  notification_public_id: z.string(),
  discussion_public_id: z.string(),
  root_discussion_public_id: z.string(),
  source_kind: z.enum(['DISCUSSION', 'ACTIVITY_COMMENT', 'ACTIVITY_MENTION']).optional().default('DISCUSSION'),
  source_activity_id: z.number().int().nullable().optional().default(null),
  notification_type: DiscussionNotificationTypeSchema,
  access_mode: DiscussionAccessModeSchema,
  actor: DiscussionUserSummarySchema,
  content_preview: z.string(),
  is_deleted: z.boolean().default(false),
  customer_name: z.string(),
  entity_type: DiscussionEntityTypeSchema,
  entity_type_label: z.string(),
  source_badge: z.string(),
  action_label: z.string(),
  is_read: z.boolean(),
  created_time: z.string(),
  open_target: DiscussionOpenTargetSchema.nullable().default(null),
})
export type DiscussionInboxItem = z.infer<typeof DiscussionInboxItemSchema>

export const DiscussionInboxListResponseSchema = z.object({
  unread_count: z.number().int(),
  total_count: z.number().int(),
  items: z.array(DiscussionInboxItemSchema),
})
export type DiscussionInboxListResponse = z.infer<typeof DiscussionInboxListResponseSchema>

export const DiscussionUnreadCountResponseSchema = z.object({
  unread_count: z.number().int(),
})
export type DiscussionUnreadCountResponse = z.infer<typeof DiscussionUnreadCountResponseSchema>

export const DiscussionMarkReadResponseSchema = z.object({
  updated: z.boolean(),
  unread_count: z.number().int(),
})
export type DiscussionMarkReadResponse = z.infer<typeof DiscussionMarkReadResponseSchema>

export const DiscussionMarkAllReadResponseSchema = z.object({
  updated_count: z.number().int(),
  unread_count: z.number().int(),
})
export type DiscussionMarkAllReadResponse = z.infer<typeof DiscussionMarkAllReadResponseSchema>

export const RedactedDiscussionEntrySchema = z.object({
  public_id: z.string(),
  parent_public_id: z.string().nullable().default(null),
  author: DiscussionUserSummarySchema,
  content: z.string(),
  mentions: z.array(DiscussionMentionRefSchema).default([]),
  is_deleted: z.boolean().default(false),
  is_edited: z.boolean().default(false),
  can_edit: z.boolean().default(false),
  can_delete: z.boolean().default(false),
  created_time: z.string(),
  edited_at: z.string().nullable().default(null),
})
export type RedactedDiscussionEntry = z.infer<typeof RedactedDiscussionEntrySchema>

export const RedactedMentionCandidateSchema = z.object({
  user_id: z.number().int(),
  name: z.string(),
  avatar_url: z.string().nullable().optional(),
  role_subtitle: z.string(),
})
export type RedactedMentionCandidate = z.infer<typeof RedactedMentionCandidateSchema>

export const RedactedDiscussionThreadResponseSchema = z.object({
  root_discussion_public_id: z.string(),
  target_discussion_public_id: z.string(),
  customer_name: z.string(),
  entity_type: DiscussionEntityTypeSchema,
  entity_type_label: z.string(),
  scope_notice: z.string(),
  root: RedactedDiscussionEntrySchema,
  replies: z.array(RedactedDiscussionEntrySchema).default([]),
  mention_candidates: z.array(RedactedMentionCandidateSchema).default([]),
})
export type RedactedDiscussionThreadResponse = z.infer<typeof RedactedDiscussionThreadResponseSchema>

export const DiscussionResolveResponseSchema = z.object({
  access_mode: DiscussionAccessModeSchema,
  discussion_public_id: z.string(),
  root_discussion_public_id: z.string(),
  customer_name: z.string(),
  entity_type: DiscussionEntityTypeSchema,
  entity_type_label: z.string(),
  open_target: DiscussionOpenTargetSchema.nullable().default(null),
  redacted_thread: RedactedDiscussionThreadResponseSchema.nullable().default(null),
})
export type DiscussionResolveResponse = z.infer<typeof DiscussionResolveResponseSchema>

export const RedactedReplyCreateResponseSchema = z.object({
  reply: RedactedDiscussionEntrySchema,
  thread: RedactedDiscussionThreadResponseSchema,
})
export type RedactedReplyCreateResponse = z.infer<typeof RedactedReplyCreateResponseSchema>
