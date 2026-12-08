import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApiModule from '@/api/assistant'

const openConversation = vi.hoisted(() => vi.fn())
const conversationText = vi.hoisted(() => vi.fn())
const pendingDrafts = vi.hoisted(() => vi.fn())
const submitInputStream = vi.hoisted(() => vi.fn())

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation,
    conversationText,
    pendingDrafts,
    getConversation: vi.fn(),
    resumeConversation: vi.fn(),
    stopTurn: vi.fn(),
  },
  submitInputStream,
}))

import SalesAssistantChat from '../SalesAssistantChat.vue'
import type { AssistantTaskView, ConversationView } from '@/schemas/assistant-contracts'

const baseView: ConversationView = {
  public_id: 'asc_scroll_1',
  version: 1,
  focused_task: null,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: null,
  messages: [],
}

const streamingTask: AssistantTaskView = {
  public_id: 'ast_scroll_1',
  status: 'ACTIVE',
  goal: '整理沟通纪要',
  task_kind: 'customer_activity',
  draft: {
    customer: { status: 'MISSING' },
    content: { status: 'MISSING' },
    next_action: { status: 'MISSING' },
    next_follow_time: { status: 'MISSING' },
  },
  committed: [],
  budget_steps: 1,
  budget_max_steps: 10,
  version: 2,
  processing_turn_id: 'atn_scroll_1',
  processing_turn_status: 'RUNNING',
  reprocess_turn_id: null,
  waiting: null,
}

let wrapper: VueWrapper | undefined

beforeEach(() => {
  for (const mock of [openConversation, conversationText, pendingDrafts, submitInputStream]) mock.mockReset()
  pendingDrafts.mockResolvedValue([])
  openConversation.mockResolvedValue(baseView)
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

describe('SalesAssistant scroll container containment (CRM-189)', () => {
  it('contains positioned descendants inside the inner message scroller and prevents root vertical scrolling', async () => {
    const mounted = mount(SalesAssistantChat)
    wrapper = mounted
    await flushPromises()

    expect(mounted.classes()).toContain('overflow-hidden')
    expect(mounted.classes()).not.toContain('overflow-x-hidden')

    const scroller = mounted.find('.overflow-y-auto')
    expect(scroller.exists()).toBe(true)
    expect(scroller.classes()).toContain('relative')
    expect(scroller.classes()).toContain('min-h-0')
    expect(scroller.classes()).toContain('flex-1')

    const composer = mounted.get('textarea').element.closest('.assistant-composer')
    expect(composer?.classList.contains('shrink-0')).toBe(true)
  })

  it('keeps the streaming status bar non-shrinking above the composer', async () => {
    conversationText.mockResolvedValueOnce({
      conversation: { ...baseView, version: 2, focused_task: streamingTask },
      submission: { task_public_id: 'ast_scroll_1', turn_id: 'atn_scroll_1', input: { kind: 'text', text: '测试流式' } },
    })
    submitInputStream.mockImplementation(
      (_taskId: string, _req: unknown, callbacks: AssistantApiModule.SubmitStreamHandlers, options?: { signal?: AbortSignal }) =>
        new Promise<void>((resolve) => {
          callbacks.onAccepted?.('atn_scroll_1', 1)
          callbacks.onTextDelta?.({ turn_id: 'atn_scroll_1', delta: '流式输出中', seq: 2 })
          options?.signal?.addEventListener('abort', () => resolve(), { once: true })
        }),
    )

    const mounted = mount(SalesAssistantChat)
    wrapper = mounted
    await flushPromises()

    await mounted.get('textarea').setValue('测试流式')
    await mounted.get('button[aria-label="发送"]').trigger('click')
    await flushPromises()

    const streamingBar = mounted.get('[data-assistant-streaming-bar]')
    expect(streamingBar.classes()).toContain('shrink-0')
  })
})
