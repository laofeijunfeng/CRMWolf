import { z } from 'zod'

const ExpectedVersionSchema = z.number().int().nonnegative()

export const FeedbackSharingSchema = z.enum(['always', 'ask', 'never'])
export type FeedbackSharing = z.infer<typeof FeedbackSharingSchema>

export const DefaultMeaningSchema = z.object({
  ambiguity_key: z.string().min(1),
  value: z.string().min(1),
  term: z.string(),
  label: z.string()
}).strict()
export type DefaultMeaning = z.infer<typeof DefaultMeaningSchema>

export const AssistantPreferenceViewSchema = z.object({
  role_text: z.string(),
  answer_style_text: z.string(),
  default_meanings: z.array(DefaultMeaningSchema),
  feedback_sharing: FeedbackSharingSchema,
  updated_at: z.string().nullable()
}).strict()
export type AssistantPreferenceView = z.infer<typeof AssistantPreferenceViewSchema>

export const AssistantPreferenceUpdateSchema = z.object({
  role_text: z.string().max(500),
  answer_style_text: z.string().max(500),
  default_meanings: z.array(z.object({
    ambiguity_key: z.string().min(1),
    value: z.string().min(1)
  }).strict()).max(10),
  feedback_sharing: FeedbackSharingSchema
}).strict()
export type AssistantPreferenceUpdate = z.infer<typeof AssistantPreferenceUpdateSchema>

export const AmbiguityCandidateSchema = z.object({
  value: z.string().min(1),
  label: z.string(),
  definition: z.string()
}).strict()
export type AmbiguityCandidate = z.infer<typeof AmbiguityCandidateSchema>

export const AmbiguityTermSchema = z.object({
  key: z.string().min(1),
  term: z.string(),
  candidates: z.array(AmbiguityCandidateSchema)
}).strict()
export type AmbiguityTerm = z.infer<typeof AmbiguityTermSchema>

export const AmbiguityTermListSchema = z.array(AmbiguityTermSchema)

export const ConventionKindSchema = z.enum(['guidance', 'knowledge'])
export type ConventionKind = z.infer<typeof ConventionKindSchema>

export const ConventionStatusSchema = z.enum(['draft', 'published', 'disabled'])
export type ConventionStatus = z.infer<typeof ConventionStatusSchema>

export const ConventionViewSchema = z.object({
  public_id: z.string().min(1),
  kind: ConventionKindSchema,
  title: z.string(),
  body: z.string(),
  draft_body: z.string().nullable(),
  status: ConventionStatusSchema,
  enabled: z.boolean(),
  version: ExpectedVersionSchema,
  published_at: z.string().nullable(),
  last_modified_time: z.string().min(1)
}).strict()
export type ConventionView = z.infer<typeof ConventionViewSchema>

export const ConventionListSchema = z.array(ConventionViewSchema)

export const ConventionCreateRequestSchema = z.object({
  kind: ConventionKindSchema,
  title: z.string().min(1).max(100),
  body: z.string().min(1).max(100_000)
}).strict()
export type ConventionCreateRequest = z.infer<typeof ConventionCreateRequestSchema>

export const ConventionUpdateRequestSchema = z.object({
  title: z.string().min(1).max(100).optional(),
  body: z.string().min(1).max(100_000).optional(),
  expected_version: ExpectedVersionSchema
}).strict().refine(value => value.title !== undefined || value.body !== undefined, {
  message: '至少修改标题或正文之一'
})
export type ConventionUpdateRequest = z.input<typeof ConventionUpdateRequestSchema>

export const ConventionPublishRequestSchema = z.object({
  expected_version: ExpectedVersionSchema
}).strict()

export const ConventionEnabledRequestSchema = z.object({
  enabled: z.boolean(),
  expected_version: ExpectedVersionSchema
}).strict()

export const ConventionDeleteRequestSchema = z.object({
  expected_version: ExpectedVersionSchema
}).strict()

export const SavedQuestionViewSchema = z.object({
  public_id: z.string().min(1),
  title: z.string().min(1).max(60),
  content: z.string().min(1).max(2000),
  last_modified_time: z.string().min(1)
}).strict()
export type SavedQuestionView = z.infer<typeof SavedQuestionViewSchema>

export const SavedQuestionListSchema = z.array(SavedQuestionViewSchema)

export const SavedQuestionCreateRequestSchema = z.object({
  title: z.string().min(1).max(60),
  content: z.string().min(1).max(2000),
  client_request_id: z.string().min(1)
}).strict()
export type SavedQuestionCreateRequest = z.infer<typeof SavedQuestionCreateRequestSchema>
