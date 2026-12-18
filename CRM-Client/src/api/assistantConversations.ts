import request from '@/utils/request'
import {
  ConversationFeedbackRequestSchema,
  ConversationFeedbackResponseSchema,
  ConversationListSchema,
  ConversationSummarySchema,
  CreateConversationRequestSchema,
  NoContentSchema,
  PendingSummarySchema,
  RenameConversationRequestSchema,
  type ConversationFeedbackResponse,
  type ConversationList,
  type ConversationSummary,
  type FeedbackRating,
  type PendingSummary
} from '@/schemas/assistantConversations'

export const assistantConversationsApi = {
  async createConversation(clientRequestId: string): Promise<ConversationSummary> {
    const body = CreateConversationRequestSchema.parse({ client_request_id: clientRequestId })
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversations', body)
    return ConversationSummarySchema.parse(payload)
  },

  async listConversations(params: { q?: string; cursor?: string | null } = {}): Promise<ConversationList> {
    const query = params.q?.trim() ?? ''
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/conversations', {
      params: {
        ...(query !== '' ? { q: query } : {}),
        ...(params.cursor !== null && params.cursor !== undefined && params.cursor !== '' ? { cursor: params.cursor } : {})
      }
    })
    return ConversationListSchema.parse(payload)
  },

  async renameConversation(
    publicId: string,
    input: { title: string; expected_version: number }
  ): Promise<ConversationSummary> {
    const body = RenameConversationRequestSchema.parse(input)
    const payload: unknown = await request.patch(
      `/v1/assistant/conversations/${encodeURIComponent(publicId)}`,
      body
    )
    return ConversationSummarySchema.parse(payload)
  },

  async deleteConversation(publicId: string): Promise<void> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.delete(
      `/v1/assistant/conversations/${encodeURIComponent(publicId)}`
    )
    NoContentSchema.parse(payload)
  },

  async pendingSummary(): Promise<PendingSummary> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/pending-summary')
    return PendingSummarySchema.parse(payload)
  },

  async recordFeedback(
    entryId: string,
    input: { conversation_id: string; rating: FeedbackRating; share_consent: boolean }
  ): Promise<ConversationFeedbackResponse> {
    const body = ConversationFeedbackRequestSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post(
      `/v1/assistant/conversation/entries/${encodeURIComponent(entryId)}/feedback`,
      body
    )
    return ConversationFeedbackResponseSchema.parse(payload)
  }
}
