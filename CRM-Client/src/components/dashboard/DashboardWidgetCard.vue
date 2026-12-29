<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  AlertCircle,
  Copy,
  Download,
  GripVertical,
  Inbox,
  Info,
  Lock,
  Maximize2,
  MoreHorizontal,
  Pencil,
  SearchX,
  Trash2,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import DashboardChartRenderer from './DashboardChartRenderer.vue'
import { getDashboardSeriesColor } from './dashboardPalette'
import type {
  ChartDrilldownPayload,
  DashboardQueryResponse,
  DashboardSummaryResponse,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'
import {
  buildSummaryCsvBlob,
  exportChartElementToPng,
  triggerBlobDownload,
} from '@/utils/dashboardLayout'
import { toast } from 'vue-sonner'

interface Props {
  widget: DashboardWidgetResponse
  loading: boolean
  error: string | null
  data: DashboardQueryResponse | null
  canEdit: boolean
  fullscreen?: boolean | undefined
  otherEditableBoards?: DashboardSummaryResponse[] | undefined
  hasGlobalFilters?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  fullscreen: false,
  otherEditableBoards: () => [],
  hasGlobalFilters: false,
})

const emit = defineEmits<{
  edit: [widget: DashboardWidgetResponse]
  delete: [widget: DashboardWidgetResponse]
  'copy-current': [widget: DashboardWidgetResponse]
  'copy-other': [widget: DashboardWidgetResponse, targetBoardId: string]
  retry: [widget: DashboardWidgetResponse]
  drilldown: [widget: DashboardWidgetResponse, payload: ChartDrilldownPayload]
  'clear-filters': []
  zoom: [widget: DashboardWidgetResponse]
  'drag-start': [widget: DashboardWidgetResponse, event: DragEvent]
  'drag-end': []
}>()

const cardRootRef = ref<HTMLElement | null>(null)
const isKpi = computed<boolean>(() => props.widget.widget_kind === 'kpi' || props.widget.chart_type === 'kpi')
const deprecationNotice = computed<string | null>(() => {
  const msg = props.data?.deprecated_notice ?? props.data?.deprecation_notice ?? null
  return msg !== null && msg.trim() !== '' ? msg : null
})
const showSkeleton = ref<boolean>(false)
let skeletonTimer: number | undefined

watch(
  () => props.loading && props.data === null,
  (pending) => {
    window.clearTimeout(skeletonTimer)
    if (!pending) {
      showSkeleton.value = false
      return
    }
    skeletonTimer = window.setTimeout(() => {
      showSkeleton.value = true
    }, 280)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  window.clearTimeout(skeletonTimer)
})
const legendItems = computed(() => {
  const d = props.data
  if (d === null || d.status !== 'ok') return []
  if (d.chart_type === 'kpi' || d.chart_type === 'donut' || d.chart_type === 'funnel') return []
  const hasPreviousPoints = d.series.some((s) =>
    s.points.some((pt) => pt.previous_value !== null && pt.previous_value !== undefined),
  )
  const showPreviousLegend =
    props.widget.config.compare_previous &&
    (d.chart_type === 'line' || d.chart_type === 'bar') &&
    d.series.length === 1 &&
    hasPreviousPoints
  if (d.series.length <= 1 && !showPreviousLegend) return []
  const items = d.series.map((s, idx) => ({
    key: s.key,
    label: showPreviousLegend && s.key === '__single__' ? '本期' : s.label,
    color: getDashboardSeriesColor(idx),
    dashed: false,
  }))
  if (showPreviousLegend) {
    items.push({
      key: '__previous__',
      label: '上期',
      color: 'hsl(var(--muted-foreground))',
      dashed: d.chart_type === 'line',
    })
  }
  return items
})
const targetLegendText = computed<string | null>(() => {
  const d = props.data
  if (d === null || d.target_display === null || d.target_display === undefined || isKpi.value) {
    return null
  }
  const label = props.widget.config.target_label
  if (label !== null && label !== undefined && label !== '') {
    return label
  }
  return `目标 ${d.target_display}`
})

function handleExportCsv(): void {
  const d = props.data
  if (d === null || d.summary_rows.length === 0) {
    toast.info('当前图表暂无可导出的汇总数据')
    return
  }
  const blob = buildSummaryCsvBlob(d.summary_columns, d.summary_rows)
  triggerBlobDownload(blob, `${props.widget.title.replace(/[\\/:*?"<>|]/g, '_')}.csv`)
  toast.success('已导出汇总 CSV')
}

async function handleExportPng(): Promise<void> {
  const el = cardRootRef.value
  if (el === null) return
  try {
    const ok = await exportChartElementToPng(
      el,
      props.widget.title,
      props.data?.scope_label ?? null,
    )
    if (ok) {
      toast.success('已下载高清 PNG')
    } else {
      toast.error('当前图表暂不支持 PNG 导出')
    }
  } catch {
    toast.error('导出 PNG 失败，请稍后重试')
  }
}

function handleTitleClick(): void {
  if (props.fullscreen) {
    emit('zoom', props.widget)
  }
}

function handleDragStart(event: DragEvent): void {
  if (!props.canEdit || props.fullscreen) {
    event.preventDefault()
    return
  }
  emit('drag-start', props.widget, event)
}
</script>

<template>
  <article
    ref="cardRootRef"
    :data-widget-id="widget.public_id"
    :data-widget-kind="widget.widget_kind"
    class="dashboard-widget-card group/card relative flex h-full min-w-0 flex-col rounded-xl border border-hairline bg-card shadow-1 transition-shadow hover:shadow-2"
    :class="isKpi ? 'p-space-4' : 'p-space-6'"
  >
    <!-- Card Header -->
    <header
      class="flex items-start justify-between gap-space-2"
      :class="[
        isKpi ? 'mb-space-2' : 'mb-space-4',
        canEdit && !fullscreen ? 'cursor-grab active:cursor-grabbing' : '',
      ]"
      :draggable="canEdit && !fullscreen"
      @dragstart="handleDragStart"
      @dragend="emit('drag-end')"
    >
      <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-space-3 gap-y-space-1">
        <Tooltip v-if="canEdit && !fullscreen">
          <TooltipTrigger as-child>
            <span
              class="hidden text-muted-foreground/60 transition-opacity group-hover/card:text-muted-foreground md:inline-flex"
              aria-hidden="true"
            >
              <GripVertical class="h-3.5 w-3.5" />
            </span>
          </TooltipTrigger>
          <TooltipContent>拖拽标题栏调整位置</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger as-child>
            <h3
              class="m-0 truncate font-medium"
              :class="[
                isKpi ? 'text-caption text-muted-foreground' : 'text-body-strong font-semibold text-foreground',
                fullscreen ? 'cursor-pointer hover:text-brand' : '',
              ]"
              @click="handleTitleClick"
            >
              {{ widget.title }}
            </h3>
          </TooltipTrigger>
          <TooltipContent>{{ fullscreen ? '点击单图放大演示' : widget.title }}</TooltipContent>
        </Tooltip>
        <!-- Inline legend (matches Design PNG 1) -->
        <div
          v-if="legendItems.length > 0 || targetLegendText !== null"
          class="flex flex-wrap items-center gap-x-space-3 gap-y-1 text-caption text-muted-foreground"
        >
          <span
            v-for="item in legendItems"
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
            v-if="targetLegendText !== null"
            class="inline-flex items-center gap-1 text-brand"
          >
            <span class="inline-block w-3 border-t border-dashed border-brand" aria-hidden="true" />
            <span>{{ targetLegendText }}</span>
          </span>
        </div>
      </div>

      <!-- Right actions: scope disclosure + fullscreen zoom + '...' menu -->
      <div class="flex shrink-0 items-center gap-1">
        <!-- Header highlight badge (dwell bottleneck e.g. 即将签约 18.4 天 or snapshot cutoff 10-01 起留底) -->
        <span
          v-if="data !== null && data.status === 'ok' && data.header_badge !== null && data.header_badge !== undefined"
          class="inline-flex shrink-0 items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-caption font-medium tabular-nums"
          :class="
            data.header_badge.tone === 'neutral'
              ? 'bg-muted text-muted-foreground'
              : 'tone-surface'
          "
          :data-tone="data.header_badge.tone !== 'neutral' ? data.header_badge.tone : undefined"
          role="status"
          data-testid="widget-header-badge"
        >
          <span
            v-if="data.header_badge.dot"
            class="h-1.5 w-1.5 rounded-pill bg-[hsl(var(--tone-indicator))]"
            aria-hidden="true"
          />
          <span>{{ data.header_badge.label }}</span>
        </span>

        <Tooltip v-if="data !== null && data.scope_clipped">
          <TooltipTrigger as-child>
            <span class="rounded-pill bg-muted px-space-2 py-0.5 text-caption text-muted-foreground">
              仅本人
            </span>
          </TooltipTrigger>
          <TooltipContent>
            {{ data.scope_clip_reason ?? '按你的业务数据权限自动裁剪' }}
          </TooltipContent>
        </Tooltip>

        <Tooltip v-if="data !== null && data.product_filter_note !== null">
          <TooltipTrigger as-child>
            <span class="rounded-pill bg-muted px-space-2 py-0.5 text-caption text-muted-foreground">
              {{ data.product_filter_note }}
            </span>
          </TooltipTrigger>
          <TooltipContent>该对象已按全局所选关联产品过滤命中记录</TooltipContent>
        </Tooltip>

        <Tooltip v-if="fullscreen">
          <TooltipTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              class="text-muted-foreground hover:text-foreground"
              aria-label="放大此图表"
              @click="emit('zoom', widget)"
            >
              <Maximize2 class="size-icon-xs" aria-hidden="true" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>放大此图表</TooltipContent>
        </Tooltip>

        <DropdownMenu v-if="!fullscreen">
          <DropdownMenuTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              class="text-muted-foreground opacity-80 transition-opacity hover:text-foreground group-hover/card:opacity-100 focus-visible:opacity-100"
              :aria-label="`${widget.title} 更多操作`"
              data-testid="widget-card-menu-btn"
            >
              <MoreHorizontal class="size-icon-sm" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" class="min-w-menu">
            <DropdownMenuItem v-if="canEdit" @select="emit('edit', widget)">
              <Pencil class="size-icon-xs" aria-hidden="true" />
              编辑配置
            </DropdownMenuItem>
            <DropdownMenuItem v-if="canEdit" @select="emit('copy-current', widget)">
              <Copy class="size-icon-xs" aria-hidden="true" />
              复制到本看板
            </DropdownMenuItem>
            <DropdownMenuSub v-if="(otherEditableBoards ?? []).length > 0">
              <DropdownMenuSubTrigger>
                <Copy class="size-icon-xs" aria-hidden="true" />
                复制到其他看板
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                <DropdownMenuItem
                  v-for="board in (otherEditableBoards ?? [])"
                  :key="board.public_id"
                  @select="emit('copy-other', widget, board.public_id)"
                >
                  {{ board.name }}
                </DropdownMenuItem>
              </DropdownMenuSubContent>
            </DropdownMenuSub>
            <DropdownMenuSeparator v-if="canEdit || (otherEditableBoards ?? []).length > 0" />
            <DropdownMenuItem
              :disabled="data === null || data.status !== 'ok' || data.summary_rows.length === 0"
              @select="handleExportCsv"
            >
              <Download class="size-icon-xs" aria-hidden="true" />
              导出汇总 CSV
            </DropdownMenuItem>
            <DropdownMenuItem
              :disabled="data === null || data.status !== 'ok'"
              @select="handleExportPng"
            >
              <Download class="size-icon-xs" aria-hidden="true" />
              下载图片 PNG
            </DropdownMenuItem>
            <template v-if="canEdit">
              <DropdownMenuSeparator />
              <DropdownMenuItem class="text-tone-danger focus:text-tone-danger" @select="emit('delete', widget)">
                <Trash2 class="size-icon-xs" aria-hidden="true" />
                删除卡片
              </DropdownMenuItem>
            </template>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>

    <!-- Card Body States -->
    <div class="min-h-0 flex-1" data-dashboard-chart-body>
      <!-- Loading skeleton (280ms delay to avoid flash on fast queries) -->
      <div v-if="loading && data === null" class="flex flex-col gap-space-3 py-space-2" aria-busy="true">
        <template v-if="showSkeleton">
          <template v-if="isKpi">
            <Skeleton class="h-8 w-28" />
            <Skeleton class="h-4 w-full" />
          </template>
          <template v-else>
            <Skeleton class="h-44 w-full rounded-lg" />
          </template>
        </template>
        <div v-else :class="isKpi ? 'h-16' : 'h-44'" />
      </div>

      <!-- Request Error -->
      <div
        v-else-if="error !== null"
        class="flex h-full min-h-24 flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-4 text-center"
        role="alert"
      >
        <AlertCircle class="size-icon-sm text-tone-danger" aria-hidden="true" />
        <p class="m-0 text-caption text-muted-foreground">{{ error }}</p>
        <Button type="button" variant="outline" size="sm" @click="emit('retry', widget)">
          重试
        </Button>
      </div>

      <!-- Permission Denied (zero data leakage, no crash) -->
      <div
        v-else-if="data !== null && data.status === 'permission_denied'"
        class="flex h-full min-h-24 flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-4 text-center"
        data-testid="widget-permission-denied"
      >
        <span class="flex h-8 w-8 items-center justify-center rounded-pill bg-muted text-muted-foreground">
          <Lock class="h-4 w-4" aria-hidden="true" />
        </span>
        <p class="m-0 text-caption font-medium text-foreground">暂无查看权限</p>
        <p class="m-0 max-w-xs text-caption text-muted-foreground">
          {{ data.permission_message ?? `你当前没有查看「${data.object_label}」数据的权限` }}
        </p>
      </div>


      <!-- Deprecated Metric Notice (Q4=A graceful degradation) -->
      <div
        v-else-if="data !== null && deprecationNotice !== null && (data.status === 'empty' || data.status === 'filtered_empty')"
        class="flex h-full min-h-24 flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-4 text-center"
        role="status"
        data-testid="widget-deprecation-notice"
      >
        <Info class="size-icon-sm text-muted-foreground" aria-hidden="true" />
        <p class="m-0 max-w-xs text-caption text-muted-foreground">
          {{ deprecationNotice }}
        </p>
        <Button
          v-if="canEdit && !fullscreen"
          type="button"
          variant="outline"
          size="sm"
          data-testid="widget-deprecation-edit-btn"
          @click="emit('edit', widget)"
        >
          编辑卡片
        </Button>
      </div>
      <!-- Filtered Empty -->
      <div
        v-else-if="data !== null && data.status === 'filtered_empty'"
        class="flex h-full min-h-24 flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-4 text-center"
      >
        <SearchX class="size-icon-sm text-muted-foreground" aria-hidden="true" />
        <p class="m-0 text-caption text-muted-foreground">当前筛选条件下暂无匹配数据</p>
        <Button
          v-if="hasGlobalFilters"
          type="button"
          variant="outline"
          size="sm"
          @click="emit('clear-filters')"
        >
          清除临时筛选
        </Button>
      </div>

      <!-- Truly Empty -->
      <div
        v-else-if="data === null || data.status === 'empty'"
        class="flex h-full min-h-24 flex-col items-center justify-center gap-space-1 rounded-lg bg-surface-inset px-space-4 py-space-4 text-center"
      >
        <Inbox class="size-icon-sm text-muted-foreground" aria-hidden="true" />
        <p class="m-0 text-caption text-muted-foreground">暂无数据</p>
      </div>
      <!-- OK: Render Chart -->
      <div v-else class="flex h-full min-h-0 flex-col gap-space-2">
        <div
          v-if="deprecationNotice !== null"
          class="flex flex-wrap items-center justify-between gap-space-2 rounded-md bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground"
          role="status"
          data-testid="widget-deprecation-notice"
        >
          <span class="inline-flex min-w-0 items-center gap-1.5">
            <Info class="size-icon-xs shrink-0" aria-hidden="true" />
            <span>{{ deprecationNotice }}</span>
          </span>
          <Button
            v-if="canEdit && !fullscreen"
            type="button"
            variant="outline"
            size="sm"
            data-testid="widget-deprecation-edit-btn"
            @click="emit('edit', widget)"
          >
            编辑卡片
          </Button>
        </div>
        <DashboardChartRenderer
          :data="data"
          :config="widget.config"
          :height="widget.height_px ?? (isKpi ? 88 : 244)"
          :interactive="!fullscreen"
          @drilldown="emit('drilldown', widget, $event)"
        />
      </div>
    </div>
  </article>
</template>
