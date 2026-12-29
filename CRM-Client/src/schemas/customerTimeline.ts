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
  effectiveness_error_message: NullableStringSchema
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
  journey: CustomerTimelineJourneySchema.nullable()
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

export const CustomerTimelineResponseSchema = z.object({
  items: z.array(z.discriminatedUnion('kind', [
    CustomerTimelineActivityItemSchema,
    CustomerTimelineDiscussionItemSchema,
    CustomerTimelineJourneyEventItemSchema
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
  }).nullable()
})

export type CustomerTimelineType = z.infer<typeof CustomerTimelineTypeSchema>
export type CustomerTimelineJourney = z.infer<typeof CustomerTimelineJourneySchema>
export type CustomerTimelineActivityPayload = z.infer<typeof CustomerTimelineActivitySchema>
export type CustomerTimelineDiscussionItem = z.infer<typeof CustomerTimelineDiscussionItemSchema>
export type CustomerTimelineJourneyEventItem = z.infer<typeof CustomerTimelineJourneyEventItemSchema>
export type CustomerTimelineResponsePayload = z.infer<typeof CustomerTimelineResponseSchema>
export type CustomerTimelineStatusBand = NonNullable<CustomerTimelineResponsePayload['status_band']>
