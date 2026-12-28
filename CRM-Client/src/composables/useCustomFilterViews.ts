import { getActivePinia } from 'pinia'
import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { toast } from 'vue-sonner'
import {
  viewPreferenceApi,
  type SummaryMetric,
  type ViewDisplayMode,
  type ViewPreferenceConfig,
  type ViewPreferenceItem,
  type ViewPreferenceScope,
} from '@/api/viewPreference'
import type { TabItem } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import type { ListFilterCondition, ListFilterField } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition, ListSortField } from '@/components/crmwolf/listSortTypes'
import { buildFilterSummaryItems, buildSortSummaryItems } from '@/components/crmwolf/listViewState'

import { confirmDelete, confirmDialog } from '@/utils/confirmDialog'
import { renameDialog } from '@/utils/renameDialog'
import { saveViewDialog, type SaveViewDialogOptions } from '@/utils/saveViewDialog'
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

export interface SanitizeTeamViewFiltersResult {
  filters: ListFilterCondition[]
  trimmedReasons?: string[] | undefined
}

export interface UseCustomFilterViewsOptions {
  viewKey: string
  activeTab: Ref<string>
  activeFilters: Ref<ListFilterCondition[]>
  activeSorts: Ref<ListSortCondition[]>
  activeColumns: Ref<ViewPreferenceConfig['columns']>
  activeSummaries?: Ref<Record<string, SummaryMetric>> | undefined
  activeDisplayMode?: Ref<ViewDisplayMode>
  // false：仍读取已保存的展示方式，创建和写回都不带 display_mode
  persistDisplayMode?: boolean
  builtInDisplayMode?: ViewDisplayMode
  normalizeDisplayMode?: (mode: ViewDisplayMode | null | undefined) => ViewDisplayMode
  getBuiltInPreset?: (tabKey: string) => BuiltInViewPreset | undefined
  canManageTeamView?: ComputedRef<boolean> | Ref<boolean> | undefined
  sanitizeTeamViewFilters?: ((filters: ListFilterCondition[]) => SanitizeTeamViewFiltersResult) | undefined
  defaultBuiltInTabKey?: string | undefined
  filterFields?: ComputedRef<ListFilterField[]> | Ref<ListFilterField[]> | undefined
  sortFields?: ComputedRef<ListSortField[]> | Ref<ListSortField[]> | undefined
  refresh: () => boolean | undefined | Promise<unknown>
  onViewApplySuccess?: (tabKey: string) => void
}

export interface UseCustomFilterViewsReturn {
  customViews: Ref<ViewPreferenceItem[]>
  teamViews: ComputedRef<ViewPreferenceItem[]>
  personalViews: ComputedRef<ViewPreferenceItem[]>
  customViewTabs: ComputedRef<TabItem[]>
  canManageTeamView: ComputedRef<boolean>
  activeCustomView: ComputedRef<ViewPreferenceItem | null>
  activeViewScope: ComputedRef<'built-in' | 'team' | 'personal'>
  activeViewName: ComputedRef<string>
  isTeamViewDirty: ComputedRef<boolean>
  teamViewDirtySummary: ComputedRef<string>
  updatingTeamView: Ref<boolean>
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
  saveActiveCustomViewSummaries: (summaries: Record<string, SummaryMetric>) => Promise<void>
  updateActiveTeamViewConfig: () => Promise<void>
  restoreTeamViewOriginal: () => Promise<void>
  saveTeamViewAsPersonal: () => Promise<void>
}

function buildTabKey(viewId: number): string {
  return `${CUSTOM_VIEW_TAB_PREFIX}${viewId}`
}

function cloneSummaries(summaries: Record<string, SummaryMetric> | undefined): Record<string, SummaryMetric> {
  if (summaries === undefined) return {}
  const result: Record<string, SummaryMetric> = {}
  for (const key of Object.keys(summaries).sort()) {
    const value = summaries[key]
    if (value !== undefined) {
      result[key] = value
    }
  }
  return result
}

function buildViewConfig(
  filters: ListFilterCondition[],
  sorts: ListSortCondition[],
  columns: ViewPreferenceConfig['columns'],
  displayMode?: ViewDisplayMode,
  summaries?: Record<string, SummaryMetric>,
): ViewPreferenceConfig {
  return {
    version: 1,
    columns,
    filters: filters as unknown as Record<string, unknown>[],
    sorts: sorts as unknown as Record<string, unknown>[],
    ...(displayMode === undefined ? {} : { display_mode: displayMode }),
    ...(summaries === undefined ? {} : { summaries: cloneSummaries(summaries) }),
  }
}

function getHttpStatus(error: unknown): number | undefined {
  if (typeof error !== 'object' || error === null) return undefined
  if ('response' in error) {
    const response = (error as { response?: unknown }).response
    if (typeof response === 'object' && response !== null && 'status' in response) {
      const status = (response as { status?: unknown }).status
      if (typeof status === 'number') return status
    }
  }
  if ('status' in error) {
    const status = (error as { status?: unknown }).status
    if (typeof status === 'number') return status
  }
  return undefined
}

function sortViewsWithinGroup(views: ViewPreferenceItem[]): ViewPreferenceItem[] {
  return [...views].sort((left, right) => {
    const leftPinned = left.sort_order !== null
    const rightPinned = right.sort_order !== null
    if (leftPinned !== rightPinned) return leftPinned ? -1 : 1
    if (left.sort_order !== null && right.sort_order !== null && left.sort_order !== right.sort_order) {
      return left.sort_order - right.sort_order
    }
    return left.id - right.id
  })
}
export function isCustomFilterViewTab(tabKey: string): boolean {
  return tabKey.startsWith(CUSTOM_VIEW_TAB_PREFIX)
}

export function useCustomFilterViews(options: UseCustomFilterViewsOptions): UseCustomFilterViewsReturn {
  const customViews = ref<ViewPreferenceItem[]>([])
  const loading = ref(false)
  const saving = ref(false)
  const updatingTeamView = ref(false)
  const applying = ref(false)
  const applyError = ref<FeedbackError | null>(null)
  const failedViewTab = ref<string | null>(null)
  const builtInViewSnapshot = ref<ViewApplySnapshot | null>(null)
  const committedViewSnapshot = ref<ViewApplySnapshot | null>(null)
  const activeTeamBaseline = ref<ViewApplySnapshot | null>(null)
  const pendingViewApply = ref<PendingViewApply | null>(null)
  let viewApplySequence = 0
  let ignoreNextStateChange = false

  const permissionStore = options.canManageTeamView === undefined && getActivePinia() !== undefined
    ? usePermissionStore()
    : null

  const canManageTeamView = computed<boolean>(() => {
    if (options.canManageTeamView !== undefined) {
      return options.canManageTeamView.value
    }
    return permissionStore?.hasAnyPermission(['view:team:manage', 'system:config']) ?? false
  })

  interface ViewApplySnapshot {
    activeTab: string
    filters: ListFilterCondition[]
    sorts: ListSortCondition[]
    columns: ViewPreferenceConfig['columns']
    displayMode?: ViewDisplayMode
    summaries?: Record<string, SummaryMetric>
  }

  interface PendingViewApply {
    target: ViewApplySnapshot
    previous: ViewApplySnapshot
    targetTeamBaseline: ViewApplySnapshot | null
    previousTeamBaseline: ViewApplySnapshot | null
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
      ...(snapshot.summaries === undefined ? {} : { summaries: cloneSummaries(snapshot.summaries) }),
    }
  }

  function writableDisplayMode(): ViewDisplayMode | undefined {
    if (options.persistDisplayMode === false) return undefined
    return options.activeDisplayMode?.value
  }

  function writableSummaries(): Record<string, SummaryMetric> | undefined {
    if (options.activeSummaries === undefined) return undefined
    return cloneSummaries(options.activeSummaries.value)
  }

  function captureCurrentSnapshot(): ViewApplySnapshot {
    return {
      activeTab: options.activeTab.value,
      filters: cloneFilters(options.activeFilters.value),
      sorts: options.activeSorts.value.map((sort) => ({ ...sort })),
      columns: options.activeColumns.value.map((column) => ({ ...column })),
      ...(options.activeDisplayMode === undefined ? {} : { displayMode: options.activeDisplayMode.value }),
      ...(options.activeSummaries === undefined ? {} : { summaries: cloneSummaries(options.activeSummaries.value) }),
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
    if (options.activeSummaries !== undefined && snapshot.summaries !== undefined) {
      options.activeSummaries.value = cloneSummaries(snapshot.summaries)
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
      ...(options.activeSummaries === undefined ? [] : [options.activeSummaries]),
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
    const isTeam = view.scope === 'team'
    const canManage = isTeam && canManageTeamView.value
    const manageActions: Partial<TabItem> = !isTeam || canManage
      ? {
          onMoveToFirst: (): void => {
            void moveCustomViewToFirst(view)
          },
          onRename: (): void => {
            void renameCustomView(view)
          },
          onDelete: (): void => {
            void deleteCustomView(view)
          },
        }
      : {}

    return {
      key: buildTabKey(view.id),
      label: view.name ?? '未命名视图',
      isCustomView: true,
      viewKind: 'custom',
      viewScope: isTeam ? 'team' : 'personal',
      canManageTeamView: canManage,
      customViewId: view.id,
      filterConditions: cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[]),
      onDuplicate: (): void => {
        void duplicateCustomView(view)
      },
      ...(canManage
        ? {
            onUpdateFromCurrent: (): void => {
              void updateTeamViewConfigById(view)
            },
          }
        : {}),
      ...manageActions,
    }
  }

  const teamViews = computed<ViewPreferenceItem[]>(() =>
    sortViewsWithinGroup(customViews.value.filter((view) => view.scope === 'team')),
  )

  const personalViews = computed<ViewPreferenceItem[]>(() =>
    sortViewsWithinGroup(customViews.value.filter((view) => view.scope !== 'team')),
  )

  const teamViewTabs = computed<TabItem[]>(() =>
    teamViews.value.map((view) => buildCustomViewTab(view)),
  )

  const personalViewTabs = computed<TabItem[]>(() =>
    personalViews.value.map((view) => buildCustomViewTab(view)),
  )

  const customViewTabs = computed<TabItem[]>(() => [
    ...teamViewTabs.value,
    ...personalViewTabs.value,
  ])

  function findViewByTabKey(tabKey: string): ViewPreferenceItem | undefined {
    if (!isCustomFilterViewTab(tabKey)) return undefined
    const id = Number(tabKey.slice(CUSTOM_VIEW_TAB_PREFIX.length))
    if (!Number.isInteger(id)) return undefined
    return customViews.value.find((view) => view.id === id)
  }

  const activeCustomView = computed<ViewPreferenceItem | null>(() =>
    findViewByTabKey(options.activeTab.value) ?? null,
  )

  const activeViewScope = computed<'built-in' | 'team' | 'personal'>(() => {
    if (activeCustomView.value === null) return 'built-in'
    return activeCustomView.value.scope === 'team' ? 'team' : 'personal'
  })

  const activeViewName = computed<string>(() => activeCustomView.value?.name ?? '')

  const teamViewDirtyDimensions = computed<string[]>(() => {
    if (activeViewScope.value !== 'team') return []
    const baseline = activeTeamBaseline.value
    if (baseline === null || baseline.activeTab !== options.activeTab.value) return []

    const changed: string[] = []
    if (JSON.stringify(cloneFilters(options.activeFilters.value)) !== JSON.stringify(cloneFilters(baseline.filters))) {
      changed.push('筛选条件')
    }
    if (JSON.stringify(options.activeSorts.value) !== JSON.stringify(baseline.sorts)) {
      changed.push('排序规则')
    }
    if (JSON.stringify(options.activeColumns.value) !== JSON.stringify(baseline.columns)) {
      changed.push('列配置')
    }
    if (
      options.activeSummaries !== undefined
      && JSON.stringify(cloneSummaries(options.activeSummaries.value)) !== JSON.stringify(cloneSummaries(baseline.summaries))
    ) {
      changed.push('列底汇总')
    }
    if (
      options.activeDisplayMode !== undefined
      && baseline.displayMode !== undefined
      && options.activeDisplayMode.value !== baseline.displayMode
    ) {
      changed.push('展示方式')
    }
    return changed
  })

  const isTeamViewDirty = computed<boolean>(() => teamViewDirtyDimensions.value.length > 0)
  const teamViewDirtySummary = computed<string>(() => teamViewDirtyDimensions.value.join('、'))

  async function reloadCustomViewsOnly(): Promise<void> {
    const response = await viewPreferenceApi.listCustomViews(options.viewKey, { skipErrorNotification: true })
    customViews.value = response.items
  }

  async function handleTeamViewNotFound(viewId: number): Promise<void> {
    toast.warning('该团队视图已被删除')
    const wasActive = options.activeTab.value === buildTabKey(viewId)
    try {
      await reloadCustomViewsOnly()
    } catch {
      customViews.value = customViews.value.filter((item) => item.id !== viewId)
    }
    const activeViewMissing = isCustomFilterViewTab(options.activeTab.value)
      && findViewByTabKey(options.activeTab.value) === undefined
    if (wasActive || activeViewMissing) {
      const fallbackTabKey = options.defaultBuiltInTabKey ?? builtInViewSnapshot.value?.activeTab ?? 'all'
      activeTeamBaseline.value = null
      applyBuiltInTab(fallbackTabKey)
      await options.refresh()
    }
  }

  async function loadCustomViews(): Promise<void> {
    loading.value = true
    try {
      const response = await viewPreferenceApi.listCustomViews(options.viewKey, { skipErrorNotification: true })
      customViews.value = response.items
      // Q4=A: 团队视图置顶仅排在团队区首位，不劫持全队成员默认首屏；仅个人显式置顶视图可作为本人首屏。
      const firstMovedPersonalView = response.items.find(
        (view) => view.scope !== 'team' && view.sort_order !== null,
      )
      if (firstMovedPersonalView !== undefined && !isCustomFilterViewTab(options.activeTab.value)) {
        applyCustomViewTab(buildTabKey(firstMovedPersonalView.id))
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

  function formatFilterPreview(filters: ListFilterCondition[]): string {
    const fields = options.filterFields?.value
    if (fields === undefined || fields.length === 0 || filters.length === 0) return ''
    const items = buildFilterSummaryItems(filters, fields)
    if (items.length === 0) return ''
    const formatted = items.slice(0, 2).map((item) => {
      if (item.plainValue === true && item.valueLabel !== undefined && item.valueLabel !== '') {
        return `${item.fieldLabel} ${item.valueLabel}`
      }
      if (item.valueLabel !== undefined && item.valueLabel !== '') {
        return `${item.fieldLabel} ${item.operatorLabel} ${item.valueLabel}`
      }
      return `${item.fieldLabel} ${item.operatorLabel}`
    })
    return items.length > 2 ? `${formatted.join('、')} 等` : formatted.join('、')
  }

  function formatSortPreview(sorts: ListSortCondition[]): string {
    const fields = options.sortFields?.value
    if (fields === undefined || fields.length === 0 || sorts.length === 0) return ''
    const items = buildSortSummaryItems(sorts, fields)
    if (items.length === 0) return ''
    const formatted = items.slice(0, 2).map((item) => `${item.fieldLabel} ${item.directionLabel}`)
    return items.length > 2 ? `${formatted.join('、')} 等` : formatted.join('、')
  }

  function sanitizeTeamViewSorts(
    sorts: readonly ListSortCondition[],
  ): { sorts: ListSortCondition[]; trimmed: boolean } {
    const fields = options.sortFields?.value
    if (fields === undefined || fields.length === 0 || sorts.length === 0) {
      return {
        sorts: sorts.map((sort) => ({ ...sort })),
        trimmed: false,
      }
    }
    const allowedKeys = new Set<string>()
    for (const field of fields) {
      allowedKeys.add(field.key)
      const apiKey = (field as ListSortField & { apiKey?: string }).apiKey
      if (typeof apiKey === 'string' && apiKey !== '') {
        allowedKeys.add(apiKey)
      }
    }
    const kept = sorts
      .filter((sort) => allowedKeys.has(sort.field))
      .map((sort) => ({ ...sort }))
    return {
      sorts: kept,
      trimmed: kept.length < sorts.length,
    }
  }

  function sanitizeTeamViewCriteria(
    filters: ListFilterCondition[],
    sorts: ListSortCondition[],
  ): { filters: ListFilterCondition[]; sorts: ListSortCondition[]; trimmedReasons: string[] } {
    let nextFilters = filters
    const trimmedReasons: string[] = []
    if (options.sanitizeTeamViewFilters !== undefined) {
      const sanitized = options.sanitizeTeamViewFilters(nextFilters)
      nextFilters = cloneFilters(sanitized.filters)
      for (const reason of sanitized.trimmedReasons ?? []) {
        if (reason.trim() !== '') trimmedReasons.push(reason)
      }
    }
    const sanitizedSorts = sanitizeTeamViewSorts(sorts)
    if (sanitizedSorts.trimmed) {
      trimmedReasons.push('已跳过无权查看的排序条件')
    }
    return {
      filters: nextFilters,
      sorts: sanitizedSorts.sorts,
      trimmedReasons,
    }
  }

  async function createCustomView(
    filters: ListFilterCondition[],
    name: string,
    scope: ViewPreferenceScope = 'personal',
  ): Promise<void> {
    const trimmedName = name.trim()
    if (trimmedName === '') return
    const source = captureCurrentSnapshot()
    saving.value = true
    try {
      const view = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: trimmedName,
        scope,
        config: buildViewConfig(
          materializeSnapshotFilters(filters),
          materializeSnapshotSorts(options.activeSorts.value),
          materializeSnapshotColumns(options.activeColumns.value),
          writableDisplayMode(),
          writableSummaries(),
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      const createdFilters = cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[])
      options.activeFilters.value = createdFilters
      options.activeSorts.value = (view.config.sorts ?? []) as unknown as ListSortCondition[]
      options.activeColumns.value = view.config.columns ?? []
      if (options.activeSummaries !== undefined) {
        options.activeSummaries.value = cloneSummaries(view.config.summaries)
      }
      if (
        options.persistDisplayMode !== false
        && options.activeDisplayMode !== undefined
        && view.config.display_mode != null
      ) {
        options.activeDisplayMode.value = options.normalizeDisplayMode === undefined
          ? view.config.display_mode
          : options.normalizeDisplayMode(view.config.display_mode)
      }
      const tabKey = buildTabKey(view.id)
      options.activeTab.value = tabKey
      activeTeamBaseline.value = view.scope === 'team' ? captureCurrentSnapshot() : null
      committedViewSnapshot.value = captureCurrentSnapshot()
      await options.refresh()
      toast.success(view.scope === 'team' ? '已保存为团队共享视图' : '已另存为视图')
    } catch {
      toast.error('另存为视图失败')
    } finally {
      saving.value = false
    }
  }

  async function promptAndCreate(
    filters: ListFilterCondition[],
    dialogOverrides?: Partial<SaveViewDialogOptions>,
  ): Promise<void> {
    const materializedFilters = materializeSnapshotFilters(filters)
    const materializedSorts = materializeSnapshotSorts(options.activeSorts.value)
    const result = await saveViewDialog({
      title: '另存为视图',
      initialName: '',
      initialScope: 'personal',
      canShareToTeam: canManageTeamView.value,
      filterCount: materializedFilters.length,
      filterPreview: formatFilterPreview(materializedFilters),
      sortCount: materializedSorts.length,
      sortPreview: formatSortPreview(materializedSorts),
      hasSummaries: true,
      maxLength: 100,
      ...dialogOverrides,
    })
    if (result === null) return
    await createCustomView(filters, result.name, result.scope)
  }

  async function saveAsCustomView(filters: ListFilterCondition[]): Promise<void> {
    const hasSorts = options.activeSorts.value.length > 0
    const hasHiddenColumns = options.activeColumns.value.some((column) => column.visible === false)
    const hasSummaries = Object.values(options.activeSummaries?.value ?? {}).some((metric) => metric !== 'none')
    if (filters.length === 0 && !hasSorts && !hasHiddenColumns && !hasSummaries) return
    await promptAndCreate(filters)
  }

  async function saveCurrentAsCustomView(): Promise<void> {
    await promptAndCreate(options.activeFilters.value)
  }

  async function saveTeamViewAsPersonal(): Promise<void> {
    const baseName = activeViewName.value.trim() || '团队视图'
    await promptAndCreate(options.activeFilters.value, {
      title: '另存为我的视图',
      initialName: `${baseName}（我的）`,
      initialScope: 'personal',
      canShareToTeam: false,
    })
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
          options.activeSummaries === undefined ? undefined : {},
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      options.activeFilters.value = []
      options.activeSorts.value = []
      options.activeColumns.value = view.config.columns ?? []
      if (options.activeSummaries !== undefined) {
        options.activeSummaries.value = cloneSummaries(view.config.summaries)
      }
      const tabKey = buildTabKey(view.id)
      options.activeTab.value = tabKey
      activeTeamBaseline.value = null
      committedViewSnapshot.value = captureCurrentSnapshot()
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
          options.activeSummaries === undefined ? undefined : {},
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, view]
      options.activeFilters.value = filters
      options.activeSorts.value = sorts
      options.activeColumns.value = view.config.columns ?? []
      if (options.activeSummaries !== undefined) {
        options.activeSummaries.value = cloneSummaries(view.config.summaries)
      }
      const tabKey = buildTabKey(view.id)
      options.activeTab.value = tabKey
      activeTeamBaseline.value = null
      committedViewSnapshot.value = captureCurrentSnapshot()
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
      let duplicatedFilters = cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[])
      let duplicatedSorts = ((view.config.sorts ?? []) as unknown as ListSortCondition[]).map((sort) => ({ ...sort }))
      if (view.scope === 'team') {
        const sanitized = sanitizeTeamViewCriteria(duplicatedFilters, duplicatedSorts)
        duplicatedFilters = sanitized.filters
        duplicatedSorts = sanitized.sorts
        if (sanitized.trimmedReasons.length > 0) {
          toast.info(`已按当前权限自动调整筛选条件：${sanitized.trimmedReasons.join('；')}`)
        }
      }
      const duplicatedColumns = (view.config.columns ?? []).map((column) => ({ ...column }))
      const duplicatedSummaries = options.activeSummaries !== undefined || view.config.summaries !== undefined
        ? cloneSummaries(view.config.summaries)
        : undefined
      const created = await viewPreferenceApi.createCustomView(options.viewKey, {
        name: nextDuplicateViewName(view.name ?? '未命名视图'),
        ...(view.scope === 'team' ? { scope: 'personal' as const } : {}),
        config: buildViewConfig(
          duplicatedFilters,
          duplicatedSorts,
          duplicatedColumns,
          options.persistDisplayMode === false ? undefined : view.config.display_mode ?? writableDisplayMode(),
          duplicatedSummaries,
        ),
      })
      if (!isCustomFilterViewTab(source.activeTab)) {
        builtInViewSnapshot.value = cloneSnapshot(source)
      }
      customViews.value = [...customViews.value, created]
      options.activeFilters.value = cloneFilters((created.config.filters ?? []) as unknown as ListFilterCondition[])
      options.activeSorts.value = (created.config.sorts ?? []) as unknown as ListSortCondition[]
      options.activeColumns.value = created.config.columns ?? []
      if (options.activeSummaries !== undefined) {
        options.activeSummaries.value = cloneSummaries(created.config.summaries)
      }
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
      activeTeamBaseline.value = null
      committedViewSnapshot.value = captureCurrentSnapshot()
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
    const builtInTagged: TabItem[] = builtInTabs.map((tab) => ({
      ...tab,
      viewKind: 'built-in' as const,
      viewScope: 'built-in' as const,
      canManageTeamView: false,
      isCustomView: false,
      ...(options.getBuiltInPreset === undefined
        ? {}
        : { filterConditions: cloneFilters(options.getBuiltInPreset(tab.key)?.filters ?? []) }),
    }))
    return [...builtInTagged, ...teamViewTabs.value, ...personalViewTabs.value]
  }

  async function updateActiveCustomViewConfig(): Promise<void> {
    const view = findViewByTabKey(options.activeTab.value)
    if (!view || view.scope === 'team') return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          options.activeFilters.value,
          options.activeSorts.value,
          options.activeColumns.value,
          writableDisplayMode(),
          writableSummaries(),
        ),
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
    } catch {
      toast.error('自定义视图更新失败')
    }
  }

  async function updateTeamViewConfigById(view: ViewPreferenceItem): Promise<void> {
    if (view.scope !== 'team') return
    if (!canManageTeamView.value) {
      toast.error('无权限更新该团队视图')
      return
    }
    if (updatingTeamView.value) return

    updatingTeamView.value = true
    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          materializeSnapshotFilters(options.activeFilters.value),
          materializeSnapshotSorts(options.activeSorts.value),
          materializeSnapshotColumns(options.activeColumns.value),
          writableDisplayMode(),
          writableSummaries(),
        ),
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
      if (options.activeTab.value === buildTabKey(updated.id)) {
        activeTeamBaseline.value = captureCurrentSnapshot()
        committedViewSnapshot.value = captureCurrentSnapshot()
      }
      toast.success('已更新团队共享视图')
    } catch (error) {
      const status = getHttpStatus(error)
      if (status === 404) {
        await handleTeamViewNotFound(view.id)
      } else if (status === 403) {
        toast.error('无权限更新该团队视图')
      } else {
        toast.error('更新团队共享视图失败')
      }
    } finally {
      updatingTeamView.value = false
    }
  }

  async function updateActiveTeamViewConfig(): Promise<void> {
    const view = activeCustomView.value
    if (view === null || view.scope !== 'team') return
    await updateTeamViewConfigById(view)
  }

  async function restoreTeamViewOriginal(): Promise<void> {
    const baseline = activeTeamBaseline.value
    if (baseline === null || activeViewScope.value !== 'team') return
    restoreSnapshot(baseline, true)
    committedViewSnapshot.value = cloneSnapshot(baseline)
    await options.refresh()
  }

  async function performViewApply(
    target: ViewApplySnapshot,
    previous: ViewApplySnapshot,
    targetTeamBaseline: ViewApplySnapshot | null,
    previousTeamBaseline: ViewApplySnapshot | null,
  ): Promise<void> {
    const sequence = ++viewApplySequence
    pendingViewApply.value = {
      target: cloneSnapshot(target),
      previous: cloneSnapshot(previous),
      targetTeamBaseline: targetTeamBaseline === null ? null : cloneSnapshot(targetTeamBaseline),
      previousTeamBaseline: previousTeamBaseline === null ? null : cloneSnapshot(previousTeamBaseline),
    }
    applyError.value = null
    failedViewTab.value = null
    applying.value = true
    activeTeamBaseline.value = targetTeamBaseline === null ? null : cloneSnapshot(targetTeamBaseline)
    restoreSnapshot(target)

    try {
      const result = await options.refresh()
      if (sequence !== viewApplySequence) return
      if (result === false) {
        activeTeamBaseline.value = previousTeamBaseline === null ? null : cloneSnapshot(previousTeamBaseline)
        restoreSnapshot(previous, true)
        applyError.value = viewApplyFailure()
        failedViewTab.value = target.activeTab
        pendingViewApply.value = {
          target: cloneSnapshot(target),
          previous: cloneSnapshot(previous),
          targetTeamBaseline: targetTeamBaseline === null ? null : cloneSnapshot(targetTeamBaseline),
          previousTeamBaseline: previousTeamBaseline === null ? null : cloneSnapshot(previousTeamBaseline),
        }
      } else {
        committedViewSnapshot.value = cloneSnapshot(target)
        pendingViewApply.value = null
        options.onViewApplySuccess?.(target.activeTab)
      }
    } catch {
      if (sequence !== viewApplySequence) return
      activeTeamBaseline.value = previousTeamBaseline === null ? null : cloneSnapshot(previousTeamBaseline)
      restoreSnapshot(previous, true)
      applyError.value = viewApplyFailure()
      failedViewTab.value = target.activeTab
      pendingViewApply.value = {
        target: cloneSnapshot(target),
        previous: cloneSnapshot(previous),
        targetTeamBaseline: targetTeamBaseline === null ? null : cloneSnapshot(targetTeamBaseline),
        previousTeamBaseline: previousTeamBaseline === null ? null : cloneSnapshot(previousTeamBaseline),
      }
    } finally {
      if (sequence === viewApplySequence) applying.value = false
    }
  }

  function applyCustomViewTab(tabKey: string): boolean {
    const view = findViewByTabKey(tabKey)
    if (!view) return false

    const previous = captureCommittedSnapshot()
    const previousTeamBaseline = activeTeamBaseline.value === null ? null : cloneSnapshot(activeTeamBaseline.value)
    if (!isCustomFilterViewTab(previous.activeTab)) {
      builtInViewSnapshot.value = cloneSnapshot(previous)
    }
    let targetFilters = cloneFilters((view.config.filters ?? []) as unknown as ListFilterCondition[])
    let targetSorts = ((view.config.sorts ?? []) as unknown as ListSortCondition[]).map((sort) => ({ ...sort }))
    if (view.scope === 'team') {
      const sanitized = sanitizeTeamViewCriteria(targetFilters, targetSorts)
      targetFilters = sanitized.filters
      targetSorts = sanitized.sorts
      if (sanitized.trimmedReasons.length > 0) {
        toast.info(`已按当前权限自动调整筛选条件：${sanitized.trimmedReasons.join('；')}`)
      }
    }
    const target: ViewApplySnapshot = {
      activeTab: tabKey,
      filters: targetFilters,
      sorts: targetSorts,
      columns: (view.config.columns ?? []).map((column) => ({ ...column })),
      ...(options.activeDisplayMode === undefined
        ? {}
        : {
            displayMode: options.normalizeDisplayMode === undefined
              ? view.config.display_mode ?? 'table'
              : options.normalizeDisplayMode(view.config.display_mode),
          }),
      ...(options.activeSummaries === undefined
        ? {}
        : { summaries: cloneSummaries(view.config.summaries) }),
    }
    const targetTeamBaseline = view.scope === 'team' ? cloneSnapshot(target) : null
    void performViewApply(target, previous, targetTeamBaseline, previousTeamBaseline)
    return true
  }

  async function retryViewApply(): Promise<void> {
    const pending = pendingViewApply.value
    if (!pending) return
    await performViewApply(
      pending.target,
      pending.previous,
      pending.targetTeamBaseline,
      pending.previousTeamBaseline,
    )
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
      if (options.activeSummaries !== undefined) {
        options.activeSummaries.value = cloneSummaries(builtInViewSnapshot.value?.summaries)
      }
      if (options.activeDisplayMode !== undefined) {
        options.activeDisplayMode.value = builtInViewSnapshot.value?.displayMode
          ?? options.builtInDisplayMode
          ?? options.activeDisplayMode.value
      }
      builtInViewSnapshot.value = null
    }
    activeTeamBaseline.value = null
    committedViewSnapshot.value = captureCurrentSnapshot()
    return wasCustomViewTab
  }

  async function saveActiveCustomViewColumns(columns: ViewPreferenceConfig['columns']): Promise<void> {
    const view = findViewByTabKey(options.activeTab.value)
    if (!view) return

    options.activeColumns.value = columns.map((column) => ({ ...column }))
    if (view.scope === 'team') return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          options.activeFilters.value,
          options.activeSorts.value,
          columns,
          writableDisplayMode(),
          writableSummaries(),
        ),
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
      toast.success('视图字段配置已保存')
    } catch {
      toast.error('视图字段配置保存失败')
    }
  }

  async function saveActiveCustomViewSummaries(summaries: Record<string, SummaryMetric>): Promise<void> {
    const cloned = cloneSummaries(summaries)
    if (options.activeSummaries !== undefined) {
      options.activeSummaries.value = cloned
    }
    const view = findViewByTabKey(options.activeTab.value)
    if (!view || view.scope === 'team') return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        config: buildViewConfig(
          options.activeFilters.value,
          options.activeSorts.value,
          options.activeColumns.value,
          writableDisplayMode(),
          cloned,
        ),
      })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
    } catch {
      toast.error('列底汇总配置保存失败')
    }
  }

  async function moveCustomViewToFirst(view: ViewPreferenceItem): Promise<void> {
    const sameScopeViews = customViews.value.filter((item) =>
      view.scope === 'team' ? item.scope === 'team' : item.scope !== 'team',
    )
    const sortOrders = sameScopeViews
      .map((item) => item.sort_order)
      .filter((sortOrder): sortOrder is number => sortOrder !== null)
    const nextSortOrder = Math.min(0, ...sortOrders) - 1

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, {
        sort_order: nextSortOrder,
      })
      customViews.value = sortViewsWithinGroup(
        customViews.value.map((item) => item.id === updated.id ? updated : item),
      )
      toast.success(view.scope === 'team' ? '已置顶到团队视图首位' : '已移到最前')
    } catch (error) {
      const status = getHttpStatus(error)
      if (view.scope === 'team' && status === 404) {
        await handleTeamViewNotFound(view.id)
      } else if (view.scope === 'team' && status === 403) {
        toast.error('无权限调整该团队视图排序')
      } else {
        toast.error('视图排序更新失败')
      }
    }
  }

  async function renameCustomView(view: ViewPreferenceItem): Promise<void> {
    const nextName = await renameDialog({
      title: view.scope === 'team' ? '重命名团队视图' : '重命名视图',
      initialName: view.name ?? '',
      maxLength: 100,
    })
    const normalizedName = nextName?.trim()
    if (normalizedName === undefined || normalizedName === '' || normalizedName === view.name) return

    try {
      const updated = await viewPreferenceApi.updateCustomView(options.viewKey, view.id, { name: normalizedName })
      customViews.value = customViews.value.map((item) => item.id === updated.id ? updated : item)
      toast.success('视图已重命名')
    } catch (error) {
      const status = getHttpStatus(error)
      if (view.scope === 'team' && status === 404) {
        await handleTeamViewNotFound(view.id)
      } else if (view.scope === 'team' && status === 403) {
        toast.error('无权限重命名该团队视图')
      } else {
        toast.error('视图重命名失败')
      }
    }
  }

  async function deleteCustomView(view: ViewPreferenceItem): Promise<void> {
    const viewName = view.name ?? '该视图'
    const confirmed = view.scope === 'team'
      ? await confirmDialog(
          `删除团队视图「${viewName}」后，全队成员都将不再看到该视图，确认删除吗？`,
          '删除团队视图',
          { variant: 'destructive', confirmText: '删除' },
        )
      : await confirmDelete(viewName)
    if (!confirmed) return

    try {
      await viewPreferenceApi.deleteCustomView(options.viewKey, view.id)
      customViews.value = customViews.value.filter((item) => item.id !== view.id)
      if (options.activeTab.value === buildTabKey(view.id)) {
        const fallbackTabKey = options.defaultBuiltInTabKey ?? 'all'
        activeTeamBaseline.value = null
        options.activeTab.value = fallbackTabKey
        options.activeFilters.value = []
        options.activeSorts.value = []
        options.activeColumns.value = []
        if (options.activeSummaries !== undefined) {
          options.activeSummaries.value = {}
        }
        await options.refresh()
      }
      toast.success('视图已删除')
    } catch (error) {
      const status = getHttpStatus(error)
      if (view.scope === 'team' && status === 404) {
        await handleTeamViewNotFound(view.id)
      } else if (view.scope === 'team' && status === 403) {
        toast.error('无权限删除该团队视图')
      } else {
        toast.error('视图删除失败')
      }
    }
  }

  return {
    customViews,
    teamViews,
    personalViews,
    customViewTabs,
    canManageTeamView,
    activeCustomView,
    activeViewScope,
    activeViewName,
    isTeamViewDirty,
    teamViewDirtySummary,
    updatingTeamView,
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
    saveActiveCustomViewSummaries,
    updateActiveTeamViewConfig,
    restoreTeamViewOriginal,
    saveTeamViewAsPersonal,
  }
}
