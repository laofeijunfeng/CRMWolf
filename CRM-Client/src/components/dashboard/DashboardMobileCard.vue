<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, ChevronRight, Info, Lock, RefreshCw } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { StatusBadge } from '@/components/crmwolf'
import type { StatusDomain } from '@/utils/statusPresentation'
import { formatCompactCurrency, formatCompactNumber } from '@/utils/format'
import { getDashboardSeriesColor } from './dashboardPalette'
import type {
  ChartDrilldownPayload,
  DashboardQueryResponse,
  DashboardTone,
  DashboardWidgetResponse,
} from '@/schemas/dashboard'

interface Props {
  widget: DashboardWidgetResponse
  loading: boolean
  error: string | null
  data: DashboardQueryResponse | null
  hasGlobalFilters?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  hasGlobalFilters: false,
})

const emit = defineEmits<{
  retry: [widget: DashboardWidgetResponse]
  drilldown: [widget: DashboardWidgetResponse, payload: ChartDrilldownPayload]
  'clear-filters': []
}>()

// 280ms delayed skeleton to avoid fast-fetch flash
const SKELETON_DELAY_MS = 280
const showCardSkeleton = ref(false)
let skeletonTimer: ReturnType<typeof setTimeout> | null = null

const isCardLoading = computed<boolean>(() => props.loading && props.data === null)

watch(
  isCardLoading,
  (loading) => {
    if (skeletonTimer !== null) {
      clearTimeout(skeletonTimer)
      skeletonTimer = null
    }
    if (!loading) {
      showCardSkeleton.value = false
      return
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null
      if (isCardLoading.value) {
        showCardSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (skeletonTimer !== null) {
    clearTimeout(skeletonTimer)
    skeletonTimer = null
  }
})

const seriesColor = getDashboardSeriesColor

function toneIndicatorColor(tone: DashboardTone | null | undefined): string {
  if (tone === 'danger') return 'hsl(var(--status-danger-indicator))'
  if (tone === 'warning') return 'hsl(var(--status-warning-indicator))'
  if (tone === 'success') return 'hsl(var(--status-success-indicator))'
  if (tone === 'brand') return 'hsl(var(--brand-indicator))'
  return 'hsl(var(--muted-foreground) / 0.55)'
}

const headerBadgeStatus = computed<{ type: StatusDomain; status: string } | null>(() => {
  const badge = props.data?.header_badge
  if (badge === null || badge === undefined) return null
  if (badge.tone === 'brand') return { type: 'agentFact', status: 'brand' }
  if (badge.tone === 'success' || badge.tone === 'warning' || badge.tone === 'danger') {
    return { type: 'generic', status: badge.tone }
  }
  return { type: 'generic', status: 'inactive' }
})
const isKpi = computed<boolean>(
  () => props.widget.widget_kind === 'kpi' || props.widget.chart_type === 'kpi',
)

const deprecationNotice = computed<string | null>(() => {
  const msg = props.data?.deprecated_notice ?? props.data?.deprecation_notice ?? null
  return msg !== null && msg.trim() !== '' ? msg : null
})
const effectiveChartType = computed(() => props.data?.chart_type ?? props.widget.chart_type)
const analysisMode = computed(() => props.data?.analysis_mode ?? props.widget.config.analysis_mode ?? 'current_distribution')
const isStageDuration = computed<boolean>(() => analysisMode.value === 'stage_duration')
const isHistoricalSnapshot = computed<boolean>(() => analysisMode.value === 'historical_snapshot')
// ------------------------------------------------------------------ KPI

const kpi = computed(() => props.data?.kpi ?? null)

const kpiPill = computed<{
  text: string
  tone: 'success' | 'danger' | 'brand' | 'neutral'
} | null>(() => {
  const k = kpi.value
  if (k === null) return null
  if (k.delta_display !== null && k.delta_display !== undefined && k.delta_display !== '') {
    return {
      text: k.delta_display,
      tone: k.delta_positive === false ? 'danger' : 'success',
    }
  }
  if (k.target_rate !== null && k.target_rate !== undefined) {
    return {
      text: `${k.target_rate.toFixed(1)}%`,
      tone: k.target_rate >= 100 ? 'success' : 'brand',
    }
  }
  if (k.secondary_left !== null && k.secondary_left !== undefined && k.secondary_left !== '') {
    return {
      text: k.secondary_left,
      tone: 'neutral',
    }
  }
  return null
})

// ------------------------------------------------------------------ Shared Bucket Formatting

const allSameYearMonths = computed<boolean>(() => {
  const labels = props.data?.bucket_labels ?? []
  if (labels.length < 2) return false
  const firstYear = /^(\d{4})-(\d{2})$/.exec(labels[0] ?? '')?.[1]
  if (firstYear === undefined) return false
  return labels.every((l) => {
    const m = /^(\d{4})-(\d{2})$/.exec(l)
    return m !== null && m[1] === firstYear
  })
})

function formatShortBucket(label: string): string {
  if (allSameYearMonths.value) {
    const m = /^\d{4}-(\d{2})$/.exec(label)
    if (m !== null && m[1] !== undefined) {
      return `${Number(m[1])}月`
    }
  }
  return label.length > 6 ? `${label.slice(0, 5)}…` : label
}

function formatCompactMoneyOrNumber(val: number, fmt: string | undefined): string {
  if (!Number.isFinite(val)) return '0'
  if (fmt === 'ratio') return `${(val * 100).toFixed(1)}%`
  if (fmt === 'money') return formatCompactCurrency(val)
  return formatCompactNumber(val)
}
const normalizedTarget = computed<number | null>(() => {
  const d = props.data
  if (d === null || d.target_value === null || d.target_value === undefined || d.target_value <= 0) {
    return null
  }
  if (d.value_format === 'ratio' && d.target_value > 1) {
    return d.target_value / 100
  }
  return d.target_value
})

const headerMetaText = computed<string | null>(() => {
  const d = props.data
  if (d === null || d.status !== 'ok') return null
  if (d.target_display !== null && d.target_display !== undefined) {
    const custom = props.widget.config.target_label
    if (custom !== null && custom !== undefined && custom !== '') return custom
    return `目标 ${d.target_display}`
  }
  // For line charts without target, show latest bucket value
  if (effectiveChartType.value === 'line' && d.series.length > 0) {
    const pts = d.series[0]?.points ?? []
    const last = pts[pts.length - 1]
    if (last !== undefined && last.display !== '') {
      return `最新 ${last.display}`
    }
  }
  return null
})

// ------------------------------------------------------------------ Bar Chart Model

interface MobileBarSegment {
  seriesKey: string
  heightPctOfBar: number
  color: string
}

interface MobileGroupedBar {
  seriesKey: string
  heightPct: number
  color: string
}

interface MobileBarColumn {
  bucketKey: string
  bucketLabel: string
  shortLabel: string
  showLabel: boolean
  total: number
  heightPct: number
  isLatest: boolean
  segments: MobileBarSegment[]
  groupedBars: MobileGroupedBar[]
}

const isGroupedBar = computed<boolean>(() => {
  const d = props.data
  return d !== null && d.series.length > 1 && !props.widget.config.stacked
})

const barMaxValue = computed<number>(() => {
  const d = props.data
  if (d === null || d.bucket_keys.length === 0) return 1
  const stacked = props.widget.config.stacked && d.series.length > 1
  let maxVal = 0
  for (let i = 0; i < d.bucket_keys.length; i += 1) {
    if (stacked) {
      let sum = 0
      for (const s of d.series) {
        const v = s.points[i]?.value
        if (v !== null && v !== undefined && Number.isFinite(v)) sum += Math.max(0, v)
      }
      if (sum > maxVal) maxVal = sum
    } else {
      for (const s of d.series) {
        const v = s.points[i]?.value
        if (v !== null && v !== undefined && Number.isFinite(v) && v > maxVal) maxVal = v
      }
    }
  }
  if (normalizedTarget.value !== null && normalizedTarget.value > maxVal) {
    maxVal = normalizedTarget.value
  }
  return maxVal > 0 ? maxVal * 1.12 : 1
})

const barTargetTopPercent = computed<number | null>(() => {
  if (normalizedTarget.value === null) return null
  const ratio = Math.max(0, Math.min(1, normalizedTarget.value / barMaxValue.value))
  return (1 - ratio) * 100
})

function shouldShowTick(idx: number, count: number): boolean {
  if (count <= 7) return true
  if (idx === count - 1) return true
  const step = Math.ceil(count / 6)
  return idx % step === 0 && count - 1 - idx >= Math.max(1, Math.floor(step / 2))
}

const barColumns = computed<MobileBarColumn[]>(() => {
  const d = props.data
  if (d === null) return []
  const count = d.bucket_keys.length
  const maxVal = barMaxValue.value
  const stacked = props.widget.config.stacked && d.series.length > 1
  const grouped = !stacked && d.series.length > 1
  return d.bucket_keys.map((bk, idx) => {
    const label = d.bucket_labels[idx] ?? bk
    const vals = d.series.map((s) => {
      const v = s.points[idx]?.value
      return v !== null && v !== undefined && Number.isFinite(v) ? Math.max(0, v) : 0
    })
    const total = stacked ? vals.reduce((a, b) => a + b, 0) : (vals[0] ?? 0)
    const heightPct = total > 0 ? Math.max(6, (total / maxVal) * 100) : 0
    const isLatest = idx === count - 1 && count > 1
    const segments: MobileBarSegment[] = stacked
      ? d.series
          .map((s, sIdx) => ({
            seriesKey: s.key,
            heightPctOfBar: total > 0 ? ((vals[sIdx] ?? 0) / total) * 100 : 0,
            color: seriesColor(sIdx),
          }))
          .filter((seg) => seg.heightPctOfBar > 0)
          .reverse()
      : [
          {
            seriesKey: d.series[0]?.key ?? 's0',
            heightPctOfBar: 100,
            color: isLatest ? seriesColor(1) : seriesColor(0),
          },
        ]
    const groupedBars: MobileGroupedBar[] = grouped
      ? d.series.map((s, sIdx) => {
          const val = vals[sIdx] ?? 0
          return {
            seriesKey: s.key,
            heightPct: val > 0 ? Math.max(6, (val / maxVal) * 100) : 0,
            color: seriesColor(sIdx),
          }
        })
      : []
    return {
      bucketKey: bk,
      bucketLabel: label,
      shortLabel: formatShortBucket(label),
      showLabel: shouldShowTick(idx, count),
      total,
      heightPct,
      isLatest,
      segments,
      groupedBars,
    }
  })
})
const multiSeriesLegend = computed(() => {
  const d = props.data
  if (d === null || d.series.length <= 1) return []
  return d.series.map((s, idx) => ({
    key: s.key,
    label: s.label,
    color: seriesColor(idx),
  }))
})

// ------------------------------------------------------------------ Line Chart SVG Model

interface MobileLinePoint {
  x: number
  y: number
  bucketKey: string
  bucketLabel: string
  shortLabel: string
  showLabel: boolean
  display: string
}

interface MobileLineSeries {
  key: string
  color: string
  points: MobileLinePoint[]
  linePath: string
  areaPath: string
}

function buildSmoothPath(points: MobileLinePoint[]): string {
  if (points.length === 1 && points[0] !== undefined) {
    return `M ${points[0].x} ${points[0].y}`
  }
  if (points.length <= 1 || points[0] === undefined) return ''
  const segs = [`M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`]
  for (let i = 1; i < points.length; i += 1) {
    const prev = points[i - 1]
    const curr = points[i]
    if (prev === undefined || curr === undefined) continue
    const cx = ((prev.x + curr.x) / 2).toFixed(1)
    segs.push(
      `C ${cx} ${prev.y.toFixed(1)}, ${cx} ${curr.y.toFixed(1)}, ${curr.x.toFixed(1)} ${curr.y.toFixed(1)}`,
    )
  }
  return segs.join(' ')
}

const lineChartModel = computed<{
  seriesLines: MobileLineSeries[]
  xLabels: { bucketKey: string; shortLabel: string; showLabel: boolean; isCurrent: boolean; isPreSnapshot: boolean }[]
  targetY: number | null
  preZoneWidth: number
  cutoffX: number | null
}>(() => {
  const d = props.data
  if (d === null || d.series.length === 0 || d.bucket_keys.length === 0) {
    return { seriesLines: [], xLabels: [], targetY: null, preZoneWidth: 0, cutoffX: null }
  }
  const W = 320
  const H = 120
  const padX = 14
  const padTop = 14
  const padBottom = 10
  const plotW = W - padX * 2
  const plotH = H - padTop - padBottom
  const baseline = H - padBottom
  const preCount = isHistoricalSnapshot.value ? Math.max(0, d.pre_snapshot_count ?? 0) : 0

  let maxVal = 0
  for (const s of d.series) {
    for (let idx = 0; idx < d.bucket_keys.length; idx += 1) {
      const pt = s.points[idx]
      if (idx < preCount || pt?.is_pre_snapshot === true) continue
      const v = pt?.value
      if (v !== null && v !== undefined && Number.isFinite(v) && v > maxVal) {
        maxVal = v
      }
    }
  }
  if (normalizedTarget.value !== null && normalizedTarget.value > maxVal) {
    maxVal = normalizedTarget.value
  }
  const yCeiling = maxVal > 0 ? maxVal * 1.15 : 1
  const count = d.bucket_keys.length
  const isSingleSeries = d.series.length === 1
  const xAt = (idx: number): number => (count === 1 ? W / 2 : padX + (idx / (count - 1)) * plotW)

  const seriesLines: MobileLineSeries[] = d.series.map((s, sIdx) => {
    const points: MobileLinePoint[] = []
    for (let idx = 0; idx < count; idx += 1) {
      const bk = d.bucket_keys[idx] ?? ''
      const pt = s.points[idx]
      if (idx < preCount || pt?.is_pre_snapshot === true) continue
      const v = pt?.value
      if (v === null || v === undefined || !Number.isFinite(v)) continue
      const val = Math.max(0, v)
      const bl = d.bucket_labels[idx] ?? bk
      points.push({
        x: xAt(idx),
        y: padTop + (1 - val / yCeiling) * plotH,
        bucketKey: bk,
        bucketLabel: bl,
        shortLabel: formatShortBucket(bl),
        showLabel: shouldShowTick(idx, count),
        display: pt?.display ?? '0',
      })
    }
    const linePath = buildSmoothPath(points)
    const first = points[0]
    const last = points[points.length - 1]
    const areaPath =
      isSingleSeries && linePath !== '' && first !== undefined && last !== undefined && points.length > 1
        ? `${linePath} L ${last.x.toFixed(1)} ${baseline} L ${first.x.toFixed(1)} ${baseline} Z`
        : ''
    return {
      key: s.key,
      color: seriesColor(sIdx),
      points,
      linePath,
      areaPath,
    }
  })

  const cutoffX = preCount > 0 && preCount < count ? xAt(preCount) : preCount >= count && count > 0 ? W - padX : null
  const preZoneWidth = cutoffX !== null ? Math.max(0, cutoffX - padX) : 0

  const xLabels = d.bucket_keys.map((bk, idx) => {
    const bl = d.bucket_labels[idx] ?? bk
    const isPre = idx < preCount
    const isCurr = (d.current_bucket_index !== null && d.current_bucket_index === idx) || idx === count - 1
    return {
      bucketKey: bk,
      shortLabel: isPre ? '' : formatShortBucket(bl),
      showLabel: !isPre && shouldShowTick(idx, count),
      isCurrent: isCurr,
      isPreSnapshot: isPre,
    }
  })

  const targetY =
    normalizedTarget.value !== null
      ? padTop + (1 - Math.max(0, Math.min(1, normalizedTarget.value / yCeiling))) * plotH
      : null

  return {
    seriesLines,
    xLabels,
    targetY,
    preZoneWidth,
    cutoffX,
  }
})
// ------------------------------------------------------------------ Ranked List Model (Horizontal Bar & Donut)

interface MobileFunnelRow {
  key: string
  label: string
  count: number
  display: string
  stepRateText: string
  widthPct: number
  color: string
}

const FUNNEL_BLUE_ALPHAS = [1, 0.84, 0.68, 0.56, 0.46, 0.38] as const

const mobileFunnelRows = computed<MobileFunnelRow[]>(() => {
  const steps = props.data?.funnel_steps ?? []
  if (steps.length === 0) return []
  const maxCount = Math.max(1, ...steps.map((s) => s.count))
  return steps.map((step, idx) => {
    let color: string
    if (step.is_terminal && step.terminal_polarity === 'positive') {
      color = 'hsl(var(--status-success-indicator))'
    } else if (step.is_terminal && step.terminal_polarity === 'negative') {
      color = 'hsl(var(--status-danger-indicator))'
    } else {
      const a = FUNNEL_BLUE_ALPHAS[idx] ?? 0.38
      color = a >= 1 ? 'hsl(var(--brand-indicator))' : `hsl(var(--brand-indicator) / ${a})`
    }
    return {
      key: step.key,
      label: step.label,
      count: step.count,
      display: step.display,
      stepRateText: idx === 0 ? '100%' : `${step.step_rate.toFixed(1)}%`,
      widthPct: step.count > 0 ? Math.max(14, (step.count / maxCount) * 100) : 0,
      color,
    }
  })
})

interface MobileRankRow {
  bucketKey: string
  bucketLabel: string
  value: number
  display: string
  sharePercent: number
  dotColor: string
  tone: DashboardTone | null
  isHighlight: boolean
}

const rankedRows = computed<MobileRankRow[]>(() => {
  const d = props.data
  if (d === null || d.bucket_keys.length === 0) return []
  const tones = d.bucket_tones ?? []
  const raw = d.bucket_keys.map((bk, idx) => {
    let total = 0
    for (const s of d.series) {
      const v = s.points[idx]?.value
      if (v !== null && v !== undefined && Number.isFinite(v)) total += Math.max(0, v)
    }
    const display =
      d.series.length === 1
        ? (d.series[0]?.points[idx]?.display ?? '0')
        : formatCompactMoneyOrNumber(total, d.value_format)
    return {
      bucketKey: bk,
      bucketLabel: d.bucket_labels[idx] ?? bk,
      value: total,
      display,
      tone: tones[idx] ?? null,
    }
  })
  const grandTotal = Math.max(1, raw.reduce((acc, r) => acc + r.value, 0))
  const maxVal = Math.max(0, ...raw.map((r) => r.value))
  return raw.map((r, idx) => ({
    ...r,
    sharePercent: (r.value / grandTotal) * 100,
    dotColor: isStageDuration.value
      ? toneIndicatorColor(r.tone)
      : effectiveChartType.value === 'donut'
        ? seriesColor(idx)
        : r.bucketLabel === '已赢单' || r.bucketLabel === '已完成' || r.bucketLabel === '签约中'
          ? seriesColor(3)
          : seriesColor(0),
    isHighlight: !isStageDuration.value && idx === 0 && r.value === maxVal && raw.length > 1,
  }))
})

const isAdditiveMetric = computed<boolean>(() => {
  const d = props.data
  if (d === null || d.value_format === 'ratio' || isStageDuration.value) return false
  const op = props.widget.config.metric_op
  return op !== 'avg' && op !== 'min' && op !== 'max'
})

const rankedSummaryBadge = computed<string | null>(() => {
  const d = props.data
  const first = rankedRows.value[0]
  if (d === null || first === undefined) return null
  if (!isAdditiveMetric.value) {
    const peak = rankedRows.value.reduce((best, r) => (r.value > best.value ? r : best), first)
    return peak.display
  }
  const sum = rankedRows.value.reduce((acc, r) => acc + r.value, 0)
  return formatCompactMoneyOrNumber(sum, d.value_format)
})

function handleDrilldown(bucketKey: string | null, bucketLabel: string | null): void {
  emit('drilldown', props.widget, {
    bucketKey,
    bucketLabel,
    seriesKey: null,
    seriesLabel: null,
  })
}
</script>

<template>
  <!-- ================================================================ -->
  <!-- 1. MOBILE KPI TILE (3-line Apple-clean tile matching Design PNG 6) -->
  <!-- ================================================================ -->
  <div
    v-if="isKpi"
    class="dashboard-mobile-card flex flex-col border border-hairline bg-card p-space-4"
    data-dashboard-chart-body
  >
    <template v-if="showCardSkeleton">
      <Skeleton class="h-3.5 w-16 rounded-sm" />
      <Skeleton class="mt-space-2 h-7 w-24 rounded-sm" />
      <Skeleton class="mt-space-2 h-5 w-14 rounded-pill" />
    </template>

    <div
      v-else-if="data !== null && data.status === 'permission_denied'"
      class="flex flex-col gap-space-2"
      data-testid="widget-permission-denied"
    >
      <span class="truncate text-caption text-muted-foreground">{{ widget.title }}</span>
      <div class="flex items-center gap-space-1 py-space-2 text-caption text-muted-foreground">
        <Lock class="size-icon-xs shrink-0" aria-hidden="true" />
        <span>暂无查看权限</span>
      </div>
    </div>

    <div v-else-if="error !== null" class="flex flex-col gap-space-2">
      <span class="truncate text-caption text-muted-foreground">{{ widget.title }}</span>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        class="h-touch-target self-start px-space-2 text-caption font-medium text-brand"
        @click="emit('retry', widget)"
      >
        <RefreshCw class="size-icon-sm" aria-hidden="true" />
        重试加载
      </Button>
    </div>

    <div
      v-else-if="deprecationNotice !== null && (data?.status === 'empty' || data?.status === 'filtered_empty')"
      class="flex flex-col gap-space-2"
      role="status"
      data-testid="widget-deprecation-notice"
    >
      <span class="truncate text-caption text-muted-foreground">{{ widget.title }}</span>
      <div class="flex items-start gap-1.5 py-space-1 text-caption text-muted-foreground">
        <Info class="mt-0.5 size-icon-xs shrink-0" aria-hidden="true" />
        <span>{{ deprecationNotice }}</span>
      </div>
    </div>

    <button
      v-else-if="kpi !== null"
      type="button"
      class="flex w-full flex-col items-start gap-space-1 text-left transition-transform active:scale-[0.98]"
      @click="handleDrilldown(null, null)"
    >
      <div class="flex w-full items-center justify-between gap-space-1">
        <span class="truncate text-caption text-muted-foreground">{{ widget.title }}</span>
        <span
          v-if="data?.scope_clipped"
          class="shrink-0 rounded-pill bg-muted px-space-2 py-0.5 text-caption text-muted-foreground"
        >
          本人
        </span>
      </div>

      <div class="w-full truncate text-title font-display tabular-nums text-foreground">
        {{ kpi.display }}
      </div>

      <span
        v-if="kpiPill !== null && kpiPill.tone !== 'neutral'"
        class="tone-surface mt-0.5 inline-flex items-center whitespace-nowrap rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
        :data-tone="kpiPill.tone"
      >
        {{ kpiPill.text }}
      </span>
      <span
        v-else-if="kpiPill !== null"
        class="mt-0.5 inline-flex items-center whitespace-nowrap rounded-pill bg-surface-inset px-space-2 py-0.5 text-caption tabular-nums text-muted-foreground"
      >
        {{ kpiPill.text }}
      </span>
    </button>

    <div v-else-if="!isCardLoading" class="flex flex-col gap-space-1">
      <span class="truncate text-caption text-muted-foreground">{{ widget.title }}</span>
      <span class="text-title font-display tabular-nums text-muted-foreground">—</span>
    </div>
  </div>

  <!-- ================================================================ -->
  <!-- 2. MOBILE CHART / LIST CARD (Purpose-built for 375px viewports)   -->
  <!-- ================================================================ -->
  <article
    v-else
    class="dashboard-mobile-card flex flex-col border border-hairline bg-card p-space-4"
    data-dashboard-chart-body
  >
    <!-- Header: single clean row (Title left, Target / Summary right) -->
    <header class="flex items-center justify-between gap-space-2">
      <div class="flex min-w-0 items-center gap-space-2">
        <h3 class="m-0 truncate text-body-strong font-semibold text-foreground">
          {{ widget.title }}
        </h3>
        <span
          v-if="data !== null && data.scope_clipped"
          class="shrink-0 rounded-pill bg-muted px-space-2 py-0.5 text-caption text-muted-foreground"
        >
          仅本人
        </span>
      </div>

      <StatusBadge
        v-if="data?.status === 'ok' && data.header_badge !== null && data.header_badge !== undefined && headerBadgeStatus !== null"
        :type="headerBadgeStatus.type"
        :status="headerBadgeStatus.status"
        :label="data.header_badge.label"
        size="small"
        class="shrink-0 tabular-nums"
      />
      <span
        v-else-if="
          (effectiveChartType === 'horizontal_bar' || effectiveChartType === 'donut') &&
          rankedSummaryBadge !== null &&
          data?.status === 'ok'
        "
        class="tone-surface shrink-0 rounded-pill px-space-2 py-0.5 text-caption font-semibold tabular-nums text-tone-brand"
        data-tone="brand"
      >
        {{ rankedSummaryBadge }}
      </span>
      <span
        v-else-if="headerMetaText !== null"
        class="shrink-0 text-caption tabular-nums text-muted-foreground"
      >
        {{ headerMetaText }}
      </span>
    </header>

    <!-- Loading skeleton (280ms delayed) -->
    <div v-if="showCardSkeleton" class="mt-space-4 flex flex-col gap-space-2">
      <Skeleton class="h-36 w-full rounded-lg" />
    </div>

    <!-- Permission denied -->
    <div
      v-else-if="data !== null && data.status === 'permission_denied'"
      class="mt-space-3 flex items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-6 text-caption text-muted-foreground"
      data-testid="widget-permission-denied"
    >
      <Lock class="size-icon-sm shrink-0" aria-hidden="true" />
      <span>{{ data.permission_message ?? '暂无查看权限，数据已受保护' }}</span>
    </div>

    <!-- Error -->
    <div
      v-else-if="error !== null || data?.status === 'error'"
      class="mt-space-3 flex flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-6 text-center"
    >
      <AlertCircle class="size-icon-sm text-tone-danger" aria-hidden="true" />
      <p class="m-0 text-caption text-muted-foreground">{{ error ?? '图表加载失败，请重试' }}</p>
      <Button type="button" variant="outline" size="sm" @click="emit('retry', widget)">
        重试
      </Button>
    </div>

    <!-- Deprecated Metric Notice -->
    <div
      v-else-if="deprecationNotice !== null && (data?.status === 'empty' || data?.status === 'filtered_empty')"
      class="mt-space-3 flex items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-6 text-caption text-muted-foreground"
      role="status"
      data-testid="widget-deprecation-notice"
    >
      <Info class="size-icon-sm shrink-0" aria-hidden="true" />
      <span>{{ deprecationNotice }}</span>
    </div>

    <!-- Empty / Filtered empty -->
    <div
      v-else-if="!isCardLoading && (data === null || data.status === 'empty' || data.status === 'filtered_empty')"
      class="mt-space-3 flex flex-col items-center justify-center gap-space-2 rounded-lg bg-surface-inset px-space-4 py-space-6 text-center"
    >
      <p class="m-0 text-caption text-muted-foreground">
        {{ data?.status === 'filtered_empty' ? '当前筛选条件下暂无数据' : '暂无数据' }}
      </p>
      <Button
        v-if="data?.status === 'filtered_empty' && hasGlobalFilters"
        type="button"
        variant="outline"
        size="sm"
        @click="emit('clear-filters')"
      >
        清除筛选
      </Button>
    </div>
    <!-- 2A. Purpose-Built Mobile Bar Chart (full-width, no Y-axis clutter, matches Design PNG 6) -->
    <div v-else-if="effectiveChartType === 'bar'" class="mt-space-3 flex flex-col">
      <div
        v-if="multiSeriesLegend.length > 0"
        class="mb-space-3 flex flex-wrap items-center gap-x-space-3 gap-y-1 text-caption text-muted-foreground"
      >
        <span
          v-for="item in multiSeriesLegend"
          :key="item.key"
          class="inline-flex items-center gap-1"
        >
          <span
            class="inline-block h-2 w-2 rounded-pill"
            :style="{ backgroundColor: item.color }"
            aria-hidden="true"
          />
          <span>{{ item.label }}</span>
        </span>
      </div>

      <!-- Column plot area -->
      <div class="relative h-36 w-full border-b border-hairline">
        <!-- Dashed target line -->
        <div
          v-if="barTargetTopPercent !== null"
          class="pointer-events-none absolute inset-x-0 z-10 border-t border-dashed border-brand"
          :style="{ top: `${barTargetTopPercent}%` }"
          aria-hidden="true"
        />

        <div
          class="flex h-full items-end px-space-1"
          :class="barColumns.length > 7 ? 'gap-space-1' : 'gap-space-2'"
        >
          <button
            v-for="col in barColumns"
            :key="col.bucketKey"
            type="button"
            class="group flex h-full min-w-0 flex-1 flex-col items-center justify-end"
            :aria-label="`${col.bucketLabel}，点击查看明细`"
            @click="handleDrilldown(col.bucketKey, col.bucketLabel)"
          >
            <div
              v-if="isGroupedBar"
              class="flex h-full w-full items-end justify-center gap-0.5 transition-opacity group-active:opacity-75"
            >
              <div
                v-for="gb in col.groupedBars"
                :key="gb.seriesKey"
                class="min-w-1 flex-1 max-w-4 rounded-t-sm"
                :style="{ height: `${gb.heightPct}%`, backgroundColor: gb.color }"
              />
            </div>
            <div
              v-else
              class="flex w-full max-w-9 flex-col overflow-hidden rounded-t-md transition-opacity group-active:opacity-75"
              :style="{ height: `${col.heightPct}%` }"
            >
              <div
                v-for="seg in col.segments"
                :key="seg.seriesKey"
                class="w-full"
                :style="{ height: `${seg.heightPctOfBar}%`, backgroundColor: seg.color }"
              />
            </div>
          </button>
        </div>
      </div>

      <!-- Compact X-axis labels -->
      <div
        class="mt-space-2 flex items-center px-space-1"
        :class="barColumns.length > 7 ? 'gap-space-1' : 'gap-space-2'"
      >
        <span
          v-for="col in barColumns"
          :key="col.bucketKey"
          class="min-w-0 flex-1 truncate text-center text-caption tabular-nums"
          :class="col.isLatest ? 'font-semibold text-foreground' : 'text-muted-foreground'"
        >
          {{ col.showLabel ? col.shortLabel : '' }}
        </span>
      </div>
    </div>

    <!-- 2B. Purpose-Built Mobile Line / Area Trend Card (clean full-bleed SVG) -->
    <div v-else-if="effectiveChartType === 'line'" class="mt-space-3 flex flex-col">
      <div
        v-if="multiSeriesLegend.length > 0"
        class="mb-space-2 flex flex-wrap items-center gap-x-space-3 gap-y-1 text-caption text-muted-foreground"
      >
        <span
          v-for="item in multiSeriesLegend"
          :key="item.key"
          class="inline-flex items-center gap-1"
        >
          <span
            class="inline-block h-2 w-2 rounded-pill"
            :style="{ backgroundColor: item.color }"
            aria-hidden="true"
          />
          <span>{{ item.label }}</span>
        </span>
      </div>

      <button
        type="button"
        class="w-full text-left"
        :aria-label="`查看 ${widget.title} 明细`"
        @click="handleDrilldown(null, null)"
      >
        <svg viewBox="0 0 320 120" class="h-32 w-full overflow-visible" aria-hidden="true">
          <defs>
            <linearGradient :id="`mob-area-${widget.public_id}`" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="hsl(var(--brand-indicator))" stop-opacity="0.18" />
              <stop offset="100%" stop-color="hsl(var(--brand-indicator))" stop-opacity="0" />
            </linearGradient>
          </defs>
          <g v-if="lineChartModel.preZoneWidth > 0">
            <rect
              x="14"
              y="14"
              :width="lineChartModel.preZoneWidth"
              height="96"
              fill="hsl(var(--muted) / 0.72)"
            />
            <line
              v-if="lineChartModel.cutoffX !== null"
              :x1="lineChartModel.cutoffX"
              y1="14"
              :x2="lineChartModel.cutoffX"
              y2="110"
              stroke="hsl(var(--brand-indicator))"
              stroke-width="1.2"
              stroke-dasharray="3 2"
            />
          </g>
          <line
            v-if="lineChartModel.targetY !== null"
            x1="0"
            :y1="lineChartModel.targetY"
            x2="320"
            :y2="lineChartModel.targetY"
            stroke="hsl(var(--brand-indicator))"
            stroke-width="1"
            stroke-dasharray="4 3"
          />
          <template v-for="seriesLine in lineChartModel.seriesLines" :key="seriesLine.key">
            <path
              v-if="seriesLine.areaPath !== ''"
              :d="seriesLine.areaPath"
              :fill="`url(#mob-area-${widget.public_id})`"
            />
            <path
              v-if="seriesLine.linePath !== ''"
              :d="seriesLine.linePath"
              fill="none"
              :stroke="seriesLine.color"
              stroke-width="2.5"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
            <circle
              v-for="(pt, idx) in seriesLine.points"
              :key="`${seriesLine.key}-${pt.bucketKey}`"
              :cx="pt.x"
              :cy="pt.y"
              :r="idx === seriesLine.points.length - 1 ? 4.5 : 3"
              :fill="idx === seriesLine.points.length - 1 ? seriesLine.color : 'hsl(var(--card))'"
              :stroke="seriesLine.color"
              stroke-width="2"
            />
          </template>
        </svg>
      </button>

      <div class="mt-space-2 flex items-center justify-between px-space-1">
        <span
          v-for="pt in lineChartModel.xLabels"
          :key="pt.bucketKey"
          class="text-caption tabular-nums"
          :class="pt.isCurrent ? 'font-semibold text-foreground' : 'text-muted-foreground'"
        >
          {{ pt.showLabel ? pt.shortLabel : '' }}
        </span>
      </div>
    </div>

    <!-- 2C. Mobile Conversion Funnel Card -->
    <div
      v-else-if="effectiveChartType === 'funnel' && mobileFunnelRows.length > 0"
      class="mt-space-3 flex flex-col gap-space-2"
    >
      <button
        v-for="step in mobileFunnelRows"
        :key="step.key"
        type="button"
        class="flex min-h-touch-target w-full items-center gap-space-2 text-left transition-opacity active:opacity-80"
        @click="handleDrilldown(step.key, step.label)"
      >
        <span class="w-16 shrink-0 truncate text-caption font-medium text-foreground">
          {{ step.label }}
        </span>
        <div class="h-6 flex-1 overflow-hidden rounded-md bg-muted/70">
          <div
            v-if="step.widthPct > 0"
            class="flex h-full items-center rounded-md px-2"
            :style="{ width: `${step.widthPct}%`, backgroundColor: step.color }"
          >
            <span class="truncate text-caption font-semibold tabular-nums text-brand-foreground">
              {{ step.count }}
            </span>
          </div>
        </div>
        <span class="w-12 shrink-0 text-right text-caption font-semibold tabular-nums text-foreground">
          {{ step.stepRateText }}
        </span>
      </button>
    </div>

    <!-- 2D. Purpose-Built Mobile Ranked Breakdown List (Horizontal Bar / Dwell / Donut) -->
    <div v-else class="mt-space-2 flex flex-col divide-y divide-hairline">
      <button
        v-for="row in rankedRows"
        :key="row.bucketKey"
        type="button"
        class="flex min-h-touch-target w-full items-center justify-between gap-space-3 py-space-2 text-left transition-colors active:bg-wash-hover"
        @click="handleDrilldown(row.bucketKey, row.bucketLabel)"
      >
        <span class="flex min-w-0 items-center gap-space-2">
          <span
            class="h-2 w-2 shrink-0 rounded-pill"
            :style="{ backgroundColor: row.dotColor }"
            aria-hidden="true"
          />
          <span
            class="truncate text-body"
            :class="
              isStageDuration && (row.tone === 'danger' || row.tone === 'warning')
                ? 'font-semibold'
                : row.isHighlight
                  ? 'font-medium text-brand'
                  : 'text-foreground'
            "
            :data-tone="isStageDuration && (row.tone === 'danger' || row.tone === 'warning') ? row.tone : undefined"
          >
            {{ row.bucketLabel }}
          </span>
        </span>

        <span class="flex shrink-0 items-center gap-space-2 tabular-nums">
          <span
            class="text-body font-semibold"
            :class="
              isStageDuration && (row.tone === 'danger' || row.tone === 'warning')
                ? ''
                : row.isHighlight
                  ? 'text-brand'
                  : 'text-foreground'
            "
            :data-tone="isStageDuration && (row.tone === 'danger' || row.tone === 'warning') ? row.tone : undefined"
          >
            {{ row.display }}
          </span>
          <span v-if="isAdditiveMetric" class="w-10 text-right text-caption text-muted-foreground">
            {{ row.sharePercent.toFixed(1) }}%
          </span>
          <ChevronRight class="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
        </span>
      </button>
    </div>
  </article>
</template>

<style scoped>
.dashboard-mobile-card {
  border-radius: var(--mobile-card-radius);
  box-shadow: var(--mobile-card-shadow);
}
</style>
