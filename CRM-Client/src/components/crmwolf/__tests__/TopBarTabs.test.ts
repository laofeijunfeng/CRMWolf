import { h } from 'vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import TopBarTabs from '../TopBarTabs.vue'
import type { ListFilterField } from '../listFilterTypes'

const filterFields: ListFilterField[] = [
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    options: [{ value: 'active', label: '跟进中' }],
  },
]

const tabs = [
  { key: 'all', label: '全部客户', viewKind: 'built-in' as const },
  { key: 'public', label: '公海客户', viewKind: 'built-in' as const },
  {
    key: 'custom-view:1',
    label: '重点客户',
    viewKind: 'custom' as const,
    isCustomView: true,
    filterConditions: [{ field: 'status', op: 'eq' as const, value: ['active'] }],
    onRename: vi.fn(),
    onMoveToFirst: vi.fn(),
    onDuplicate: vi.fn(),
    onDelete: vi.fn(),
  },
]

const mountedWrappers: VueWrapper[] = []
function mountTabs(props: Record<string, unknown> = {}): VueWrapper {
  const wrapper = mount(TooltipProvider, {
    attachTo: document.body,
    slots: {
      default: () => h(TopBarTabs, {
        tabs,
        activeTab: 'all',
        filterFields,
        ...props,
      }),
    },
  })
  mountedWrappers.push(wrapper)
  return wrapper
}

describe('TopBarTabs', () => {
  afterEach(() => {
    while (mountedWrappers.length > 0) {
      mountedWrappers.pop()?.unmount()
    }
    vi.useRealTimers()
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
  })

  it('renders plain tab labels without redundant view-kind tooltips or inline action buttons', () => {
    const wrapper = mountTabs()
    expect(wrapper.find('[aria-label="系统视图：全部客户"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="系统视图：公海客户"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="我的视图：重点客户"]').exists()).toBe(false)
    expect(wrapper.find('[role="separator"]').exists()).toBe(false)
    expect(wrapper.find('.tabs-item--group-start').exists()).toBe(false)
    // No always-visible inline ⋮ button in the tab bar
    expect(wrapper.findAll('[aria-label="视图操作"]')).toHaveLength(0)
    expect(document.body.querySelectorAll('[aria-label="视图操作"]')).toHaveLength(0)
  })

  it('opens a hover filter summary popover with 视图操作 menu on custom views', async () => {
    vi.useFakeTimers()
    const wrapper = mountTabs()

    const tabItems = wrapper.findAll('.tabs-item')
    expect(tabItems).toHaveLength(3)
    const customTab = tabItems[2]
    expect(customTab).toBeDefined()
    expect(tabItems[0]?.find('.tab-custom-icon').exists()).toBe(false)
    expect(customTab?.find('.tab-custom-icon').exists()).toBe(true)
    expect(wrapper.find('.tab-custom-dot').exists()).toBe(false)
    await customTab?.trigger('mouseenter')
    vi.advanceTimersByTime(180)
    await wrapper.vm.$nextTick()

    const popover = document.body.querySelector('.tab-view-popover')
    expect(popover).not.toBeNull()
    expect(popover?.textContent).toContain('重点客户')
    expect(popover?.textContent).toContain('自定义')
    expect(popover?.textContent).toContain('当前筛选条件（1 项）')
    expect(popover?.textContent).toContain('状态')
    expect(popover?.textContent).toContain('属于')
    expect(popover?.textContent).toContain('跟进中')
    expect(popover?.querySelector('[aria-label="视图操作"]')).not.toBeNull()
  })
  it('opens the action menu when clicking 视图操作 inside the hover popover and invokes actions', async () => {
    vi.useFakeTimers()
    const wrapper = mountTabs()

    const customTab = wrapper.findAll('.tabs-item')[2]
    await customTab?.trigger('mouseenter')
    vi.advanceTimersByTime(180)
    await wrapper.vm.$nextTick()

    const popover = document.body.querySelector('.tab-view-popover')
    const moreBtn = popover?.querySelector<HTMLButtonElement>('[aria-label="视图操作"]')
    expect(moreBtn).not.toBeNull()

    moreBtn?.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
    moreBtn?.click()
    await wrapper.vm.$nextTick()
    await Promise.resolve()
    await wrapper.vm.$nextTick()

    const menu = document.body.querySelector('.tab-menu-content')
    expect(menu).not.toBeNull()
    expect(menu?.textContent).toContain('重命名')
    expect(menu?.textContent).toContain('置顶')
    expect(menu?.textContent).toContain('复制')
    expect(menu?.textContent).toContain('删除')
  })


  it('hides custom view hover popover and add-view button when showCustomMenu is false', async () => {
    vi.useFakeTimers()
    const wrapper = mountTabs({ showCustomMenu: false, canAddView: true })

    expect(wrapper.text()).toContain('重点客户')
    expect(wrapper.find('[aria-label="新增自定义视图"]').exists()).toBe(false)

    const tabItems = wrapper.findAll('.tabs-item')
    const customTab = tabItems[2]
    expect(customTab).toBeDefined()
    expect(customTab?.find('.tab-custom-icon').exists()).toBe(false)
    expect(wrapper.find('.tab-custom-dot').exists()).toBe(false)
    await customTab?.trigger('mouseenter')
    vi.advanceTimersByTime(200)
    await wrapper.vm.$nextTick()

    expect(document.body.querySelector('.tab-view-popover')).toBeNull()
  })

  it('renders ghost add-view button and emits add-view when canAddView is true', async () => {
    const onAddView = vi.fn()
    const wrapper = mountTabs({ canAddView: true, onAddView })

    const addBtn = wrapper.find('[aria-label="新增自定义视图"]')
    expect(addBtn.exists()).toBe(true)
    await addBtn.trigger('click')
    expect(onAddView).toHaveBeenCalledTimes(1)
  })

  it('opens a template dropdown on + click when viewTemplates are provided and emits add-view or add-view-template', async () => {
    const onAddView = vi.fn()
    const onAddViewTemplate = vi.fn()
    const viewTemplates = [
      {
        key: 'vip_sleeping',
        name: '大客户沉睡预警',
        description: '累计合同金额 ≥ 50万 · 30天未触达',
        filters: [{ field: 'status', op: 'eq' as const, value: ['active'] }],
        sorts: [{ field: 'status', direction: 'desc' as const }],
        columns: [{ key: 'status', visible: true }],
      },
    ]
    const wrapper = mountTabs({
      canAddView: true,
      viewTemplates,
      onAddView,
      onAddViewTemplate,
    })

    const addBtn = wrapper.find('[aria-label="新增自定义视图"]')
    expect(addBtn.exists()).toBe(true)
    addBtn.element.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
    await addBtn.trigger('click')
    await wrapper.vm.$nextTick()
    await Promise.resolve()
    await wrapper.vm.$nextTick()

    const menu = document.body.querySelector('.tab-template-menu-content')
    expect(menu).not.toBeNull()
    expect(menu?.textContent).toContain('空白视图')
    expect(menu?.textContent).toContain('从空白筛选条件开始创建')
    expect(menu?.textContent).toContain('推荐模板')
    expect(menu?.textContent).toContain('大客户沉睡预警')
    expect(menu?.textContent).toContain('累计合同金额 ≥ 50万 · 30天未触达')

    const items = menu?.querySelectorAll<HTMLElement>('.tab-template-menu-item')
    expect(items?.length).toBe(2)
    items?.[1]?.click()
    await wrapper.vm.$nextTick()
    expect(onAddViewTemplate).toHaveBeenCalledWith(viewTemplates[0])
    expect(onAddView).not.toHaveBeenCalled()
  })

  it('collapses overflowing tabs into +N dropdown and switches view when selected', async () => {
    const resizeCallbacks: (() => void)[] = []
    class MockResizeObserver {
      constructor(cb: ResizeObserverCallback) {
        resizeCallbacks.push(() => cb([], this as unknown as ResizeObserver))
      }
      observe = vi.fn()
      unobserve = vi.fn()
      disconnect = vi.fn()
    }
    vi.stubGlobal('ResizeObserver', MockResizeObserver)

    const onChange = vi.fn()
    const manyTabs = [
      { key: 'all', label: '全部客户', viewKind: 'built-in' as const },
      { key: 'public', label: '公海客户', viewKind: 'built-in' as const },
      { key: 'custom-view:1', label: '重点客户', viewKind: 'custom' as const, isCustomView: true, onRename: vi.fn(), onDelete: vi.fn() },
      { key: 'custom-view:2', label: '本周新增', viewKind: 'custom' as const, isCustomView: true, onRename: vi.fn(), onDelete: vi.fn() },
    ]
    const wrapper = mountTabs({ tabs: manyTabs, activeTab: 'custom-view:2', canAddView: true, onChange })
    await wrapper.vm.$nextTick()

    const shell = wrapper.find('.top-bar-tabs-shell').element as HTMLElement
    Object.defineProperty(shell, 'clientWidth', { configurable: true, value: 300 })
    const measureItems = wrapper.findAll('.tabs-measure-item')
    measureItems.forEach((item) => {
      vi.spyOn(item.element, 'getBoundingClientRect').mockReturnValue({
        width: 90,
        height: 32,
        top: 0,
        left: 0,
        right: 90,
        bottom: 32,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      })
    })

    resizeCallbacks.forEach((fn) => fn())
    await wrapper.vm.$nextTick()

    // 300 - (32 + 4) - (68 + 4) = 192px budget -> fits 2 tabs (90 + 6 + 90 = 186), 2 overflow
    expect(wrapper.findAll('.tabs-item')).toHaveLength(2)
    const trigger = wrapper.find('.tabs-overflow-trigger')
    expect(trigger.exists()).toBe(true)
    expect(trigger.text()).toContain('+2')
    expect(trigger.classes()).toContain('tabs-overflow-trigger--active')
    expect(trigger.find('.tab-custom-dot').exists()).toBe(false)
    expect(trigger.find('.tab-custom-icon').exists()).toBe(false)
    await trigger.trigger('click')
    await wrapper.vm.$nextTick()

    const popover = document.body.querySelector('.tabs-overflow-popover')
    expect(popover).not.toBeNull()
    expect(popover?.textContent).toContain('2 个更多视图')
    expect(popover?.textContent).toContain('重点客户')
    expect(popover?.textContent).toContain('本周新增')
    expect(popover?.querySelectorAll('.tabs-overflow-item-icon--custom')).toHaveLength(2)
    expect(popover?.querySelector('.tab-custom-dot')).toBeNull()

    const overflowButtons = popover?.querySelectorAll<HTMLButtonElement>('.tabs-overflow-item-main')
    overflowButtons?.[0]?.click()
    await wrapper.vm.$nextTick()

    expect(onChange).toHaveBeenCalledWith('custom-view:1')
  })
})
