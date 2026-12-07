import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { useCustomFilterViews } from '../useCustomFilterViews'
import { viewPreferenceApi } from '@/api/viewPreference'
import { renameDialog } from '@/utils/renameDialog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { ViewDisplayMode, ViewPreferenceItem } from '@/api/viewPreference'

vi.mock('vue-sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDelete: vi.fn(),
}))

vi.mock('@/utils/renameDialog', () => ({
  renameDialog: vi.fn(),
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
    vi.mocked(renameDialog).mockResolvedValue('跟进中的我的客户')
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

  it('moves a custom view before built-in tabs', async () => {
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

    expect(mergedTabs.map((tab) => tab.label)).toEqual(['视图 2', '所有客户', '公海客户', '视图 1'])
    expect(mergedTabs.map((tab) => tab.viewKind)).toEqual(['custom', 'built-in', 'built-in', 'custom'])
    expect(mergedTabs.slice(1, 3).every((tab) => tab.isCustomView === false)).toBe(true)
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

    expect(renameDialog).not.toHaveBeenCalled()
    expect(viewPreferenceApi.createCustomView).not.toHaveBeenCalled()
  })

  it('asks for a name and does not create a view when the dialog is cancelled', async () => {
    vi.mocked(renameDialog).mockResolvedValueOnce(null)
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
    const displayMode = ref<ViewDisplayMode>('chart')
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
      config: {
        version: 1,
        columns: [{ key: 'product_name', order: 1, visible: false }],
        filters: [{ field: 'owner_id', op: 'in', value: ['7'] }],
        sorts: [{ field: 'last_event_at', direction: 'desc' }],
      },
    })
    expect(displayMode.value).toBe('chart')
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
    expect(displayMode.value).toBe('chart')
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
})
