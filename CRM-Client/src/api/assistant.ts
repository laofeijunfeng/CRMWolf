import { z } from 'zod'

import {
  AssistantCapabilitiesSchema, AssistantTaskViewSchema,
  ConversationAttachmentRefSchema, ConversationViewSchema, ConversationReplySchema, ConversationRequestStatusSchema,
  AssistantTurnStatusSchema, PendingEntityDraftSchema,
  StopTurnResponseSchema, TextDeltaEventSchema,
} from '@/schemas/assistant-contracts'
import { AgentUIBlockSchema } from '@/schemas/agent-contracts/ui-blocks'
import { MetricRequestCreateSchema, MetricRequestViewSchema } from '@/schemas/assistantMetricRequest'
import type { MetricRequestView } from '@/schemas/assistantMetricRequest'
import { EntryTraceSchema } from '@/schemas/assistantTrace'
import type { EntryTrace } from '@/schemas/assistantTrace'
import type {
  AssistantCapabilities, AssistantInputKind, AssistantRejectReason, AssistantTaskView,
  ConversationAttachmentRef, ConversationMessageAttachment, ConversationReply, ConversationRequestStatus, ConversationView,
  PendingEntityDraft, StopTurnReason, StopTurnResponse, TextDeltaEvent,
} from '@/schemas/assistant-contracts'
import type { AgentUIBlock } from '@/schemas/agent-contracts/ui-blocks'

export type {
  ConversationAttachmentRef,
  ConversationMessageAttachment,
  StopTurnReason,
  StopTurnResponse,
  TextDeltaEvent,
}
import type { JsonObject } from '@/schemas/agent-contracts/common'
import { useUserStore } from '@/stores/user'
import request from '@/utils/request'

export const StageNameSchema = z.enum([
  'route', 'locate', 'context', 'judge', 'propose', 'classify', 'structure', 'quality_gate', 'write'
])
export type StageName = z.infer<typeof StageNameSchema>
export const StagePhaseSchema = z.enum(['start', 'done', 'failed'])

const StageSegmentSchema = z.object({ index: z.number().int().positive(), total: z.number().int().positive() })
export type StageSegment = z.infer<typeof StageSegmentSchema>

export interface StageEvent {
  stage: StageName
  phase: z.infer<typeof StagePhaseSchema>
  ms?: number | undefined
  score?: number | undefined
  /** What the stage works on (e.g. 部署信息); absent for generic stages. */
  subject?: string | undefined
  segment?: StageSegment | undefined
  step_started_at?: string | undefined
}

// Stage events are progress only: a malformed one is dropped, never fatal.
export const parseStageEvent = (data: Record<string, unknown>): StageEvent | null => {
  const stage = StageNameSchema.safeParse(data['stage'])
  const phase = StagePhaseSchema.safeParse(data['phase'])
  if (!stage.success || !phase.success) return null
  const segment = StageSegmentSchema.safeParse(data['segment'])
  return {
    stage: stage.data,
    phase: phase.data,
    ms: typeof data['ms'] === 'number' ? data['ms'] : undefined,
    score: typeof data['score'] === 'number' ? data['score'] : undefined,
    subject: typeof data['subject'] === 'string' && data['subject'] !== '' ? data['subject'] : undefined,
    segment: segment.success ? segment.data : undefined,
    step_started_at: typeof data['step_started_at'] === 'string' && data['step_started_at'] !== '' ? data['step_started_at'] : undefined,
  }
}

export interface SubmitStreamError {
  code: string
  retryable: boolean
  message: string
  stage?: StageName | undefined
  seq?: number | undefined
}

export interface SubmitStreamHandlers {
  onAccepted(turnId: string, seq?: number | undefined): void
  onStage(event: StageEvent & { seq?: number | undefined }): void
  onTextDelta?(event: TextDeltaEvent): void
  onWaiting(data: { task: AssistantTaskView; message: string; seq?: number | undefined }): void
  onError(event: SubmitStreamError): void
  onNetworkLost(): void
  onTerminalInvalid?(detail: { event: string; turnId: string; seq?: number | undefined; issues: string[] }): void
}

export interface SubmitInputStreamOptions {
  signal?: AbortSignal | undefined
}

const TurnEventSchema = z.object({
  seq: z.number().int().nonnegative(),
  event: z.string(),
  data: z.record(z.unknown())
}).strict()

const AssistantTurnSchema = z.object({
  turn_id: z.string(),
  status: AssistantTurnStatusSchema,
  lease_version: z.number().int().nonnegative(),
  reprocess_allowed: z.boolean().optional().default(false),
  events: z.array(TurnEventSchema),
  task: AssistantTaskViewSchema
}).strict()

export type AssistantTurn = z.infer<typeof AssistantTurnSchema>

const AssistantTaskReconcileOutcomeSchema = z.enum(['WRITTEN', 'NOT_WRITTEN', 'STILL_UNKNOWN', 'NOOP'])

const AssistantTaskReconcileResponseSchema = z.object({
  outcome: AssistantTaskReconcileOutcomeSchema,
  task: AssistantTaskViewSchema,
  message: z.string().min(1).max(2000),
  followup_turn_id: z.string().nullable().optional().default(null),
}).strict()

export type AssistantTaskReconcileOutcome = z.infer<typeof AssistantTaskReconcileOutcomeSchema>
export type AssistantTaskReconcileResponse = z.infer<typeof AssistantTaskReconcileResponseSchema>

export type SseSplitter = ((chunk: string) => string[]) & { flush(): string[] }

/** Empty build args must follow the axios rule and stay on the `/api` proxy. */
export function resolveAssistantApiBase(raw: string | null | undefined): string {
  if (raw === undefined || raw === null || raw.trim() === '') return '/api'
  return raw
}

function schemaIssuePaths(error: z.ZodError): string[] {
  return error.issues.map((issue) => issue.path.map((part) => String(part)).join('.') || '$')
}

function logAssistantClient(level: 'info' | 'warn' | 'error', action: string, data: Record<string, unknown>): void {
  void import('@/utils/logger').then(({ logger }) => {
    logger[level]('[SalesAssistant]', action, data)
  }).catch(() => undefined)
}

/** Parse one SSE frame block into [event, data-json]; returns null on noise. */
export function parseSseBlock(block: string): { event: string; data: string } | null {
  let event = ''
  let data = ''
  const normalized = block.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  for (const line of normalized.split('\n')) {
    if (line.startsWith('event: ')) {
      event = line.slice('event: '.length).trim()
    } else if (line.startsWith('data: ')) {
      data += line.slice('data: '.length)
    }
  }
  if (event === '' && data === '') return null
  return { event, data }
}

/** Incremental splitter: LF and CRLF frames, plus a legal tail frame on flush. */
export function createSseSplitter(): SseSplitter {
  let buffer = ''
  const take = (final: boolean): string[] => {
    const holdCarriage = !final && buffer.endsWith('\r')
    const body = holdCarriage ? buffer.slice(0, -1) : buffer
    buffer = body.replace(/\r\n/g, '\n')
    const blocks: string[] = []
    let idx = buffer.indexOf('\n\n')
    while (idx !== -1) {
      blocks.push(buffer.slice(0, idx))
      buffer = buffer.slice(idx + 2)
      idx = buffer.indexOf('\n\n')
    }
    if (holdCarriage) buffer += '\r'
    if (final && buffer.trim() !== '') {
      blocks.push(buffer.replace(/\s+$/g, ''))
      buffer = ''
    }
    return blocks
  }
  const push = ((chunk: string): string[] => {
    buffer += chunk
    return take(false)
  }) as SseSplitter
  push.flush = (): string[] => take(true)
  return push
}

export async function submitInputStream(
  publicId: string,
  input: SubmitAssistantInput,
  handlers: SubmitStreamHandlers,
  options?: SubmitInputStreamOptions
): Promise<void> {
  const userStore = useUserStore()
  const base = resolveAssistantApiBase(import.meta.env.VITE_API_BASE_URL as string | undefined)
  let settled = false
  let streamTurnId = ''

  const finish = (): void => {
    settled = true
  }
  const deliver = (block: string): boolean => {
    const parsed = parseSseBlock(block)
    if (parsed === null) return false
    let payload: Record<string, unknown>
    try {
      payload = JSON.parse(parsed.data) as Record<string, unknown>
    } catch {
      logAssistantClient('warn', 'sse_frame_invalid', {
        event_name: parsed.event, turn_id: streamTurnId, task: publicId, client_request_id: input.client_request_id ?? ''
      })
      return false
    }
    const sequence = typeof payload['seq'] === 'number' ? payload['seq'] : undefined
    if (parsed.event === 'accepted') {
      streamTurnId = typeof payload['turn_id'] === 'string' ? payload['turn_id'] : streamTurnId
      handlers.onAccepted(streamTurnId, sequence)
      return false
    }
    if (parsed.event === 'stage') {
      const stageEvent = parseStageEvent(payload)
      if (stageEvent !== null) handlers.onStage({ ...stageEvent, seq: sequence })
      return false
    }
    if (parsed.event === 'text_delta') {
      const delta = TextDeltaEventSchema.safeParse(payload)
      if (delta.success) handlers.onTextDelta?.(delta.data)
      return false
    }
    if (parsed.event === 'waiting') {
      const task = AssistantTaskViewSchema.safeParse(payload['task'])
      const message = typeof payload['message'] === 'string' ? payload['message'] : ''
      if (task.success && message !== '') {
        handlers.onWaiting({ task: task.data, message, seq: sequence })
        finish()
        return true
      }
      const issues = task.success ? ['message'] : schemaIssuePaths(task.error)
      logAssistantClient('error', 'terminal_schema_invalid', {
        event_name: 'waiting', turn_id: streamTurnId, task: publicId, seq: sequence ?? null,
        client_request_id: input.client_request_id ?? '', issues
      })
      handlers.onTerminalInvalid?.({ event: 'waiting', turnId: streamTurnId, seq: sequence, issues })
      return false
    }
    if (parsed.event === 'error') {
      const code = typeof payload['code'] === 'string' ? payload['code'] : ''
      const message = typeof payload['message'] === 'string' ? payload['message'] : ''
      const stage = StageNameSchema.safeParse(payload['stage'])
      if (code === '' || message === '') {
        logAssistantClient('error', 'terminal_schema_invalid', {
          event_name: 'error', turn_id: streamTurnId, task: publicId, seq: sequence ?? null,
          client_request_id: input.client_request_id ?? '', issues: [code === '' ? 'code' : 'message']
        })
        handlers.onTerminalInvalid?.({ event: 'error', turnId: streamTurnId, seq: sequence, issues: [code === '' ? 'code' : 'message'] })
        return false
      }
      handlers.onError({
        code, retryable: payload['retryable'] === true, message,
        stage: stage.success ? stage.data : undefined, seq: sequence
      })
      finish()
      return true
    }
    logAssistantClient('info', 'sse_event_ignored', {
      event_name: parsed.event, turn_id: streamTurnId, task: publicId, seq: sequence ?? null
    })
    return false
  }

  try {
    const response = await fetch(`${base}/v1/assistant/tasks/${encodeURIComponent(publicId)}/submit`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        Authorization: `Bearer ${userStore.token}`
      },
      body: JSON.stringify({
        kind: input.kind, text: input.text ?? null, choice: input.choice ?? null,
        client_request_id: input.client_request_id,
        action_id: input.action_id, expected_version: input.expected_version,
        values: input.values, form_revision: input.form_revision, choices: input.choices,
        suppress_week: input.suppress_week, reason: input.reason
      }),
      signal: options?.signal ?? null
    })
    if (!response.ok || response.body === null) {
      logAssistantClient('warn', 'sse_disconnect', {
        task: publicId, turn_id: streamTurnId, client_request_id: input.client_request_id ?? '',
        http_status: response.status, event_name: 'submit'
      })
      handlers.onNetworkLost()
      finish()
      return
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    const split = createSseSplitter()
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      for (const block of split(decoder.decode(value, { stream: true }))) {
        if (deliver(block)) return
      }
    }
    for (const block of split.flush()) {
      if (deliver(block)) return
    }
    if (!settled && options?.signal?.aborted !== true) handlers.onNetworkLost()
  } catch (err: unknown) {
    const isAbort = options?.signal?.aborted === true
      || (err instanceof Error && err.name === 'AbortError')
    if (isAbort) {
      finish()
      return
    }
    if (!settled) {
      logAssistantClient('warn', 'sse_disconnect', {
        task: publicId, turn_id: streamTurnId, client_request_id: input.client_request_id ?? '',
        http_status: null, event_name: 'submit'
      })
      handlers.onNetworkLost()
    }
  }
}

export interface SubmitAssistantInput {
  kind: AssistantInputKind
  text?: string | undefined
  choice?: string | undefined
  client_request_id?: string | undefined
  action_id?: string | undefined
  expected_version?: number | undefined
  values?: JsonObject | undefined
  form_revision?: number | undefined
  choices?: string[] | undefined
  suppress_week?: boolean | undefined
  reason?: AssistantRejectReason | undefined
}

// Leave room for the server's 180-second understanding budget.
const CONVERSATION_UNDERSTANDING_TIMEOUT_MS = 190_000
// A status read is cheap; fail fast so the card can fall back to 「查看结果」.
const CONVERSATION_STATUS_TIMEOUT_MS = 10_000

export interface ConversationStreamHandlers {
  onAccepted?: (entryId: string, version: number) => void
  onProcess?: (block: AgentUIBlock) => void
  onReply: (reply: ConversationReply) => void
  onError: (code: string, message: string) => void
}

export async function conversationTextStream(
  input: ConversationTextInput,
  handlers: ConversationStreamHandlers,
  options?: { signal?: AbortSignal | undefined }
): Promise<void> {
  const userStore = useUserStore()
  const base = resolveAssistantApiBase(import.meta.env.VITE_API_BASE_URL as string | undefined)
  let settled = false
  try {
    const response = await fetch(`${base}/v1/assistant/conversation/messages/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        Authorization: `Bearer ${userStore.token}`
      },
      body: JSON.stringify(input),
      signal: options?.signal ?? null
    })
    if (!response.ok || response.body === null) {
      handlers.onError('HTTP_ERROR', `会话流请求失败（${response.status}）`)
      return
    }
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    const split = createSseSplitter()
    const deliver = (block: string): boolean => {
      const parsed = parseSseBlock(block)
      if (parsed === null) return false
      let payload: Record<string, unknown>
      try {
        payload = JSON.parse(parsed.data) as Record<string, unknown>
      } catch {
        return false
      }
      if (parsed.event === 'accepted') {
        const entryId = typeof payload['entry_id'] === 'string' ? payload['entry_id'] : ''
        const version = typeof payload['version'] === 'number' ? payload['version'] : 0
        if (entryId !== '') handlers.onAccepted?.(entryId, version)
        return false
      }
      if (parsed.event === 'process') {
        const process = AgentUIBlockSchema.safeParse(payload)
        if (process.success) handlers.onProcess?.(process.data)
        return false
      }
      if (parsed.event === 'reply') {
        const reply = ConversationReplySchema.safeParse(payload)
        if (reply.success) {
          handlers.onReply(reply.data)
          settled = true
          return true
        }
        handlers.onError('CONTRACT_INVALID', '会话返回了无法解析的结果')
        settled = true
        return true
      }
      if (parsed.event === 'error') {
        handlers.onError(
          typeof payload['code'] === 'string' ? payload['code'] : 'INTERNAL_ERROR',
          typeof payload['message'] === 'string' ? payload['message'] : '处理失败，请重试。'
        )
        settled = true
        return true
      }
      return false
    }
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      for (const block of split(decoder.decode(value, { stream: true }))) {
        if (deliver(block)) return
      }
    }
    for (const block of split.flush()) {
      if (deliver(block)) return
    }
    if (!settled && options?.signal?.aborted !== true) handlers.onError('NETWORK_LOST', '连接中断，请刷新查看结果')
  } catch (error) {
    if (options?.signal?.aborted === true) return
    handlers.onError('NETWORK_LOST', error instanceof Error ? error.message : '连接中断，请刷新查看结果')
  }
}

/** A record the user pointed the assistant at: an `@` pick wins over the same kind carried in from the page. */
export interface ConversationRecordRef {
  kind: 'customer' | 'opportunity' | 'contract'
  id: string
  source: 'mention' | 'page'
}

/** One text send; every conversation request names the conversation it belongs to. */
export interface ConversationTextInput {
  conversation_id: string
  text: string
  client_request_id: string
  expected_version: number
  records?: ConversationRecordRef[] | undefined
  attachments?: ConversationAttachmentRef[] | undefined
  explicit_action?: string | null | undefined
}

export const assistantApi = {
  /** Opens the owner's latest conversation, creating the first one; a named conversation is read with `getConversation`. */
  async openConversation(): Promise<ConversationView> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/open')
    return ConversationViewSchema.parse(payload)
  },
  async getConversation(conversationId: string, before?: number): Promise<ConversationView> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/conversation', { params: { conversation_id: conversationId, before } })
    return ConversationViewSchema.parse(payload)
  },
  /** The read-only trace of one assistant entry: every loop step, tool call and model call of that turn. */
  async getEntryTrace(entryId: string, conversationId: string): Promise<EntryTrace> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get(
      `/v1/assistant/conversation/entries/${encodeURIComponent(entryId)}/trace`,
      { params: { conversation_id: conversationId } }
    )
    return EntryTraceSchema.parse(payload)
  },
  async conversationRequestStatus(clientRequestId: string, conversationId: string): Promise<ConversationRequestStatus> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get(
      `/v1/assistant/conversation/requests/${encodeURIComponent(clientRequestId)}`,
      { params: { conversation_id: conversationId }, timeout: CONVERSATION_STATUS_TIMEOUT_MS }
    )
    return ConversationRequestStatusSchema.parse(payload)
  },
  async conversationText(input: ConversationTextInput): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/messages', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  conversationTextStream,
  async stopConversationEntry(entryId: string, conversationId: string): Promise<{ stopped: boolean }> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- small closed response
    const payload: unknown = await request.post(`/v1/assistant/conversation/entries/${encodeURIComponent(entryId)}/stop`, { conversation_id: conversationId })
    return z.object({ stopped: z.boolean() }).parse(payload)
  },
  async reanswer(input: {
    conversation_id: string
    entry_id: string
    mode: 'again' | 'detailed' | 'brief'
    expected_version: number
    client_request_id: string
  }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/reanswer', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async createMetricRequest(input: {
    conversation_id: string
    entry_id: string
    action_id: string
    client_request_id: string
  }): Promise<MetricRequestView> {
    const parsed = MetricRequestCreateSchema.parse(input)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/metric-requests', parsed)
    return MetricRequestViewSchema.parse(payload)
  },
  /** Store one image server-side; only the returned ref may be sent in `conversationText.attachments`. */
  async uploadAttachment(file: File): Promise<ConversationAttachmentRef> {
    const formData = new FormData()
    formData.append('file', file)
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/attachments', formData)
    return ConversationAttachmentRefSchema.parse(payload)
  },
  /** Fetch one user-owned image attachment with auth header and return a local blob URL. */
  async fetchAttachmentBlobUrl(fileUrl: string): Promise<string> {
    const storedName = fileUrl.split('/').pop() ?? ''
    if (storedName === '' || storedName === '.' || storedName === '..') {
      throw new Error('Invalid attachment path')
    }
    // eslint-disable-next-line crmwolf/require-zod-schema -- binary image blob response
    const payload: unknown = await request.get<unknown>(
      `/v1/assistant/attachments/${encodeURIComponent(storedName)}`,
      { responseType: 'blob' }
    )
    if (!(payload instanceof Blob)) {
      throw new Error('Invalid attachment blob')
    }
    return window.URL.createObjectURL(payload)
  },
  async conversationPagination(input: {
    conversation_id: string
    action_id: string
    expected_version: number
    client_request_id: string
  }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/pagination', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async conversationRefinement(input: {
    conversation_id: string
    action_id: string
    expected_version: number
    client_request_id: string
  }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/refinement', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async conversationClarification(input: {
    conversation_id: string
    submit_action_id: string
    value: string
    expected_version: number
    client_request_id: string
  }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/clarification', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async retryConversationEntry(entryId: string, conversationId: string, expectedVersion: number): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post(
      `/v1/assistant/conversation/entries/${encodeURIComponent(entryId)}/retry`,
      { conversation_id: conversationId, expected_version: expectedVersion },
      { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS }
    )
    return ConversationReplySchema.parse(payload)
  },
  async conversationChoice(input: { conversation_id: string; entry_id: string; choice: 'CONTINUE' | 'NEW' | 'CANCEL'; client_request_id: string; expected_version: number }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/choices', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async conversationCommand(input: { conversation_id: string; task_public_id: string; input: SubmitAssistantInput; expected_version: number }): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/commands', input, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  async resumeConversation(conversationId: string): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/resume', { conversation_id: conversationId }, { timeout: CONVERSATION_UNDERSTANDING_TIMEOUT_MS })
    return ConversationReplySchema.parse(payload)
  },
  /** Refetch on team switch; the fingerprint changes only when the visible list does. */
  async capabilities(): Promise<AssistantCapabilities> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/capabilities')
    return AssistantCapabilitiesSchema.parse(payload)
  },
  async pendingDrafts(): Promise<PendingEntityDraft[]> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.get('/v1/assistant/pending-drafts')
    return z.array(PendingEntityDraftSchema).parse(payload)
  },
  /** Open one waiting task of this conversation (a parked 「待补充」 draft or a pending card) as the live card. */
  async focusConversation(taskPublicId: string, expectedVersion: number, conversationId: string): Promise<ConversationReply> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- parsed at this boundary
    const payload: unknown = await request.post('/v1/assistant/conversation/focus', {
      conversation_id: conversationId, task_public_id: taskPublicId, expected_version: expectedVersion
    })
    return ConversationReplySchema.parse(payload)
  },
  async getTask(publicId: string): Promise<AssistantTaskView> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- payload is parsed below
    const payload: unknown = await request.get(`/v1/assistant/tasks/${encodeURIComponent(publicId)}`)
    return AssistantTaskViewSchema.parse(payload)
  },
  async getTurn(publicId: string, turnId: string, afterSeq = 0): Promise<AssistantTurn> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- payload is parsed below
    const payload: unknown = await request.get(
      `/v1/assistant/tasks/${encodeURIComponent(publicId)}/turns/${encodeURIComponent(turnId)}`,
      { params: { after_seq: afterSeq } }
    )
    return AssistantTurnSchema.parse(payload)
  },
  async retryTurn(publicId: string, turnId: string, expectedLeaseVersion: number, afterSeq = 0): Promise<AssistantTurn> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- payload is parsed below
    const payload: unknown = await request.post(
      `/v1/assistant/tasks/${encodeURIComponent(publicId)}/turns/${encodeURIComponent(turnId)}/retry`,
      { expected_lease_version: expectedLeaseVersion, after_seq: afterSeq }
    )
    return AssistantTurnSchema.parse(payload)
  },
  async reconcileTask(publicId: string): Promise<AssistantTaskReconcileResponse> {
    // eslint-disable-next-line crmwolf/require-zod-schema -- payload is parsed below
    const payload: unknown = await request.post(
      `/v1/assistant/tasks/${encodeURIComponent(publicId)}/reconcile`
    )
    return AssistantTaskReconcileResponseSchema.parse(payload)
  },
  async stopTurn(publicId: string, turnId: string): Promise<StopTurnResponse> {
    // keepalive lets the stop reach the server even when the page is being closed mid-generation.
    // eslint-disable-next-line crmwolf/require-zod-schema -- payload is parsed below
    const payload: unknown = await request.post(
      `/v1/assistant/tasks/${encodeURIComponent(publicId)}/turns/${encodeURIComponent(turnId)}/stop`,
      undefined,
      { adapter: 'fetch', fetchOptions: { keepalive: true } }
    )
    return StopTurnResponseSchema.parse(payload)
  },
}
