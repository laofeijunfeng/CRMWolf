import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { toast } from 'vue-sonner'
import { viewPreferenceApi, type ViewDisplayMode, type ViewPreferenceConfig, type ViewPreferenceItem } from '@/api/viewPreference'
import type { TabItem } from '@/stores/header'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'

import { confirmDelete } from '@/utils/confirmDialog'
import { renameDialog } from '@/utils/renameDialog'
import type { FeedbackError } from '@/types/feedback'

const CUSTOM_VIEW_TAB_PREFIX = 'custom-view:'

export interface BuiltInViewPreset {
  filters: ListFilterCondition[]
  sorts?: ListSortCondition[]
  visibleColumns?: readonly string[]
}

export interface CustomViewTemplate {
  key: string
  name: string
  description: string
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
  columns: ViewPreferenceConfig['columns']
}

interface UseCustomFilterViewsOptions {
  viewKey: string
  activeTab: Ref<string>
  activeFilters: Ref<ListFilterCondition[]>
  activeSorts: Ref<ListSortCondition[]>
  activeColumns: Ref<ViewPreferenceConfig['columns']>
  activeDisplayMode?: Ref<ViewDisplayMode>
  // false：仍读取已保存的展示方式，创建和写回都不带 display_mode
  persistDisplayMode?: boolean
  builtInDisplayMode?: ViewDisplayMode
  normalizeDisplayMode?: (mode: ViewDisplayMode | null | undefined) => ViewDisplayMode
  getBuiltInPreset?: (tabKey: string) => BuiltInViewPreset | undefined
  refresh: () => boolean | undefined | Promise<unknown>
  onViewApplySuccess?: (tabKey: string) => void
}

interface UseCustomFilterViewsReturn {
  customViews: Ref<ViewPreferenceItem[]>
  customViewTabs: ComputedRef<TabItem[]>
  loading: Ref<boolean>
  saving: Ref<boolean>
  loadCustomViews: () => Promise<void>
  saveAsCustomView: (filters: ListFilterCondition[]) => Promise<void>
  saveCurrentAsCustomView: () => Promise<void>
  createBlankCustomView: () => Promise<void>
  createCustomViewFromTemplate: (template: CustomViewTemplate) => Promise<void>
  mergeTabs: (builtInTabs: TabItem[]) => TabItem[]
  applyCustomViewTab: (tabKey: string) => boolean
  applying: Ref<boolean>
  applyError: Ref<FeedbackError | null>
  retryViewApply: () => Promise<void>
  consumeFailedViewApply: (tabKey: string) => boolean
  applyBuiltInTab: (tabKey: string) => boolean
  updateActiveCustomViewConfig: () => Promise<void>
  saveActiveCustomViewColumns: (columns: ViewPreferenceConfig['columns']) => Promise<void>
}

function buildTabKey(viewId: number): string {
  return `${CUSTOM_VIEW_TAB_PREFIX}${viewId}`
}

function buildViewConfig(
  filters: ListFilterCondition[],
  sorts: ListSortCondition[],
  columns: ViewPreferenceConfig['columns'],
  displayMode?: ViewDisplayMode
): ViewPreferenceConfig {
  return {
    version: 1,
    columns,
    filters: filters as unknown as Record<string, unknown>[],
    sorts: sorts as unknown as Record<string, unknown>[],
    ...(displayMode === undefined ? {} : { display_mode: displayMode }),
  }
}

export function isCustomFilterViewTab(tabKey: string): boolean {
  return tabKey.startsWith(CUSTOM_VIEW_TAB_PREFIX)
}

export function useCustomFilterViews(options: UseCustomFilterViewsOptions): UseCustomFilterViewsReturn {
  const customViews = ref<ViewPreferenceItem[]>([])
  const loading = ref(false)
  const saving = ref(false)
  const applying = ref(false)
  const applyError = ref<FeedbackError | null>(null)
  const failedViewTab = ref<string | null>(null)
  const builtInViewSnapshot = ref<ViewApplySnapshot | null>(null)
  const committedViewSnapshot = ref<ViewApplySnapshot | null>(null)
  const pendingViewApply = ref<PendingViewApply | null>(null)
  let viewApplySequence = 0
  let ignoreNextStateChange = false

  interface ViewApplySnapshot {
    activeTab: string
    filters: ListFilterCondition[]
    sorts: ListSortCondition[]
    columns: ViewPreferenceConfig['columns']
    displayMode?: ViewDisplayMode
  }

  interface PendingViewApply {
    target: ViewApplySnapshot
    previous: ViewApplySnapshot
  }

  const retiredDatePresetOperators: Record<string, true> = {
    past_1_day: true,
    past_3_months: true,
    past_6_months: true,
    past_1_year: true,
  }

  function cloneFilters(filters: ListFilterCondition[]): ListFilterCondition[] {
    return filters
      .filter((filter) => retiredDatePresetOperators[String(filter.op)] !== true)
      .map((filter) => ({
        ...filter,
        ...(Array.isArray(filter.value) ? { value: [...filter.value] } : {}),
      }))
  }

  function cloneSnapshot(snapshot: ViewApplySnapshot): ViewApplySnapshot {
    return {
      activeTab: snapshot.activeTab,
      filters: cloneFilters(snapshot.filters),
      sorts: snapshot.sorts.map((sort) => ({ ...sort })),
      columns: snapshot.columns.map((column) => ({ ...column })),
      ...(snapshot.displayMode === undefined ? {} : { displayMode: snapshot.displayMode }),
    }
  }

  function writableDisplayMode(): ViewDisplayMode | undefined {
    if (options.persistDisplayMode === false) return undefined
    return options.activeDisplayMode?.value
  }

  function captureCurrentSnapshot(): ViewApplySnapshot {
    return {
      activeTab: options.activeTab.value,
      filters: cloneFilters(options.activeFilters.value),
      sorts: options.activeSorts.value.map((sort) => ({ ...sort })),
      columns: options.activeColumns.value.map((column) => ({ ...column })),
      ...(options.activeDisplayMode === undefined ? {} : { displayMode: options.activeDisplayMode.value }),
    }
  }

  function captureCommittedSnapshot(): ViewApplySnapshot {
    if (committedViewSnapshot.value === null) {
      committedViewSnapshot.value = captureCurrentSnapshot()
    }
    return cloneSnapshot(committedViewSnapshot.value)
  }

  function restoreSnapshot(snapshot: ViewApplySnapshot, suppressStateWatch = false): void {
    if (suppressStateWatch) ignoreNextStateChange = true
    options.activeTab.value = snapshot.activeTab
    options.activeFilters.value = cloneFilters(snapshot.filters)
    options.activeSorts.value = snapshot.sorts.map((sort) => ({ ...sort }))
    options.activeColumns.value = snapshot.columns.map((column) => ({ ...column }))
    if (options.activeDisplayMode !== undefined && snapshot.displayMode !== undefined) {
      options.activeDisplayMode.value = snapshot.displayMode
    }
  }

  function snapshotsEqual(left: ViewApplySnapshot, right: ViewApplySnapshot): boolean {
    return JSON.stringify(left) === JSON.stringify(right)
  }

  watch(
    [
      options.activeTab,
      options.activeFilters,
      options.activeSorts,
      options.activeColumns,
      ...(options.activeDisplayMode === undefined ? [] : [options.activeDisplayMode]),
    ],
    () => {
      if (ignoreNextStateChange) {
        ignoreNextStateChange = false
        return
      }
      if (applying.value) {
        const pending = pendingViewApply.value
        if (pending !== null && !snapshotsEqual(captureCurrentSnapshot(), pending.target)) {
          // 用户在视图应用期间手动修改了筛选/排序/字段配置。
          // 这次修改优先于过期请求，避免 refresh() 将“请求过期”误判为应用失败并回滚用户输入。
          viewApplySequence += 1
          applying.value = false
          pendingViewApply.value = null
          applyError.value = null
          failedViewTab.value = null
          committedViewSnapshot.value = captureCurrentSnapshot()
        }
        return
      }
      committedViewSnapshot.value = captureCurrentSnapshot()
    },
    { deep: true },
  )

  function viewApplyFailure(): FeedbackError {
    return {
      title: '视图应用失败',
      description: '当前仍显示上一次成功加载的列表，可重试应用该视图',
      kind: 'unknown',
      retryable: true,
      variant: 'error',
    }
  }

  function buildCustomViewTab(view: ViewPreferenceItem): TabItem {
    return {
      key: buildTabKey(view.id),
      label: view.name ?? '未命名视图',
      isCustomView: true,
      viewKind: 'custom',
      customViewId: view.id,
      filterConditions: cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[]),
      onMoveToFirst: (): void => {
        void moveCustomViewToFirst(view)
      },
      onRename: (): void => {
        void renameCustomView(view)
      },
      onDuplicate: (): void => {
        void duplicateCustomView(view)
      },
      onDelete: (): void => {
        void deleteCustomView(view)
      }
    }
  }

  const customViewTabs = computed<TabItem[]>(() =>
    customViews.value.map((view) => buildCustomViewTab(view))
  )

  function findViewByTabKey(tabKey: string): ViewPreferenceItem | undefined {
    if (!isCustomFilterViewTab(tabKey)) return undefined
    const id = Number(tabKey.slice(CUSTOM_VIEW_TAB_PREFIX.length))
    if (!Number.isInteger(id)) return undefined
    return customViews.value.find((view) => view.id === id)
  }

  async function loadCustomViews(): Promise<void> {
    loading.value = true
    try {
      const response = await viewPreferenceApi.listCustomViews(options.viewKey, { skipErrorNotification: true })
      customViews.value = response.items
      const firstMovedView = response.items.find((view) => view.sort_order !== null)
      if (firstMovedView !== undefined && !isCustomFilterViewTab(options.activeTab.value)) {
        applyCustomViewTab(buildTabKey(firstMovedView.id))
      }
    } catch {
      toast.error('自定义视图加载失败')
    } finally {
      loading.value = false
    }
  }

  function materializeSnapshotFilters(filters: ListFilterCondition[]): ListFilterCondition[] {
    const builtInFilters = isCustomFilterViewTab(options.activeTab.value)
      ? []
      : options.getBuiltInPreset?.(options.activeTab.value)?.filters ?? []
    const explicitFields = new Set(filters.map((filter) => filter.field))
    return cloneFilters([
      ...builtInFilters.filter((filter) => !explicitFields.has(filter.field)),
      ...filters,
    ])
  }

  function materializeSnapshotSorts(sorts: ListSortCondition[]): ListSortCondition[] {
    if (sorts.length > 0 || isCustomFilterViewTab(options.activeTab.value)) {
      return sorts.map((sort) => ({ ...sort }))
    }
    return (options.getBuiltInPreset?.(options.activeTab.value)?.sorts ?? []).map((sort) => ({ ...sort }))
  }

  function materializeSnapshotColumns(columns: ViewPreferenceConfig['columns']): ViewPreferenceConfig['columns'] {
    const base = columns.map((col) => ({ ...col }))
    if (isCustomFilterViewTab(options.activeTab.value)) return base
    const forcedKeys = options.getBuiltInPreset?.(options.activeTab.value)?.visibleColumns ?? []
    if (forcedKeys.length === 0) return base
    const existingByKey = new Map(base.map((col) => [col.key, col]))
    let maxOrder = base.reduce((acc, col) => Math.max(acc, col.order ?? 0), -10)
    for (const key of forcedKeys) {
      const existing = existingByKey.get(key)
      if (existing) {
        existing.visible = true
      } else {
        maxOrder += 10
        base.push({ key, order: maxOrder, visible: true })
      }
    }
    return base
  }

  async function createCustomView(filters: ListFilterCondition[], name: string): Promise<void> {
    const trimmedName = name.trim()
    if (trimmedName === '') return
    const source = captureCurrentSnapshot()
    saving.value = true
    try {
      const view = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: trimmedName,
        config: buildViewConfig(
          materializeSnapshotFilters(filters),
          materializeSnapshotSorts(options.activeSorts.value),
          materializeSnapshotColumns(options.activeColumns.value),
          writableDisplayMode(),
        )
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      options.activeFilters.value = cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[])
      options.activeSorts.value = (view.config.sorts ?? []) as unknown as ListSortCondition[]
      options.activeColumns.value = view.config.columns ?? []
      if (
        options.persistDisplayMode !== false
        && options.activeDisplayMode !== undefined
        && view.config.display_mode != null
      ) {
        options.activeDisplayMode.value = options.normalizeDisplayMode === undefined
          ? view.config.display_mode
          : options.normalizeDisplayMode(view.config.display_mode)
      }
      options.activeTab.value = buildTabKey(view.id)
      await options.refresh()
      toast.success('已另存为视图')
    } catch {
      toast.error('另存为视图失败')
    } finally {
      saving.value = false
    }
  }

  async function promptAndCreate(filters: ListFilterCondition[]): Promise<void> {
    const name = await renameDialog({
      title: '另存为视图',
      description: '保存当前筛选、排序和隐藏列。搜索词不保存。',
      initialName: '',
      confirmText: '确定',
      cancelText: '取消',
      maxLength: 100,
    })
    if (name === null) return
    await createCustomView(filters, name)
  }

  async function saveAsCustomView(filters: ListFilterCondition[]): Promise<void> {
    const hasSorts = options.activeSorts.value.length > 0
    const hasHiddenColumns = options.activeColumns.value.some((column) => column.visible === false)
    if (filters.length === 0 && !hasSorts && !hasHiddenColumns) return
    await promptAndCreate(filters)
  }

  async function saveCurrentAsCustomView(): Promise<void> {
    await promptAndCreate(options.activeFilters.value)
  }

  function nextBlankViewName(): string {
    const existing = new Set(customViews.value.map((item) => (item.name ?? '').trim()))
    let index = 1
    while (existing.has(`未命名视图 ${index}`)) {
      index += 1
    }
    return `未命名视图 ${index}`
  }

  function nextDuplicateViewName(sourceName: string): string {
    const base = sourceName.trim() || '未命名视图'
    const existing = new Set(customViews.value.map((item) => (item.name ?? '').trim()))
    const first = `${base} 副本`
    if (!existing.has(first)) return first
    let index = 2
    while (existing.has(`${first} ${index}`)) {
      index += 1
    }
    return `${first} ${index}`
  }

  async function createBlankCustomView(): Promise<void> {
    if (saving.value) return
    const source = captureCurrentSnapshot()
    saving.value = true
    try {
      const view = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: nextBlankViewName(),
        config: buildViewConfig(
          [],
          [],
          options.activeColumns.value.map((column) => ({ ...column })),
          writableDisplayMode(),
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      options.activeFilters.value = []
      options.activeSorts.value = []
      options.activeColumns.value = view.config.columns ?? []
      const tabKey = buildTabKey(view.id)
      options.activeTab.value = tabKey
      options.onViewApplySuccess?.(tabKey)
      await options.refresh()
      toast.success('已新建视图')
    } catch {
      toast.error('新建视图失败')
    } finally {
      saving.value = false
    }
  }

  async function createCustomViewFromTemplate(template: CustomViewTemplate): Promise<void> {
    if (saving.value) return
    const source = captureCurrentSnapshot()
    saving.value = true
    try {
      const filters = cloneFilters(template.filters)
      const sorts = template.sorts.map((sort) => ({ ...sort }))
      const columns = template.columns.map((column) => ({ ...column }))
      const view = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: template.name,
        config: buildViewConfig(
          filters,
          sorts,
          columns,
          writableDisplayMode(),
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      options.activeFilters.value = filters
      options.activeSorts.value = sorts
      options.activeColumns.value = view.config.columns ?? []
      const tabKey = buildTabKey(view.id)
      options.activeTab.value = tabKey
      options.onViewApplySuccess?.(tabKey)
      await options.refresh()
      toast.success('已新建视图')
    } catch {
      toast.error('新建视图失败')
    } finally {
      saving.value = false
    }
  }

  async function duplicateCustomView(view: ViewPreferenceItem): Promise<void> {
    if (saving.value) return
    const source = captureCurrentSnapshot()
    saving.value = true
    try {
      const duplicatedFilters = cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[])
      const duplicatedSorts = ((view.config.sorts ?? []) as unknown as ListSortCondition[]).map((sort) => ({ ...sort }))
      const duplicatedColumns = (view.config.columns ?? []).map((column) => ({ ...column }))
      const created = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: nextDuplicateViewName(view.name ?? '未命名视图'),
        config: buildViewConfig(
          duplicatedFilters,
          duplicatedSorts,
          duplicatedColumns,
          options.persistDisplayMode === false ? undefined : view.config.display_mode ?? writableDisplayMode(),
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, created]
      options.activeFilters.value = cloneFilters((created.config.filters ?? []) as unknown as ListFilterCondition[])
      options.activeSorts.value = (created.config.sorts ?? []) as unknown as ListSortCondition[]
      options.activeColumns.value = created.config.columns ?? []
      if (
        options.persistDisplayMode !== false
        && options.activeDisplayMode !== undefined
        && created.config.display_mode != null
      ) {
        options.activeDisplayMode.value = options.normalizeDisplayMode === undefined
          ? created.config.display_mode
          : options.normalizeDisplayMode(created.config.display_mode)
      }
      const tabKey = buildTabKey(created.id)
      options.activeTab.value = tabKey
      options.onViewApplySuccess?.(tabKey)
      await options.refresh()
      toast.success('已复制视图')
    } catch {
      toast.error('复制视图失败')
    } finally {
      saving.value = false
    }
  }

  function mergeTabs(builtInTabs: TabItem[]): TabItem[] {
    const pinnedTabs = customViews.value
      .filter((view) => view.sort_order !== null)
      .map((view) => buildCustomViewTab(view))
    const normalTabs = customViews.value
      .filter((view) => view.sort_order === null)
      .map((view) => buildCustomViewTab(view))

    const normalizedBuiltInTabs: TabItem[] = builtInTabs.map((tab) => ({
      ...tab,
      viewKind: 'built-in' as const,
      isCustomView: false,
      ...(options.getBuiltInPreset === undefined
        ? {}
        : { filterConditions: cloneFilters(options.getBuiltInPreset(tab.key)?.filters ?? []) }),
    }))
    return [...pinnedTabs, ...normalizedBuiltInTabs, ...normalTabs]
  }

  async function updateActiveCustomViewConfig(): Promise<void> {
    const view = findViewByTabKey(options.activeTab.value)
    if (!view) return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          options.activeFilters.value,
          options.activeSorts.value,
          options.activeColumns.value,
          writableDisplayMode(),
        )
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
    } catch {
      toast.error('自定义视图更新失败')
    }
  }

  async function performViewApply(target: ViewApplySnapshot, previous: ViewApplySnapshot): Promise<void> {
    const sequence = ++viewApplySequence
    pendingViewApply.value = { target: cloneSnapshot(target), previous: cloneSnapshot(previous) }
    applyError.value = null
    failedViewTab.value = null
    applying.value = true
    restoreSnapshot(target)

    try {
      const result = await options.refresh()
      if (sequence !== viewApplySequence) return
      if (result === false) {
        restoreSnapshot(previous, true)
        applyError.value = viewApplyFailure()
        failedViewTab.value = target.activeTab
        pendingViewApply.value = { target: cloneSnapshot(target), previous: cloneSnapshot(previous) }
      } else {
        committedViewSnapshot.value = cloneSnapshot(target)
        pendingViewApply.value = null
        options.onViewApplySuccess?.(target.activeTab)
      }
    } catch {
      if (sequence !== viewApplySequence) return
      restoreSnapshot(previous, true)
      applyError.value = viewApplyFailure()
      failedViewTab.value = target.activeTab
      pendingViewApply.value = { target: cloneSnapshot(target), previous: cloneSnapshot(previous) }
    } finally {
      if (sequence === viewApplySequence) applying.value = false
    }
  }

  function applyCustomViewTab(tabKey: string): boolean {
    const view = findViewByTabKey(tabKey)
    if (!view) return false

    const previous = captureCommittedSnapshot()
    if (!isCustomFilterViewTab(previous.activeTab)) {
      builtInViewSnapshot.value = cloneSnapshot(previous)
    }
    const target: ViewApplySnapshot = {
      activeTab: tabKey,
      filters: (view.config.filters ?? []) as unknown as ListFilterCondition[],
      sorts: (view.config.sorts ?? []) as unknown as ListSortCondition[],
      columns: view.config.columns ?? [],
      ...(options.activeDisplayMode === undefined
        ? {}
        : { displayMode: options.normalizeDisplayMode === undefined
          ? view.config.display_mode ?? 'table'
          : options.normalizeDisplayMode(view.config.display_mode) }),
    }
    void performViewApply(target, previous)
    return true
  }

  async function retryViewApply(): Promise<void> {
    const pending = pendingViewApply.value
    if (!pending) return
    await performViewApply(pending.target, pending.previous)
  }

  function consumeFailedViewApply(tabKey: string): boolean {
    if (failedViewTab.value !== tabKey) return false
    failedViewTab.value = null
    return true
  }

  function applyBuiltInTab(tabKey: string): boolean {
    if (isCustomFilterViewTab(tabKey)) return false

    // 内置 Tab 是同步切换路径。若用户在自定义视图请求尚未完成时切回内置 Tab，
    // 必须使旧请求失效，避免它返回后再次提交已过期的自定义视图状态。
    viewApplySequence += 1
    applying.value = false
    pendingViewApply.value = null
    applyError.value = null
    failedViewTab.value = null

    const wasCustomViewTab = isCustomFilterViewTab(options.activeTab.value)
    options.activeTab.value = tabKey
    if (wasCustomViewTab) {
      options.activeFilters.value = builtInViewSnapshot.value?.filters ?? []
      options.activeSorts.value = builtInViewSnapshot.value?.sorts ?? []
      options.activeColumns.value = builtInViewSnapshot.value?.columns ?? []
      if (options.activeDisplayMode !== undefined) {
        options.activeDisplayMode.value = builtInViewSnapshot.value?.displayMode
          ?? options.builtInDisplayMode
          ?? options.activeDisplayMode.value
      }
      builtInViewSnapshot.value = null
    }
    committedViewSnapshot.value = captureCurrentSnapshot()
    return wasCustomViewTab
  }

  async function saveActiveCustomViewColumns(columns: ViewPreferenceConfig['columns']): Promise<void> {
    const view = findViewByTabKey(options.activeTab.value)
    if (!view) return

    options.activeColumns.value = columns
    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          options.activeFilters.value,
          options.activeSorts.value,
          columns,
          writableDisplayMode(),
        )
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
      toast.success('视图字段配置已保存')
    } catch {
      toast.error('视图字段配置保存失败')
    }
  }

  async function moveCustomViewToFirst(view: ViewPreferenceItem): Promise<void> {
    const sortOrders = customViews.value
      .map((item) => item.sort_order)
      .filter((sortOrder): sortOrder is number => sortOrder !== null)
    const nextSortOrder = Math.min(0, ...sortOrders) - 1

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        sort_order: nextSortOrder,
      })
      customViews.value = customViews.value
        .map((item) => item.id === updated.id ? updated : item)
        .sort((left, right) => {
          const leftPinned = left.sort_order !== null
          const rightPinned = right.sort_order !== null
          if (leftPinned !== rightPinned) return leftPinned ? -1 : 1
          if (left.sort_order !== null && right.sort_order !== null && left.sort_order !== right.sort_order) {
            return left.sort_order - right.sort_order
          }
          return left.id - right.id
        })
      toast.success('已移到最前')
    } catch {
      toast.error('视图排序更新失败')
    }
  }

  async function renameCustomView(view: ViewPreferenceItem): Promise<void> {
    const nextName = await renameDialog({
      title: '重命名视图',
      initialName: view.name ?? '',
      maxLength: 100,
    })
    const normalizedName = nextName?.trim()
    if (normalizedName === undefined || normalizedName === '' || normalizedName === view.name) return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, { name: normalizedName })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
      toast.success('视图已重命名')
    } catch {
      toast.error('视图重命名失败')
    }
  }

  async function deleteCustomView(view: ViewPreferenceItem): Promise<void> {
    const confirmed = await confirmDelete(view.name ?? '该视图')
    if (!confirmed) return

    try {
      await viewPreferenceApi.deleteCustomView(options.viewKey, view.id)
      customViews.value = customViews.value.filter((item) => item.id !== view.id)
      if (options.activeTab.value === buildTabKey(view.id)) {
        options.activeTab.value = 'all'
        options.activeFilters.value = []
        options.activeSorts.value = []
        options.activeColumns.value = []
        await options.refresh()
      }
      toast.success('视图已删除')
    } catch {
      toast.error('视图删除失败')
    }
  }

  return {
    customViews,
    customViewTabs,
    loading,
    saving,
    loadCustomViews,
    saveAsCustomView,
    saveCurrentAsCustomView,
    createBlankCustomView,
    createCustomViewFromTemplate,
    mergeTabs,
    applyCustomViewTab,
    applying,
    applyError,
    retryViewApply,
    consumeFailedViewApply,
    applyBuiltInTab,
    updateActiveCustomViewConfig,
    saveActiveCustomViewColumns,
  }
}
