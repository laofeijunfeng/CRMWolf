import { beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import type { AgentUIAction, AssistantTaskView, ConversationReply, ConversationView, TaskWaiting } from '@/schemas/agent-contracts'
import type { PendingSummary } from '@/schemas/assistantConversations'
import type { TeamResponse } from '@/api/team'
import type { UserResponse } from '@/schemas/auth'
import type { SubmitStreamHandlers } from '@/api/assistant'
import type * as AssistantApiModule from '@/api/assistant'
import type * as AssistantSettingsModule from '@/api/assistantSettings'
import type * as AssistantConversationsModule from '@/api/assistantConversations'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const mocks = vi.hoisted(() => ({
  open: vi.fn(), get: vi.fn(), text: vi.fn(), choice: vi.fn(), command: vi.fn(),
  turn: vi.fn(), retry: vi.fn(), task: vi.fn(), resume: vi.fn(), stream: vi.fn(), retryEntry: vi.fn(), requestStatus: vi.fn(),
  reconcile: vi.fn(), stopEntry: vi.fn(), focus: vi.fn(), capabilities: vi.fn(), pendingDrafts: vi.fn(),
  // CRM-294 conversation frame: saved questions, feedback, history, pending summary.
  savedQuestions: vi.fn(), createSavedQuestion: vi.fn(), deleteSavedQuestion: vi.fn(), getPreferences: vi.fn(),
  listConversations: vi.fn(), recordFeedback: vi.fn(), fetchSummary: vi.fn(),
  // CRM-295 turn trace: read when 「这一轮的记录」 opens.
  getEntryTrace: vi.fn(),
}))
export { mocks }
/** The pending store as the chat sees it; the `@/stores/assistantPending` mock below makes it reactive. */
const pending = vi.hoisted(() => ({ store: null as { summary: PendingSummary | null } | null }))
vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation: mocks.open, getConversation: mocks.get,
    conversationText: mocks.text, conversationChoice: mocks.choice, conversationCommand: mocks.command,
    resumeConversation: mocks.resume,
    conversationRequestStatus: mocks.requestStatus,
    retryConversationEntry: mocks.retryEntry,
    getTurn: mocks.turn, retryTurn: mocks.retry, getTask: mocks.task, reconcileTask: mocks.reconcile,
    stopConversationEntry: mocks.stopEntry, focusConversation: mocks.focus,
    capabilities: mocks.capabilities, pendingDrafts: mocks.pendingDrafts,
    getEntryTrace: mocks.getEntryTrace
  },
  submitInputStream: mocks.stream
}))
// Only the calls the chat frame makes are replaced; the rest of each module stays as shipped.
vi.mock('@/api/assistantSettings', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantSettingsModule>()
  return {
    assistantSettingsApi: {
      ...actual.assistantSettingsApi,
      listSavedQuestions: mocks.savedQuestions, createSavedQuestion: mocks.createSavedQuestion,
      deleteSavedQuestion: mocks.deleteSavedQuestion, getPreferences: mocks.getPreferences
    }
  }
})
vi.mock('@/api/assistantConversations', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantConversationsModule>()
  return {
    assistantConversationsApi: {
      ...actual.assistantConversationsApi,
      listConversations: mocks.listConversations, recordFeedback: mocks.recordFeedback
    }
  }
})
/** The pending store as the chat sees it: a reactive `summary` plus the refresh call it triggers. */
vi.mock('@/stores/assistantPending', async () => {
  // This factory is hoisted above the harness imports, so `reactive` cannot be a top-level binding here.
  const { reactive } = await import('vue')
  const store: { summary: PendingSummary | null } = reactive({ summary: null })
  pending.store = store
  return { useAssistantPendingStore: () => Object.assign(store, { fetchSummary: mocks.fetchSummary }) }
})

export const draft = {
  customer: { status: 'ACCEPTED' as const, value: '睿狐科技' },
  content: { status: 'ACCEPTED' as const, value: '客户确认 POC 可行' },
  next_action: { status: 'ACCEPTED' as const, value: '周三复盘' },
  next_follow_time: { status: 'MISSING' as const }
}
export const makeTask = (overrides: Partial<AssistantTaskView> = {}): AssistantTaskView => ({
  public_id: 'ast_one', status: 'ACTIVE', goal: '客户沟通原文', activity_kind: 'FOLLOW_UP', draft,
  waiting: null, committed: [], budget_steps: 0, budget_max_steps: 50, version: 1, ...overrides
})
export const field = (overrides: Partial<TaskWaiting> = {}): TaskWaiting => ({
  type: 'FIELD', field: 'customer', question_id: 'q1', action_id: 'action1', expected_version: 1,
  prompt: '请补充客户名称', ...overrides
})
export const confirmation = (overrides: Partial<TaskWaiting> = {}): TaskWaiting => field({
  type: 'CONFIRMATION', field: 'activity_write', prompt: '确认后写入这条客户活动？',
  confirmation_payload: { kind: 'activity_write', preview: {
    customer_name: '冻结客户', activity_kind: 'OTHER_FOLLOW_UP', title: '冻结标题', summary: '冻结整理稿',
    content_json: {}, source_content: '冻结原文', score: 85, score_reason: '要素完整'
  } }, ...overrides
})
export const message = (id: string, text: string, task: AssistantTaskView | null = null, role: 'user' | 'assistant' = 'assistant'): ConversationView['messages'][number] => ({
  id, role, text, at: '2026-10-23T14:00:00', task, boundary: null, outcome: null, ui: null
})

// Mirrors the server's kind_choice_candidates(): grouped, described, no default.
const KIND_OPTIONS = [
  { value: 'ONLINE_MEETING', label: '线上会议', description: '远程会议', group: '会议' },
  { value: 'OFFLINE_MEETING', label: '线下会议', description: '当面开会', group: '会议' },
  { value: 'PHONE_FOLLOW_UP', label: '电话跟进', description: '电话沟通', group: '跟进' },
  { value: 'WECHAT_FOLLOW_UP', label: '微信跟进', description: '微信 / 企业微信', group: '跟进' },
  { value: 'EMAIL_FOLLOW_UP', label: '邮件跟进', description: '邮件往来', group: '跟进' },
  { value: 'VISIT_FOLLOW_UP', label: '拜访跟进', description: '上门拜访、面谈', group: '跟进' },
  { value: 'OTHER_FOLLOW_UP', label: '其他跟进', description: '以上都不是', group: '跟进' }
]

const fixtureEnvelope = (
  item: ConversationView['messages'][number],
  active: boolean,
  pendingEntryId: string | null
): ConversationView['messages'][number]['ui'] => {
  if (item.role !== 'assistant' || item.outcome === 'task_completed') return null
  if (item.boundary !== null) {
    const boundaryActive = pendingEntryId === item.boundary.entry_id
    return {
      schema_version: 'crm.agent.ui.v1' as const,
      message_id: 1,
      turn_id: item.id,
      role: 'assistant' as const,
      state: 'final' as const,
      suggested_actions: [],
      metadata: { display: 'MESSAGE' as const, route: 'CLARIFY' as const, accessibility_label: item.boundary.prompt },
      blocks: [{
        id: 'b_interaction_1', type: 'interaction' as const, interaction_id: `ix-${item.id}`, interaction_type: 'choice' as const,
        business_action: 'assistant_boundary', state: boundaryActive ? 'ACTIVE' as const : 'READ_ONLY' as const, prompt: item.boundary.prompt,
        fields: [], facts: [], options: [
          { value: 'CONTINUE', label: '接着刚才', description: null, disabled: false },
          { value: 'NEW', label: '另记一件', description: null, disabled: false }
        ],
        selection_mode: 'single' as const, min_selections: 1, max_selections: 1, submit_on_select: true, submit_label: '提交',
        allow_cancel: false, submit_action_id: boundaryActive ? `boundary:${item.boundary.entry_id}` : null
      }]
    }
  }
  const base = {
    schema_version: 'crm.agent.ui.v1' as const,
    message_id: 1,
    turn_id: item.id,
    role: 'assistant' as const,
    state: 'final' as const,
    suggested_actions: [],
    metadata: { display: 'MESSAGE' as const, route: 'WORKFLOW' as const, accessibility_label: item.text }
  }
  if (item.outcome === 'activity_written') {
    return { ...base, blocks: [{ id: 'b_result_1', type: 'action_result', action_id: item.id, status: 'SUCCESS', title: '已写入', message: item.text }] }
  }
  if (item.outcome === 'failure') {
    return { ...base, state: 'failed', blocks: [{ id: 'b_error_1', type: 'error', code: 'INTERNAL_ERROR', title: '遇到问题', message: item.text, retryable: false }] }
  }
  const waiting = item.task?.waiting ?? null
  if (waiting?.type === 'CONFIRMATION' && waiting.confirmation_payload?.kind === 'activity_write') {
    const preview = waiting.confirmation_payload.preview
    const facts = [
      { key: 'customer', label: '客户', value: preview.customer_name },
      { key: 'title', label: '标题', value: preview.title ?? '' },
      { key: 'summary', label: '摘要', value: preview.summary ?? '' },
      { key: 'next_action', label: '行动项', value: preview.next_action ?? '未提供行动项' }
    ].filter((fact) => fact.value !== '')
    const confirmationBlocks = item.text !== waiting.prompt
      ? [{ id: 'b_text_1', type: 'text' as const, format: 'plain' as const, text: item.text }]
      : []
    return {
      ...base,
      blocks: [...confirmationBlocks, {
        id: 'b_interaction_1', type: 'interaction', interaction_id: `ix-${item.id}`, interaction_type: 'confirmation',
        business_action: 'confirm_activity_write', state: active ? 'ACTIVE' : 'READ_ONLY', prompt: waiting.prompt,
        fields: [], facts, options: [
          { value: 'confirm', label: '确认写入', description: null, disabled: false },
          { value: 'cancel', label: '取消', description: null, disabled: false }
        ],
        selection_mode: 'single', submit_on_select: true, submit_label: '提交', allow_cancel: false,
        submit_action_id: active ? (waiting.action_id ?? 'act') : null
      }]
    }
  }
  if (waiting?.type === 'OBJECT_SELECTION' || waiting?.type === 'ACTIVITY_KIND' || waiting?.field === 'temporal_choice') {
    const isKind = waiting.type === 'ACTIVITY_KIND'
    const options = isKind
      ? KIND_OPTIONS.map((option) => ({ ...option, disabled: false }))
      : (waiting.candidates ?? []).map((candidate) => ({
          value: candidate.id,
          label: 'account_name' in candidate ? candidate.account_name : candidate.label,
          description: null,
          disabled: false
        }))
    const choiceBlocks = item.text !== waiting.prompt
      ? [{ id: 'b_text_1', type: 'text' as const, format: 'plain' as const, text: item.text }]
      : []
    return {
      ...base,
      blocks: [...choiceBlocks, {
        id: 'b_interaction_1', type: 'interaction', interaction_id: `ix-${item.id}`, interaction_type: 'choice',
        business_action: isKind
          ? 'select_activity_kind'
          : (waiting.field === 'temporal_choice' ? 'resolve_temporal_choice' : 'select_customer'),
        state: active ? 'ACTIVE' : 'READ_ONLY', prompt: waiting.prompt, fields: [], facts: [],
        hint: isKind ? (waiting.hint ?? null) : null,
        options,
        selection_mode: 'single' as const, min_selections: 1, max_selections: 1, submit_on_select: true, submit_label: '提交',
        allow_cancel: false, submit_action_id: active ? (waiting.action_id ?? 'act') : null
      }]
    }
  }
  if (waiting?.type === 'FIELD') {
    const chips: string[] = []
    const draft = item.task?.draft
    if (draft?.customer.status === 'ACCEPTED' && (draft.customer.value ?? '') !== '') chips.push(`客户：${draft.customer.value}`)
    const blocks = []
    if (item.text !== waiting.prompt) blocks.push({ id: 'b_text_1', type: 'text' as const, format: 'plain' as const, text: item.text })
    if (chips.length > 0) blocks.push({ id: 'b_notice_1', type: 'notice' as const, tone: 'info' as const, title: '已确认', text: chips.join('、') })
    blocks.push({
      id: 'b_interaction_1', type: 'interaction' as const, interaction_id: `ix-${item.id}`, interaction_type: 'text_input' as const,
      business_action: 'collect_field', state: active ? 'ACTIVE' as const : 'READ_ONLY' as const, prompt: waiting.prompt,
      fields: [{ key: waiting.field ?? 'answer', label: waiting.field === 'customer' ? '客户名称' : '补充内容', field_type: 'text' as const, required: true, min_length: 1, max_length: 2000, default_value: null, options: [], suggestions: [] }],
      facts: [], options: [], allow_blank: false, allow_cancel: false, submit_label: '提交',
      submit_action_id: active ? (waiting.action_id ?? 'act') : null
    })
    return { ...base, blocks }
  }
  return { ...base, blocks: [{ id: 'b_text_1', type: 'text', format: 'plain', text: item.text }] }
}

const withFixtureUi = (state: ConversationView): ConversationView => {
  const focused = state.focused_task
  let liveId: string | null = null
  if (focused?.status === 'ACTIVE' && focused.waiting != null) {
    for (const item of state.messages) {
      const waiting = item.task?.waiting
      if (item.task?.public_id === focused.public_id && waiting?.action_id === focused.waiting.action_id && waiting?.expected_version === focused.waiting.expected_version && waiting?.question_id === focused.waiting.question_id) {
        liveId = item.id
      }
    }
  }
  return {
    ...state,
    messages: state.messages.map((item) => ({ ...item, ui: item.ui ?? fixtureEnvelope(item, item.id === liveId, state.pending_choice?.entry_id ?? null) }))
  }
}

export const view = (overrides: Partial<ConversationView> = {}): ConversationView => withFixtureUi({
  public_id: 'asc_one', version: 0, focused_task: null, pending_choice: null, has_pending_request: false, messages: [], older_cursor: null, ...overrides
})
export const show = (state: ConversationView): void => {
  mocks.open.mockResolvedValue(state)
  mocks.get.mockResolvedValue(state)
}
export const reply = (state: ConversationView, submission: ConversationReply['submission'] = null): ConversationReply => ({ conversation: state, submission })
export const prepared = (task: AssistantTaskView, kind: 'text' | 'confirm' | 'submit_field' | 'cancel' = 'text'): NonNullable<ConversationReply['submission']> => ({
  task_public_id: task.public_id, turn_id: 'atn_one', input: { kind, text: kind === 'text' ? task.goal : null,
    choice: kind === 'confirm' ? 'confirm' : null, client_request_id: 'conv-turn-key', action_id: null, expected_version: null }
})
export const drive = (callback: (handlers: SubmitStreamHandlers) => Promise<void> | void): void => {
  mocks.stream.mockImplementation(async (_id: string, _input: unknown, handlers: SubmitStreamHandlers) => { await callback(handlers) })
}

export const team: TeamResponse = { id: 1, name: '演示', code: 'DEMO', owner_id: '12', created_at: '2026-01-01T00:00:00Z' }
export const owner: UserResponse = {
  id: 12, name: '所有者', email: 'owner@example.com', mobile: null, avatar_url: null, employee_no: null,
  region: null, status: 'active', created_at: null, updated_at: null, roles: null,
}
/** One read-only answer with a server id, so feedback and quick questions can find it. */
export const answer = (id: string, text: string, suggestedActions: readonly AgentUIAction[] = []): ConversationView['messages'][number] => {
  const entry = message(id, text)
  entry.ui = {
    schema_version: 'crm.agent.ui.v1', message_id: 1, turn_id: id, role: 'assistant', state: 'final',
    suggested_actions: [...suggestedActions], metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: text },
    blocks: [{ id: `b_${id}`, type: 'text', format: 'plain', text }]
  }
  return entry
}
/**
 * A pinia carrying the team and user the chat keys its drafts and `/` menu on, optionally with a
 * confirmed permission snapshot. Pass it to `mount(SalesAssistantChat, { global: { plugins: [pinia] } })`.
 */
export const stores = (permissions: readonly string[] = []): Pinia => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useTeamStore(pinia).currentTeam = team
  useUserStore(pinia).userInfo = owner
  const store = usePermissionStore(pinia)
  store.permissions = permissions.map((code, index) => ({
    id: index + 1, code, name: code, resource: code.split(':')[0] ?? code, action: 'view', scope: null, description: null
  }))
  store.loadState = 'ready'
  return pinia
}
/** What the pending store currently holds; the chat reads it through `useAssistantPendingStore`. */
export const setPendingSummary = (value: PendingSummary | null): void => {
  if (pending.store === null) throw new Error('the pending store stand-in was not installed')
  pending.store.summary = value
}
beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
  if (pending.store !== null) pending.store.summary = null
  show(view())
  mocks.command.mockResolvedValue(reply(view()))
  mocks.reconcile.mockRejectedValue(new Error('reconcile unavailable'))
  mocks.pendingDrafts.mockResolvedValue([])
  // An entry that recorded no turn; a test that opens 「这一轮的记录」 replaces it.
  mocks.getEntryTrace.mockResolvedValue({
    entry_id: '', outcome: null, outcome_reason: null, created_time: '', elapsed_ms: 0, attempts: 1, invalid_steps: 0, steps: [], previous: []
  })
  mocks.capabilities.mockResolvedValue({ team_id: 1, fingerprint: 'a'.repeat(64), actions: [] })
  mocks.savedQuestions.mockResolvedValue([])
  mocks.getPreferences.mockResolvedValue({
    role_text: '', answer_style_text: '', default_meanings: [], feedback_sharing: 'never', updated_at: null
  })
  mocks.listConversations.mockResolvedValue({ items: [], next_cursor: null })
})
