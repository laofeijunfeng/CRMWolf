import request from '@/utils/request'
import {
  UncoveredListResponseSchema,
  UncoveredTransitionRequestSchema,
  UncoveredViewSchema,
  UncoveredWeeklySchema,
  type UncoveredListResponse,
  type UncoveredReason,
  type UncoveredStatus,
  type UncoveredTransitionRequest,
  type UncoveredView,
  type UncoveredWeekly
} from '@/schemas/assistantUncovered'

export interface ListUncoveredQuestionsParams {
  status?: UncoveredStatus
  reason?: UncoveredReason
  object?: string
  field?: string
  limit?: number
  offset?: number
}

export async function listUncoveredQuestions(
  params?: ListUncoveredQuestionsParams
): Promise<UncoveredListResponse> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.get('/v1/assistant/uncovered-questions', {
    params
  })
  return UncoveredListResponseSchema.parse(payload)
}

export async function getUncoveredQuestionsWeekly(
  weeks = 12,
  status?: UncoveredStatus
): Promise<UncoveredWeekly> {
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.get('/v1/assistant/uncovered-questions/weekly', {
    params: status !== undefined ? { weeks, status } : { weeks }
  })
  return UncoveredWeeklySchema.parse(payload)
}

export async function transitionUncoveredQuestion(
  questionId: number,
  body: UncoveredTransitionRequest
): Promise<UncoveredView> {
  const validated = UncoveredTransitionRequestSchema.parse(body)
  // eslint-disable-next-line crmwolf/require-zod-schema -- parsed below
  const payload: unknown = await request.post(
    `/v1/assistant/uncovered-questions/${encodeURIComponent(String(questionId))}/transition`,
    validated
  )
  return UncoveredViewSchema.parse(payload)
}
