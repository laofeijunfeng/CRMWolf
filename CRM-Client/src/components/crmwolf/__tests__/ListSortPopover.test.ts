import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
class ResizeObserverStub {
  observe(): void { return undefined }
  unobserve(): void { return undefined }
  disconnect(): void { return undefined }
}

import { nextTick } from 'vue'
import ListSortPopover from '../ListSortPopover.vue'
import type { ListSortCondition } from '../listSortTypes'

const attached: VueWrapper[] = []

const fields = [
  { key: 'account_name', label: '客户名称', type: 'text' as const },
  { key: 'created_time', label: '创建时间', type: 'date' as const },
  { key: 'license_authorized_users', label: '授权人数', type: 'number' as const },
  { key: 'status', label: '状态', type: 'enum' as const }
]

async function openSortPopover(wrapper: VueWrapper): Promise<void> {
  const trigger = wrapper.findAll('button').find((button) => (
    button.text().includes('排序') || (button.attributes('aria-label')?.includes('排序') ?? false)
  ))
  if (trigger === undefined) throw new Error('Sort popover trigger not found')
  await trigger.trigger('click')
  await flushPromises()
  await nextTick()
}

function fieldButton(label: string): HTMLButtonElement {
  const button = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.sort-field-button'))
    .find((node) => node.textContent?.includes(label) === true)
  if (button === undefined) throw new Error(`Sort field not found: ${label}`)
  return button
}

async function hoverField(label: string): Promise<void> {
  fieldButton(label).dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }))
  vi.advanceTimersByTime(80)
  await nextTick()
}

function directionButton(label: string): HTMLButtonElement {
  const button = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.sort-direction-button'))
    .find((node) => node.textContent?.replace(/\s+/g, '') === label)
  if (button === undefined) throw new Error(`Sort direction not found: ${label}`)
  return button
}

function lastSorts(wrapper: VueWrapper): ListSortCondition[] | undefined {
  const events = wrapper.emitted('apply')
  const event = events?.[events.length - 1]
  return event?.[0] as ListSortCondition[] | undefined
}

describe('ListSortPopover', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  })

  it('applies the hovered direction immediately and keeps the menu open', async () => {
    const wrapper = mount(ListSortPopover, {
      props: { fields, modelValue: [] },
      attachTo: document.body
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    expect(document.body.textContent).not.toContain('应用')
    expect(document.body.textContent).not.toContain('清空')
    expect(document.body.textContent).not.toContain('添加条件')

    await hoverField('创建时间')
    expect(Array.from(document.body.querySelectorAll('.sort-direction-button'), (node) => node.textContent?.trim()))
      .toEqual(['最早-最晚', '最晚-最早'])

    directionButton('最晚-最早').click()
    await nextTick()

    expect(lastSorts(wrapper)).toEqual([{ field: 'created_time', direction: 'desc' }])
    expect(wrapper.emitted('update:open')?.some((event) => event[0] === false)).not.toBe(true)
    const sortTrigger = wrapper.get('button')
    expect(sortTrigger.attributes('aria-label')).toContain('排序：创建时间')
    expect(sortTrigger.find('.table-toolbar-button-dot').exists()).toBe(true)
    expect(fieldButton('创建时间').textContent?.replace(/\s+/g, '')).toContain('创建时间1')
  })

  it('keeps the first choice first when a second field is chosen', async () => {
    const wrapper = mount(ListSortPopover, {
      props: {
        fields,
        modelValue: [{ field: 'created_time', direction: 'desc' }]
      },
      attachTo: document.body
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    await hoverField('授权人数')
    expect(Array.from(document.body.querySelectorAll('.sort-direction-button'), (node) => node.textContent?.trim()))
      .toEqual(['0-9', '9-0'])
    directionButton('9-0').click()
    await nextTick()

    expect(lastSorts(wrapper)).toEqual([
      { field: 'created_time', direction: 'desc' },
      { field: 'license_authorized_users', direction: 'desc' }
    ])
    expect(fieldButton('创建时间').querySelector('.sort-field-priority')?.textContent).toBe('1')
    expect(fieldButton('授权人数').querySelector('.sort-field-priority')?.textContent).toBe('2')
  })

  it('changes direction without moving the field and removes only that field when clicked again', async () => {
    const wrapper = mount(ListSortPopover, {
      props: {
        fields,
        modelValue: [
          { field: 'created_time', direction: 'desc' },
          { field: 'license_authorized_users', direction: 'desc' }
        ]
      },
      attachTo: document.body
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    await hoverField('创建时间')
    directionButton('最早-最晚').click()
    await nextTick()
    expect(lastSorts(wrapper)).toEqual([
      { field: 'created_time', direction: 'asc' },
      { field: 'license_authorized_users', direction: 'desc' }
    ])

    directionButton('最早-最晚').click()
    await nextTick()
    expect(lastSorts(wrapper)).toEqual([
      { field: 'license_authorized_users', direction: 'desc' }
    ])
    expect(wrapper.emitted('reset')).toBeUndefined()
    expect(fieldButton('授权人数').querySelector('.sort-field-priority')?.textContent).toBe('1')
    expect(fieldButton('创建时间').querySelector('.sort-field-priority')).toBeNull()
  })

  it('renders a trailing right chevron icon after the priority badge', async () => {
    const wrapper = mount(ListSortPopover, {
      props: {
        fields,
        modelValue: [{ field: 'created_time', direction: 'desc' }]
      },
      attachTo: document.body
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    const buttons = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.sort-field-button'))
    expect(buttons).toHaveLength(fields.length)
    for (const button of buttons) {
      expect(button.textContent).not.toContain('‹')
      const chevron = button.querySelector('svg.sort-field-chevron')
      expect(chevron).not.toBeNull()
      expect(chevron?.getAttribute('aria-hidden')).toBe('true')
    }

    const activeRow = fieldButton('创建时间')
    const priority = activeRow.querySelector('.sort-field-priority')
    const chevron = activeRow.querySelector('svg.sort-field-chevron')
    expect(priority?.textContent).toBe('1')
    expect(chevron).not.toBeNull()
    expect(priority !== null && chevron !== null && Boolean(priority.compareDocumentPosition(chevron) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
  })

  it('keeps flat mode DOM free of grouped search and section chrome when fieldGroups is omitted', async () => {
    const wrapper = mount(ListSortPopover, {
      props: { fields, modelValue: [] },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    expect(document.body.querySelector('.sort-search')).toBeNull()
    expect(document.body.querySelector('.sort-group')).toBeNull()
  })

  it('renders grouped sections with CSS token accents, supports search, and shows sort.hint', async () => {
    const groupedFields = [
      { key: 'account_name', label: '客户名称', type: 'text' as const, group: 'basic' },
      {
        key: 'days_since_last_touchpoint',
        label: '未触达天数',
        type: 'number' as const,
        group: 'touchpoint',
        hint: '从未触达的客户排在末尾',
      },
    ]
    const fieldGroups = [
      { key: 'basic', label: '基础信息', accent: 'neutral' },
      { key: 'touchpoint', label: '触达热度', accent: 'blue' },
    ]

    const wrapper = mount(ListSortPopover, {
      props: { fields: groupedFields, fieldGroups, modelValue: [] },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openSortPopover(wrapper)
    const bars = Array.from(document.body.querySelectorAll<HTMLElement>('.sort-group-bar'))
    expect(bars).toHaveLength(2)
    expect(bars[0]?.getAttribute('style')).toContain('hsl(var(--muted-foreground))')
    expect(bars[1]?.getAttribute('style')).toContain('hsl(var(--brand))')

    const searchInput = document.body.querySelector<HTMLInputElement>('[data-testid="list-sort-search"]')
    if (searchInput === null) throw new Error('Sort search input not found')
    searchInput.value = '触达'
    searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()

    expect(Array.from(document.body.querySelectorAll('.sort-group')).map((el) => el.getAttribute('data-group-key')))
      .toEqual(['touchpoint'])

    await hoverField('未触达天数')
    expect(document.body.querySelector('.sort-field-hint')?.textContent?.trim()).toBe('从未触达的客户排在末尾')
  })
  afterEach(() => {
    while (attached.length > 0) attached.pop()?.unmount()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })
})
