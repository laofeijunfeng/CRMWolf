<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, BookmarkPlus, Download, Inbox } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { ErrorState, SegmentedChoiceControl } from '@/components/crmwolf'
import DashboardChartConfigPanel from '@/components/dashboard/DashboardChartConfigPanel.vue'
import DashboardChartRenderer from '@/components/dashboard/DashboardChartRenderer.vue'
import DashboardEditorTitleInput from '@/components/dashboard/DashboardEditorTitleInput.vue'
import DashboardSaveTemplateDialog from '@/components/dashboard/DashboardSaveTemplateDialog.vue'
import DashboardTemplateGalleryModal from '@/components/dashboard/DashboardTemplateGalleryModal.vue'
import { getDashboardSeriesColor } from '@/components/dashboard/dashboardPalette'
import { dashboardApi } from '@/api/dashboard'
import type {
  ChartTemplateItemResponse,
  DashboardQueryResponse,
  DashboardTimeGrain,
  DashboardWidgetConfig,
} from '@/schemas/dashboard'
import { useDashboardStore, type DashboardAiDraft } from '@/stores/dashboard'
import { useRouteLeaveGuard } from '@/composables/useRouteLeaveGuard'
import {
  buildSummaryCsvBlob,
  cloneWidgetConfig,
  exportChartElementToPng,
  triggerBlobDownload,
} from '@/utils/dashboardLayout'
import { toast } from 'vue-sonner'

const route = useRoute()
const router = useRouter()
const dashboardStore = useDashboardStore()

const boardId = computed<string>(() => String(route.params['boardId'] ?? ''))
const widgetId = computed<string | null>(() => {
  const raw = route.params['widgetId']
  return typeof raw === 'string' && raw !== '' ? raw : null
})
const isEditMode = computed<boolean>(() => widgetId.value !== null)

const title = ref<string>('新建图表')
const config = ref<DashboardWidgetConfig>({
  object_key: 'contract',
  analysis_mode: 'current_distribution',
  metric_op: 'standard',
  metric_field: null,
  standard_metric: 'contract_amount',
  base_rule: 'valid_contract',
  primary_dimension: 'signing_date',
  time_grain: 'month',
  secondary_dimension: null,
  chart_type: 'bar',
  filters: { logic: 'and', conditions: [{ field: 'signing_date', operator: 'relative_period', value: 'last_6_months' }] },
  stacked: false,
  compare_previous: false,
  target_value: null,
  target_label: null,
  kpi_viz: 'none',
  subtitle: null,
  stage_field: null,
  stage_keys: [],
  funnel_terminal_stage: null,
  dwell_agg: 'avg',
  dwell_only_active: false,
  snapshot_split_mode: 'none',
})
const sourceTemplateKey = ref<string | null>(null)
const hasUnsavedAiDraft = ref<boolean>(false)
const initialSnapshot = ref<string>('')
const initializing = ref<boolean>(true)
const saving = ref<boolean>(false)
const titleInvalid = ref<boolean>(false)
const previewLoading = ref<boolean>(false)
const showPreviewSkeleton = ref<boolean>(false)
const previewError = ref<string | null>(null)
const previewData = ref<DashboardQueryResponse | null>(null)
const highlightedBucketKey = ref<string | null>(null)
const previewDeprecationNotice = computed<string | null>(() => {
  const msg = previewData.value?.deprecated_notice ?? previewData.value?.deprecation_notice ?? null
  return msg !== null && msg.trim() !== '' ? msg : null
})
const previewCardRef = ref<HTMLElement | null>(null)
const swapModalOpen = ref<boolean>(false)
const saveTemplateOpen = ref<boolean>(false)

let queryDebounceTimer: number | undefined
let previewSkeletonTimer: number | undefined
let previewAbort: AbortController | null = null
let skipNextPreviewWatch = false
const currentSnapshot = computed<string>(() =>
  JSON.stringify({ title: title.value.trim(), config: config.value }),
)
const isDirty = computed<boolean>(
  () =>
    hasUnsavedAiDraft.value ||
    (initialSnapshot.value !== '' && currentSnapshot.value !== initialSnapshot.value),
)

const routeGuard = useRouteLeaveGuard({
  isDirty: () => isDirty.value,
  isSubmitting: () => saving.value,
})

const boardName = computed<string>(() => {
  if (dashboardStore.activeDashboard?.public_id === boardId.value) {
    return dashboardStore.activeDashboard.name
  }
  const found = dashboardStore.allDashboards.find((b) => b.public_id === boardId.value)
  return found?.name ?? '返回看板'
})

const isPrimaryTemporal = computed<boolean>(() => {
  const mode = config.value.analysis_mode ?? 'current_distribution'
  if (mode === 'stage_advancement' || mode === 'historical_snapshot') return true
  const meta = dashboardStore.metadata
  if (meta === null || config.value.primary_dimension === null) return false
  const obj = meta.objects.find((o) => o.key === config.value.object_key)
  const dim = obj?.dimensions.find((d) => d.key === config.value.primary_dimension)
  return dim?.temporal === true
})
const TIME_GRAIN_OPTIONS: { value: DashboardTimeGrain; label: string }[] = [
  { value: 'week', label: '按周' },
  { value: 'month', label: '按月' },
  { value: 'quarter', label: '按季' },
]

watch(title, () => {
  if (titleInvalid.value && title.value.trim() !== '') {
    titleInvalid.value = false
  }
})

watch(
  () => previewLoading.value && previewData.value === null,
  (pending) => {
    window.clearTimeout(previewSkeletonTimer)
    if (!pending) {
      showPreviewSkeleton.value = false
      return
    }
    previewSkeletonTimer = window.setTimeout(() => {
      showPreviewSkeleton.value = true
    }, 280)
  },
)

const previewLegend = computed(() => {
  const d = previewData.value
  if (d === null || d.status !== 'ok') return []
  if (d.chart_type === 'kpi' || d.chart_type === 'donut' || d.chart_type === 'funnel') return []
  const hasCompare =
    config.value.compare_previous &&
    (d.chart_type === 'line' || d.chart_type === 'bar') &&
    d.series.length === 1 &&
    d.series[0]?.points.some((p) => p.previous_value !== null && p.previous_value !== undefined) === true
  if (d.series.length <= 1 && !hasCompare) return []
  const list = d.series.map((s, idx) => ({
    key: s.key,
    label: hasCompare && s.key === '__single__' ? '本期' : s.label,
    color: getDashboardSeriesColor(idx),
    dashed: false,
  }))
  if (hasCompare) {
    list.push({
      key: '__previous__',
      label: '上期',
      color: 'hsl(var(--muted-foreground))',
      dashed: d.chart_type === 'line',
    })
  }
  return list
})
async function runPreviewQuery(): Promise<void> {
  if (previewAbort !== null) {
    previewAbort.abort()
  }
  previewAbort = new AbortController()
  previewLoading.value = true
  previewError.value = null
  try {
    const res = await dashboardApi.queryWidget(
      {
        config: config.value,
        global_filters: dashboardStore.globalFilters,
        dashboard_id: boardId.value !== '' ? boardId.value : null,
        widget_id: widgetId.value,
      },
      { signal: previewAbort.signal, skipErrorNotification: true },
    )
    previewData.value = res
  } catch (err) {
    if (previewAbort.signal.aborted) return
    previewError.value = err instanceof Error ? err.message : '预览查询失败'
  } finally {
    if (!previewAbort.signal.aborted) {
      previewLoading.value = false
    }
  }
}

function schedulePreview(): void {
  window.clearTimeout(queryDebounceTimer)
  queryDebounceTimer = window.setTimeout(() => {
    void runPreviewQuery()
  }, 160)
}

watch(
  config,
  () => {
    if (initializing.value) return
    if (skipNextPreviewWatch) {
      skipNextPreviewWatch = false
      return
    }
    schedulePreview()
  },
  { deep: true },
)

async function initEditor(): Promise<void> {
  initializing.value = true
  hasUnsavedAiDraft.value = false
  let initialPreview: DashboardQueryResponse | null = null
  try {
    const meta = await dashboardStore.loadMetadata()
    if (dashboardStore.allDashboards.length === 0) {
      await dashboardStore.loadDashboards()
    }
    const board =
      dashboardStore.activeDashboard?.public_id === boardId.value
        ? dashboardStore.activeDashboard
        : await dashboardStore.loadDashboard(boardId.value, true)

    if (board === null) {
      toast.error('未找到对应的数据看板')
      routeGuard.allowNextNavigation()
      void router.replace('/dashboards')
      return
    }

    if (isEditMode.value && widgetId.value !== null) {
      const existing = board.widgets.find((w) => w.public_id === widgetId.value)
      if (existing === undefined) {
        toast.error('未找到该图表卡片')
        routeGuard.allowNextNavigation()
        void router.replace(`/dashboards/${boardId.value}`)
        return
      }
      title.value = existing.title
      config.value = cloneWidgetConfig(existing.config)
      sourceTemplateKey.value = existing.source_template_key ?? null
    } else {
      const aiDraft =
        route.query['source'] === 'ai' ? dashboardStore.consumePendingAiDraft() : null
      const tplKey = typeof route.query['template'] === 'string' ? route.query['template'] : null
      if (aiDraft !== null) {
        title.value = aiDraft.title
        config.value = cloneWidgetConfig(aiDraft.config)
        sourceTemplateKey.value = null
        hasUnsavedAiDraft.value = true
        initialPreview = aiDraft.preview
      } else if (tplKey !== null && tplKey !== '') {
        const templates = await dashboardStore.loadTemplates()
        const found = templates.items.find((t) => t.key === tplKey || t.public_id === tplKey)
        if (found !== undefined) {
          title.value = found.name
          config.value = cloneWidgetConfig(found.config)
          sourceTemplateKey.value = found.key
        }
      } else {
        // Blank default: pick first viewable object
        const firstViewable = meta.objects.find((o) => o.can_view)
        if (firstViewable !== undefined) {
          const defaultStd = firstViewable.standard_metrics[0]
          const defaultDim = firstViewable.dimensions[0]
          title.value = `${firstViewable.label}分布`
          config.value = {
            ...config.value,
            object_key: firstViewable.key,
            metric_op: defaultStd !== undefined ? 'standard' : 'count',
            standard_metric: defaultStd?.key ?? null,
            metric_field: null,
            base_rule: defaultStd?.default_rule ?? null,
            primary_dimension: defaultDim?.key ?? null,
            time_grain: defaultDim?.temporal === true ? 'month' : null,
            secondary_dimension: null,
            filters: { logic: 'and', conditions: [] },
          }
        }
      }
    }

    initialSnapshot.value = JSON.stringify({ title: title.value.trim(), config: config.value })
    initializing.value = false
    if (initialPreview !== null) {
      previewData.value = initialPreview
      if (dashboardStore.hasActiveGlobalFilters) {
        await runPreviewQuery()
      }
    } else {
      await runPreviewQuery()
    }
  } catch {
    initializing.value = false
    toast.error('加载图表编辑器失败')
  }
}

onMounted(() => {
  void initEditor()
})

onBeforeUnmount(() => {
  window.clearTimeout(queryDebounceTimer)
  window.clearTimeout(previewSkeletonTimer)
  if (previewAbort !== null) {
    previewAbort.abort()
  }
})

function handleTimeGrainChange(grain: DashboardTimeGrain): void {
  config.value = { ...config.value, time_grain: grain }
}

function handleSwapTemplate(tpl: ChartTemplateItemResponse): void {
  title.value = tpl.name
  config.value = cloneWidgetConfig(tpl.config)
  sourceTemplateKey.value = tpl.key
  swapModalOpen.value = false
}

function handleCreateBlankFromSwap(): void {
  swapModalOpen.value = false
}

function handleSwapAiGenerated(draft: DashboardAiDraft): void {
  title.value = draft.title
  sourceTemplateKey.value = null
  if (draft.preview !== null && !dashboardStore.hasActiveGlobalFilters) {
    skipNextPreviewWatch = true
    previewData.value = draft.preview
  }
  config.value = cloneWidgetConfig(draft.config)
  swapModalOpen.value = false
  toast.success('已按描述生成图表配置，可继续微调')
}

function handleBack(): void {
  void router.push(`/dashboards/${boardId.value}`)
}

async function handleSave(): Promise<void> {
  const trimmed = title.value.trim()
  if (trimmed === '') {
    titleInvalid.value = true
    toast.warning('请输入图表标题')
    return
  }
  saving.value = true
  try {
    const widgetKind = config.value.chart_type === 'kpi' ? 'kpi' : 'chart'
    if (isEditMode.value && widgetId.value !== null) {
      await dashboardStore.updateWidget(boardId.value, widgetId.value, {
        title: trimmed,
        widget_kind: widgetKind,
        chart_type: config.value.chart_type,
        config: config.value,
      })
      toast.success('已更新图表配置')
    } else {
      await dashboardStore.createWidget(boardId.value, {
        title: trimmed,
        widget_kind: widgetKind,
        chart_type: config.value.chart_type,
        config: config.value,
        source_template_key: sourceTemplateKey.value,
      })
      toast.success('已添加到看板')
    }
    hasUnsavedAiDraft.value = false
    initialSnapshot.value = currentSnapshot.value
    routeGuard.allowNextNavigation()
    void router.push(`/dashboards/${boardId.value}`)
  } catch {
    toast.error('保存图表失败，请检查配置后重试')
  } finally {
    saving.value = false
  }
}

async function handleDownloadPng(): Promise<void> {
  const el = previewCardRef.value
  if (el === null) return
  try {
    const ok = await exportChartElementToPng(
      el,
      title.value.trim() !== '' ? title.value.trim() : '图表',
      previewData.value?.scope_label ?? null,
    )
    if (ok) {
      toast.success('已下载高清 PNG')
    }
  } catch {
    toast.error('导出 PNG 失败')
  }
}

function handleExportSummaryCsv(): void {
  const d = previewData.value
  if (d === null || d.summary_rows.length === 0) {
    toast.info('当前暂无可导出的汇总数据')
    return
  }
  const blob = buildSummaryCsvBlob(d.summary_columns, d.summary_rows)
  triggerBlobDownload(blob, `${(title.value.trim() || '汇总数据').replace(/[\\/:*?"<>|]/g, '_')}.csv`)
  toast.success('已导出汇总 CSV')
}
</script>

<template>
  <div
    class="flex min-h-0 flex-col gap-space-4 p-[var(--page-padding)]"
    data-testid="dashboard-chart-editor-page"
  >
    <!-- Top Editor Bar -->
    <header class="flex flex-wrap items-center justify-between gap-space-3">
      <div class="flex min-w-0 flex-1 items-center gap-space-3">
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="shrink-0 border-hairline bg-card shadow-none hover:bg-wash-hover"
          data-testid="chart-editor-back-btn"
          @click="handleBack"
        >
          <ArrowLeft class="size-icon-xs" aria-hidden="true" />
          {{ boardName }}
        </Button>

        <DashboardEditorTitleInput v-model="title" :invalid="titleInvalid" />
      </div>

      <div class="flex shrink-0 flex-wrap items-center gap-space-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          class="border-hairline bg-card shadow-none hover:bg-wash-hover"
          data-testid="chart-editor-save-template-btn"
          @click="saveTemplateOpen = true"
        >
          <BookmarkPlus class="size-icon-xs" aria-hidden="true" />
          另存为模板
        </Button>

        <Button
          type="button"
          variant="outline"
          size="sm"
          class="border-hairline bg-card shadow-none hover:bg-wash-hover"
          :disabled="previewData === null || previewData.status !== 'ok'"
          data-testid="chart-editor-download-png-btn"
          @click="handleDownloadPng"
        >
          <Download class="size-icon-xs" aria-hidden="true" />
          下载 PNG
        </Button>

        <Button
          type="button"
          size="sm"
          class="h-control-sm gap-space-1 px-space-4 text-caption font-medium shadow-1"
          :disabled="saving || initializing"
          data-testid="chart-editor-save-btn"
          @click="handleSave"
        >
          {{ saving ? '保存中…' : '保存到看板' }}
        </Button>
      </div>
    </header>

    <!-- Main 2-column workspace: Left Preview + Summary Table | Right Progressive Config -->
    <div class="grid min-h-0 flex-1 grid-cols-1 items-start gap-space-4 md:grid-cols-[minmax(0,1fr)_340px]">
      <div class="flex min-w-0 flex-col gap-space-4">
        <!-- Live Chart Preview Card -->
        <section
          ref="previewCardRef"
          class="flex flex-col gap-space-4 rounded-xl border border-hairline bg-card p-space-6 shadow-1"
          aria-label="图表实时预览"
        >
          <div class="flex flex-wrap items-center justify-between gap-space-3">
            <div class="flex min-w-0 flex-wrap items-center gap-x-space-3 gap-y-1">
              <h2 class="m-0 text-body-strong font-semibold text-foreground">
                {{ title.trim() !== '' ? title : '未命名图表' }}
              </h2>

              <div
                v-if="previewLegend.length > 0 || (previewData?.target_display !== null && previewData?.target_display !== undefined)"
                class="flex flex-wrap items-center gap-x-space-3 gap-y-1 text-caption text-muted-foreground"
              >
                <span
                  v-for="item in previewLegend"
                  :key="item.key"
                  class="inline-flex items-center gap-1"
                >
                  <span
                    v-if="item.dashed"
                    class="inline-block w-3 border-t border-dashed"
                    :style="{ borderColor: item.color }"
                    aria-hidden="true"
                  />
                  <span
                    v-else
                    class="inline-block h-2 w-2 rounded-pill"
                    :style="{ backgroundColor: item.color }"
                    aria-hidden="true"
                  />
                  <span>{{ item.label }}</span>
                </span>

                <span
                  v-if="previewData?.target_display !== null && previewData?.target_display !== undefined && config.chart_type !== 'kpi'"
                  class="inline-flex items-center gap-1 text-brand"
                >
                  <span class="inline-block w-3 border-t border-dashed border-brand" aria-hidden="true" />
                  <span>目标 {{ previewData.target_display }}</span>
                </span>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-space-2">
              <span
                v-if="previewData?.header_badge"
                class="tone-surface inline-flex items-center gap-1.5 rounded-pill px-space-2 py-0.5 text-caption font-medium"
                :data-tone="previewData.header_badge.tone"
                role="status"
                data-testid="chart-editor-header-badge"
              >
                <span
                  v-if="previewData.header_badge.dot"
                  class="h-1.5 w-1.5 rounded-pill bg-[hsl(var(--tone-indicator))]"
                  aria-hidden="true"
                />
                {{ previewData.header_badge.label }}
              </span>

              <!-- 按周 / 按月 / 按季 quick switcher -->
              <SegmentedChoiceControl
                v-if="isPrimaryTemporal && config.chart_type !== 'kpi'"
                :model-value="config.time_grain ?? 'month'"
                :options="TIME_GRAIN_OPTIONS"
                aria-label="时间粒度切换"
                @update:model-value="handleTimeGrainChange($event as DashboardTimeGrain)"
              />
            </div>
          </div>

          <div class="min-h-64" data-dashboard-chart-body>
            <div v-if="previewLoading && previewData === null" class="h-72" aria-busy="true">
              <Skeleton v-if="showPreviewSkeleton" class="h-full w-full rounded-lg" />
            </div>

            <ErrorState
              v-else-if="previewError !== null"
              title="预览加载失败"
              :description="previewError"
            >
              <template #action>
                <Button type="button" variant="outline" size="sm" @click="runPreviewQuery">
                  重试
                </Button>
              </template>
            </ErrorState>

            <ErrorState
              v-else-if="previewData !== null && previewData.status === 'permission_denied'"
              variant="forbidden"
              title="暂无查看权限"
              :description="previewData.permission_message ?? '暂无当前对象的数据查看权限'"
            />

            <Empty
              v-else-if="previewData === null || previewData.status === 'empty' || previewData.status === 'filtered_empty'"
              density="compact"
              class="h-64 bg-surface-inset"
            >
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Inbox aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle>{{ previewDeprecationNotice !== null ? '当前指标已下线' : '暂无数据' }}</EmptyTitle>
                <EmptyDescription>{{ previewDeprecationNotice ?? '当前配置与筛选条件下暂无数据' }}</EmptyDescription>
              </EmptyHeader>
            </Empty>

            <DashboardChartRenderer
              v-else
              :data="previewData"
              :config="config"
              :height="config.chart_type === 'kpi' ? 140 : 310"
              :highlighted-bucket-key="highlightedBucketKey"
              :interactive="false"
              @hover-bucket="highlightedBucketKey = $event"
            />
          </div>
        </section>

        <!-- Linked Summary Data Table Card (matches Design PNG 3 bottom left) -->
        <section
          class="flex flex-col gap-space-3 rounded-xl border border-hairline bg-card p-space-6 shadow-1"
          aria-label="汇总数据"
          data-testid="chart-editor-summary-table"
        >
          <div class="flex items-center justify-between gap-space-3">
            <h3 class="m-0 text-body-strong font-semibold text-foreground">汇总数据</h3>
            <Button
              type="button"
              variant="outline"
              size="sm"
              class="border-hairline bg-card shadow-none hover:bg-wash-hover"
              :disabled="previewData === null || previewData.summary_rows.length === 0"
              data-testid="chart-editor-export-csv-btn"
              @click="handleExportSummaryCsv"
            >
              <Download class="size-icon-xs" aria-hidden="true" />
              导出 CSV
            </Button>
          </div>

          <ErrorState
            v-if="previewError !== null"
            title="汇总数据加载失败"
            :description="previewError"
          >
            <template #action>
              <Button type="button" variant="outline" size="sm" @click="runPreviewQuery">
                重试
              </Button>
            </template>
          </ErrorState>

          <Empty
            v-else-if="previewData === null || previewData.summary_rows.length === 0"
            density="compact"
          >
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <Inbox aria-hidden="true" />
              </EmptyMedia>
              <EmptyTitle>暂无可展示的汇总行</EmptyTitle>
            </EmptyHeader>
          </Empty>

          <div v-else class="overflow-x-auto">
            <table class="w-full border-collapse text-body">
              <thead>
                <tr class="border-b border-hairline text-caption text-muted-foreground">
                  <th
                    v-for="col in previewData.summary_columns"
                    :key="col.key"
                    class="px-space-3 py-space-2 font-medium"
                    :class="col.align === 'right' ? 'text-right' : 'text-left'"
                  >
                    {{ col.label }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in previewData.summary_rows"
                  :key="row.bucket_key"
                  class="border-b border-hairline transition-colors last:border-b-0"
                  :class="highlightedBucketKey === row.bucket_key ? 'bg-wash-selected' : 'hover:bg-wash-hover'"
                  @mouseenter="highlightedBucketKey = row.bucket_key"
                  @mouseleave="highlightedBucketKey = null"
                >
                  <td
                    v-for="col in previewData.summary_columns"
                    :key="col.key"
                    class="px-space-3 py-space-3 tabular-nums"
                    :class="[
                      col.align === 'right' ? 'text-right' : 'text-left',
                      col.kind === 'dimension' && highlightedBucketKey === row.bucket_key
                        ? 'font-semibold text-brand'
                        : col.kind === 'total'
                          ? 'font-semibold text-foreground'
                          : 'text-foreground',
                    ]"
                    :data-tone="
                      col.kind === 'target_rate' && row.target_met === true ? 'success' : undefined
                    "
                  >
                    {{ row.cells[col.key] ?? '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <!-- Right Column: Progressive Config Panel -->
      <DashboardChartConfigPanel
        v-if="dashboardStore.metadata !== null"
        v-model="config"
        :metadata="dashboardStore.metadata"
        @swap-template="swapModalOpen = true"
      />
      <Skeleton v-else class="h-96 rounded-xl" />
    </div>

    <!-- Swap Template Modal -->
    <DashboardTemplateGalleryModal
      v-model:open="swapModalOpen"
      mode="swap"
      :dashboard-id="boardId !== '' ? boardId : null"
      @add-template="handleSwapTemplate"
      @customize-template="handleSwapTemplate"
      @create-blank="handleCreateBlankFromSwap"
      @ai-generated="handleSwapAiGenerated"
    />

    <!-- Save As Template Dialog -->
    <DashboardSaveTemplateDialog
      v-model:open="saveTemplateOpen"
      :default-name="title"
      :config="config"
      :can-share-team-template="dashboardStore.canManageTeamDashboards"
    />
  </div>
</template>
