import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  dashboardApi,
  type ChartTemplateCreatePayload,
  type DashboardCreatePayload,
  type DashboardLayoutItemPayload,
  type DashboardSharesUpdatePayload,
  type DashboardUpdatePayload,
  type DashboardWidgetCopyPayload,
  type DashboardWidgetCreatePayload,
  type DashboardWidgetUpdatePayload,
} from '@/api/dashboard'
import type {
  ChartTemplateItemResponse,
  ChartTemplateListResponse,
  DashboardDetailResponse,
  DashboardGlobalFilters,
  DashboardMetadataResponse,
  DashboardQueryResponse,
  DashboardSharesResponse,
  DashboardSummaryResponse,
  DashboardWidgetConfig,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'

export interface WidgetQueryState {
  loading: boolean
  error: string | null
  data: DashboardQueryResponse | null
}

export interface DrilldownContext {
  widgetTitle: string
  config: DashboardWidgetConfig
  bucketKey: string | null
  bucketLabel: string | null
  seriesKey: string | null
  seriesLabel: string | null
}

export function createEmptyGlobalFilters(): DashboardGlobalFilters {
  return {
    date_preset: null,
    start_date: null,
    end_date: null,
    owner_ids: [],
    product_ids: [],
  }
}
export interface DashboardAiDraft {
  title: string
  config: DashboardWidgetConfig
  preview: DashboardQueryResponse | null
  prompt: string
}


export const useDashboardStore = defineStore('dashboard', () => {
  const metadata = ref<DashboardMetadataResponse | null>(null)
  const metadataLoading = ref(false)

  const pinnedDashboards = ref<DashboardSummaryResponse[]>([])
  const allDashboards = ref<DashboardSummaryResponse[]>([])
  const listLoading = ref(false)
  const canManageTeamDashboards = ref(false)

  const activeDashboard = ref<DashboardDetailResponse | null>(null)
  const activeLoading = ref(false)
  const activeError = ref<string | null>(null)

  const globalFilters = ref<DashboardGlobalFilters>(createEmptyGlobalFilters())
  const widgetStates = ref<Record<string, WidgetQueryState>>({})
  const staleWidgetIds = ref<string[]>([])

  // Fullscreen presentation state
  const fullscreenMode = ref(false)
  const fullscreenZoomWidgetId = ref<string | null>(null)

  // Drilldown sheet state
  const drilldownOpen = ref(false)
  const drilldownContext = ref<DrilldownContext | null>(null)

  // Templates cache
  const templatesResponse = ref<ChartTemplateListResponse | null>(null)
  const templatesLoading = ref(false)


  // AI-generated chart draft handoff (template gallery -> chart editor)
  const pendingAiDraft = ref<DashboardAiDraft | null>(null)
  // Request cancellation & race protection
  let activeBoardRequestGen = 0
  let activeQueryBatchGen = 0
  const activeAbortControllers = new Map<string, AbortController>()

  const hasActiveGlobalFilters = computed<boolean>(() => {
    const f = globalFilters.value
    return (
      (f.date_preset !== null && f.date_preset !== undefined && f.date_preset !== '') ||
      (f.start_date !== null && f.start_date !== undefined && f.start_date !== '') ||
      (f.end_date !== null && f.end_date !== undefined && f.end_date !== '') ||
      f.owner_ids.length > 0 ||
      f.product_ids.length > 0
    )
  })

  const canEditActiveDashboard = computed<boolean>(() => {
    const board = activeDashboard.value
    if (board === null) return false
    return board.effective_access === 'edit' || board.effective_access === 'manage'
  })

  const canManageActiveDashboard = computed<boolean>(() => {
    const board = activeDashboard.value
    if (board === null) return false
    return board.effective_access === 'manage'
  })

  function abortInFlightWidgetQueries(): void {
    activeQueryBatchGen += 1
    for (const controller of activeAbortControllers.values()) {
      controller.abort()
    }
    activeAbortControllers.clear()
  }

  function resetForTeamSwitch(): void {
    abortInFlightWidgetQueries()
    activeBoardRequestGen += 1
    metadata.value = null
    pinnedDashboards.value = []
    allDashboards.value = []
    canManageTeamDashboards.value = false
    activeDashboard.value = null
    activeError.value = null
    globalFilters.value = createEmptyGlobalFilters()
    widgetStates.value = {}
    staleWidgetIds.value = []
    fullscreenMode.value = false
    fullscreenZoomWidgetId.value = null
    drilldownOpen.value = false
    drilldownContext.value = null
    templatesResponse.value = null
    pendingAiDraft.value = null
  }

  async function loadMetadata(force = false): Promise<DashboardMetadataResponse> {
    if (metadata.value !== null && !force) {
      return metadata.value
    }
    metadataLoading.value = true
    try {
      const res = await dashboardApi.getMetadata({ skipErrorNotification: true })
      metadata.value = res
      canManageTeamDashboards.value = res.can_manage_team_dashboards
      return res
    } finally {
      metadataLoading.value = false
    }
  }

  async function loadDashboards(): Promise<DashboardSummaryResponse[]> {
    listLoading.value = true
    try {
      const res = await dashboardApi.listDashboards({ skipErrorNotification: true })
      pinnedDashboards.value = res.pinned
      allDashboards.value = res.items
      canManageTeamDashboards.value = res.can_manage_team_dashboards
      return res.items
    } finally {
      listLoading.value = false
    }
  }

  async function loadDashboard(publicId: string, preserveFilters = false): Promise<DashboardDetailResponse | null> {
    const gen = ++activeBoardRequestGen
    abortInFlightWidgetQueries()
    activeLoading.value = true
    activeError.value = null
    staleWidgetIds.value = []

    try {
      const detail = await dashboardApi.getDashboard(publicId, { skipErrorNotification: true })
      if (gen !== activeBoardRequestGen) return null

      activeDashboard.value = detail
      if (!preserveFilters) {
        globalFilters.value = {
          date_preset: detail.default_filters.date_preset ?? null,
          start_date: detail.default_filters.start_date ?? null,
          end_date: detail.default_filters.end_date ?? null,
          owner_ids: [...detail.default_filters.owner_ids],
          product_ids: [...detail.default_filters.product_ids],
        }
      }
      widgetStates.value = {}
      for (const w of detail.widgets) {
        widgetStates.value[w.public_id] = { loading: true, error: null, data: null }
      }
      void queryAllActiveWidgets()
      return detail
    } catch (error) {
      if (gen !== activeBoardRequestGen) return null
      activeError.value = error instanceof Error ? error.message : '加载看板失败'
      return null
    } finally {
      if (gen === activeBoardRequestGen) {
        activeLoading.value = false
      }
    }
  }

  async function querySingleWidget(
    widget: DashboardWidgetResponse,
    batchGen?: number,
  ): Promise<DashboardQueryResponse | null> {
    const board = activeDashboard.value
    const id = widget.public_id

    const existing = activeAbortControllers.get(id)
    if (existing !== undefined) {
      existing.abort()
    }
    const controller = new AbortController()
    activeAbortControllers.set(id, controller)

    const prevData = widgetStates.value[id]?.data ?? null
    widgetStates.value = {
      ...widgetStates.value,
      [id]: { loading: true, error: null, data: prevData },
    }

    try {
      const response = await dashboardApi.queryWidget(
        {
          config: widget.config,
          global_filters: globalFilters.value,
          dashboard_id: board?.public_id ?? null,
          widget_id: id,
        },
        { signal: controller.signal, skipErrorNotification: true },
      )
      if (batchGen !== undefined && batchGen !== activeQueryBatchGen) {
        return null
      }
      widgetStates.value = {
        ...widgetStates.value,
        [id]: { loading: false, error: null, data: response },
      }
      staleWidgetIds.value = staleWidgetIds.value.filter((sid) => sid !== id)
      return response
    } catch (err) {
      if (controller.signal.aborted) return null
      if (batchGen !== undefined && batchGen !== activeQueryBatchGen) {
        return null
      }
      const message = err instanceof Error ? err.message : '图表数据加载失败'
      widgetStates.value = {
        ...widgetStates.value,
        [id]: { loading: false, error: message, data: null },
      }
      return null
    } finally {
      if (activeAbortControllers.get(id) === controller) {
        activeAbortControllers.delete(id)
      }
    }
  }

  async function queryAllActiveWidgets(concurrency = 5): Promise<void> {
    const board = activeDashboard.value
    if (board === null) return

    abortInFlightWidgetQueries()
    const batchGen = activeQueryBatchGen
    staleWidgetIds.value = []

    const queue = [...board.widgets]
    if (queue.length === 0) return

    const nextStates: Record<string, WidgetQueryState> = {}
    for (const w of queue) {
      nextStates[w.public_id] = {
        loading: true,
        error: null,
        data: widgetStates.value[w.public_id]?.data ?? null,
      }
    }
    widgetStates.value = nextStates

    let cursor = 0
    const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
      while (cursor < queue.length) {
        if (batchGen !== activeQueryBatchGen) return
        const widget = queue[cursor]
        cursor += 1
        if (widget !== undefined) {
          await querySingleWidget(widget, batchGen)
        }
      }
    })
    await Promise.all(workers)
  }

  function setGlobalFilters(next: DashboardGlobalFilters): void {
    globalFilters.value = {
      date_preset: next.date_preset ?? null,
      start_date: next.start_date ?? null,
      end_date: next.end_date ?? null,
      owner_ids: [...next.owner_ids],
      product_ids: [...next.product_ids],
    }
    void queryAllActiveWidgets()
  }

  function resetGlobalFilters(): void {
    globalFilters.value = createEmptyGlobalFilters()
    void queryAllActiveWidgets()
  }

  async function checkForStaleData(): Promise<boolean> {
    const board = activeDashboard.value
    if (board === null || board.widgets.length === 0) return false
    const known: Record<string, string> = {}
    for (const w of board.widgets) {
      const fp = widgetStates.value[w.public_id]?.data?.fingerprint
      if (fp !== null && fp !== undefined && fp !== '') {
        known[w.public_id] = fp
      }
    }
    if (Object.keys(known).length === 0) return false
    try {
      const res = await dashboardApi.checkRefresh(
        board.public_id,
        { global_filters: globalFilters.value, known_fingerprints: known },
        { skipErrorNotification: true },
      )
      staleWidgetIds.value = res.has_updates ? res.changed_widget_ids : []
      return res.has_updates
    } catch {
      return false
    }
  }

  async function createDashboard(payload: DashboardCreatePayload): Promise<DashboardDetailResponse> {
    const created = await dashboardApi.createDashboard(payload)
    await loadDashboards()
    return created
  }

  async function updateDashboard(publicId: string, payload: DashboardUpdatePayload): Promise<DashboardDetailResponse> {
    const updated = await dashboardApi.updateDashboard(publicId, payload)
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = updated
    }
    await loadDashboards()
    return updated
  }

  async function deleteDashboard(publicId: string): Promise<void> {
    await dashboardApi.deleteDashboard(publicId)
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = null
      widgetStates.value = {}
    }
    await loadDashboards()
  }

  async function togglePin(publicId: string, nextPinned: boolean): Promise<void> {
    if (nextPinned) {
      await dashboardApi.pinDashboard(publicId)
    } else {
      await dashboardApi.unpinDashboard(publicId)
    }
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = { ...activeDashboard.value, is_pinned: nextPinned }
    }
    await loadDashboards()
  }

  async function reorderPins(dashboardIds: string[]): Promise<void> {
    await dashboardApi.reorderPins(dashboardIds)
    await loadDashboards()
  }

  async function loadShares(publicId: string): Promise<DashboardSharesResponse> {
    return dashboardApi.getShares(publicId)
  }

  async function updateShares(publicId: string, payload: DashboardSharesUpdatePayload): Promise<DashboardSharesResponse> {
    const res = await dashboardApi.updateShares(publicId, payload)
    await loadDashboards()
    if (activeDashboard.value?.public_id === publicId) {
      const fresh = await dashboardApi.getDashboard(publicId, { skipErrorNotification: true })
      activeDashboard.value = fresh
    }
    return res
  }

  async function syncActiveDashboardDetail(publicId: string): Promise<void> {
    if (activeDashboard.value?.public_id !== publicId) return
    try {
      const fresh = await dashboardApi.getDashboard(publicId, { skipErrorNotification: true })
      if (activeDashboard.value?.public_id === publicId) {
        activeDashboard.value = fresh
      }
    } catch {
      // Keep local optimistic state if background sync fails
    }
  }

  async function createWidget(
    publicId: string,
    payload: DashboardWidgetCreatePayload,
  ): Promise<DashboardWidgetResponse> {
    const created = await dashboardApi.createWidget(publicId, payload)
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = {
        ...activeDashboard.value,
        widgets: [...activeDashboard.value.widgets, created],
        widget_count: activeDashboard.value.widgets.length + 1,
        version: activeDashboard.value.version + 1,
      }
      await syncActiveDashboardDetail(publicId)
      void querySingleWidget(created)
    }
    void loadDashboards()
    return created
  }

  async function updateWidget(
    publicId: string,
    widgetId: string,
    payload: DashboardWidgetUpdatePayload,
  ): Promise<DashboardWidgetResponse> {
    const updated = await dashboardApi.updateWidget(publicId, widgetId, payload)
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = {
        ...activeDashboard.value,
        widgets: activeDashboard.value.widgets.map((w) => (w.public_id === widgetId ? updated : w)),
        version: activeDashboard.value.version + 1,
      }
      await syncActiveDashboardDetail(publicId)
      void querySingleWidget(updated)
    }
    return updated
  }

  async function deleteWidget(publicId: string, widgetId: string): Promise<void> {
    await dashboardApi.deleteWidget(publicId, widgetId)
    if (activeDashboard.value?.public_id === publicId) {
      const remaining = activeDashboard.value.widgets.filter((w) => w.public_id !== widgetId)
      activeDashboard.value = {
        ...activeDashboard.value,
        widgets: remaining,
        widget_count: remaining.length,
        version: activeDashboard.value.version + 1,
      }
      widgetStates.value = Object.fromEntries(
        Object.entries(widgetStates.value).filter(([id]) => id !== widgetId),
      )
      await syncActiveDashboardDetail(publicId)
    }
    void loadDashboards()
  }

  async function copyWidget(
    publicId: string,
    widgetId: string,
    payload: DashboardWidgetCopyPayload,
  ): Promise<DashboardWidgetResponse> {
    const copied = await dashboardApi.copyWidget(publicId, widgetId, payload)
    const targetId = payload.target_dashboard_id ?? publicId
    if (activeDashboard.value?.public_id === targetId) {
      activeDashboard.value = {
        ...activeDashboard.value,
        widgets: [...activeDashboard.value.widgets, copied],
        widget_count: activeDashboard.value.widgets.length + 1,
        version: activeDashboard.value.version + 1,
      }
      await syncActiveDashboardDetail(targetId)
      void querySingleWidget(copied)
    }
    void loadDashboards()
    return copied
  }
  async function saveLayout(publicId: string, items: DashboardLayoutItemPayload[]): Promise<DashboardDetailResponse> {
    const version = activeDashboard.value?.public_id === publicId ? activeDashboard.value.version : null
    const updated = await dashboardApi.updateLayout(publicId, { version, items })
    if (activeDashboard.value?.public_id === publicId) {
      activeDashboard.value = updated
    }
    return updated
  }

  async function loadTemplates(params?: {
    category?: string | null
    q?: string | null
    object_key?: string | null
  }): Promise<ChartTemplateListResponse> {
    templatesLoading.value = true
    try {
      const res = await dashboardApi.listTemplates(params)
      templatesResponse.value = res
      return res
    } finally {
      templatesLoading.value = false
    }
  }

  async function createTemplate(payload: ChartTemplateCreatePayload): Promise<ChartTemplateItemResponse> {
    const created = await dashboardApi.createTemplate(payload)
    void loadTemplates()
    return created
  }

  async function deleteTemplate(templateId: string): Promise<void> {
    await dashboardApi.deleteTemplate(templateId)
    void loadTemplates()
  }

  function openDrilldown(ctx: DrilldownContext): void {
    drilldownContext.value = ctx
    drilldownOpen.value = true
  }

  function closeDrilldown(): void {
    drilldownOpen.value = false
  }

  function enterFullscreen(zoomWidgetId: string | null = null): void {
    fullscreenMode.value = true
    fullscreenZoomWidgetId.value = zoomWidgetId
  }

  function exitFullscreen(): void {
    fullscreenMode.value = false
    fullscreenZoomWidgetId.value = null
  }

  function setPendingAiDraft(draft: DashboardAiDraft | null): void {
    pendingAiDraft.value = draft
  }

  function consumePendingAiDraft(): DashboardAiDraft | null {
    const draft = pendingAiDraft.value
    pendingAiDraft.value = null
    return draft
  }

  return {
    metadata,
    metadataLoading,
    pinnedDashboards,
    allDashboards,
    listLoading,
    canManageTeamDashboards,
    activeDashboard,
    activeLoading,
    activeError,
    globalFilters,
    hasActiveGlobalFilters,
    canEditActiveDashboard,
    canManageActiveDashboard,
    widgetStates,
    staleWidgetIds,
    fullscreenMode,
    fullscreenZoomWidgetId,
    drilldownOpen,
    drilldownContext,
    templatesResponse,
    templatesLoading,
    pendingAiDraft,
    resetForTeamSwitch,
    loadMetadata,
    loadDashboards,
    loadDashboard,
    querySingleWidget,
    queryAllActiveWidgets,
    setGlobalFilters,
    resetGlobalFilters,
    checkForStaleData,
    createDashboard,
    updateDashboard,
    deleteDashboard,
    togglePin,
    reorderPins,
    loadShares,
    updateShares,
    createWidget,
    updateWidget,
    deleteWidget,
    copyWidget,
    saveLayout,
    loadTemplates,
    createTemplate,
    deleteTemplate,
    openDrilldown,
    closeDrilldown,
    enterFullscreen,
    exitFullscreen,
    setPendingAiDraft,
    consumePendingAiDraft,
  }
})
