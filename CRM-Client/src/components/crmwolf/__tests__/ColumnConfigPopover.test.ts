import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import ColumnConfigPopover from '../ColumnConfigPopover.vue'
import type { ColumnConfigOption } from '../columnConfigTypes'
import type { ListFieldGroupMeta } from '../listFieldCatalog'

class ResizeObserverStub {
  observe(): void { return undefined }
  unobserve(): void { return undefined }
  disconnect(): void { return undefined }
}

const attached: VueWrapper[] = []

const fieldGroups: readonly ListFieldGroupMeta[] = [
  { key: 'basic', label: '基础信息', accent: 'neutral', defaultExpanded: true },
  { key: 'touchpoint', label: '触达热度', accent: 'blue', defaultExpanded: false },
]

const baseColumns: ColumnConfigOption[] = [
  { key: 'account_name', title: '客户名称', group: 'basic', visible: true, defaultVisible: true, hideable: false, configurable: false },
  { key: 'owner', title: '负责人', group: 'basic', visible: true, defaultVisible: true, hideable: true, configurable: true },
  { key: 'days_since_last_touchpoint', title: '未触达天数', group: 'touchpoint', visible: false, defaultVisible: false, hideable: true, configurable: true },
  { key: 'actions', title: '操作', visible: true, defaultVisible: true, hideable: false, configurable: false },
]

async function openPopover(wrapper: VueWrapper): Promise<void> {
  const trigger = wrapper.get('button')
  await trigger.trigger('click')
  await flushPromises()
  await nextTick()
}

describe('ColumnConfigPopover', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  })

  afterEach(() => {
    while (attached.length > 0) attached.pop()?.unmount()
    vi.unstubAllGlobals()
  })

  it('keeps flat mode DOM free of grouped tabs, search, and grouped footer when fieldGroups is omitted', async () => {
    const wrapper = mount(ColumnConfigPopover, {
      props: { columns: baseColumns },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openPopover(wrapper)
    expect(document.body.querySelector('.column-config-tabs')).toBeNull()
    expect(document.body.querySelector('.column-config-search')).toBeNull()
    expect(document.body.querySelector('.column-config-groups')).toBeNull()
    expect(document.body.querySelector('.column-config-grouped-footer')).toBeNull()
  })

  it('renders CSS token accents, searches across groups, appends checked column before trailing locked column, and saves shared draft', async () => {
    const wrapper = mount(ColumnConfigPopover, {
      props: { columns: baseColumns, fieldGroups },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openPopover(wrapper)

    // Shown view renders dot with resolved CSS variable token
    const dots = Array.from(document.body.querySelectorAll<HTMLElement>('.column-config-group-dot'))
    expect(dots[0]?.getAttribute('style')).toContain('hsl(var(--muted-foreground))')

    // Switch to grouped view
    const groupedTab = document.body.querySelector<HTMLButtonElement>('[data-testid="column-config-tab-grouped"]')
    if (groupedTab === null) throw new Error('Grouped tab not found')
    groupedTab.click()
    await nextTick()

    const bars = Array.from(document.body.querySelectorAll<HTMLElement>('.column-config-group-bar'))
    expect(bars.some((bar) => bar.getAttribute('style')?.includes('hsl(var(--brand))') === true)).toBe(true)

    // Search auto-expands collapsed touchpoint group and filters to matching field
    const searchInput = document.body.querySelector<HTMLInputElement>('[data-testid="column-config-search"]')
    if (searchInput === null) throw new Error('Search input not found')
    searchInput.value = '未触达'
    searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()

    const visibleGroupKeys = Array.from(document.body.querySelectorAll('.column-config-group'))
      .map((el) => el.getAttribute('data-group-key'))
    expect(visibleGroupKeys).toEqual(['touchpoint'])

    // Toggle 未触达天数 on: should NOT emit change/save yet (draft mode)
    const checkbox = document.body.querySelector<HTMLButtonElement>('.column-config-check-row button[role="checkbox"]')
    if (checkbox === null) throw new Error('Checkbox not found')
    checkbox.click()
    await nextTick()
    expect(wrapper.emitted('change')).toBeUndefined()
    expect(wrapper.emitted('save')).toBeUndefined()

    // Save emits change with 未触达天数 appended before trailing locked actions column, then save
    const saveButton = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.column-config-grouped-footer button'))
      .find((btn) => btn.textContent?.includes('保存配置') === true)
    if (saveButton === undefined) throw new Error('Save button not found')
    saveButton.click()
    await nextTick()

    const changed = wrapper.emitted('change')?.[0]?.[0] as ColumnConfigOption[] | undefined
    expect(changed?.map((col) => col.key)).toEqual([
      'account_name',
      'owner',
      'days_since_last_touchpoint',
      'actions',
    ])
    expect(changed?.find((col) => col.key === 'days_since_last_touchpoint')?.visible).toBe(true)
    expect(wrapper.emitted('save')?.[0]).toEqual(['personal'])
  })

  it('discards draft edits on cancel without emitting change or save', async () => {
    const wrapper = mount(ColumnConfigPopover, {
      props: { columns: baseColumns, fieldGroups },
      attachTo: document.body,
    })
    attached.push(wrapper)

    await openPopover(wrapper)

    const hideOwner = document.body.querySelector<HTMLButtonElement>('button[aria-label="隐藏负责人"]')
    if (hideOwner === null) throw new Error('Hide owner button not found')
    hideOwner.click()
    await nextTick()

    const cancelButton = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.column-config-grouped-footer button'))
      .find((btn) => btn.textContent?.trim() === '取消')
    if (cancelButton === undefined) throw new Error('Cancel button not found')
    cancelButton.click()
    await nextTick()

    expect(wrapper.emitted('change')).toBeUndefined()
    expect(wrapper.emitted('save')).toBeUndefined()

    // Reopen confirms draft was reset to props
    await openPopover(wrapper)
    expect(document.body.textContent).toContain('负责人')
  })
})
