<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDown, ArrowUp, Minimize2, RefreshCw, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog'
import { StatusBadge } from '@/components/crmwolf'
import type { StatusDomain } from '@/utils/statusPresentation'
import DashboardChartRenderer from './DashboardChartRenderer.vue'
import { getDashboardSeriesColor } from './dashboardPalette'
import type { DashboardDetailResponse, DashboardTone, DashboardWidgetResponse } from '@/schemas/dashboard'
import type { WidgetQueryState } from '@/stores/dashboard'

interface Props {
  dashboard: DashboardDetailResponse
  widgetStates: Record<string, WidgetQueryState>
  zoomWidgetId: string | null
  refreshing: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  exit: []
  'update:zoomWidgetId': [widgetId: string | null]
  refresh: []
}>()

const orderedWidgets = computed<DashboardWidgetResponse[]>(() =>
  [...props.dashboard.widgets].sort((a, b) =>
    a.row_index !== b.row_index ? a.row_index - b.row_index : a.col_order - b.col_order,
  ),
)

const zoomIndex = computed<number>(() => {
  if (props.zoomWidgetId === null) return -1
  return orderedWidgets.value.findIndex((w) => w.public_id === props.zoomWidgetId)
})

const zoomedWidget = computed<DashboardWidgetResponse | null>(() => {
  const idx = zoomIndex.value
  return idx >= 0 ? (orderedWidgets.value[idx] ?? null) : null
})

const zoomedState = computed<WidgetQueryState | null>(() => {
  const w = zoomedWidget.value
  if (w === null) return null
  return props.widgetStates[w.public_id] ?? null
})

const zoomedLegendItems = computed(() => {
  const d = zoomedState.value?.data
  const w = zoomedWidget.value
  if (d === null || d === undefined || w === null || d.status !== 'ok') return []
  if (d.chart_type === 'kpi' || d.chart_type === 'donut' || d.chart_type === 'funnel') return []
  const hasPrev =
    w.config.compare_previous &&
    (d.chart_type === 'line' || d.chart_type === 'bar') &&
    d.series.length === 1 &&
    d.series[0]?.points.some((pt) => pt.previous_value !== null && pt.previous_value !== undefined) === true
  if (d.series.length <= 1 && !hasPrev) return []
  const list = d.series.map((s, idx) => ({
    key: s.key,
    label: hasPrev && s.key === '__single__' ? '本期' : s.label,
    color: getDashboardSeriesColor(idx),
    dashed: false,
  }))
  if (hasPrev) {
    list.push({
      key: '__previous__',
      label: '上期',
      color: 'hsl(var(--muted-foreground))',
      dashed: d.chart_type === 'line',
    })
  }
  return list
})

const zoomedTargetLabel = computed<string | null>(() => {
  const d = zoomedState.value?.data
  const w = zoomedWidget.value
  if (d === null || d === undefined || w === null || d.target_display === null || d.target_display === undefined) {
    return null
  }
  return w.config.target_label !== null && w.config.target_label !== undefined && w.config.target_label !== ''
    ? w.config.target_label
    : `目标 ${d.target_display}`
})

const zoomedHeaderBadgeStatus = computed<{ type: StatusDomain; status: string } | null>(() => {
  const badge = zoomedState.value?.data?.header_badge
  if (badge === null || badge === undefined) return null
  const tone: DashboardTone = badge.tone
  if (tone === 'brand') return { type: 'agentFact', status: 'brand' }
  if (tone === 'success' || tone === 'warning' || tone === 'danger') {
    return { type: 'generic', status: tone }
  }
  return { type: 'generic', status: 'inactive' }
})

function stepZoom(delta: number): void {
  const list = orderedWidgets.value
  if (list.length === 0) return
  const current = zoomIndex.value
  const next = (current + delta + list.length) % list.length
  const target = list[next]
  if (target !== undefined) {
    emit('update:zoomWidgetId', target.public_id)
  }
}

function handleOpenChange(nextOpen: boolean): void {
  if (!nextOpen) {
    emit('exit')
  }
}

function handleEscapeKeyDown(event: KeyboardEvent): void {
  if (props.zoomWidgetId !== null) {
    event.preventDefault()
    emit('update:zoomWidgetId', null)
  }
}

function handleContentKeydown(event: KeyboardEvent): void {
  if (props.zoomWidgetId === null) return
  if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
    event.preventDefault()
    stepZoom(-1)
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
    event.preventDefault()
    stepZoom(1)
  }
}
</script>

<template>
  <Dialog :open="true" @update:open="handleOpenChange">
    <DialogContent
      size="full"
      hide-close
      data-dashboard-fullscreen
      data-testid="dashboard-fullscreen-bar"
      class="dashboard-fullscreen-dialog shadow-3"
      @escape-key-down="handleEscapeKeyDown"
      @keydown="handleContentKeydown"
    >
      <DialogTitle class="sr-only">{{ dashboard.name }} 全屏演示</DialogTitle>
      <DialogDescription class="sr-only">
        点击任意卡片标题可单图放大，按方向键切换图表，按 Esc 退出
      </DialogDescription>

      <!-- Fullscreen Header Bar -->
      <div class="flex shrink-0 items-center justify-between gap-space-3 rounded-xl border border-hairline bg-card px-space-4 py-space-3 shadow-1">
        <div class="flex min-w-0 items-center gap-space-3">
          <StatusBadge type="agentFact" status="fullscreen" label="全屏演示" />
          <h2 class="m-0 truncate text-title text-foreground">{{ dashboard.name }}</h2>
          <span class="hidden text-caption text-muted-foreground sm:inline">
            点击任意卡片标题可单图放大，按 Esc 退出
          </span>
        </div>

        <div class="flex shrink-0 items-center gap-space-2">
          <Button type="button" variant="outline" size="sm" @click="emit('refresh')">
            <RefreshCw
              class="size-icon-sm"
              :class="refreshing ? 'animate-spin motion-reduce:animate-none' : ''"
              aria-hidden="true"
            />
            刷新
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="dashboard-exit-fullscreen-btn"
            @click="emit('exit')"
          >
            <Minimize2 class="size-icon-sm" aria-hidden="true" />
            退出全屏
          </Button>
        </div>
      </div>

      <!-- Single-Chart Zoom Presentation Stage -->
      <div
        v-if="zoomedWidget !== null"
        class="flex flex-1 flex-col gap-space-4 rounded-xl border border-hairline bg-card p-space-6 shadow-2"
        data-testid="dashboard-fullscreen-zoom-stage"
      >
        <div class="flex items-center justify-between gap-space-3 border-b border-hairline pb-space-3">
          <div class="min-w-0">
            <p class="m-0 text-caption tabular-nums text-muted-foreground">
              第 {{ zoomIndex + 1 }} / {{ orderedWidgets.length }} 张图表
            </p>
            <div class="flex flex-wrap items-center gap-x-space-4 gap-y-space-1">
              <h3 class="m-0 truncate text-display text-foreground">{{ zoomedWidget.title }}</h3>
              <div
                v-if="zoomedLegendItems.length > 0 || zoomedTargetLabel !== null || zoomedState?.data?.header_badge"
                class="flex flex-wrap items-center gap-x-space-3 gap-y-space-1 text-caption text-muted-foreground"
              >
                <span
                  v-for="item in zoomedLegendItems"
                  :key="item.key"
                  class="inline-flex items-center gap-space-1"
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
                <span v-if="zoomedTargetLabel !== null" class="inline-flex items-center gap-space-1 text-brand">
                  <span class="inline-block w-3 border-t border-dashed border-brand" aria-hidden="true" />
                  <span>{{ zoomedTargetLabel }}</span>
                </span>
                <StatusBadge
                  v-if="zoomedState?.data?.header_badge && zoomedHeaderBadgeStatus !== null"
                  :type="zoomedHeaderBadgeStatus.type"
                  :status="zoomedHeaderBadgeStatus.status"
                  :label="zoomedState.data.header_badge.label"
                  size="small"
                />
              </div>
            </div>
          </div>
          <div class="flex shrink-0 items-center gap-space-2">
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="上一张图表"
              data-testid="dashboard-fullscreen-prev-btn"
              @click="stepZoom(-1)"
            >
              <ArrowUp class="size-icon-sm" aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="下一张图表"
              data-testid="dashboard-fullscreen-next-btn"
              @click="stepZoom(1)"
            >
              <ArrowDown class="size-icon-sm" aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="返回整板演示"
              @click="emit('update:zoomWidgetId', null)"
            >
              <X class="size-icon-sm" aria-hidden="true" />
            </Button>
          </div>
        </div>

        <div class="py-space-4">
          <DashboardChartRenderer
            v-if="zoomedState?.data !== null && zoomedState?.data !== undefined && zoomedState.data.status === 'ok'"
            :data="zoomedState.data"
            :config="zoomedWidget.config"
            :height="460"
            :interactive="false"
          />
          <div
            v-else
            class="flex h-64 items-center justify-center rounded-lg bg-surface-inset text-body text-muted-foreground"
          >
            {{ zoomedState?.data?.permission_message ?? zoomedState?.error ?? '暂无可展示数据' }}
          </div>
        </div>
      </div>

      <!-- Whole-board presentation grid slot -->
      <div v-else class="min-h-0 flex-1 overflow-y-auto">
        <slot />
      </div>
    </DialogContent>
  </Dialog>
</template>

<style>
.crm-dialog-content.dashboard-fullscreen-dialog {
  display: flex;
  flex-direction: column;
  gap: 16px;
  height: calc(100dvh - 32px);
  max-height: calc(100dvh - 32px);
  overflow: hidden;
  background: var(--canvas-ambient);
}
</style>
