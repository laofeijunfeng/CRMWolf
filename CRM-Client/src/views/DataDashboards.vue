<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { Inbox, Plus, Sparkles } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { InputField, RefreshProgressBar } from '@/components/crmwolf'
import ListViewStateSummary from '@/components/crmwolf/ListViewStateSummary.vue'
import type { FilterSummaryItem } from '@/components/crmwolf/listViewState'
import { Skeleton } from '@/components/ui/skeleton'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import DashboardTopBar from '@/components/dashboard/DashboardTopBar.vue'
import DashboardCanvasGrid from '@/components/dashboard/DashboardCanvasGrid.vue'
import DashboardTemplateGalleryModal from '@/components/dashboard/DashboardTemplateGalleryModal.vue'
import DashboardDrilldownSheet from '@/components/dashboard/DashboardDrilldownSheet.vue'
import DashboardDirectoryView from '@/components/dashboard/DashboardDirectoryView.vue'
import DashboardShareDialog from '@/components/dashboard/DashboardShareDialog.vue'
import DashboardFullscreenOverlay from '@/components/dashboard/DashboardFullscreenOverlay.vue'
import DashboardMobileView from '@/components/dashboard/DashboardMobileView.vue'
import type { DashboardLayoutItemPayload } from '@/api/dashboard'
import type {
  ChartDrilldownPayload,
  ChartTemplateItemResponse,
  DashboardGlobalFilters,
  DashboardSummaryResponse,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'
import { useDashboardStore, type DashboardAiDraft } from '@/stores/dashboard'
import { useTeamStore } from '@/stores/team'
import { usePageTitle } from '@/composables/usePageTitle'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDialogCloseGuard } from '@/composables/useDialogCloseGuard'
import { confirmDelete } from '@/utils/confirmDialog'
import { cloneWidgetConfig } from '@/utils/dashboardLayout'
import { toast } from 'vue-sonner'

usePageTitle()

const route = useRoute()
const router = useRouter()
const dashboardStore = useDashboardStore()
const teamStore = useTeamStore()
const isMobile = useMobileViewport()

const {
  metadata,
  pinnedDashboards,
  allDashboards,
  activeDashboard,
  activeLoading,
  activeError,
  globalFilters,
  hasActiveGlobalFilters,
  canEditActiveDashboard,
  widgetStates,
  staleWidgetIds,
  fullscreenMode,
  fullscreenZoomWidgetId,
  drilldownOpen,
  drilldownContext,
} = storeToRefs(dashboardStore)

const isDirectoryMode = computed<boolean>(
  () => !isMobile.value && route.meta['dashboardMode'] === 'directory',
)

const routeBoardId = computed<string | null>(() => {
  const raw = route.params['boardId']
  return typeof raw === 'string' && raw !== '' ? raw : null
})

const topBarRef = ref<InstanceType<typeof DashboardTopBar> | null>(null)
const refreshing = ref(false)
const templateModalOpen = ref(false)
const shareDialogOpen = ref(false)

// 280ms delayed skeleton to avoid fast-fetch flash
const SKELETON_DELAY_MS = 280
const showInitialSkeleton = ref(false)
let skeletonTimer: ReturnType<typeof setTimeout> | null = null

const isInitialLoading = computed<boolean>(
  () => activeLoading.value && activeDashboard.value === null,
)

watch(
  isInitialLoading,
  (loading) => {
    if (skeletonTimer !== null) {
      clearTimeout(skeletonTimer)
      skeletonTimer = null
    }
    if (!loading) {
      showInitialSkeleton.value = false
      return
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null
      if (isInitialLoading.value) {
        showInitialSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)
  },
  { immediate: true },
)

// Quick create / Save-as-new board modal
const boardDialogOpen = ref(false)
const boardDialogMode = ref<'create' | 'save-as' | 'copy-preset'>('create')
const boardDialogName = ref('')
const boardDialogInitialName = ref('')
const boardDialogSubmitting = ref(false)

const isBoardDialogDirty = computed<boolean>(
  () => boardDialogOpen.value && boardDialogName.value.trim() !== boardDialogInitialName.value.trim(),
)

const boardDialogGuard = useDialogCloseGuard({
  isDirty: isBoardDialogDirty,
  submitting: boardDialogSubmitting,
  emitOpen: (nextOpen) => {
    boardDialogOpen.value = nextOpen
  },
})

// Background freshness check (60s gentle reminder without silent chart jump)
let freshnessTimer: number | undefined

const otherEditableBoards = computed<DashboardSummaryResponse[]>(() => {
  const currentId = activeDashboard.value?.public_id
  return allDashboards.value.filter(
    (b) =>
      (b.effective_access === 'edit' || b.effective_access === 'manage') &&
      !b.is_system_preset &&
      b.public_id !== currentId,
  )
})

const datePresetOptions = computed(() => metadata.value?.date_presets ?? [])
const memberOptions = computed(() => metadata.value?.members ?? [])
const productOptions = computed(() => metadata.value?.products ?? [])

async function bootstrapDashboards(): Promise<void> {
  await Promise.all([
    metadata.value === null ? dashboardStore.loadMetadata() : Promise.resolve(metadata.value),
    dashboardStore.loadDashboards(),
  ])

  if (isDirectoryMode.value) return

  const targetId =
    routeBoardId.value ??
    pinnedDashboards.value[0]?.public_id ??
    allDashboards.value[0]?.public_id ??
    null

  if (targetId === null) return

  if (routeBoardId.value === null && route.path === '/dashboards') {
    void router.replace(`/dashboards/${targetId}`)
    return
  }

  const currentActive = activeDashboard.value
  const freshSummary = allDashboards.value.find((b) => b.public_id === targetId)
  const boardStructureChanged =
    currentActive !== null &&
    freshSummary !== undefined &&
    (freshSummary.version !== currentActive.version ||
      freshSummary.widget_count !== currentActive.widgets.length ||
      freshSummary.updated_time !== currentActive.updated_time)

  if (currentActive?.public_id !== targetId) {
    await dashboardStore.loadDashboard(targetId)
  } else if (boardStructureChanged) {
    await dashboardStore.loadDashboard(targetId, true)
  } else {
    await dashboardStore.queryAllActiveWidgets()
  }
}

watch(
  [routeBoardId, isDirectoryMode],
  ([boardId, dirMode]) => {
    if (dirMode) {
      if (allDashboards.value.length === 0) {
        void dashboardStore.loadDashboards()
      }
      return
    }
    if (boardId !== null && activeDashboard.value?.public_id !== boardId) {
      void dashboardStore.loadDashboard(boardId)
    } else if (boardId === null && allDashboards.value.length > 0) {
      const firstId = pinnedDashboards.value[0]?.public_id ?? allDashboards.value[0]?.public_id
      if (firstId !== undefined) {
        void router.replace(`/dashboards/${firstId}`)
      }
    }
  },
)

watch(
  () => teamStore.currentTeam?.id,
  (newTeamId, oldTeamId) => {
    if (oldTeamId !== undefined && newTeamId !== oldTeamId) {
      dashboardStore.resetForTeamSwitch()
      void bootstrapDashboards()
    }
  },
)

onMounted(() => {
  void bootstrapDashboards()
  freshnessTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible' && !isDirectoryMode.value && !fullscreenMode.value) {
      void dashboardStore.checkForStaleData()
    }
  }, 60_000)
})

onBeforeUnmount(() => {
  window.clearInterval(freshnessTimer)
  if (skeletonTimer !== null) {
    clearTimeout(skeletonTimer)
    skeletonTimer = null
  }
  if (fullscreenMode.value) {
    dashboardStore.exitFullscreen()
  }
})
// ------------------------------------------------------------------ Actions

function handleSelectBoard(publicId: string): void {
  if (routeBoardId.value === publicId && !isDirectoryMode.value) return
  void router.push(`/dashboards/${publicId}`)
}

function handleOpenDirectory(): void {
  void router.push('/dashboards/directory')
}

function handleBackFromDirectory(): void {
  const targetId =
    activeDashboard.value?.public_id ??
    pinnedDashboards.value[0]?.public_id ??
    allDashboards.value[0]?.public_id
  if (targetId !== undefined) {
    void router.push(`/dashboards/${targetId}`)
  } else {
    void router.push('/dashboards')
  }
}

const activeFilterSummaryItems = computed<FilterSummaryItem[]>(() => {
  const f = globalFilters.value
  const items: FilterSummaryItem[] = []

  if (f.date_preset !== null && f.date_preset !== undefined && f.date_preset !== '') {
    const found = datePresetOptions.value.find((p) => p.value === f.date_preset)
    items.push({
      id: 'date',
      field: 'date',
      fieldLabel: '时间范围',
      operator: 'eq',
      operatorLabel: '等于',
      valueLabel: found?.label ?? f.date_preset,
      removable: true,
    })
  } else if (
    (f.start_date !== null && f.start_date !== undefined && f.start_date !== '') ||
    (f.end_date !== null && f.end_date !== undefined && f.end_date !== '')
  ) {
    items.push({
      id: 'date',
      field: 'date',
      fieldLabel: '时间范围',
      operator: 'between',
      operatorLabel: '介于',
      valueLabel: `${f.start_date ?? '起始'} 至 ${f.end_date ?? '至今'}`,
      removable: true,
    })
  }

  if (f.owner_ids.length > 0) {
    const names = f.owner_ids.map(
      (id) => memberOptions.value.find((m) => m.id === id)?.name ?? id,
    )
    items.push({
      id: 'owners',
      field: 'owners',
      fieldLabel: '销售成员',
      operator: 'in',
      operatorLabel: '包含',
      valueLabel: names.join('、'),
      removable: true,
    })
  }

  if (f.product_ids.length > 0) {
    const labels = f.product_ids.map(
      (id) => productOptions.value.find((p) => p.value === id)?.label ?? id,
    )
    items.push({
      id: 'products',
      field: 'products',
      fieldLabel: '所属产品',
      operator: 'in',
      operatorLabel: '包含',
      valueLabel: labels.join('、'),
      removable: true,
    })
  }

  return items
})

function handleUpdateGlobalFilters(filters: DashboardGlobalFilters): void {
  dashboardStore.setGlobalFilters(filters)
}

function handleRemoveFilterChip(id: string): void {
  const current = globalFilters.value
  if (id === 'date') {
    dashboardStore.setGlobalFilters({
      ...current,
      date_preset: null,
      start_date: null,
      end_date: null,
    })
    return
  }
  if (id === 'owners') {
    dashboardStore.setGlobalFilters({ ...current, owner_ids: [] })
    return
  }
  if (id === 'products') {
    dashboardStore.setGlobalFilters({ ...current, product_ids: [] })
  }
}

function handleClearFilters(): void {
  dashboardStore.resetGlobalFilters()
}

async function handleRefresh(): Promise<void> {
  if (refreshing.value || activeDashboard.value === null) return
  refreshing.value = true
  try {
    await dashboardStore.queryAllActiveWidgets()
  } finally {
    refreshing.value = false
  }
}

function openBoardDialog(mode: 'create' | 'save-as' | 'copy-preset'): void {
  boardDialogMode.value = mode
  const initialName =
    mode === 'save-as' && activeDashboard.value !== null
      ? `${activeDashboard.value.name}（筛选视图）`
      : mode === 'copy-preset' && activeDashboard.value !== null
        ? `${activeDashboard.value.name}（我的副本）`
        : ''
  boardDialogName.value = initialName
  boardDialogInitialName.value = initialName
  boardDialogGuard.reset()
  boardDialogOpen.value = true
}

async function handleBoardDialogSubmit(): Promise<void> {
  const name = boardDialogName.value.trim()
  if (name === '' || boardDialogSubmitting.value) return
  boardDialogSubmitting.value = true
  try {
    const sourceId =
      boardDialogMode.value === 'create' ? null : (activeDashboard.value?.public_id ?? null)
    const defaultFilters =
      boardDialogMode.value === 'save-as' ? { ...globalFilters.value } : null
    const created = await dashboardStore.createDashboard({
      name,
      source_dashboard_id: sourceId,
      default_filters: defaultFilters,
      pin: true,
    })
    boardDialogGuard.approveClose()
    boardDialogOpen.value = false
    toast.success(`已创建看板「${created.name}」`)
    void router.push(`/dashboards/${created.public_id}`)
  } catch {
    toast.error('创建看板失败，请重试')
  } finally {
    boardDialogSubmitting.value = false
  }
}
// ------------------------------------------------------------------ Widgets & Templates

async function handleAddTemplateToBoard(tpl: ChartTemplateItemResponse): Promise<void> {
  if (activeDashboard.value === null) return
  try {
    await dashboardStore.createWidget(activeDashboard.value.public_id, {
      title: tpl.name,
      widget_kind: tpl.chart_type === 'kpi' ? 'kpi' : 'chart',
      chart_type: tpl.chart_type,
      config: cloneWidgetConfig(tpl.config),
      source_template_key: tpl.key,
    })
    templateModalOpen.value = false
    toast.success(`已添加「${tpl.name}」到看板`)
  } catch {
    toast.error('添加图表失败，请重试')
  }
}

function handleCustomizeTemplate(tpl: ChartTemplateItemResponse): void {
  if (activeDashboard.value === null) return
  templateModalOpen.value = false
  void router.push({
    path: `/dashboards/${activeDashboard.value.public_id}/charts/new`,
    query: { template: tpl.key },
  })
}

function handleCreateBlankChart(): void {
  if (activeDashboard.value === null) return
  templateModalOpen.value = false
  void router.push(`/dashboards/${activeDashboard.value.public_id}/charts/new`)
}

function handleAiGeneratedChart(draft: DashboardAiDraft): void {
  if (activeDashboard.value === null) return
  dashboardStore.setPendingAiDraft(draft)
  templateModalOpen.value = false
  void router.push({
    path: `/dashboards/${activeDashboard.value.public_id}/charts/new`,
    query: { source: 'ai' },
  })
}

function handleEditWidget(widget: DashboardWidgetResponse): void {
  if (activeDashboard.value === null) return
  void router.push(
    `/dashboards/${activeDashboard.value.public_id}/charts/${widget.public_id}/edit`,
  )
}

async function handleDeleteWidget(widget: DashboardWidgetResponse): Promise<void> {
  if (activeDashboard.value === null) return
  const ok = await confirmDelete(`图表「${widget.title}」`)
  if (!ok) return
  try {
    await dashboardStore.deleteWidget(activeDashboard.value.public_id, widget.public_id)
    toast.success('已移除图表')
  } catch {
    toast.error('移除图表失败')
  }
}

async function handleCopyWidgetToCurrent(widget: DashboardWidgetResponse): Promise<void> {
  if (activeDashboard.value === null) return
  try {
    await dashboardStore.copyWidget(activeDashboard.value.public_id, widget.public_id, {
      target_dashboard_id: activeDashboard.value.public_id,
      title: `${widget.title}（副本）`,
    })
    toast.success('已复制到当前看板')
  } catch {
    toast.error('复制图表失败')
  }
}

async function handleCopyWidgetToOther(
  widget: DashboardWidgetResponse,
  targetBoardId: string,
): Promise<void> {
  if (activeDashboard.value === null) return
  try {
    await dashboardStore.copyWidget(activeDashboard.value.public_id, widget.public_id, {
      target_dashboard_id: targetBoardId,
    })
    toast.success('已复制到目标看板')
  } catch {
    toast.error('复制到其他看板失败')
  }
}

async function handleLayoutChange(items: DashboardLayoutItemPayload[]): Promise<void> {
  if (activeDashboard.value === null) return
  try {
    await dashboardStore.saveLayout(activeDashboard.value.public_id, items)
  } catch {
    toast.error('保存布局失败，已还原最新布局')
    await dashboardStore.loadDashboard(activeDashboard.value.public_id, true)
  }
}

function handleRetryWidget(widget: DashboardWidgetResponse): void {
  void dashboardStore.querySingleWidget(widget)
}

function handleDrilldown(widget: DashboardWidgetResponse, payload: ChartDrilldownPayload): void {
  dashboardStore.openDrilldown({
    widgetTitle: widget.title,
    config: widget.config,
    bucketKey: payload.bucketKey,
    bucketLabel: payload.bucketLabel,
    seriesKey: payload.seriesKey,
    seriesLabel: payload.seriesLabel,
  })
}

function handleZoomWidget(widget: DashboardWidgetResponse): void {
  dashboardStore.enterFullscreen(widget.public_id)
}

function handleEntityUpdatedInDrilldown(): void {
  if (activeDashboard.value !== null) {
    void dashboardStore.queryAllActiveWidgets()
  }
}
</script>

<template>
  <!-- 移动端只读模式（< 768px） -->
  <DashboardMobileView
    v-if="isMobile"
    :all-dashboards="allDashboards"
    :active-dashboard="activeDashboard"
    :active-loading="activeLoading"
    :widget-states="widgetStates"
    :global-filters="globalFilters"
    :members="memberOptions"
    :refreshing="refreshing"
    :has-active-filters="hasActiveGlobalFilters"
    @select-board="handleSelectBoard"
    @update:global-filters="handleUpdateGlobalFilters"
    @refresh="handleRefresh"
    @retry="handleRetryWidget"
    @drilldown="handleDrilldown"
    @clear-filters="handleClearFilters"
  />

  <!-- 桌面端统一工作区 -->
  <div
    v-else
    class="flex w-full flex-col gap-space-3 p-[var(--page-padding)]"
    data-testid="data-dashboards-page"
  >
    <!-- 目录视图（/dashboards/directory） -->
    <DashboardDirectoryView
      v-if="isDirectoryMode"
      :active-board-id="activeDashboard?.public_id ?? null"
      @open-board="handleSelectBoard"
      @back="handleBackFromDirectory"
    />

    <!-- 画布视图（/dashboards/:boardId） -->
    <template v-else>
      <RefreshProgressBar :active="refreshing" />

      <DashboardTopBar
        ref="topBarRef"
        :pinned-dashboards="pinnedDashboards"
        :active-dashboard="activeDashboard"
        :global-filters="globalFilters"
        :date-presets="datePresetOptions"
        :members="memberOptions"
        :products="productOptions"
        :can-edit="canEditActiveDashboard"
        :refreshing="refreshing"
        :has-stale-updates="staleWidgetIds.length > 0"
        @select-board="handleSelectBoard"
        @quick-create="openBoardDialog('create')"
        @open-directory="handleOpenDirectory"
        @update:global-filters="handleUpdateGlobalFilters"
        @save-as-new="openBoardDialog('save-as')"
        @open-share="shareDialogOpen = true"
        @enter-fullscreen="dashboardStore.enterFullscreen(null)"
        @refresh="handleRefresh"
        @add-chart="templateModalOpen = true"
        @copy-preset="openBoardDialog('copy-preset')"
      />

      <ListViewStateSummary
        v-if="activeFilterSummaryItems.length > 0"
        :filters="activeFilterSummaryItems"
        :save-view-enabled="true"
        save-view-label="另存为新看板"
        @remove-filter="handleRemoveFilterChip"
        @edit-filter="topBarRef?.openFilterPopover()"
        @clear-filters="handleClearFilters"
        @save-view="openBoardDialog('save-as')"
      />
      <!-- 全屏演示模态框（Dialog Portal） -->
      <DashboardFullscreenOverlay
        v-if="fullscreenMode && activeDashboard !== null"
        :dashboard="activeDashboard"
        :widget-states="widgetStates"
        :zoom-widget-id="fullscreenZoomWidgetId"
        :refreshing="refreshing"
        @exit="dashboardStore.exitFullscreen()"
        @update:zoom-widget-id="(id) => { fullscreenZoomWidgetId = id }"
        @refresh="handleRefresh"
      >
        <DashboardCanvasGrid
          v-if="activeDashboard.widgets.length > 0 && fullscreenZoomWidgetId === null"
          :widgets="activeDashboard.widgets"
          :widget-states="widgetStates"
          :can-edit="false"
          :fullscreen="true"
          :other-editable-boards="otherEditableBoards"
          :has-global-filters="hasActiveGlobalFilters"
          @layout-change="handleLayoutChange"
          @edit="handleEditWidget"
          @delete="handleDeleteWidget"
          @copy-current="handleCopyWidgetToCurrent"
          @copy-other="handleCopyWidgetToOther"
          @retry="handleRetryWidget"
          @drilldown="handleDrilldown"
          @clear-filters="handleClearFilters"
          @zoom="handleZoomWidget"
        />
      </DashboardFullscreenOverlay>

      <!-- 加载骨架屏（280ms 延迟防闪） -->
      <div v-if="showInitialSkeleton" class="flex flex-col gap-space-4">
        <div class="grid grid-cols-1 gap-space-4 md:grid-cols-4">
          <Skeleton v-for="i in 4" :key="i" class="h-32 rounded-xl" />
        </div>
        <div class="grid grid-cols-1 gap-space-4 md:grid-cols-12">
          <Skeleton class="h-72 rounded-xl md:col-span-7" />
          <Skeleton class="h-72 rounded-xl md:col-span-5" />
        </div>
      </div>

      <!-- 错误状态 -->
      <ErrorState
        v-else-if="activeError !== null && activeDashboard === null"
        title="加载数据看板失败"
        :description="activeError"
      >
        <template #action>
          <Button type="button" size="sm" @click="bootstrapDashboards">
            重新加载
          </Button>
        </template>
      </ErrorState>

      <!-- 画布主体 -->
      <template v-else-if="activeDashboard !== null">
        <!-- 空白看板引导 -->
        <Empty
          v-if="activeDashboard.widgets.length === 0"
          variant="dashed"
          class="rounded-xl border-hairline bg-card py-16"
          data-testid="dashboard-empty-canvas"
        >
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Inbox aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle>这个看板还没有图表</EmptyTitle>
            <EmptyDescription>
              从 CRM 常用模板库一键添加图表，或自由选择 9 类核心业务对象组合你的分析视角。
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent v-if="canEditActiveDashboard">
            <div class="flex items-center gap-space-2">
              <Button
                type="button"
                data-testid="empty-board-open-templates-btn"
                @click="templateModalOpen = true"
              >
                <Sparkles class="size-icon-sm" aria-hidden="true" />
                从模板库添加图表
              </Button>
              <Button
                type="button"
                variant="outline"
                data-testid="empty-board-create-blank-btn"
                @click="handleCreateBlankChart"
              >
                <Plus class="size-icon-sm" aria-hidden="true" />
                空白自定义
              </Button>
            </div>
          </EmptyContent>
        </Empty>

        <!-- 12 列自由拼板网格 -->
        <DashboardCanvasGrid
          v-else-if="!fullscreenMode"
          :widgets="activeDashboard.widgets"
          :widget-states="widgetStates"
          :can-edit="canEditActiveDashboard"
          :fullscreen="false"
          :other-editable-boards="otherEditableBoards"
          :has-global-filters="hasActiveGlobalFilters"
          @layout-change="handleLayoutChange"
          @edit="handleEditWidget"
          @delete="handleDeleteWidget"
          @copy-current="handleCopyWidgetToCurrent"
          @copy-other="handleCopyWidgetToOther"
          @retry="handleRetryWidget"
          @drilldown="handleDrilldown"
          @clear-filters="handleClearFilters"
          @zoom="handleZoomWidget"
        />
      </template>
    </template>

    <!-- 模板库选择弹窗（图 2） -->
    <DashboardTemplateGalleryModal
      v-model:open="templateModalOpen"
      :dashboard-id="activeDashboard?.public_id ?? null"
      @add-template="handleAddTemplateToBoard"
      @customize-template="handleCustomizeTemplate"
      @create-blank="handleCreateBlankChart"
      @ai-generated="handleAiGeneratedChart"
    />

    <!-- 共享设置弹窗（图 6） -->
    <DashboardShareDialog
      v-model:open="shareDialogOpen"
      :dashboard-id="activeDashboard?.public_id ?? null"
      :dashboard-name="activeDashboard?.name ?? ''"
    />

    <!-- 快速新建 / 另存为 / 复制预置弹窗 -->
    <Dialog :open="boardDialogOpen" @update:open="boardDialogGuard.handleOpenChange">
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>
            {{
              boardDialogMode === 'save-as'
                ? '另存为新看板'
                : boardDialogMode === 'copy-preset'
                  ? '复制改造系统预置看板'
                  : '新建空白看板'
            }}
          </DialogTitle>
          <DialogDescription>
            {{
              boardDialogMode === 'save-as'
                ? '将当前图表布局与全局筛选条件保存为一个独立的新看板。'
                : boardDialogMode === 'copy-preset'
                  ? '复制当前预置看板的全部图表，生成你可自由编辑和共享的新看板。'
                  : '创建一个新的空白数据看板，自动置顶在顶部栏。'
            }}
          </DialogDescription>
        </DialogHeader>

        <form
          class="flex flex-col gap-space-4 py-space-1"
          data-testid="quick-create-board-dialog"
          @submit.prevent="handleBoardDialogSubmit"
        >
          <InputField
            id="quick-board-name"
            label="看板名称"
            :model-value="boardDialogName"
            placeholder="输入看板名称"
            maxlength="80"
            data-testid="quick-board-name-input"
            @update:model-value="(val) => { boardDialogName = String(val) }"
          />
          <DialogFooter>
            <Button type="button" variant="outline" @click="boardDialogGuard.requestClose()">
              取消
            </Button>
            <Button
              type="submit"
              :loading="boardDialogSubmitting"
              :disabled="boardDialogName.trim() === ''"
              data-testid="quick-board-submit-btn"
            >
              确认创建
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  </div>
  <!-- 75% 纸面下钻抽屉（桌面端 & 移动端共用，图 4） -->
  <DashboardDrilldownSheet
    v-model:open="drilldownOpen"
    :context="drilldownContext"
    :global-filters="globalFilters"
    @entity-updated="handleEntityUpdatedInDrilldown"
  />
</template>
