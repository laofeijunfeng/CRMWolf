// @vitest-environment happy-dom
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Pinia } from 'pinia'
import type * as ConfirmDialogModule from '@/utils/confirmDialog'
import type { ConversationReply } from '@/schemas/assistant-contracts'
import type { EntryTrace } from '@/schemas/assistantTrace'
import type { ConversationSummary, PendingSummary } from '@/schemas/assistantConversations'
import { answer, confirmation, makeTask, message, mocks, reply, setPendingSummary, show, stores, view } from './assistantChatHarness'
import { handOffAssistantTurn } from '@/components/sales-assistant/assistantBackgroundTurn'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'

const confirmDialog = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))
// The dialogs also read their discard confirmations from this module, so only `confirmDialog` is replaced.
vi.mock('@/utils/confirmDialog', async (importOriginal) => ({
  ...(await importOriginal<typeof ConfirmDialogModule>()),
  confirmDialog,
}))
vi.mock('vue-sonner', () => ({ toast }))

const WAITING_HINT = '有 1 条跟进等你确认。期间可以继续问只读的问题。'
const reanswers = [
  { type: 'reanswer' as const, action_id: 'reanswer:again', label: '换个说法', mode: 'again' as const },
  { type: 'reanswer' as const, action_id: 'reanswer:detailed', label: '更详细', mode: 'detailed' as const }
]
const asked = view({ version: 2, messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。', reanswers)] })

let wrapper: VueWrapper | undefined

const mountChat = async (state = view(), options: { pinia?: Pinia, props?: Record<string, unknown> } = {}): Promise<VueWrapper> => {
  show(state)
  wrapper = mount(SalesAssistantChat, {
    attachTo: document.body,
    props: options.props,
    global: { plugins: options.pinia === undefined ? [] : [options.pinia] },
  })
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
  sessionStorage.clear()
})

const send = async (mounted: VueWrapper, text: string): Promise<void> => {
  await mounted.get('textarea[aria-label="客户沟通内容"]').setValue(text)
  await mounted.get('button[aria-label="发送"]').trigger('click')
  await flushPromises()
}
const summary = (overrides: Partial<PendingSummary> = {}): PendingSummary => ({
  total: 3, confirm: 2, supplement: 1, reconcile: 0, items: [], ...overrides
})

describe('SalesAssistantChat conversation frame', () => {
  it('opens the conversation the page names through getConversation and sends into it', async () => {
    mocks.get.mockResolvedValue(view({ public_id: 'asc_two', version: 5 }))
    const mounted = await mountChat(view({ public_id: 'asc_two', version: 5 }), { props: { conversationId: 'asc_two' } })
    expect(mocks.get).toHaveBeenCalledWith('asc_two')
    expect(mocks.open).not.toHaveBeenCalled()
    expect(mounted.emitted('opened')).toEqual([['asc_two']])

    mocks.text.mockResolvedValue(reply(view({ public_id: 'asc_two', version: 6 })))
    await send(mounted, '这个会话的问题')
    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({ text: '这个会话的问题', conversation_id: 'asc_two', expected_version: 5 }))
  })

  it('opens the latest conversation when the page names none and reports it', async () => {
    const mounted = await mountChat(view({ public_id: 'asc_latest', version: 2 }))
    expect(mocks.open).toHaveBeenCalledTimes(1)
    expect(mocks.get).not.toHaveBeenCalled()
    expect(mounted.emitted('opened')).toEqual([['asc_latest']])
  })

  it('asks the page for a new conversation from the top bar', async () => {
    const mounted = await mountChat()
    await mounted.get('button[aria-label="新建会话"]').trigger('click')
    expect(mounted.emitted('switch-conversation')).toEqual([[{ kind: 'new' }]])
  })

  it('names the conversation picked from the history, scrolled to nothing in particular', async () => {
    const item: ConversationSummary = {
      public_id: 'asc_hist', title: '云杉科技报价', preview: '', last_active_time: new Date().toISOString(),
      version: 1, pending: { confirm: 0, supplement: 0, reconcile: 0 }
    }
    mocks.listConversations.mockResolvedValue({ items: [item], next_cursor: null })
    const mounted = await mountChat()
    await mounted.get('button[aria-label="历史会话"]').trigger('click')
    await flushPromises()

    const option = document.body.querySelector<HTMLButtonElement>('[role="option"]')
    if (option === null) throw new Error('history option not rendered')
    expect(option.textContent).toContain('云杉科技报价')
    await new DOMWrapper(option).trigger('click')
    await flushPromises()

    expect(mounted.emitted('switch-conversation')).toEqual([[{ kind: 'id', conversationId: 'asc_hist' }]])
  })

  it('takes back the handed-off turn of the conversation it opens, and leaves other conversations alone', async () => {
    handOffAssistantTurn({ conversationId: 'asc_two', targetId: 'ast_two', turnId: 'atn_two' })
    handOffAssistantTurn({ conversationId: 'asc_other', targetId: 'ast_other', turnId: 'atn_other' })
    mocks.get.mockResolvedValue(view({ public_id: 'asc_two', version: 5 }))

    await mountChat(view({ public_id: 'asc_two', version: 5 }), { props: { conversationId: 'asc_two' } })

    // A keyed remount never reaches onActivated: without this, leaving the page later would announce
    // a turn this chat has already shown.
    const armed = JSON.parse(sessionStorage.getItem('crmwolf.assistant.background-turn') ?? 'null') as Record<string, unknown> | null
    expect(Object.keys(armed ?? {})).toEqual(['asc_other'])
  })

  it('shows the waiting hint beside an open composer and brings its card into view on 去确认', async () => {
    const waiting = makeTask({ public_id: 'ast_waiting', waiting: confirmation() })
    mocks.focus.mockResolvedValue(reply(view({ version: 1, focused_task: waiting, messages: [message('card', '确认后写入这条客户活动？', waiting)] })))
    const mounted = await mountChat(view({ waiting_hint: { text: WAITING_HINT, task_public_id: 'ast_waiting' } }))

    const hint = mounted.get('[data-assistant-waiting-hint]')
    expect(hint.text()).toContain(WAITING_HINT)
    expect(hint.attributes('role')).toBe('status')
    expect(mounted.get('textarea[aria-label="客户沟通内容"]').attributes('disabled')).toBeUndefined()
    expect(mounted.get('[data-assistant-waiting-hint] button').text()).toBe('去确认')
    await mounted.get('[data-assistant-waiting-hint] button').trigger('click')
    await flushPromises()

    expect(mocks.focus).toHaveBeenCalledWith('ast_waiting', 0, 'asc_one')
    expect(mounted.findAll('button').filter((button) => button.text() === '确认写入' && button.attributes('disabled') === undefined)).toHaveLength(1)
    expect(mounted.find('[data-assistant-waiting-hint]').exists()).toBe(false)
  })

  it('hides the waiting hint while a request is in flight and brings it back afterwards', async () => {
    let resolveSend: ((value: ConversationReply) => void) | undefined
    // This project targets ES2020, so Promise.withResolvers is not available.
    mocks.text.mockImplementation(() => new Promise<ConversationReply>((resolve) => { resolveSend = resolve }))
    const state = view({ version: 2, waiting_hint: { text: WAITING_HINT, task_public_id: 'ast_waiting' } })
    const mounted = await mountChat(state)
    expect(mounted.find('[data-assistant-waiting-hint]').exists()).toBe(true)

    await send(mounted, '先问一个只读的问题')
    expect(mounted.find('[data-assistant-waiting-hint]').exists()).toBe(false)

    resolveSend?.(reply({ ...state, version: 3 }))
    await flushPromises()
    expect(mounted.get('[data-assistant-waiting-hint]').text()).toContain(WAITING_HINT)
  })
})

describe('SalesAssistantChat pending summary', () => {
  /** A pending card that lives in the conversation on screen. */
  const ownPending = summary({ items: [{ kind: 'confirm', label: '客户活动', conversation_public_id: 'asc_one', task_public_id: 'ast_card' }] })

  it('refreshes the pending summary on load and lists only the non-zero counters', async () => {
    const mounted = await mountChat(view(), { pinia: stores() })
    expect(mocks.fetchSummary).toHaveBeenCalled()
    expect(mounted.find('[data-assistant-pending-summary]').exists()).toBe(false)
    expect(mounted.find('button[aria-label^="待处理"]').exists()).toBe(false)

    setPendingSummary(summary())
    await flushPromises()

    const line = mounted.get('[data-assistant-pending-summary]')
    expect(line.text()).toContain('待处理 3：')
    expect(line.findAll('button').map((button) => button.text())).toEqual(['待确认 2', '待补充 1', '查看'])
    expect(line.text()).not.toContain('待核对')
    expect(mounted.get('button[aria-label="待处理 3 条"]').exists()).toBe(true)
  })

  it('refreshes the pending summary when a card appears without another version bump', async () => {
    const card = makeTask({ public_id: 'ast_card_new', waiting: confirmation() })
    mocks.text.mockResolvedValue(reply(view({ version: 1, focused_task: card })))
    show(view({ version: 1 }))
    const mounted = await mountChat(view({ version: 1 }), { pinia: stores() })
    await flushPromises()
    const before = mocks.fetchSummary.mock.calls.length

    await send(mounted, '刚打了电话，客户同意下周演示')

    expect(mocks.fetchSummary.mock.calls.length).toBe(before + 1)
  })

  it('shows neither the summary line nor the top-bar count while nothing is pending', async () => {
    const mounted = await mountChat(view(), { pinia: stores() })
    setPendingSummary(summary({ total: 0, confirm: 0, supplement: 0, reconcile: 0 }))
    await flushPromises()
    expect(mounted.find('[data-assistant-pending-summary]').exists()).toBe(false)
    expect(mounted.find('button[aria-label^="待处理"]').exists()).toBe(false)
  })

  it('switches to the conversation holding a pending card when a counter is clicked', async () => {
    const mounted = await mountChat(view(), { pinia: stores() })
    setPendingSummary(summary({ items: [{ kind: 'confirm', label: '客户活动', conversation_public_id: 'asc_other', task_public_id: 'ast_other' }] }))
    await flushPromises()

    await mounted.get('[data-assistant-pending-summary] button').trigger('click')
    await flushPromises()

    expect(mounted.emitted('switch-conversation')).toEqual([[{ kind: 'id', conversationId: 'asc_other', taskPublicId: 'ast_other' }]])
    expect(mocks.focus).not.toHaveBeenCalled()
  })

  it('keeps the pending chips inert while a turn runs and says why its card cannot be opened yet', async () => {
    let resolveSend: ((value: ConversationReply) => void) | undefined
    // This project targets ES2020, so Promise.withResolvers is not available.
    mocks.text.mockImplementation(() => new Promise<ConversationReply>((resolve) => { resolveSend = resolve }))
    setPendingSummary(ownPending)
    const mounted = await mountChat(view({ version: 2 }), { pinia: stores() })
    await flushPromises()
    const chips = (): DOMWrapper<Element>[] => mounted.get('[data-assistant-pending-summary]').findAll('button')
    expect(chips().every((chip) => chip.attributes('disabled') === undefined)).toBe(true)

    await send(mounted, '先问一个只读的问题')
    expect(chips().every((chip) => chip.attributes('disabled') !== undefined)).toBe(true)

    // The top-bar count stays reachable and explains itself instead of doing nothing.
    await mounted.get('button[aria-label="待处理 3 条"]').trigger('click')
    await flushPromises()
    expect(toast.warning).toHaveBeenCalledWith('正在处理上一条，处理完再打开这张卡片。')
    expect(mocks.focus).not.toHaveBeenCalled()

    resolveSend?.(reply(view({ version: 3 })))
    await flushPromises()
    expect(chips().every((chip) => chip.attributes('disabled') === undefined)).toBe(true)
  })

  it('explains with the server detail when a pending card of this conversation cannot be opened', async () => {
    setPendingSummary(ownPending)
    const mounted = await mountChat(view({ version: 2 }), { pinia: stores() })
    await flushPromises()
    mocks.focus.mockRejectedValue(Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true, response: { status: 409, data: { detail: '这条对话已被其他窗口更新' } }
    }))
    mocks.get.mockResolvedValue(view({ version: 3 }))

    await mounted.get('[data-assistant-pending-summary] button').trigger('click')
    await flushPromises()

    expect(mocks.focus).toHaveBeenCalledWith('ast_card', 2, 'asc_one')
    expect(toast.error).toHaveBeenCalledWith('这条对话已被其他窗口更新')
  })
})

describe('SalesAssistantChat answer feedback', () => {
  it('offers 有用 / 没用 only under an answer that can be re-answered', async () => {
    const mounted = await mountChat(asked)
    expect(mounted.get('[data-assistant-feedback="useful"]').text()).toBe('有用')
    expect(mounted.get('[data-assistant-feedback="not_useful"]').text()).toBe('没用')
    mounted.unmount()
    wrapper = undefined

    const plain = await mountChat(view({ messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。')] }))
    expect(plain.find('[data-assistant-feedback]').exists()).toBe(false)
  })

  it('keeps re-answering in its own row: no second bar of 再答一次 / 更详细 / 更简短 under the answer', async () => {
    const mounted = await mountChat(asked)
    // The row is the one place that re-answers; the generic bar under an answer keeps only result-bound actions.
    expect(mounted.findAll('[aria-label="可用操作"]')).toHaveLength(0)
    expect(mounted.findAll('[data-assistant-reanswer]')).toHaveLength(1)
    expect(mounted.findAll('[data-assistant-reanswer] button').map((button) => button.text())).toContain('重新回答')
  })

  it('puts back the question behind a card answer on 编辑重问, not the option that was picked', async () => {
    const picked = { ...message('u2', '有效合同签约额', null, 'user' as const), reask_text: '本月业绩多少' }
    const state = view({
      version: 4,
      messages: [
        message('u1', '本月业绩多少', null, 'user'),
        answer('acm_ask:reply', '「业绩」按哪个口径？'),
        picked,
        answer('acm_card:reply', '按你确认的「有效合同签约额」计算。', reanswers),
      ],
    })
    const mounted = await mountChat(state)

    await mounted.get('[data-assistant-edit-reask]').trigger('click')
    await flushPromises()

    expect((mounted.get('textarea[aria-label="客户沟通内容"]').element as HTMLTextAreaElement).value).toBe('本月业绩多少')
  })

  it('records 有用 without reading the sharing preference', async () => {
    const mounted = await mountChat(asked)
    await mounted.get('[data-assistant-feedback="useful"]').trigger('click')
    await flushPromises()

    expect(mocks.recordFeedback).toHaveBeenCalledWith('acm_a', { conversation_id: 'asc_one', rating: 'useful', share_consent: false })
    expect(mocks.getPreferences).not.toHaveBeenCalled()
    expect(confirmDialog).not.toHaveBeenCalled()
    expect(toast.success).toHaveBeenCalledWith('已记下：有用')
  })

  it('asks before sharing on 没用 when the preference says to ask every time', async () => {
    mocks.getPreferences.mockResolvedValue({ role_text: '', answer_style_text: '', default_meanings: [], feedback_sharing: 'ask', updated_at: null })
    confirmDialog.mockResolvedValue(true)
    const mounted = await mountChat(asked)

    await mounted.get('[data-assistant-feedback="not_useful"]').trigger('click')
    await flushPromises()

    expect(confirmDialog).toHaveBeenCalledWith('把这段对话分享给团队，用于改进助手？', '分享这段对话', { confirmText: '分享', cancelText: '不分享' })
    expect(mocks.recordFeedback).toHaveBeenCalledWith('acm_a', { conversation_id: 'asc_one', rating: 'not_useful', share_consent: true })
    expect(toast.success).toHaveBeenCalledWith('已记下：没用')
  })

  it('keeps 没用 private when the rep answers 不分享 or the preference says never', async () => {
    mocks.getPreferences.mockResolvedValue({ role_text: '', answer_style_text: '', default_meanings: [], feedback_sharing: 'ask', updated_at: null })
    confirmDialog.mockResolvedValue(false)
    const mounted = await mountChat(asked)
    await mounted.get('[data-assistant-feedback="not_useful"]').trigger('click')
    await flushPromises()
    expect(mocks.recordFeedback).toHaveBeenLastCalledWith('acm_a', { conversation_id: 'asc_one', rating: 'not_useful', share_consent: false })

    mocks.getPreferences.mockResolvedValue({ role_text: '', answer_style_text: '', default_meanings: [], feedback_sharing: 'never', updated_at: null })
    confirmDialog.mockClear()
    await mounted.get('[data-assistant-feedback="not_useful"]').trigger('click')
    await flushPromises()
    expect(confirmDialog).not.toHaveBeenCalled()
    expect(mocks.recordFeedback).toHaveBeenLastCalledWith('acm_a', { conversation_id: 'asc_one', rating: 'not_useful', share_consent: false })
  })
})

describe('SalesAssistantChat turn trace', () => {
  it('opens 这一轮的记录 for that answer and reads its trace in the same conversation', async () => {
    const recorded: EntryTrace = {
      entry_id: 'acm_a', outcome: 'answer', outcome_reason: null, created_time: '2026-10-23T14:00:05', elapsed_ms: 4200,
      attempts: 1, invalid_steps: 0,
      steps: [{
        step: 1, title: '查询回款记录', status: 'COMPLETED', description: null, elapsed_ms: 4200, model_ms: 1200, tool_ms: 3000,
        rejected: false, calls: [],
        model_calls: [{ stage: 'nominate', model: 'glm-4.6', duration_ms: 1200, result: 'success', code: null }],
      }],
      previous: [],
    }
    mocks.getEntryTrace.mockResolvedValue(recorded)
    const mounted = await mountChat(asked)

    await mounted.get('[data-assistant-open-trace]').trigger('click')
    await flushPromises()

    expect(mocks.getEntryTrace).toHaveBeenCalledWith('acm_a', 'asc_one')
    const sheet = new DOMWrapper(document.body).get('[data-assistant-trace-sheet]')
    expect(sheet.text()).toContain('这一轮的记录')
    expect(sheet.text()).toContain('1 步 · 4.2s')
    expect(sheet.text()).toContain('模型调用 1 次')
    expect(sheet.text()).toContain('第 1 步 · glm-4.6 · 1.2s · 成功')
  })
})
