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

  it('renders segment dividers only at transitions between built-in, team, and personal tabs', () => {
    const threeSegmentTabs = [
      { key: 'all', label: '全部客户', viewKind: 'built-in' as const, viewScope: 'built-in' as const },
      { key: 'public', label: '公海客户', viewKind: 'built-in' as const, viewScope: 'built-in' as const },
      { key: 'custom-view:10', label: '团队视图 A', viewKind: 'custom' as const, viewScope: 'team' as const, isCustomView: true },
      { key: 'custom-view:11', label: '团队视图 B', viewKind: 'custom' as const, viewScope: 'team' as const, isCustomView: true },
      { key: 'custom-view:20', label: '个人视图 A', viewKind: 'custom' as const, viewScope: 'personal' as const, isCustomView: true },
      { key: 'custom-view:21', label: '个人视图 B', viewKind: 'custom' as const, viewScope: 'personal' as const, isCustomView: true },
    ]
    const wrapper = mountTabs({ tabs: threeSegmentTabs })

    const listEl = wrapper.get('.tabs-list-underline').element
    const directChildren = Array.from(listEl.children)
    const dividerIndices = directChildren
      .map((el, idx) => (el.classList.contains('top-bar-tabs-divider') ? idx : -1))
      .filter((idx) => idx >= 0)

    // [all, public, DIVIDER, teamA, teamB, DIVIDER, personalA, personalB]
    expect(dividerIndices).toEqual([2, 5])
  })

  it('renders team Users icon on team tabs in both desktop and mobile modes', () => {
    const mixedTabs = [
      { key: 'all', label: '全部客户', viewKind: 'built-in' as const, viewScope: 'built-in' as const },
      { key: 'custom-view:10', label: '团队重点', viewKind: 'custom' as const, viewScope: 'team' as const, isCustomView: true },
      { key: 'custom-view:20', label: '我的重点', viewKind: 'custom' as const, viewScope: 'personal' as const, isCustomView: true },
    ]

    const desktop = mountTabs({ tabs: mixedTabs, showCustomMenu: true })
    const desktopItems = desktop.findAll('.tabs-item')
    expect(desktopItems[0]?.find('.top-bar-tab-team-icon').exists()).toBe(false)
    expect(desktopItems[1]?.find('.top-bar-tab-team-icon').exists()).toBe(true)
    expect(desktopItems[1]?.find('.tab-custom-icon').exists()).toBe(false)
    expect(desktopItems[2]?.find('.top-bar-tab-team-icon').exists()).toBe(false)
    expect(desktopItems[2]?.find('.tab-custom-icon').exists()).toBe(true)

    const mobile = mountTabs({ tabs: mixedTabs, showCustomMenu: false })
    const mobileItems = mobile.findAll('.tabs-item')
    expect(mobileItems[0]?.find('.top-bar-tab-team-icon').exists()).toBe(false)
    expect(mobileItems[1]?.find('.top-bar-tab-team-icon').exists()).toBe(true)
    expect(mobileItems[2]?.find('.top-bar-tab-team-icon').exists()).toBe(false)
    expect(mobileItems[2]?.find('.tab-custom-icon').exists()).toBe(false)
  })

  it('renders 5 manager actions on team tab menu when canManageTeamView is true and only copy-to-personal when false', async () => {
    vi.useFakeTimers()
    const onUpdateFromCurrent = vi.fn()
    const onRename = vi.fn()
    const onMoveToFirst = vi.fn()
    const onDuplicate = vi.fn()
    const onDelete = vi.fn()

    const managerWrapper = mountTabs({
      tabs: [
        { key: 'all', label: '全部客户', viewKind: 'built-in' as const, viewScope: 'built-in' as const },
        {
          key: 'custom-view:10',
          label: '全队重点',
          viewKind: 'custom' as const,
          viewScope: 'team' as const,
          canManageTeamView: true,
          isCustomView: true,
          onUpdateFromCurrent,
          onRename,
          onMoveToFirst,
          onDuplicate,
          onDelete,
        },
      ],
    })

    const managerTab = managerWrapper.findAll('.tabs-item')[1]
    await managerTab?.trigger('mouseenter')
    vi.advanceTimersByTime(180)
    await managerWrapper.vm.$nextTick()

    const managerMoreBtn = document.body.querySelector<HTMLButtonElement>('.tab-view-popover [aria-label="视图操作"]')
    expect(managerMoreBtn).not.toBeNull()
    managerMoreBtn?.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
    managerMoreBtn?.click()
    await managerWrapper.vm.$nextTick()
    await Promise.resolve()
    await managerWrapper.vm.$nextTick()

    const managerMenu = document.body.querySelector('.tab-menu-content')
    expect(managerMenu).not.toBeNull()
    const managerItems = Array.from(managerMenu?.querySelectorAll('.tab-menu-item') ?? []).map((el) => el.textContent?.trim())
    expect(managerItems).toEqual([
      '用当前条件更新团队视图',
      '重命名团队视图',
      '置顶到团队视图首位',
      '复制为我的视图',
      '删除团队视图',
    ])

    managerWrapper.unmount()
    document.body.innerHTML = ''

    const memberDuplicate = vi.fn()
    const memberWrapper = mountTabs({
      tabs: [
        { key: 'all', label: '全部客户', viewKind: 'built-in' as const, viewScope: 'built-in' as const },
        {
          key: 'custom-view:11',
          label: '全队只读',
          viewKind: 'custom' as const,
          viewScope: 'team' as const,
          canManageTeamView: false,
          isCustomView: true,
          onUpdateFromCurrent: vi.fn(),
          onRename: vi.fn(),
          onMoveToFirst: vi.fn(),
          onDuplicate: memberDuplicate,
          onDelete: vi.fn(),
        },
      ],
    })

    const memberTab = memberWrapper.findAll('.tabs-item')[1]
    await memberTab?.trigger('mouseenter')
    vi.advanceTimersByTime(180)
    await memberWrapper.vm.$nextTick()

    const memberMoreBtn = document.body.querySelector<HTMLButtonElement>('.tab-view-popover [aria-label="视图操作"]')
    expect(memberMoreBtn).not.toBeNull()
    memberMoreBtn?.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
    memberMoreBtn?.click()
    await memberWrapper.vm.$nextTick()
    await Promise.resolve()
    await memberWrapper.vm.$nextTick()

    const memberMenu = document.body.querySelector('.tab-menu-content')
    expect(memberMenu).not.toBeNull()
    const memberItems = Array.from(memberMenu?.querySelectorAll('.tab-menu-item') ?? []).map((el) => el.textContent?.trim())
    expect(memberItems).toEqual(['复制为我的视图'])
  })

  it('keeps custom Bookmark icon and add-view button while suppressing hover popover when showTabPopover is false', async () => {
    vi.useFakeTimers()
    const onAddView = vi.fn()
    const wrapper = mountTabs({
      showCustomMenu: true,
      showTabPopover: false,
      canAddView: true,
      addViewLabel: '新建看板',
      onAddView,
    })

    const tabItems = wrapper.findAll('.tabs-item')
    expect(tabItems[0]?.find('.tab-custom-icon').exists()).toBe(false)
    const customTab = tabItems[2]
    expect(customTab).toBeDefined()
    expect(customTab?.find('.tab-custom-icon').exists()).toBe(true)

    const addBtn = wrapper.find('[aria-label="新建看板"]')
    expect(addBtn.exists()).toBe(true)
    await addBtn.trigger('click')
    expect(onAddView).toHaveBeenCalledTimes(1)

    await customTab?.trigger('mouseenter')
    vi.advanceTimersByTime(200)
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('.tab-view-popover')).toBeNull()
  })

  it('renders #trailing slot immediately inside shell and reserves its width when folding overflow tabs', async () => {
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

    const manyTabs = [
      { key: 'all', label: '管理层总览', viewKind: 'built-in' as const },
      { key: 'sales', label: '销售过程', viewKind: 'built-in' as const },
      { key: 'custom-1', label: '华东看板', viewKind: 'custom' as const },
    ]
    const wrapper = mount(TooltipProvider, {
      attachTo: document.body,
      slots: {
        default: () => h(
          TopBarTabs,
          {
            tabs: manyTabs,
            activeTab: 'all',
            showTabPopover: false,
            canAddView: true,
          },
          {
            trailing: () => h('button', { type: 'button', 'data-testid': 'trailing-dir-btn' }, '全部'),
          },
        ),
      },
    })
    mountedWrappers.push(wrapper)
    await wrapper.vm.$nextTick()

    const shell = wrapper.find('.top-bar-tabs-shell').element as HTMLElement
    expect(wrapper.find('.top-bar-tabs-shell [data-testid="trailing-dir-btn"]').exists()).toBe(true)

    Object.defineProperty(shell, 'clientWidth', { configurable: true, value: 330 })
    wrapper.findAll('.tabs-measure-item').forEach((item) => {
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
    const trailingWrapper = wrapper.find('[data-testid="trailing-dir-btn"]').element.parentElement as HTMLElement
    vi.spyOn(trailingWrapper, 'getBoundingClientRect').mockReturnValue({
      width: 32,
      height: 32,
      top: 0,
      left: 0,
      right: 32,
      bottom: 32,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    })

    resizeCallbacks.forEach((fn) => fn())
    await wrapper.vm.$nextTick()

    // 3 tabs = 90*3 + 6*2 = 282px; available = 330 - (32+4 add) - (32+4 trailing) = 258px -> must fold into +N
    expect(wrapper.find('.tabs-overflow-trigger').exists()).toBe(true)
    expect(wrapper.findAll('.tabs-item').length).toBeLessThan(3)
  })
})
