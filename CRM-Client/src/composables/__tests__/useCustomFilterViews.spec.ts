import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { toast } from 'vue-sonner'
import { useCustomFilterViews } from '../useCustomFilterViews'
import { viewPreferenceApi } from '@/api/viewPreference'
import { confirmDelete, confirmDialog } from '@/utils/confirmDialog'
import { renameDialog } from '@/utils/renameDialog'
import { saveViewDialog } from '@/utils/saveViewDialog'
import type { ListFilterCondition, ListFilterField } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition, ListSortField } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewDisplayMode, ViewPreferenceItem } from '@/api/viewPreference'

vi.mock('vue-sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDelete: vi.fn(),
  confirmDialog: vi.fn(),
}))

vi.mock('@/utils/renameDialog', () => ({
  renameDialog: vi.fn(),
}))

vi.mock('@/utils/saveViewDialog', () => ({
  saveViewDialog: vi.fn(),
}))
vi.mock('@/api/viewPreference', () => ({
  viewPreferenceApi: {
    listCustomViews: vi.fn(),
    createCustomView: vi.fn(),
    updateCustomView: vi.fn(),
    deleteCustomView: vi.fn(),
  },
}))

const customView = {
  id: 1,
  team_id: 1,
  user_id: 1,
  view_key: 'customers.list',
  scope: 'personal',
  preference_key: 'custom:1',
  name: '视图 1',
  is_default: false,
  sort_order: null,
  config: {
    version: 1,
    columns: [{ key: 'account_name', order: 0, visible: true }],
    filters: [{ field: 'account_name', operator: 'contains', value: '测试客户' }],
    sorts: [{ field: 'created_time', order: 'desc' }],
  },
  created_by: 1,
  updated_by: 1,
  created_time: '2026-08-01T00:00:00Z',
  updated_time: '2026-08-01T00:00:00Z',
} satisfies ViewPreferenceItem

describe('useCustomFilterViews', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(saveViewDialog).mockResolvedValue({ name: '跟进中的我的客户', scope: 'personal' })
    vi.mocked(renameDialog).mockResolvedValue('重命名后的视图')
    vi.mocked(confirmDelete).mockResolvedValue(true)
    vi.mocked(confirmDialog).mockResolvedValue(true)
  })

  it('loads saved views without sending retired date operators or losing remaining filters', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const survivingFilters: ListFilterCondition[] = [
      { field: 'owner_id', op: 'eq', value: 'me' },
      { field: 'created_time', op: 'current_quarter', value: null },
    ]
    const sentFilters: string[] = []
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts: ref([]),
      activeColumns: ref([]),
      refresh: () => {
        sentFilters.push(JSON.stringify(activeFilters.value))
        return true
      },
    })
    views.customViews.value = [{
      ...customView,
      config: {
        ...customView.config,
        filters: [
          ...survivingFilters.map((filter) => ({ ...filter })),
          ...['past_1_day', 'past_3_months', 'past_6_months', 'past_1_year'].map((op) => ({
            field: 'created_time', op, value: null,
          })),
        ],
      },
    }]

    views.applyCustomViewTab('custom-view:1')
    await flushPromises()

    expect(sentFilters).toEqual([JSON.stringify(survivingFilters)])
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      config: { ...customView.config, filters: survivingFilters.map((filter) => ({ ...filter })) },
    })
    await views.saveCurrentAsCustomView()
    expect(sentFilters).toEqual([
      JSON.stringify(survivingFilters),
      JSON.stringify(survivingFilters),
    ])
    expect(views.applyError.value).toBeNull()
  })

  it('applies the first moved custom view after loading custom views', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const refresh = vi.fn()
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    vi.mocked(viewPreferenceApi.listCustomViews).mockResolvedValue({
      view_key: 'customers.list',
      items: [
        { ...customView, id: 2, name: '视图 2', sort_order: -1 },
        customView,
      ],
    })

    await customFilterViews.loadCustomViews()

    expect(activeTab.value).toBe('custom-view:2')
    expect(activeFilters.value).toEqual(customView.config.filters)
    expect(activeSorts.value).toEqual(customView.config.sorts)
    expect(activeColumns.value).toEqual(customView.config.columns)
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('restores built-in tab filters and sorts when switching back from a custom view tab', () => {
    const activeTab = ref('all')
    const builtInFilters: ListFilterCondition[] = [{ field: 'owner_id', op: 'eq', value: 1 }]
    const builtInSorts: ListSortCondition[] = [{ field: 'updated_time', direction: 'desc' }]
    const builtInColumns = [{ key: 'account_name', order: 0, visible: true }]
    const activeFilters = ref<ListFilterCondition[]>(builtInFilters)
    const activeSorts = ref<ListSortCondition[]>(builtInSorts)
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>(builtInColumns)
    const refresh = vi.fn()

    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    customFilterViews.customViews.value = [customView]

    expect(customFilterViews.applyCustomViewTab('custom-view:1')).toBe(true)
    expect(activeTab.value).toBe('custom-view:1')
    expect(activeFilters.value).toHaveLength(1)
    expect(activeSorts.value).toHaveLength(1)

    expect(customFilterViews.applyBuiltInTab('public')).toBe(true)
    expect(activeTab.value).toBe('public')
    expect(activeFilters.value).toEqual(builtInFilters)
    expect(activeSorts.value).toEqual(builtInSorts)
    expect(activeColumns.value).toEqual(builtInColumns)
  })

  it('pins a personal custom view first within the personal segment without overtaking built-in tabs', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const refresh = vi.fn()
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    const secondView = { ...customView, id: 2, name: '视图 2' }
    customFilterViews.customViews.value = [customView, secondView]
    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValue({
      ...secondView,
      sort_order: -1,
    })

    customFilterViews.customViewTabs.value[1]?.onMoveToFirst?.()
    await Promise.resolve()

    expect(viewPreferenceApi.updateCustomView).toHaveBeenCalledWith('customers.list', 2, { sort_order: -1 })
    const mergedTabs = customFilterViews.mergeTabs([
      { key: 'all', label: '所有客户', isCustomView: true, viewKind: 'custom' },
      { key: 'public', label: '公海客户' },
    ])

    expect(mergedTabs.map((tab) => tab.label)).toEqual(['所有客户', '公海客户', '视图 2', '视图 1'])
    expect(mergedTabs.map((tab) => tab.viewKind)).toEqual(['built-in', 'built-in', 'custom', 'custom'])
    expect(mergedTabs.map((tab) => tab.viewScope)).toEqual(['built-in', 'built-in', 'personal', 'personal'])
    expect(mergedTabs.slice(0, 2).every((tab) => tab.isCustomView === false)).toBe(true)
  })

  it('saves column config into the active custom view', async () => {
    const activeTab = ref('custom-view:1')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const refresh = vi.fn()
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    customFilterViews.customViews.value = [customView]
    const columns = [{ key: 'account_name', order: 0, visible: true }]
    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValue({
      ...customView,
      config: {
        ...customView.config,
        columns,
      },
    })

    await customFilterViews.saveActiveCustomViewColumns(columns)

    expect(activeColumns.value).toEqual(columns)
    expect(viewPreferenceApi.updateCustomView).toHaveBeenCalledWith('customers.list', 1, {
      config: {
        version: 1,
        columns,
        filters: [],
        sorts: [],
      },
    })
  })


  it('rolls back the previous view state when applying a custom view fails and retries the target', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'owner_id', op: 'eq', value: 1 },
    ])
    const activeSorts = ref<ListSortCondition[]>([
      { field: 'updated_time', direction: 'desc' },
    ])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'account_name', order: 0, visible: true },
    ])
    const refresh = vi.fn()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true)
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    customFilterViews.customViews.value = [customView]

    expect(customFilterViews.applyCustomViewTab('custom-view:1')).toBe(true)
    await Promise.resolve()

    expect(activeTab.value).toBe('all')
    expect(activeFilters.value).toEqual([{ field: 'owner_id', op: 'eq', value: 1 }])
    expect(customFilterViews.applyError.value).not.toBeNull()
    expect(customFilterViews.applying.value).toBe(false)

    await customFilterViews.retryViewApply()

    expect(activeTab.value).toBe('custom-view:1')
    expect(activeFilters.value).toEqual(customView.config.filters)
    expect(customFilterViews.applyError.value).toBeNull()
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('drops stale custom-view responses when views are switched quickly', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    let resolveFirst: (value: boolean) => void = () => undefined
    const firstRequest = new Promise<boolean>((resolve) => {
      resolveFirst = resolve
    })
    const refresh = vi.fn()
      .mockReturnValueOnce(firstRequest)
      .mockResolvedValueOnce(true)
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    const secondView = { ...customView, id: 2, name: '视图 2' }
    customFilterViews.customViews.value = [customView, secondView]

    customFilterViews.applyCustomViewTab('custom-view:1')
    customFilterViews.applyCustomViewTab('custom-view:2')
    resolveFirst(false)
    await Promise.resolve()
    await Promise.resolve()

    expect(activeTab.value).toBe('custom-view:2')
    expect(customFilterViews.applyError.value).toBeNull()
    expect(customFilterViews.applying.value).toBe(false)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('keeps manual state when a custom-view request becomes stale after user edits', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    let resolveRequest: (value: boolean) => void = () => undefined
    const request = new Promise<boolean>((resolve) => {
      resolveRequest = resolve
    })
    const refresh = vi.fn().mockReturnValue(request)
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    customFilterViews.customViews.value = [customView]

    customFilterViews.applyCustomViewTab('custom-view:1')
    const manualFilter = { field: 'owner_id', op: 'eq', value: 7 } as ListFilterCondition
    activeFilters.value = [manualFilter]
    await nextTick()
    resolveRequest(false)
    await nextTick()
    await nextTick()

    expect(activeTab.value).toBe('custom-view:1')
    expect(activeFilters.value).toEqual([manualFilter])
    expect(customFilterViews.applyError.value).toBeNull()
    expect(customFilterViews.applying.value).toBe(false)
  })

  it('cancels an in-flight custom-view apply when switching to a built-in tab', async () => {
    const activeTab = ref('all')
    const builtInFilters: ListFilterCondition[] = [{ field: 'owner_id', op: 'eq', value: 1 }]
    const activeFilters = ref<ListFilterCondition[]>(builtInFilters)
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    let resolveRequest: (value: boolean) => void = () => undefined
    const request = new Promise<boolean>((resolve) => {
      resolveRequest = resolve
    })
    const refresh = vi.fn().mockReturnValue(request)
    const onViewApplySuccess = vi.fn()
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
      onViewApplySuccess,
    })
    customFilterViews.customViews.value = [customView]

    customFilterViews.applyCustomViewTab('custom-view:1')
    customFilterViews.applyBuiltInTab('public')
    resolveRequest(true)
    await Promise.resolve()
    await Promise.resolve()

    expect(activeTab.value).toBe('public')
    expect(activeFilters.value).toEqual(builtInFilters)
    expect(customFilterViews.applying.value).toBe(false)
    expect(onViewApplySuccess).not.toHaveBeenCalled()
  })

  it('updates the active custom view with filters, sorts, and columns together', async () => {
    const activeTab = ref('custom-view:1')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'account_name', op: 'contains', value: '重点' },
    ])
    const activeSorts = ref<ListSortCondition[]>([
      { field: 'updated_time', direction: 'desc' },
    ])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'owner_name', order: 0, visible: false },
    ])
    const refresh = vi.fn()
    const customFilterViews = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    customFilterViews.customViews.value = [customView]
    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValue({
      ...customView,
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: activeFilters.value as unknown as Record<string, unknown>[],
        sorts: activeSorts.value as unknown as Record<string, unknown>[],
      },
    })

    await customFilterViews.updateActiveCustomViewConfig()

    expect(viewPreferenceApi.updateCustomView).toHaveBeenCalledWith('customers.list', 1, {
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: activeFilters.value,
        sorts: activeSorts.value,
      },
    })
  })

  it('applies custom display mode and restores the built-in mode', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const displayMode = ref<ViewDisplayMode>('board')
    const refresh = vi.fn().mockResolvedValue(true)
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeDisplayMode: displayMode,
      builtInDisplayMode: 'table',
      refresh,
    })
    views.customViews.value = [{
      ...customView,
      config: { ...customView.config, display_mode: 'table' },
    }]

    expect(views.applyCustomViewTab('custom-view:1')).toBe(true)
    await flushPromises()
    expect(displayMode.value).toBe('table')

    expect(views.applyBuiltInTab('all')).toBe(true)
    expect(displayMode.value).toBe('board')
  })

  it('restores the exact built-in snapshot after saving it as a custom view', async () => {
    const activeTab = ref('active')
    const builtInFilters: ListFilterCondition[] = [
      { field: 'status', op: 'eq', value: 'ACTIVE' },
      { field: 'owner_id', op: 'eq', value: 'me' },
    ]
    const builtInSorts: ListSortCondition[] = [
      { field: 'updated_time', direction: 'desc' },
    ]
    const builtInColumns: ViewPreferenceItem['config']['columns'] = [
      { key: 'customer_name', order: 0, visible: true },
      { key: 'owner_name', order: 1, visible: false },
    ]
    const activeFilters = ref<ListFilterCondition[]>(builtInFilters)
    const activeSorts = ref<ListSortCondition[]>(builtInSorts)
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>(builtInColumns)
    const displayMode = ref<ViewDisplayMode>('board')
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      config: {
        version: 1,
        filters: builtInFilters as unknown as Record<string, unknown>[],
        sorts: builtInSorts as unknown as Record<string, unknown>[],
        columns: builtInColumns,
        display_mode: 'board',
      },
    })
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeDisplayMode: displayMode,
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveCurrentAsCustomView()
    expect(activeTab.value).toBe('custom-view:1')

    expect(views.applyBuiltInTab('active')).toBe(true)
    expect(activeFilters.value).toEqual(builtInFilters)
    expect(activeSorts.value).toEqual(builtInSorts)
    expect(activeColumns.value).toEqual(builtInColumns)
    expect(displayMode.value).toBe('board')
  })

  it('defaults legacy custom views without display mode to table', async () => {
    const activeTab = ref('all')
    const displayMode = ref<ViewDisplayMode>('board')
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters: ref<ListFilterCondition[]>([]),
      activeSorts: ref<ListSortCondition[]>([]),
      activeColumns: ref<ViewPreferenceItem['config']['columns']>([]),
      activeDisplayMode: displayMode,
      refresh: vi.fn().mockResolvedValue(true),
    })
    views.customViews.value = [customView]

    expect(views.applyCustomViewTab('custom-view:1')).toBe(true)
    await flushPromises()

    expect(displayMode.value).toBe('table')
  })

  it('saves a board-only current snapshot without filters', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const displayMode = ref<ViewDisplayMode>('board')
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      config: { ...customView.config, filters: [], sorts: [], columns: [], display_mode: 'board' },
    })
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeDisplayMode: displayMode,
      getBuiltInPreset: () => ({ filters: [] }),
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveCurrentAsCustomView()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('business-journeys.list', {
      name: '跟进中的我的客户',
      scope: 'personal',
      config: { version: 1, columns: [], filters: [], sorts: [], display_mode: 'board' },
    })
  })

  it('materializes built-in tab scope and lets explicit filters win by field', async () => {
    const activeTab = ref('active')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'status', op: 'eq', value: 'WON' },
      { field: 'owner_id', op: 'eq', value: 'me' },
    ])
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue(customView)
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters,
      activeSorts: ref<ListSortCondition[]>([]),
      activeColumns: ref([]),
      activeDisplayMode: ref<ViewDisplayMode>('table'),
      getBuiltInPreset: tab => tab === 'active'
        ? { filters: [{ field: 'status', op: 'in', value: ['ACTIVE', 'WON'] }] }
        : { filters: [] },
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveCurrentAsCustomView()

    const call = vi.mocked(viewPreferenceApi.createCustomView).mock.calls[0]
    expect(call?.[1].config.filters).toEqual([
      { field: 'status', op: 'eq', value: 'WON' },
      { field: 'owner_id', op: 'eq', value: 'me' },
    ])
  })

  it('keeps existing callers free of display_mode', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh: vi.fn().mockResolvedValue(true),
    })
    views.customViews.value = [customView]
    activeTab.value = 'custom-view:1'
    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValue(customView)

    await views.updateActiveCustomViewConfig()

    const config = vi.mocked(viewPreferenceApi.updateCustomView).mock.calls[0]?.[2].config
    expect(config).not.toHaveProperty('display_mode')
  })

  it('keeps the existing empty-state save guard', async () => {
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab: ref('all'),
      activeFilters: ref<ListFilterCondition[]>([]),
      activeSorts: ref<ListSortCondition[]>([]),
      activeColumns: ref([]),
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveAsCustomView([])

    expect(saveViewDialog).not.toHaveBeenCalled()
    expect(viewPreferenceApi.createCustomView).not.toHaveBeenCalled()
  })

  it('asks for a name and does not create a view when the dialog is cancelled', async () => {
    vi.mocked(saveViewDialog).mockResolvedValueOnce(null)
    const activeTab = ref('all')
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters: ref<ListFilterCondition[]>([{ field: 'status', op: 'eq', value: 'ACTIVE' }]),
      activeSorts: ref<ListSortCondition[]>([]),
      activeColumns: ref([]),
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveCurrentAsCustomView()

    expect(viewPreferenceApi.createCustomView).not.toHaveBeenCalled()
    expect(activeTab.value).toBe('all')
  })

  it('saves a sort-only snapshot under the entered name', async () => {
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab: ref('all'),
      activeFilters: ref<ListFilterCondition[]>([]),
      activeSorts: ref<ListSortCondition[]>([{ field: 'updated_time', direction: 'desc' }]),
      activeColumns: ref([]),
      refresh: vi.fn().mockResolvedValue(true),
    })
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue(customView)

    await views.saveCurrentAsCustomView()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('customers.list', expect.objectContaining({
      name: '跟进中的我的客户',
      // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
      config: expect.objectContaining({
        sorts: [{ field: 'updated_time', direction: 'desc' }],
      }),
    }))
  })

  it('omits display mode when persistence is off and keeps the current mode', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'owner_id', op: 'in', value: ['7'] },
    ])
    const activeSorts = ref<ListSortCondition[]>([
      { field: 'last_event_at', direction: 'desc' },
    ])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'product_name', order: 1, visible: false },
    ])
    const displayMode = ref<ViewDisplayMode>('board')
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: activeFilters.value as unknown as Record<string, unknown>[],
        sorts: activeSorts.value as unknown as Record<string, unknown>[],
        display_mode: 'table',
      },
    })
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeDisplayMode: displayMode,
      persistDisplayMode: false,
      refresh: vi.fn().mockResolvedValue(true),
    })

    await views.saveCurrentAsCustomView()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('business-journeys.list', {
      name: '跟进中的我的客户',
      scope: 'personal',
      config: {
        version: 1,
        columns: [{ key: 'product_name', order: 1, visible: false }],
        filters: [{ field: 'owner_id', op: 'in', value: ['7'] }],
        sorts: [{ field: 'last_event_at', direction: 'desc' }],
      },
    })
    expect(displayMode.value).toBe('board')
    expect(activeTab.value).toBe('custom-view:1')

    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValue({
      ...customView,
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: [],
        sorts: activeSorts.value as unknown as Record<string, unknown>[],
        display_mode: 'board',
      },
    })
    activeFilters.value = []
    await views.updateActiveCustomViewConfig()

    const updated = vi.mocked(viewPreferenceApi.updateCustomView).mock.calls[0]?.[2].config
    expect(updated).not.toHaveProperty('display_mode')
    expect(updated?.sorts).toEqual([{ field: 'last_event_at', direction: 'desc' }])
    expect(displayMode.value).toBe('board')
  })

  it('still opens a saved board view when display mode is not persisted', async () => {
    const displayMode = ref<ViewDisplayMode>('table')
    const views = useCustomFilterViews({
      viewKey: 'business-journeys.list',
      activeTab: ref('all'),
      activeFilters: ref<ListFilterCondition[]>([]),
      activeSorts: ref<ListSortCondition[]>([]),
      activeColumns: ref<ViewPreferenceItem['config']['columns']>([]),
      activeDisplayMode: displayMode,
      persistDisplayMode: false,
      refresh: vi.fn().mockResolvedValue(true),
    })
    views.customViews.value = [{
      ...customView,
      config: { ...customView.config, display_mode: 'board' },
    }]

    expect(views.applyCustomViewTab('custom-view:1')).toBe(true)
    await flushPromises()

    expect(displayMode.value).toBe('board')
  })

  it('creates a blank custom view with an unused sequential name and activates it', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([{ field: 'status', op: 'in', value: ['active'] }])
    const activeSorts = ref<ListSortCondition[]>([{ field: 'created_time', direction: 'desc' }])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'account_name', order: 0, visible: true },
    ])
    const refresh = vi.fn().mockResolvedValue(true)
    const onViewApplySuccess = vi.fn()
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
      onViewApplySuccess,
    })
    views.customViews.value = [{ ...customView, name: '未命名视图 1' }]
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      id: 9,
      preference_key: 'custom:9',
      name: '未命名视图 2',
      config: { version: 1, columns: activeColumns.value, filters: [], sorts: [] },
    })

    await views.createBlankCustomView()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('customers.list', {
      name: '未命名视图 2',
      config: { version: 1, columns: activeColumns.value, filters: [], sorts: [] },
    })
    expect(activeTab.value).toBe('custom-view:9')
    expect(activeFilters.value).toEqual([])
    expect(activeSorts.value).toEqual([])
    expect(onViewApplySuccess).toHaveBeenCalledWith('custom-view:9')
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('duplicates a custom view via tab.onDuplicate and exposes filterConditions on custom tabs', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const refresh = vi.fn().mockResolvedValue(true)
    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
    })
    const sourceView: ViewPreferenceItem = {
      ...customView,
      id: 3,
      name: '重点客户',
      config: {
        version: 1,
        columns: [{ key: 'account_name', order: 0, visible: true }],
        filters: [{ field: 'status', op: 'eq', value: ['active'] }],
        sorts: [{ field: 'created_time', direction: 'desc' }],
      },
    }
    views.customViews.value = [sourceView]
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...sourceView,
      id: 4,
      preference_key: 'custom:4',
      name: '重点客户 副本',
    })

    const [tab] = views.customViewTabs.value
    expect(tab?.filterConditions).toEqual([{ field: 'status', op: 'eq', value: ['active'] }])
    tab?.onDuplicate?.()
    await flushPromises()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('customers.list', {
      name: '重点客户 副本',
      config: sourceView.config,
    })
    expect(activeTab.value).toBe('custom-view:4')
    expect(activeFilters.value).toEqual([{ field: 'status', op: 'eq', value: ['active'] }])
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('exposes built-in preset filterConditions on tabs and materializes preset filters, sorts, and visibleColumns on save', async () => {
    const activeTab = ref('vip_sleeping')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'days_since_last_touchpoint', op: 'gte', value: 60 },
    ])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'account_name', order: 0, visible: true },
      { key: 'days_since_last_touchpoint', order: 1, visible: false },
      { key: 'total_contract_amount', order: 2, visible: false },
    ])
    const refresh = vi.fn().mockResolvedValue(true)

    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
      getBuiltInPreset: (tabKey) => {
        if (tabKey === 'vip_sleeping') {
          return {
            filters: [
              { field: 'total_contract_amount', op: 'gte', value: 100000 },
              { field: 'days_since_last_touchpoint', op: 'gte', value: 30 },
            ],
            sorts: [{ field: 'days_since_last_touchpoint', direction: 'desc' }],
            visibleColumns: ['days_since_last_touchpoint', 'total_contract_amount'],
          }
        }
        return { filters: [], sorts: [] }
      },
    })

    // Built-in tabs expose preset filterConditions
    const tabs = views.mergeTabs([
      { key: 'all', label: '全部客户' },
      { key: 'vip_sleeping', label: '大客沉睡' },
    ])
    expect(tabs.find((tab) => tab.key === 'vip_sleeping')?.filterConditions).toEqual([
      { field: 'total_contract_amount', op: 'gte', value: 100000 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 30 },
    ])
    expect(tabs.find((tab) => tab.key === 'all')?.filterConditions).toEqual([])

    // Saving from a built-in preset tab merges preset filters (explicit user filter wins on same field),
    // falls back to preset sorts, and forces preset visibleColumns visible in the saved snapshot.
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      id: 12,
      preference_key: 'custom:12',
      name: '大客沉睡',
    })
    await views.saveAsCustomView([{ field: 'days_since_last_touchpoint', op: 'gte', value: 60 }])

    const createCalls = vi.mocked(viewPreferenceApi.createCustomView).mock.calls
    const createCall = createCalls[createCalls.length - 1]
    expect(createCall?.[0]).toBe('customers.list')
    expect(createCall?.[1].config.filters).toEqual([
      { field: 'total_contract_amount', op: 'gte', value: 100000 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 60 },
    ])
    expect(createCall?.[1].config.sorts).toEqual([
      { field: 'days_since_last_touchpoint', direction: 'desc' },
    ])
    expect(createCall?.[1].config.columns.find((col) => col.key === 'days_since_last_touchpoint')?.visible).toBe(true)
    expect(createCall?.[1].config.columns.find((col) => col.key === 'total_contract_amount')?.visible).toBe(true)
  })

  it('creates and activates a custom view from a recommended template', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const refresh = vi.fn().mockResolvedValue(true)
    const onViewApplySuccess = vi.fn()
    const template = {
      key: 'vip_sleeping',
      name: '大客户沉睡预警',
      description: '累计合同金额 ≥ 50万 · 30天未触达',
      filters: [
        { field: 'total_contract_amount', op: 'gte' as const, value: 500000 },
        { field: 'days_since_last_touchpoint', op: 'gte' as const, value: 30 },
      ],
      sorts: [{ field: 'days_since_last_touchpoint', direction: 'desc' as const }],
      columns: [
        { key: 'total_contract_amount', visible: true },
        { key: 'days_since_last_touchpoint', visible: true },
        { key: 'last_touchpoint_at', visible: true },
      ],
    }
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValue({
      ...customView,
      id: 21,
      preference_key: 'custom:21',
      name: template.name,
      config: {
        version: 1,
        filters: template.filters.map((filter) => ({ ...filter })) as unknown as ViewPreferenceItem['config']['filters'],
        sorts: template.sorts.map((sort) => ({ ...sort })) as unknown as ViewPreferenceItem['config']['sorts'],
        columns: template.columns.map((column) => ({ ...column })),
      },
    })

    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      refresh,
      onViewApplySuccess,
    })

    await views.createCustomViewFromTemplate(template)

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('customers.list', {
      name: '大客户沉睡预警',
      config: {
        version: 1,
        filters: template.filters,
        sorts: template.sorts,
        columns: template.columns,
      },
    })
    expect(activeTab.value).toBe('custom-view:21')
    expect(activeFilters.value).toEqual(template.filters)
    expect(activeSorts.value).toEqual(template.sorts)
    expect(activeColumns.value).toEqual(template.columns)
    expect(onViewApplySuccess).toHaveBeenCalledWith('custom-view:21')
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('creates a team shared view with summaries and readable filter/sort dialog previews', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([
      { field: 'status', op: 'eq', value: 'ACTIVE' },
    ])
    const activeSorts = ref<ListSortCondition[]>([
      { field: 'total_amount', direction: 'desc' },
    ])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([
      { key: 'total_amount', order: 0, visible: true },
    ])
    const activeSummaries = ref<Record<string, SummaryMetric>>({
      total_amount: 'sum',
      win_probability: 'avg',
    })
    const filterFields = ref<ListFilterField[]>([
      {
        key: 'status',
        label: '状态',
        type: 'enum',
        options: [{ value: 'ACTIVE', label: '进行中' }],
      },
    ])
    const sortFields = ref<ListSortField[]>([
      { key: 'total_amount', label: '预计金额', type: 'number' },
    ])
    const refresh = vi.fn().mockResolvedValue(true)

    vi.mocked(saveViewDialog).mockResolvedValueOnce({ name: 'Q4 重点商机', scope: 'team' })
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValueOnce({
      ...customView,
      id: 31,
      scope: 'team',
      preference_key: 'custom:31',
      name: 'Q4 重点商机',
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: activeFilters.value as unknown as Record<string, unknown>[],
        sorts: activeSorts.value as unknown as Record<string, unknown>[],
        summaries: { total_amount: 'sum', win_probability: 'avg' },
      },
    })

    const views = useCustomFilterViews({
      viewKey: 'opportunities.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeSummaries,
      canManageTeamView: ref(true),
      filterFields,
      sortFields,
      refresh,
    })

    await views.saveCurrentAsCustomView()

    expect(saveViewDialog).toHaveBeenCalledWith(expect.objectContaining({
      canShareToTeam: true,
      filterCount: 1,
      filterPreview: '状态 属于 进行中',
      sortCount: 1,
      sortPreview: '预计金额 从大到小',
    }))
    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('opportunities.list', {
      name: 'Q4 重点商机',
      scope: 'team',
      config: {
        version: 1,
        columns: activeColumns.value,
        filters: activeFilters.value,
        sorts: activeSorts.value,
        summaries: { total_amount: 'sum', win_probability: 'avg' },
      },
    })
    expect(activeTab.value).toBe('custom-view:31')
    expect(views.activeViewScope.value).toBe('team')
    expect(views.activeViewName.value).toBe('Q4 重点商机')
    expect(views.isTeamViewDirty.value).toBe(false)
    expect(toast.success).toHaveBeenCalledWith('已保存为团队共享视图')
  })

  it('enforces Q4=A three-segment ordering and pins within each segment independently', async () => {
    const teamA: ViewPreferenceItem = { ...customView, id: 10, scope: 'team', preference_key: 'custom:10', name: '团队 A', sort_order: null }
    const teamB: ViewPreferenceItem = { ...customView, id: 11, scope: 'team', preference_key: 'custom:11', name: '团队 B', sort_order: null }
    const personalA: ViewPreferenceItem = { ...customView, id: 20, scope: 'personal', preference_key: 'custom:20', name: '个人 A', sort_order: null }
    const personalB: ViewPreferenceItem = { ...customView, id: 21, scope: 'personal', preference_key: 'custom:21', name: '个人 B', sort_order: null }

    const views = useCustomFilterViews({
      viewKey: 'customers.list',
      activeTab: ref('all'),
      activeFilters: ref([]),
      activeSorts: ref([]),
      activeColumns: ref([]),
      canManageTeamView: ref(true),
      refresh: vi.fn().mockResolvedValue(true),
    })
    views.customViews.value = [personalA, teamA, personalB, teamB]

    const builtIns = [
      { key: 'all', label: '全部客户' },
      { key: 'public', label: '公海客户' },
    ]
    expect(views.mergeTabs(builtIns).map((tab) => tab.label)).toEqual([
      '全部客户', '公海客户', '团队 A', '团队 B', '个人 A', '个人 B',
    ])

    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValueOnce({ ...teamB, sort_order: -1 })
    views.customViewTabs.value.find((tab) => tab.key === 'custom-view:11')?.onMoveToFirst?.()
    await flushPromises()

    expect(viewPreferenceApi.updateCustomView).toHaveBeenCalledWith('customers.list', 11, { sort_order: -1 })
    expect(views.mergeTabs(builtIns).map((tab) => tab.label)).toEqual([
      '全部客户', '公海客户', '团队 B', '团队 A', '个人 A', '个人 B',
    ])

    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValueOnce({ ...personalB, sort_order: -1 })
    views.customViewTabs.value.find((tab) => tab.key === 'custom-view:21')?.onMoveToFirst?.()
    await flushPromises()

    expect(viewPreferenceApi.updateCustomView).toHaveBeenLastCalledWith('customers.list', 21, { sort_order: -1 })
    expect(views.mergeTabs(builtIns).map((tab) => tab.label)).toEqual([
      '全部客户', '公海客户', '团队 B', '团队 A', '个人 B', '个人 A',
    ])
  })

  it('protects team views from auto-overwrite, tracks dirty state, and supports restore, explicit update, and save-as-personal', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const activeColumns = ref<ViewPreferenceItem['config']['columns']>([])
    const activeSummaries = ref<Record<string, SummaryMetric>>({})
    const refresh = vi.fn().mockResolvedValue(true)

    const teamView: ViewPreferenceItem = {
      ...customView,
      id: 40,
      scope: 'team',
      preference_key: 'custom:40',
      name: '全队商机池',
      config: {
        version: 1,
        columns: [{ key: 'total_amount', order: 0, visible: true }],
        filters: [{ field: 'status', op: 'eq', value: 'OPEN' }],
        sorts: [{ field: 'total_amount', direction: 'desc' }],
        summaries: { total_amount: 'sum' },
      },
    }

    const views = useCustomFilterViews({
      viewKey: 'opportunities.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns,
      activeSummaries,
      canManageTeamView: ref(true),
      refresh,
    })
    views.customViews.value = [teamView]

    views.applyCustomViewTab('custom-view:40')
    await flushPromises()
    expect(views.activeViewScope.value).toBe('team')
    expect(views.isTeamViewDirty.value).toBe(false)

    // Mutating filters/sorts/columns/summaries must NOT auto-PATCH the team view
    activeFilters.value = [{ field: 'status', op: 'eq', value: 'WON' }]
    activeSorts.value = [{ field: 'total_amount', direction: 'asc' }]
    await views.saveActiveCustomViewColumns([{ key: 'total_amount', order: 0, visible: false }])
    await views.saveActiveCustomViewSummaries({ total_amount: 'avg' })
    await views.updateActiveCustomViewConfig()

    expect(viewPreferenceApi.updateCustomView).not.toHaveBeenCalled()
    expect(views.isTeamViewDirty.value).toBe(true)
    expect(views.teamViewDirtySummary.value).toBe('筛选条件、排序规则、列配置、列底汇总')

    // Restore cleanly reverts all mutated dimensions and refreshes
    await views.restoreTeamViewOriginal()
    expect(activeFilters.value).toEqual([{ field: 'status', op: 'eq', value: 'OPEN' }])
    expect(activeSorts.value).toEqual([{ field: 'total_amount', direction: 'desc' }])
    expect(activeColumns.value).toEqual([{ key: 'total_amount', order: 0, visible: true }])
    expect(activeSummaries.value).toEqual({ total_amount: 'sum' })
    expect(views.isTeamViewDirty.value).toBe(false)

    // Explicit manager update PATCHes and clears dirty state
    activeFilters.value = [{ field: 'status', op: 'eq', value: 'WON' }]
    expect(views.isTeamViewDirty.value).toBe(true)
    vi.mocked(viewPreferenceApi.updateCustomView).mockResolvedValueOnce({
      ...teamView,
      config: {
        ...teamView.config,
        filters: [{ field: 'status', op: 'eq', value: 'WON' }],
      },
    })
    await views.updateActiveTeamViewConfig()

    expect(viewPreferenceApi.updateCustomView).toHaveBeenCalledTimes(1)
    const [updateViewKey, updateId, updateBody] = vi.mocked(viewPreferenceApi.updateCustomView).mock.calls[0] ?? []
    expect(updateViewKey).toBe('opportunities.list')
    expect(updateId).toBe(40)
    expect(updateBody?.config?.filters).toEqual([{ field: 'status', op: 'eq', value: 'WON' }])
    expect(updateBody?.config?.summaries).toEqual({ total_amount: 'sum' })
    expect(views.isTeamViewDirty.value).toBe(false)
    expect(toast.success).toHaveBeenCalledWith('已更新团队共享视图')

    // Save team view as personal creates a personal copy with canShareToTeam: false
    activeSummaries.value = { total_amount: 'max' }
    vi.mocked(saveViewDialog).mockResolvedValueOnce({ name: '全队商机池（我的）', scope: 'personal' })
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValueOnce({
      ...teamView,
      id: 41,
      scope: 'personal',
      preference_key: 'custom:41',
      name: '全队商机池（我的）',
      config: {
        ...teamView.config,
        filters: [{ field: 'status', op: 'eq', value: 'WON' }],
        summaries: { total_amount: 'max' },
      },
    })
    await views.saveTeamViewAsPersonal()

    expect(saveViewDialog).toHaveBeenCalledWith(expect.objectContaining({
      title: '另存为我的视图',
      initialName: '全队商机池（我的）',
      initialScope: 'personal',
      canShareToTeam: false,
    }))
    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('opportunities.list', expect.objectContaining({
      name: '全队商机池（我的）',
      scope: 'personal',
    }))
    expect(activeTab.value).toBe('custom-view:41')
    expect(views.activeViewScope.value).toBe('personal')
  })

  it('sanitizes team view filters per Q1=A without marking the view dirty and shows info toast when trimmed', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const refresh = vi.fn().mockResolvedValue(true)
    const teamView: ViewPreferenceItem = {
      ...customView,
      id: 50,
      scope: 'team',
      preference_key: 'custom:50',
      name: '高价值商机',
      config: {
        version: 1,
        columns: [],
        filters: [
          { field: 'status', op: 'eq', value: 'OPEN' },
          { field: 'total_amount', op: 'gte', value: 100000 },
        ],
        sorts: [],
      },
    }
    const sanitizeTeamViewFilters = vi.fn((filters: ListFilterCondition[]) => ({
      filters: filters.filter((f) => f.field !== 'total_amount'),
      trimmedReasons: ['已跳过无权查看的字段筛选条件'],
    }))

    const views = useCustomFilterViews({
      viewKey: 'opportunities.list',
      activeTab,
      activeFilters,
      activeSorts: ref([]),
      activeColumns: ref([]),
      sanitizeTeamViewFilters,
      refresh,
    })
    views.customViews.value = [teamView]

    views.applyCustomViewTab('custom-view:50')
    await flushPromises()

    expect(sanitizeTeamViewFilters).toHaveBeenCalledWith([
      { field: 'status', op: 'eq', value: 'OPEN' },
      { field: 'total_amount', op: 'gte', value: 100000 },
    ])
    expect(activeFilters.value).toEqual([{ field: 'status', op: 'eq', value: 'OPEN' }])
    expect(views.isTeamViewDirty.value).toBe(false)
    expect(toast.info).toHaveBeenCalledWith('已按当前权限自动调整筛选条件：已跳过无权查看的字段筛选条件')
  })

  it('strips unauthorized sort fields on team view apply and duplicate without marking dirty', async () => {
    const activeTab = ref('all')
    const activeFilters = ref<ListFilterCondition[]>([])
    const activeSorts = ref<ListSortCondition[]>([])
    const refresh = vi.fn().mockResolvedValue(true)
    const sortFields = ref<ListSortField[]>([
      { key: 'created_time', label: '创建时间', type: 'date' },
      Object.assign(
        { key: 'owner', label: '负责人', type: 'enum' as const },
        { apiKey: 'owner_id' },
      ),
    ])
    const teamView: ViewPreferenceItem = {
      ...customView,
      id: 51,
      scope: 'team',
      preference_key: 'custom:51',
      name: '按敏感毛利排序的团队视图',
      config: {
        version: 1,
        columns: [],
        filters: [],
        sorts: [
          { field: 'created_time', direction: 'desc' },
          { field: 'secret_margin', direction: 'desc' },
          { field: 'owner_id', direction: 'asc' },
        ],
      },
    }

    const views = useCustomFilterViews({
      viewKey: 'opportunities.list',
      activeTab,
      activeFilters,
      activeSorts,
      activeColumns: ref([]),
      sortFields,
      refresh,
    })
    views.customViews.value = [teamView]

    views.applyCustomViewTab('custom-view:51')
    await flushPromises()

    expect(activeSorts.value).toEqual([
      { field: 'created_time', direction: 'desc' },
      { field: 'owner_id', direction: 'asc' },
    ])
    expect(views.isTeamViewDirty.value).toBe(false)
    expect(toast.info).toHaveBeenCalledWith('已按当前权限自动调整筛选条件：已跳过无权查看的排序条件')

    vi.mocked(toast.info).mockClear()
    vi.mocked(viewPreferenceApi.createCustomView).mockResolvedValueOnce({
      ...teamView,
      id: 52,
      scope: 'personal',
      preference_key: 'custom:52',
      name: '按敏感毛利排序的团队视图 副本',
      config: {
        version: 1,
        columns: [],
        filters: [],
        sorts: [
          { field: 'created_time', direction: 'desc' },
          { field: 'owner_id', direction: 'asc' },
        ],
      },
    })

    const teamTab = views.customViewTabs.value.find((tab) => tab.key === 'custom-view:51')
    teamTab?.onDuplicate?.()
    await flushPromises()

    expect(viewPreferenceApi.createCustomView).toHaveBeenCalledWith('opportunities.list', expect.objectContaining({
      scope: 'personal',
      // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
      config: expect.objectContaining({
        sorts: [
          { field: 'created_time', direction: 'desc' },
          { field: 'owner_id', direction: 'asc' },
        ],
      }),
    }))
    expect(toast.info).toHaveBeenCalledWith('已按当前权限自动调整筛选条件：已跳过无权查看的排序条件')
  })

  it('falls back to the built-in tab, reloads views, and warns on HTTP 404 when updating or deleting a team view', async () => {
    const activeTab = ref('custom-view:60')
    const activeFilters = ref<ListFilterCondition[]>([{ field: 'status', op: 'eq', value: 'OPEN' }])
    const refresh = vi.fn().mockResolvedValue(true)
    const teamView: ViewPreferenceItem = {
      ...customView,
      id: 60,
      scope: 'team',
      preference_key: 'custom:60',
      name: '即将失效的团队视图',
    }

    const views = useCustomFilterViews({
      viewKey: 'opportunities.list',
      activeTab,
      activeFilters,
      activeSorts: ref([]),
      activeColumns: ref([]),
      canManageTeamView: ref(true),
      defaultBuiltInTabKey: 'active',
      refresh,
    })
    views.customViews.value = [teamView]

    // 404 on updateActiveTeamViewConfig
    vi.mocked(viewPreferenceApi.updateCustomView).mockRejectedValueOnce({ response: { status: 404 } })
    vi.mocked(viewPreferenceApi.listCustomViews).mockResolvedValueOnce({ view_key: 'opportunities.list', items: [] })
    await views.updateActiveTeamViewConfig()

    expect(toast.warning).toHaveBeenCalledWith('该团队视图已被删除')
    expect(viewPreferenceApi.listCustomViews).toHaveBeenCalledWith('opportunities.list', { skipErrorNotification: true })
    expect(activeTab.value).toBe('active')
    expect(views.customViews.value).toEqual([])
    expect(refresh).toHaveBeenCalledTimes(1)

    // 404 on deleteCustomView
    views.customViews.value = [teamView]
    activeTab.value = 'custom-view:60'
    vi.mocked(viewPreferenceApi.deleteCustomView).mockRejectedValueOnce({ status: 404 })
    vi.mocked(viewPreferenceApi.listCustomViews).mockResolvedValueOnce({ view_key: 'opportunities.list', items: [] })

    const teamTab = views.customViewTabs.value.find((tab) => tab.key === 'custom-view:60')
    teamTab?.onDelete?.()
    await flushPromises()

    expect(confirmDialog).toHaveBeenCalledTimes(1)
    expect(toast.warning).toHaveBeenCalledTimes(2)
    expect(activeTab.value).toBe('active')
    expect(refresh).toHaveBeenCalledTimes(2)
  })
})
