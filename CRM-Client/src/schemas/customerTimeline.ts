import { z } from 'zod'
import { BusinessDateTimeStringSchema, NullableStringSchema } from './common'
import { DiscussionItemSchema } from './internalDiscussion'

export const CustomerTimelineTypeSchema = z.enum(['all', 'activity', 'discussion', 'journey'])
export const CustomerTimelineJourneySchema = z.object({
  public_id: z.string().min(1),
  name: z.string(),
  status: z.string()
})

const TimelineUserSchema = z.object({
  id: z.string().min(1),
  name: z.string(),
  avatar_url: NullableStringSchema.optional()
})

const TimelineCustomerSchema = z.object({
  id: z.string().min(1),
  public_id: NullableStringSchema.optional(),
  account_name: z.string()
})
export const CustomerTimelineDerivedTodoSchema = z.object({
  public_id: z.string().min(1),
  title: z.string(),
  business_type: z.string(),
  business_type_label: z.string(),
  status: z.string(),
  due_at: BusinessDateTimeStringSchema.nullable().optional().default(null),
  due_at_granularity: NullableStringSchema.optional().default(null),
  owner_id: z.string(),
  owner_name: NullableStringSchema.optional().default(null),
  is_overdue: z.boolean().optional().default(false),
  can_operate: z.boolean().optional().default(false),
  is_external_business_type: z.boolean().optional().default(false),
  can_create_activity_on_customer: z.boolean().optional().default(false),
  completion_mode: NullableStringSchema.optional().default(null),
  completion_note: NullableStringSchema.optional().default(null)
})

export const CustomerTimelineSourceTaskBadgeSchema = z.object({
  public_id: z.string().min(1),
  title: z.string(),
  business_type: z.string(),
  business_type_label: z.string()
})

export const CustomerTimelineMentionSchema = z.object({
  user_id: z.number().int(),
  name: z.string()
})

export const CustomerTimelineTodoCompletionSchema = z.object({
  public_id: z.string().min(1),
  title: z.string(),
  business_type: z.string(),
  business_type_label: z.string(),
  completion_note: NullableStringSchema.optional().default(null),
  actor_name: NullableStringSchema.optional().default(null),
  completed_at: BusinessDateTimeStringSchema,
  linked_entity_type: NullableStringSchema.optional().default(null),
  linked_entity_type_label: NullableStringSchema.optional().default(null),
  linked_entity_label: NullableStringSchema.optional().default(null),
  can_view_linked_entity: z.boolean().optional().default(true)
})


export const CustomerTimelineActivitySchema = z.object({
  id: z.number().int(),
  customer_id: NullableStringSchema,
  original_lead_id: NullableStringSchema,
  deal_journey_id: z.number().int().nullable(),
  activity_kind: z.string(),
  activity_category: z.string(),
  activity_label: z.string(),
  title: NullableStringSchema,
  source_content: z.string(),
  content_json: z.record(z.string(), z.unknown()).nullable(),
  summary: NullableStringSchema,
  brief_summary: NullableStringSchema,
  display_summary: z.string(),
  processing_status: z.string(),
  processing_error: NullableStringSchema,
  processed_at: BusinessDateTimeStringSchema.nullable(),
  next_follow_time: BusinessDateTimeStringSchema.nullable(),
  next_action: NullableStringSchema,
  occurred_at: BusinessDateTimeStringSchema,
  creator_id: z.string(),
  created_time: BusinessDateTimeStringSchema,
  creator_info: TimelineUserSchema.nullable(),
  customer_info: TimelineCustomerSchema.nullable(),
  effectiveness_score: z.number().int().nullable(),
  effectiveness_is_valid: z.boolean().nullable(),
  effectiveness_reason: NullableStringSchema,
  effectiveness_detail_json: NullableStringSchema,
  effectiveness_status: NullableStringSchema,
  effectiveness_evaluated_time: BusinessDateTimeStringSchema.nullable(),
  effectiveness_error_message: NullableStringSchema,
  source_task_id: z.number().int().nullable().optional().default(null),
  mentioned_user_ids: z.array(z.number().int()).nullable().optional().default(null),
  comments: z.array(DiscussionItemSchema).optional().default([]),
  derived_todos: z.array(CustomerTimelineDerivedTodoSchema).optional().default([]),
  source_task: CustomerTimelineSourceTaskBadgeSchema.nullable().optional().default(null),
  mentions: z.array(CustomerTimelineMentionSchema).optional().default([])
})

export const CustomerTimelineActivityItemSchema = z.object({
  kind: z.literal('activity'),
  id: z.string().min(1),
  occurred_at: BusinessDateTimeStringSchema,
  activity: CustomerTimelineActivitySchema,
  journey: CustomerTimelineJourneySchema.nullable()
})

export const CustomerTimelineDiscussionItemSchema = z.object({
  kind: z.literal('discussion'),
  id: z.string().min(1),
  occurred_at: BusinessDateTimeStringSchema,
  discussion: DiscussionItemSchema,
  journey: CustomerTimelineJourneySchema.nullable(),
  derived_todos: z.array(CustomerTimelineDerivedTodoSchema).optional().default([])
})

export const CustomerTimelineJourneyEventItemSchema = z.object({
  kind: z.literal('journey_event'),
  id: z.string().min(1),
  occurred_at: BusinessDateTimeStringSchema,
  event_type: z.string(),
  summary: NullableStringSchema,
  operator_name: NullableStringSchema,
  journey: CustomerTimelineJourneySchema
})
export const CustomerTimelineTodoCompletionItemSchema = z.object({
  kind: z.literal('todo_completion'),
  id: z.string().min(1),
  occurred_at: BusinessDateTimeStringSchema,
  todo_completion: CustomerTimelineTodoCompletionSchema,
  journey: CustomerTimelineJourneySchema.nullable()
})


export const CustomerTimelineResponseSchema = z.object({
  items: z.array(z.discriminatedUnion('kind', [
    CustomerTimelineActivityItemSchema,
    CustomerTimelineDiscussionItemSchema,
    CustomerTimelineJourneyEventItemSchema,
    CustomerTimelineTodoCompletionItemSchema
  ])),
  total: z.number().int().min(0),
  page: z.number().int(),
  page_size: z.number().int(),
  total_pages: z.number().int(),
  counts: z.object({
    all: z.number().int().min(0),
    activity: z.number().int().min(0),
    discussion: z.number().int().min(0),
    journey: z.number().int().min(0)
  }),
  journey_options: z.array(CustomerTimelineJourneySchema.extend({
    count: z.number().int().min(0)
  })),
  unfiltered_total: z.number().int().min(0),
  status_band: z.object({
    next_action: NullableStringSchema,
    next_follow_time: BusinessDateTimeStringSchema.nullable(),
    is_overdue: z.boolean(),
    risks: z.array(z.string())
  }).nullable(),
  recommended_journey_public_id: NullableStringSchema.optional(),
  recommended_journey_name: NullableStringSchema.optional(),
  recommended_journey_reason: NullableStringSchema.optional()
})

export type CustomerTimelineType = z.infer<typeof CustomerTimelineTypeSchema>
export type CustomerTimelineJourney = z.infer<typeof CustomerTimelineJourneySchema>
export type CustomerTimelineActivityPayload = z.infer<typeof CustomerTimelineActivitySchema>
export type CustomerTimelineDiscussionItem = z.infer<typeof CustomerTimelineDiscussionItemSchema>
export type CustomerTimelineJourneyEventItem = z.infer<typeof CustomerTimelineJourneyEventItemSchema>
export type CustomerTimelineDerivedTodo = z.infer<typeof CustomerTimelineDerivedTodoSchema>
export type CustomerTimelineSourceTaskBadge = z.infer<typeof CustomerTimelineSourceTaskBadgeSchema>
export type CustomerTimelineMention = z.infer<typeof CustomerTimelineMentionSchema>
export type CustomerTimelineTodoCompletion = z.infer<typeof CustomerTimelineTodoCompletionSchema>
export type CustomerTimelineTodoCompletionItem = z.infer<typeof CustomerTimelineTodoCompletionItemSchema>
export type CustomerTimelineResponsePayload = z.infer<typeof CustomerTimelineResponseSchema>
export type CustomerTimelineStatusBand = NonNullable<CustomerTimelineResponsePayload['status_band']>
