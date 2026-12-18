import request from '@/utils/request'
import { NoContentSchema } from '@/schemas/assistantConversations'
import {
  AmbiguityTermListSchema,
  AssistantPreferenceUpdateSchema,
  AssistantPreferenceViewSchema,
  ConventionCreateRequestSchema,
  ConventionDeleteRequestSchema,
  ConventionEnabledRequestSchema,
  ConventionListSchema,
  ConventionPublishRequestSchema,
  ConventionUpdateRequestSchema,
  ConventionViewSchema,
  SavedQuestionCreateRequestSchema,
  SavedQuestionListSchema,
  SavedQuestionViewSchema,
  type AmbiguityTerm,
  type AssistantPreferenceUpdate,
  type AssistantPreferenceView,
  type ConventionKind,
  type ConventionUpdateRequest,
  type ConventionView,
  type SavedQuestionCreateRequest,
  type SavedQuestionView
} from '@/schemas/assistantSettings'

const conventionPath = (publicId: string): string => `/v1/assistant/conventions/${encodeURIComponent(publicId)}`
const savedQuestionPath = (publicId: string): string => `/v1/assistant/saved-questions/${encodeURIComponent(publicId)}`

export const assistantSettingsApi = {
  async getPreferences(): Promise<AssistantPreferenceView> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/preferences')
    return AssistantPreferenceViewSchema.parse(payload)
  },

  async savePreferences(input: AssistantPreferenceUpdate): Promise<AssistantPreferenceView> {
    const body = AssistantPreferenceUpdateSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.put('/v1/assistant/preferences', body)
    return AssistantPreferenceViewSchema.parse(payload)
  },

  async listAmbiguityTerms(): Promise<AmbiguityTerm[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/ambiguity-terms')
    return AmbiguityTermListSchema.parse(payload)
  },

  async listConventions(): Promise<ConventionView[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/conventions')
    return ConventionListSchema.parse(payload)
  },

  async createConvention(input: { kind: ConventionKind; title: string; body: string }): Promise<ConventionView> {
    const body = ConventionCreateRequestSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conventions', body)
    return ConventionViewSchema.parse(payload)
  },

  async updateConvention(publicId: string, input: ConventionUpdateRequest): Promise<ConventionView> {
    const body = ConventionUpdateRequestSchema.parse(input)
    const payload: unknown = await request.patch(conventionPath(publicId), body)
    return ConventionViewSchema.parse(payload)
  },

  async publishConvention(publicId: string, expectedVersion: number): Promise<ConventionView> {
    const body = ConventionPublishRequestSchema.parse({ expected_version: expectedVersion })
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post(`${conventionPath(publicId)}/publish`, body)
    return ConventionViewSchema.parse(payload)
  },

  async setConventionEnabled(
    publicId: string,
    input: { enabled: boolean; expected_version: number }
  ): Promise<ConventionView> {
    const body = ConventionEnabledRequestSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post(`${conventionPath(publicId)}/enabled`, body)
    return ConventionViewSchema.parse(payload)
  },

  async deleteConvention(publicId: string, expectedVersion: number): Promise<void> {
    const body = ConventionDeleteRequestSchema.parse({ expected_version: expectedVersion })
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.delete(conventionPath(publicId), { data: body })
    NoContentSchema.parse(payload)
  },

  async listSavedQuestions(): Promise<SavedQuestionView[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/saved-questions')
    return SavedQuestionListSchema.parse(payload)
  },

  async createSavedQuestion(input: SavedQuestionCreateRequest): Promise<SavedQuestionView> {
    const body = SavedQuestionCreateRequestSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/saved-questions', body)
    return SavedQuestionViewSchema.parse(payload)
  },

  async deleteSavedQuestion(publicId: string): Promise<void> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.delete(savedQuestionPath(publicId))
    NoContentSchema.parse(payload)
  }
}
