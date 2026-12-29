import { mount, type DOMWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import AssistantContextIndicator from '../AssistantContextIndicator.vue'
import AssistantPendingSummary from '../AssistantPendingSummary.vue'
import AssistantQuickQuestions, { type AssistantQuickQuestion } from '../AssistantQuickQuestions.vue'
import AssistantWaitingHint from '../AssistantWaitingHint.vue'
import type { PendingSummary } from '@/schemas/assistantConversations'

const mounted: VueWrapper[] = []
const render = (component: Parameters<typeof mount>[0], options: Parameters<typeof mount>[1] = {}): VueWrapper => {
  const wrapper = mount(component, options)
  mounted.push(wrapper)
  return wrapper
}

const chipAt = (wrapper: VueWrapper, index: number): DOMWrapper<Element> => {
  const chip = wrapper.findAll('button')[index]
  if (chip === undefined) throw new Error(`chip ${index} not rendered`)
  return chip
}

afterEach(() => {
  while (mounted.length > 0) mounted.pop()?.unmount()
})

describe('AssistantQuickQuestions', () => {
  const items: AssistantQuickQuestion[] = [
    { key: 'read', label: '云杉科技最近三次跟进聊了什么', write: false, kind: 'send' },
    { key: 'write', label: '记一条今天的沟通', write: true, kind: 'send' },
    { key: 'fill', label: '改时间', write: false, kind: 'fill' },
    { key: 'fourth', label: '本月回款率多少', write: false, kind: 'send' },
  ]

  const tooltipStubs = {
    TooltipProvider: { template: '<slot />' },
    Tooltip: { template: '<span data-testid="tooltip-root"><slot /></span>' },
    TooltipTrigger: { template: '<slot />' },
    TooltipContent: { template: '<span data-testid="tooltip-content"><slot /></span>' },
  }

  it('shows at most three chips and explains only the write one via Tooltip without native title', () => {
    const wrapper = render(AssistantQuickQuestions, {
      props: { items, disabled: false },
      global: { stubs: tooltipStubs },
    })

    const row = wrapper.get('[data-assistant-quick-questions]')
    expect(row.attributes('aria-label')).toBe('快捷提问')
    expect(row.text()).toContain('试试')

    const chips = wrapper.findAll('button')
    expect(chips.map(chip => chip.text())).toEqual([
      '云杉科技最近三次跟进聊了什么', '记一条今天的沟通', '改时间'
    ])
    expect(chips.every(chip => chip.attributes('title') === undefined)).toBe(true)
    // 只有会触发写入的快捷提问挂「会先出确认卡」的 Tooltip 说明
    const tooltips = wrapper.findAll('[data-testid="tooltip-content"]')
    expect(tooltips.map(node => node.text())).toEqual(['会先出确认卡'])
    expect(chips.map(chip => chip.find('.bg-brand').exists())).toEqual([false, true, false])
  })

  it('emits the picked question and respects disabled', async () => {
    const wrapper = render(AssistantQuickQuestions, { props: { items, disabled: false } })

    await chipAt(wrapper, 2).trigger('click')
    expect(wrapper.emitted('pick')).toEqual([[{ key: 'fill', label: '改时间', write: false, kind: 'fill' }]])

    await wrapper.setProps({ disabled: true })
    expect(wrapper.findAll('button').every(chip => chip.attributes('disabled') !== undefined)).toBe(true)
  })

  it('renders a cancel chip like a send chip and emits it unchanged', async () => {
    const cancelItem: AssistantQuickQuestion = { key: 'cancel', label: '取消这条', write: false, kind: 'cancel' }
    const wrapper = render(AssistantQuickQuestions, { props: { items: [cancelItem], disabled: false } })

    const chip = wrapper.get('button')
    expect(chip.text()).toBe('取消这条')
    expect(chip.attributes('title')).toBeUndefined()

    await chip.trigger('click')
    expect(wrapper.emitted('pick')).toEqual([[cancelItem]])
  })
})

describe('AssistantContextIndicator', () => {
  const tooltipStubs = {
    TooltipProvider: { template: '<slot />' },
    Tooltip: { template: '<span data-testid="tooltip-root"><slot /></span>' },
    TooltipTrigger: { template: '<slot />' },
    TooltipContent: { template: '<span data-testid="tooltip-content"><slot /></span>' },
  }

  it('shows the current record with its full name in Tooltip (no native title) and lets the user drop it', async () => {
    const wrapper = render(AssistantContextIndicator, {
      props: { label: '当前：云杉科技（上海）有限公司华东区分公司' },
      global: { stubs: tooltipStubs },
    })

    const chip = wrapper.get('[data-assistant-context-indicator]')
    expect(chip.text()).toContain('当前：云杉科技')
    expect(chip.find('[title]').exists()).toBe(false)
    expect(chip.get('[data-testid="tooltip-content"]').text()).toBe('当前：云杉科技（上海）有限公司华东区分公司')

    await chip.get('button').trigger('click')
    expect(wrapper.emitted('remove')).toEqual([[]])
  })
})

describe('AssistantPendingSummary', () => {
  const summary = (overrides: Partial<PendingSummary> = {}): PendingSummary => ({
    total: 4, confirm: 2, supplement: 1, reconcile: 1, items: [], ...overrides
  })

  it('renders nothing without a summary or without pending work', async () => {
    const wrapper = render(AssistantPendingSummary, { props: { summary: null, disabled: false } })
    expect(wrapper.find('[data-assistant-pending-summary]').exists()).toBe(false)

    await wrapper.setProps({ summary: summary({ total: 0, confirm: 0, supplement: 0, reconcile: 0 }) })
    expect(wrapper.find('[data-assistant-pending-summary]').exists()).toBe(false)
  })

  it('lists only the non-zero counters and opens the matching scope', async () => {
    const wrapper = render(AssistantPendingSummary, { props: { summary: summary({ total: 3, confirm: 2, supplement: 0, reconcile: 1 }), disabled: false } })

    const row = wrapper.get('[data-assistant-pending-summary]')
    expect(row.attributes('aria-label')).toBe('待处理')
    expect(row.text()).toContain('待处理 3：')
    expect(row.text()).not.toContain('待补充')

    const buttons = wrapper.findAll('button')
    expect(buttons.map(button => button.text())).toEqual(['待确认 2', '待核对 1', '查看'])
    await buttons[0]?.trigger('click')
    await buttons[2]?.trigger('click')
    expect(wrapper.emitted('open')).toEqual([['confirm'], ['all']])
  })

  it('keeps every button inert while disabled', async () => {
    const wrapper = render(AssistantPendingSummary, { props: { summary: summary(), disabled: true } })

    const buttons = wrapper.get('[data-assistant-pending-summary]').findAll('button')
    expect(buttons).toHaveLength(4)
    for (const button of buttons) await button.trigger('click')
    expect(buttons.every(button => button.attributes('disabled') !== undefined)).toBe(true)
    expect(wrapper.emitted('open')).toBeUndefined()
  })
})

describe('AssistantWaitingHint', () => {
  it('keeps the waiting text visible as a status and offers the way to the card', async () => {
    const wrapper = render(AssistantWaitingHint, {
      props: { text: '有 1 条跟进等你确认。期间可以继续问只读的问题。' }
    })

    const hint = wrapper.get('[data-assistant-waiting-hint]')
    expect(hint.attributes('role')).toBe('status')
    expect(hint.text()).toContain('有 1 条跟进等你确认')
    expect(hint.text()).toContain('去确认')

    await hint.get('button').trigger('click')
    expect(wrapper.emitted('go')).toEqual([[]])
  })
})
