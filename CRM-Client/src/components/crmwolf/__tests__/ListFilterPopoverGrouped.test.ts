import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import ListFilterPopover from '../ListFilterPopover.vue'
import type { ListFieldGroupMeta } from '../listFieldCatalog'
import type { ListFilterCondition, ListFilterField } from '../listFilterTypes'

class ResizeObserverStub {
  observe(): void { return undefined }
  unobserve(): void { return undefined }
  disconnect(): void { return undefined }
}

const attached: VueWrapper[] = []

const fieldGroups: readonly ListFieldGroupMeta[] = [
  { key: 'basic', label: '基础信息', accent: 'neutral' },
  { key: 'touchpoint', label: '触达热度', accent: 'blue' },
]

const fields: ListFilterField[] = [
  { key: 'account_name', label: '客户名称', type: 'text', group: 'basic' },
  {
    key: 'days_since_last_touchpoint',
    label: '未触达天数',
    type: 'number',
    group: 'touchpoint',
    operators: ['gte', 'lte', 'between', 'is_empty', 'is_not_empty'],
    presets: [
      { label: '超过 30 天', op: 'gte', value: 30 },
      { label: '从未触达', op: 'is_empty', value: null },
    ],
    hint: '按最近一次客户活动距今天数计算',
  },
]

async function openFilterPopover(wrapper: VueWrapper): Promise<void> {
  const trigger = wrapper.findAll('button').find((button) => (
    button.text().includes('筛选') || (button.attributes('aria-label')?.includes('筛选') ?? false)
  ))
  if (trigger === undefined) throw new Error('Filter popover trigger not found')
  await trigger.trigger('click')
  await flushPromises()
  await nextTick()
}

function fieldButton(label: string): HTMLButtonElement {
  const button = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.filter-field-button'))
    .find((node) => node.textContent?.includes(label) === true)
  if (button === undefined) throw new Error(`Filter field not found: ${label}`)
  return button
}

describe('ListFilterPopover grouped mode', () => {
  beforeAll(() => {
    vi.stubGlobal('CSS', { escape: (value: string) => value.replace(/["\\]/g, '\\$&') })
    vi.stubGlobal('matchMedia', vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })))
  })

  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  })

  afterEach(() => {
    while (attached.length > 0) attached.pop()?.unmount()
  })

  it('keeps flat mode DOM free of grouped pane, search, and grouped footer when fieldGroups is omitted', async () => {
    const wrapper = mount(ListFilterPopover, {
      props: { fields, modelValue: [] },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openFilterPopover(wrapper)
    expect(document.body.querySelector('.filter-field-grouped-pane')).toBeNull()
    expect(document.body.querySelector('.filter-group')).toBeNull()
    expect(document.body.querySelector('[data-testid="list-filter-footer"]')).toBeNull()
  })

  it('renders grouped sections with CSS token accents, supports preset chips and hint, and applies draft only on submit', async () => {
    const wrapper = mount(ListFilterPopover, {
      props: { fields, fieldGroups, modelValue: [] },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openFilterPopover(wrapper)

    const bars = Array.from(document.body.querySelectorAll<HTMLElement>('.filter-group-bar'))
    expect(bars).toHaveLength(2)
    expect(bars[0]?.getAttribute('style')).toContain('hsl(var(--muted-foreground))')
    expect(bars[1]?.getAttribute('style')).toContain('hsl(var(--brand))')

    // Click 未触达天数 to open number editor with preset chips and hint
    fieldButton('未触达天数').click()
    await nextTick()

    expect(document.body.querySelector('.filter-field-hint')?.textContent?.trim()).toBe('按最近一次客户活动距今天数计算')
    const presetChip = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.filter-preset-chip'))
      .find((btn) => btn.textContent?.trim() === '超过 30 天')
    if (presetChip === undefined) throw new Error('Preset chip not found')
    presetChip.click()
    await nextTick()

    // Draft mode: does not emit apply until 应用筛选 is clicked
    expect(wrapper.emitted('apply')).toBeUndefined()
    expect(document.body.querySelector('.filter-group-enabled')?.textContent?.trim()).toBe('1 已启用')

    const applyButton = document.body.querySelector<HTMLButtonElement>('[data-testid="list-filter-apply"]')
    if (applyButton === null) throw new Error('Apply button not found')
    expect(applyButton.textContent?.trim()).toBe('应用筛选 (1)')
    applyButton.click()
    await nextTick()

    const applied = wrapper.emitted('apply')?.[0]?.[0] as ListFilterCondition[] | undefined
    expect(applied).toEqual([{ field: 'days_since_last_touchpoint', op: 'gte', value: 30 }])
  })

  it('discards unapplied draft changes when closed without clicking apply', async () => {
    const wrapper = mount(ListFilterPopover, {
      props: { fields, fieldGroups, modelValue: [] },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openFilterPopover(wrapper)
    fieldButton('未触达天数').click()
    await nextTick()

    const presetChip = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.filter-preset-chip'))
      .find((btn) => btn.textContent?.trim() === '从未触达')
    if (presetChip === undefined) throw new Error('Preset chip not found')
    presetChip.click()
    await nextTick()
    expect(document.body.querySelector('[data-testid="list-filter-apply"]')?.textContent?.trim()).toBe('应用筛选 (1)')

    // Close popover by clicking trigger again
    await openFilterPopover(wrapper)
    expect(wrapper.emitted('apply')).toBeUndefined()

    // Reopen confirms draft was discarded
    await openFilterPopover(wrapper)
    expect(document.body.querySelector('[data-testid="list-filter-apply"]')?.textContent?.trim()).toBe('应用筛选 (0)')
  })
})
