import { z } from 'zod'

/** 会话待处理计数：待确认 / 待补充 / 待核对。 */
export const PendingCountersSchema = z.object({
  confirm: z.number().int().nonnegative(),
  supplement: z.number().int().nonnegative(),
  reconcile: z.number().int().nonnegative()
}).strict()
export type PendingCounters = z.infer<typeof PendingCountersSchema>

/**
 * 会话列表项。首句发出前服务端不给标题（title 为空串或 null），界面自行回退到摘要或「新会话」。
 */
export const ConversationSummarySchema = z.object({
  public_id: z.string().min(1),
  title: z.string().nullable(),
  preview: z.string(),
  last_active_time: z.string().min(1),
  version: z.number().int().nonnegative(),
  pending: PendingCountersSchema
}).strict()
export type ConversationSummary = z.infer<typeof ConversationSummarySchema>

export const ConversationListSchema = z.object({
  items: z.array(ConversationSummarySchema),
  next_cursor: z.string().nullable()
}).strict()
export type ConversationList = z.infer<typeof ConversationListSchema>

export const CreateConversationRequestSchema = z.object({
  client_request_id: z.string().min(1)
}).strict()

export const RenameConversationRequestSchema = z.object({
  title: z.string().min(1).max(80),
  expected_version: z.number().int().nonnegative()
}).strict()

export const PendingKindSchema = z.enum(['confirm', 'supplement', 'reconcile'])
export type PendingKind = z.infer<typeof PendingKindSchema>

export const PendingItemSchema = z.object({
  kind: PendingKindSchema,
  label: z.string(),
  conversation_public_id: z.string().min(1),
  task_public_id: z.string().min(1)
}).strict()
export type PendingItem = z.infer<typeof PendingItemSchema>

export const PendingSummarySchema = z.object({
  total: z.number().int().nonnegative(),
  confirm: z.number().int().nonnegative(),
  supplement: z.number().int().nonnegative(),
  reconcile: z.number().int().nonnegative(),
  items: z.array(PendingItemSchema)
}).strict()
export type PendingSummary = z.infer<typeof PendingSummarySchema>

export const FeedbackRatingSchema = z.enum(['useful', 'not_useful'])
export type FeedbackRating = z.infer<typeof FeedbackRatingSchema>

export const ConversationFeedbackRequestSchema = z.object({
  conversation_id: z.string().min(1),
  rating: FeedbackRatingSchema,
  share_consent: z.boolean()
}).strict()

export const ConversationFeedbackResponseSchema = z.object({
  rating: FeedbackRatingSchema,
  shared: z.boolean()
}).strict()
export type ConversationFeedbackResponse = z.infer<typeof ConversationFeedbackResponseSchema>

/** 204 响应没有正文；带正文的「删除成功」同样视为契约不符。 */
export const NoContentSchema = z.union([z.literal(''), z.null(), z.undefined()])
