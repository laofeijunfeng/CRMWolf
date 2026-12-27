import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConversationList, ConversationSummary } from '@/schemas/assistantConversations'

const apiMocks = vi.hoisted(() => ({
  listConversations: vi.fn(),
}))

vi.mock('@/api/assistantConversations', () => ({
  assistantConversationsApi: apiMocks,
}))

import AssistantHistoryPopover from '../AssistantHistoryPopover.vue'

const item = (overrides: Partial<ConversationSummary> = {}): ConversationSummary => ({
  public_id: 'asc_1',
  title: null,
  preview: '',
  last_active_time: '2026-12-18T09:30:00',
  version: 1,
  pending: { confirm: 0, supplement: 0, reconcile: 0 },
  ...overrides,
})

const page = (items: ConversationSummary[], nextCursor: string | null = null): ConversationList => ({
  items, next_cursor: nextCursor
})

let wrapper: VueWrapper | undefined

const mountPopover = async (props: { open?: boolean; currentId?: string | null } = {}): Promise<VueWrapper> => {
  wrapper = mount(AssistantHistoryPopover, {
    props: { open: props.open ?? true, currentId: props.currentId ?? null },
    slots: { trigger: '<button type="button" data-testid="history-trigger">历史会话</button>' },
    attachTo: document.body,
  })
  await flushPromises()
  return wrapper
}

const body = (): string => document.body.textContent ?? ''

const groupLabels = (): string[] => Array.from(document.body.querySelectorAll('[role="group"]')).map(group => (
  group.querySelector(':scope > div')?.textContent?.trim() ?? ''
))

const options = (): HTMLButtonElement[] => Array.from(document.body.querySelectorAll<HTMLButtonElement>('[role="option"]'))

/** 每行由「标题 / 摘要」文字块和右侧时间组成，按空格拼起来读。 */
const optionTexts = (): string[] => options().map((row) => {
  const [textBlock, time] = Array.from(row.children)
  const lines = textBlock === undefined ? [] : Array.from(textBlock.children).map(line => line.textContent?.trim() ?? '')
  return [...lines, time?.textContent?.trim() ?? ''].filter(text => text !== '').join(' ')
})

const hasButton = (label: string): boolean => Array.from(document.body.querySelectorAll('button'))
  .some(button => button.textContent?.trim() === label)

const getButton = (label: string): HTMLButtonElement => {
  const button = Array.from(document.body.querySelectorAll<HTMLButtonElement>('button'))
    .find(candidate => candidate.textContent?.trim() === label)
  if (button === undefined) throw new Error(`button not rendered: ${label}`)
  return button
}

const getSearchInput = (): HTMLInputElement => {
  const input = document.body.querySelector<HTMLInputElement>('input[type="search"]')
  if (input === null) throw new Error('search input not rendered')
  return input
}

beforeEach(() => {
  vi.clearAllMocks()
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
  vi.useRealTimers()
})

describe('AssistantHistoryPopover', () => {
  it('groups conversations by activity, shows the right time and highlights the current one', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 18, 10, 0, 0))
    apiMocks.listConversations.mockResolvedValue(page([
      item({ public_id: 'asc_today', title: '今天的会话', preview: '今天说过的话', last_active_time: '2026-12-18T09:30:00' }),
      item({ public_id: 'asc_yesterday', title: '昨天的会话', last_active_time: '2026-12-17T22:10:00' }),
      item({ public_id: 'asc_week', title: '', preview: '本周早些时候的摘要', last_active_time: '2026-12-14T08:00:00' }),
      item({ public_id: 'asc_older', title: null, preview: '', last_active_time: '2026-11-28T08:00:00' }),
    ]))

    await mountPopover({ currentId: 'asc_week' })

    expect(apiMocks.listConversations).toHaveBeenCalledWith({ q: '', cursor: null })
    expect(groupLabels()).toEqual(['今天', '昨天', '最近 7 天', '更早'])
    // 标题为空时回退到摘要；两者都没有时显示「新会话」。
    expect(optionTexts()).toEqual([
      '今天的会话 今天说过的话 09:30',
      '昨天的会话 昨天',
      '本周早些时候的摘要 12-14',
      '新会话 11-28',
    ])
    expect(options().map(row => row.getAttribute('aria-selected'))).toEqual(['false', 'false', 'true', 'false'])
    expect(document.body.querySelector('[role="listbox"]')?.getAttribute('aria-label')).toBe('历史会话')
    expect(hasButton('显示更多会话')).toBe(false)
  })

  it('searches once per paused keystroke and tells an unmatched search from an empty history', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    apiMocks.listConversations.mockResolvedValue(page([]))

    await mountPopover()
    expect(body()).toContain('还没有其他会话')

    await new DOMWrapper(getSearchInput()).setValue('云')
    await new DOMWrapper(getSearchInput()).setValue('云杉')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()

    expect(apiMocks.listConversations).toHaveBeenCalledTimes(2)
    expect(apiMocks.listConversations).toHaveBeenLastCalledWith({ q: '云杉', cursor: null })
    expect(body()).toContain('没有找到相关的会话')
  })

  it('shows a loading state until the first page arrives', async () => {
    // This project targets ES2020, so Promise.withResolvers is not available.
    apiMocks.listConversations.mockReturnValue(new Promise<ConversationList>(() => undefined))

    await mountPopover()

    expect(body()).toContain('正在加载…')
    expect(options()).toHaveLength(0)
  })

  it('appends the next page and drops the pager once the cursor is exhausted', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 18, 10, 0, 0))
    apiMocks.listConversations
      .mockResolvedValueOnce(page([item({ public_id: 'asc_1', title: '第一条' })], 'cursor-2'))
      .mockResolvedValueOnce(page([item({ public_id: 'asc_2', title: '第二条', last_active_time: '2026-12-17T08:00:00' })]))
    await mountPopover()
    expect(hasButton('显示更多会话')).toBe(true)

    await new DOMWrapper(getButton('显示更多会话')).trigger('click')
    await flushPromises()

    expect(apiMocks.listConversations).toHaveBeenLastCalledWith({ q: '', cursor: 'cursor-2' })
    expect(optionTexts()).toEqual(['第一条 09:30', '第二条 昨天'])
    expect(hasButton('显示更多会话')).toBe(false)
  })

  it('offers a retry when the list cannot be loaded', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 18, 10, 0, 0))
    apiMocks.listConversations
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(page([item({ title: '重试后的会话' })]))
    await mountPopover()
    expect(body()).toContain('会话加载失败')

    await new DOMWrapper(getButton('重试')).trigger('click')
    await flushPromises()

    expect(optionTexts()).toEqual(['重试后的会话 09:30'])
  })

  it('selects a conversation and closes', async () => {
    apiMocks.listConversations.mockResolvedValue(page([item({ public_id: 'asc_1', title: '云杉科技跟进' })]))
    const mounted = await mountPopover()

    const first = options()[0]
    if (first === undefined) throw new Error('conversation not rendered')
    await new DOMWrapper(first).trigger('click')

    expect(mounted.emitted('select')).toEqual([['asc_1']])
    expect(mounted.emitted('update:open')).toEqual([[false]])
  })

  it('lets the trigger open it, closes on Escape and hands focus back to the trigger', async () => {
    apiMocks.listConversations.mockResolvedValue(page([item({ title: '云杉科技跟进' })]))
    const mounted = await mountPopover({ open: false })
    const trigger = mounted.get('[data-testid="history-trigger"]')

    await trigger.trigger('click')
    expect(mounted.emitted('update:open')).toEqual([[true]])

    await mounted.setProps({ open: true })
    await flushPromises()
    const dialog = document.body.querySelector('[role="dialog"]')
    expect(trigger.attributes('aria-expanded')).toBe('true')

    await new DOMWrapper(dialog).trigger('keydown', { key: 'Escape' })
    await flushPromises()
    const openUpdates = mounted.emitted('update:open')
    expect(openUpdates?.[openUpdates.length - 1]).toEqual([false])

    // 受控开关：宿主把 open 置回 false 后浮层卸载，焦点回到触发按钮。
    await mounted.setProps({ open: false })
    await flushPromises()

    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(document.activeElement).toBe(trigger.element)
  })
})
