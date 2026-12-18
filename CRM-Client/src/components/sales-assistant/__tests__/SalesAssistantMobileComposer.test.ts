import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApiModule from '@/api/assistant'
import type * as AssistantSettingsModule from '@/api/assistantSettings'
import type * as AssistantConversationsModule from '@/api/assistantConversations'

const openConversation = vi.hoisted(() => vi.fn())
const conversationText = vi.hoisted(() => vi.fn())
const pendingDrafts = vi.hoisted(() => vi.fn())
const submitInputStream = vi.hoisted(() => vi.fn())
const reconcileTask = vi.hoisted(() => vi.fn())
const pendingSummary = vi.hoisted(() => vi.fn())
const listSavedQuestions = vi.hoisted(() => vi.fn())

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation,
    conversationText,
    pendingDrafts,
    getConversation: vi.fn(),
    resumeConversation: vi.fn(),
    reconcileTask,
  },
  submitInputStream,
}))
// The conversation frame (top bar, pending line) reads these; nothing here needs the network.
vi.mock('@/api/assistantConversations', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantConversationsModule>()
  return { assistantConversationsApi: { ...actual.assistantConversationsApi, pendingSummary } }
})
vi.mock('@/api/assistantSettings', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantSettingsModule>()
  return { assistantSettingsApi: { ...actual.assistantSettingsApi, listSavedQuestions } }
})

import SalesAssistantChat from '../SalesAssistantChat.vue'
import type { AssistantTaskView, ConversationView } from '@/schemas/assistant-contracts'
import { useHeaderStore } from '@/stores/header'

const baseView = (overrides: Partial<ConversationView> = {}): ConversationView => ({
  public_id: 'asc_mobile_1',
  version: 1,
  focused_task: null,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: null,
  messages: [],
  ...overrides,
})

const mockMobileMatchMedia = (matches: boolean): void => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query === '(max-width: 767px)' ? matches : false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}

let wrapper: VueWrapper | undefined
const originalMatchMedia = window.matchMedia

const mountChat = async (view: ConversationView = baseView(), mobile = true): Promise<VueWrapper> => {
  mockMobileMatchMedia(mobile)
  wrapper?.unmount()
  const pinia = createPinia()
  setActivePinia(pinia)
  openConversation.mockResolvedValue(view)
  const mounted = mount(SalesAssistantChat, {
    attachTo: document.body,
    global: { plugins: [pinia] },
  })
  wrapper = mounted
  await flushPromises()
  return mounted
}

beforeEach(() => {
  for (const mock of [openConversation, conversationText, pendingDrafts, submitInputStream, reconcileTask]) mock.mockReset()
  pendingDrafts.mockResolvedValue([])
  pendingSummary.mockResolvedValue({ total: 0, confirm: 0, supplement: 0, reconcile: 0, items: [] })
  listSavedQuestions.mockResolvedValue([])
  // An unknown result stays unknown for the whole test: the reconcile check never answers.
  reconcileTask.mockImplementation(() => new Promise(() => undefined))
  localStorage.clear()
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  localStorage.clear()
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: originalMatchMedia,
  })
})

describe('SalesAssistantChat mobile composer states', () => {
  it('shows one short line on the idle pill instead of the contextual placeholder', async () => {
    const mounted = await mountChat()
    expect(mounted.get('[data-assistant-mobile-expand]').text()).toBe('说一句话或打字…')
  })

  it('toggles collapsed pill and expanded sheet, syncs mobileBottomNavHidden, and preserves draft', async () => {
    const mounted = await mountChat()
    const headerStore = useHeaderStore()

    expect(mounted.find('[data-assistant-mobile-composer="pill"]').exists()).toBe(true)
    expect(mounted.find('[data-assistant-voice-reserved]').exists()).toBe(false)
    expect(headerStore.mobileBottomNavHidden).toBe(false)

    await mounted.get('[data-assistant-mobile-expand]').trigger('click')
    await flushPromises()
    expect(mounted.find('[data-assistant-mobile-composer="sheet"]').exists()).toBe(true)
    expect(headerStore.mobileBottomNavHidden).toBe(true)
    expect(mounted.find('[data-assistant-voice-reserved]').exists()).toBe(false)

    const textarea = mounted.get('textarea')
    await textarea.setValue('和星辰智造确认二期预算')
    await mounted.get('[data-assistant-mobile-collapse]').trigger('click')
    await flushPromises()

    expect(headerStore.mobileBottomNavHidden).toBe(false)
    expect(mounted.find('[data-assistant-mobile-composer="draft"]').exists()).toBe(true)
    expect(mounted.get('[data-assistant-mobile-expand]').text()).toContain('[草稿]')
    expect(mounted.get('[data-assistant-mobile-expand]').text()).toContain('和星辰智造确认二期预算')
    expect((mounted.get('[data-assistant-mobile-send]').element as HTMLButtonElement).disabled).toBe(false)

    await mounted.get('[data-assistant-mobile-expand]').trigger('click')
    await flushPromises()
    expect(headerStore.mobileBottomNavHidden).toBe(true)
    mounted.unmount()
    wrapper = undefined
    expect(headerStore.mobileBottomNavHidden).toBe(false)
  })

  it('auto-expands without forcing focus on direct image upload and shows attachment badge when collapsed', async () => {
    const mounted = await mountChat()
    const input = mounted.get('input[type="file"]').element as HTMLInputElement
    const file = new File([new Uint8Array([137, 80, 78, 71])], 'visit.png', { type: 'image/png' })
    Object.defineProperty(input, 'files', { value: [file], configurable: true })

    await mounted.get('input[type="file"]').trigger('change')
    await flushPromises()

    expect(mounted.find('[data-assistant-mobile-composer="sheet"]').exists()).toBe(true)
    expect(document.activeElement).not.toBe(mounted.get('textarea').element)

    await mounted.get('[data-assistant-mobile-collapse]').trigger('click')
    await flushPromises()

    expect(mounted.find('[data-assistant-mobile-composer="draft"]').exists()).toBe(true)
    expect(mounted.get('[data-assistant-mobile-attachment-badge]').text()).toBe('1')
    expect((mounted.get('[data-assistant-mobile-send]').element as HTMLButtonElement).disabled).toBe(false)
  })

  it('shows the idle pill, not a locked one, while a two-choice card is pending, and opens the composer', async () => {
    const pendingView = baseView({
      version: 3,
      pending_choice: {
        entry_id: 'entry-1',
        prompt: '请选择要继续的任务',
      },
    })

    const mounted = await mountChat(pendingView)
    expect(mounted.find('[data-assistant-mobile-composer="pill"]').exists()).toBe(true)
    expect(mounted.find('[data-assistant-mobile-composer="locked"]').exists()).toBe(false)
    expect(mounted.text()).not.toContain('暂不可输入')

    await mounted.get('[data-assistant-mobile-expand]').trigger('click')
    await flushPromises()
    expect(mounted.find('[data-assistant-mobile-composer="sheet"]').exists()).toBe(true)
    expect((mounted.get('textarea').element as HTMLTextAreaElement).disabled).toBe(false)
  })

  it('locks the pill only while the previous save is being reconciled, and keeps bottom nav visible', async () => {
    const unconfirmed: AssistantTaskView = {
      public_id: 'ast_unconfirmed', status: 'ACTIVE', goal: '记录客户沟通', task_kind: 'customer_activity',
      draft: { customer: { status: 'MISSING' }, content: { status: 'MISSING' }, next_action: { status: 'MISSING' }, next_follow_time: { status: 'MISSING' } },
      committed: [], budget_steps: 1, budget_max_steps: 10, version: 2,
      processing_turn_id: null, processing_turn_status: null, reprocess_turn_id: null, waiting: null, reconciliation_required: true,
    }
    const mounted = await mountChat(baseView({ version: 2, focused_task: unconfirmed }))

    const pill = mounted.get('[data-assistant-mobile-composer="locked"][data-assistant-mobile-lock="reconcile"]')
    expect(pill.get('[data-assistant-reconcile-lock]').text()).toBe('正在核对上一条保存结果，暂不可输入')
    expect(mounted.find('[data-assistant-mobile-expand]').exists()).toBe(false)
    expect(useHeaderStore().mobileBottomNavHidden).toBe(false)
  })

  it('auto-collapses to processing pill and restores bottom nav when sending', async () => {
    conversationText.mockImplementation(() => new Promise<never>(() => undefined))
    const mounted = await mountChat()
    const headerStore = useHeaderStore()

    await mounted.get('[data-assistant-mobile-expand]').trigger('click')
    await flushPromises()
    expect(headerStore.mobileBottomNavHidden).toBe(true)

    await mounted.get('textarea').setValue('记录今天电话沟通')
    await mounted.get('textarea').trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(mounted.find('[data-assistant-mobile-composer="locked"][data-assistant-mobile-lock="processing"]').exists()).toBe(true)
    expect(headerStore.mobileBottomNavHidden).toBe(false)
  })

  it('leaves the live process card as the only spinner while the processing pill keeps its label', async () => {
    conversationText.mockResolvedValueOnce({
      conversation: baseView({
        version: 2,
        focused_task: {
          public_id: 'ast_mobile_1', status: 'ACTIVE', goal: '记录客户沟通', task_kind: 'customer_activity',
          draft: {
            customer: { status: 'MISSING' }, content: { status: 'MISSING' },
            next_action: { status: 'MISSING' }, next_follow_time: { status: 'MISSING' },
          },
          committed: [], budget_steps: 1, budget_max_steps: 10, version: 1,
          processing_turn_id: 'atn_mobile_1', processing_turn_status: 'RUNNING', reprocess_turn_id: null, waiting: null,
        },
      }),
      submission: { task_public_id: 'ast_mobile_1', turn_id: 'atn_mobile_1', input: { kind: 'text', text: '记录今天电话沟通' } },
    })
    submitInputStream.mockImplementation(
      (_taskId: string, _req: unknown, callbacks: AssistantApiModule.SubmitStreamHandlers) => new Promise<never>(() => {
        callbacks.onAccepted?.('atn_mobile_1', 1)
        callbacks.onStage({ stage: 'classify', phase: 'start', seq: 2 })
      }),
    )
    const mounted = await mountChat()

    await mounted.get('[data-assistant-mobile-expand]').trigger('click')
    await mounted.get('textarea').setValue('记录今天电话沟通')
    await mounted.get('textarea').trigger('keydown', { key: 'Enter' })
    await flushPromises()

    expect(mounted.find('section[aria-label="执行过程"] .animate-spin').exists()).toBe(true)
    const pill = mounted.get('[data-assistant-mobile-composer="locked"][data-assistant-mobile-lock="processing"]')
    expect(pill.find('.animate-spin').exists()).toBe(false)
    expect(pill.get('[role="status"]').text()).not.toBe('')
  })

  it('keeps desktop composer expanded with no voice reserved button at >= 768px', async () => {
    const mounted = await mountChat(baseView(), false)
    expect(mounted.find('[data-assistant-mobile-composer]').exists()).toBe(false)
    expect(mounted.find('.assistant-composer').exists()).toBe(true)
    expect(mounted.find('.assistant-composer--mobile-sheet').exists()).toBe(false)
    expect(mounted.find('[data-assistant-voice-reserved]').exists()).toBe(false)
  })

  it('updates --mobile-keyboard-inset and keyboard-open class on visualViewport resize and scroll', async () => {
    const originalVisualViewport = window.visualViewport
    const originalInnerHeight = window.innerHeight
    const listeners = new Map<string, Set<EventListener>>()
    const fakeViewport = {
      height: 812,
      offsetTop: 0,
      addEventListener: vi.fn((type: string, cb: EventListener) => {
        if (!listeners.has(type)) listeners.set(type, new Set())
        listeners.get(type)?.add(cb)
      }),
      removeEventListener: vi.fn((type: string, cb: EventListener) => {
        listeners.get(type)?.delete(cb)
      }),
    }

    Object.defineProperty(window, 'innerHeight', { writable: true, configurable: true, value: 812 })
    Object.defineProperty(window, 'visualViewport', { writable: true, configurable: true, value: fakeViewport })

    try {
      const mounted = await mountChat()
      await mounted.get('[data-assistant-mobile-expand]').trigger('click')
      await flushPromises()

      const sheet = mounted.get('.assistant-composer--mobile-sheet')
      expect((sheet.element as HTMLElement).style.getPropertyValue('--mobile-keyboard-inset')).toBe('0px')
      expect(sheet.classes()).not.toContain('assistant-composer--keyboard-open')

      fakeViewport.height = 512
      fakeViewport.offsetTop = 20
      for (const cb of listeners.get('resize') ?? []) cb(new Event('resize'))
      await flushPromises()

      expect((sheet.element as HTMLElement).style.getPropertyValue('--mobile-keyboard-inset')).toBe('280px')
      expect(sheet.classes()).toContain('assistant-composer--keyboard-open')

      fakeViewport.offsetTop = 0
      for (const cb of listeners.get('scroll') ?? []) cb(new Event('scroll'))
      await flushPromises()

      expect((sheet.element as HTMLElement).style.getPropertyValue('--mobile-keyboard-inset')).toBe('300px')

      fakeViewport.height = 812
      for (const cb of listeners.get('resize') ?? []) cb(new Event('resize'))
      await flushPromises()

      expect((sheet.element as HTMLElement).style.getPropertyValue('--mobile-keyboard-inset')).toBe('0px')
      expect(sheet.classes()).not.toContain('assistant-composer--keyboard-open')
    } finally {
      Object.defineProperty(window, 'visualViewport', { writable: true, configurable: true, value: originalVisualViewport })
      Object.defineProperty(window, 'innerHeight', { writable: true, configurable: true, value: originalInnerHeight })
    }
  })
})
