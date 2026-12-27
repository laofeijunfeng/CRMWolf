<script setup lang="ts">
import { computed, ref } from 'vue'
import { CurveType, Donut, GroupedBar, Scatter, StackedBar } from '@unovis/ts'
import {
  VisArea,
  VisAxis,
  VisDonut,
  VisGroupedBar,
  VisLine,
  VisScatter,
  VisSingleContainer,
  VisStackedBar,
  VisXYContainer,
} from '@unovis/vue'
import { ChartContainer, ChartTooltip, type ChartConfig } from '@/components/ui/chart'
import type {
  ChartDrilldownPayload,
  DashboardChartType,
  DashboardQueryResponse,
  DashboardWidgetConfig,
} from '@/schemas/dashboard'

interface Props {
  data: DashboardQueryResponse
  config: DashboardWidgetConfig
  compact?: boolean
  height?: number
  highlightedBucketKey?: string | null
  interactive?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  compact: false,
  height: 248,
  highlightedBucketKey: null,
  interactive: true,
})

const emit = defineEmits<{
  drilldown: [payload: ChartDrilldownPayload]
  'hover-bucket': [bucketKey: string | null]
}>()

// Ordered palette matching CRMWolf design mockups (Cobalt -> Indigo -> Muted Slate -> Green -> Amber -> Red)
const SERIES_PALETTE = [
  'hsl(var(--brand-indicator))',
  'hsl(var(--status-info-indicator))',
  'hsl(var(--muted-foreground))',
  'hsl(var(--status-success-indicator))',
  'hsl(var(--status-warning-indicator))',
  'hsl(var(--status-danger-indicator))',
] as const

const seriesColor = (index: number): string =>
  SERIES_PALETTE[index % SERIES_PALETTE.length] ?? 'hsl(var(--brand-indicator))'

const effectiveChartType = computed<DashboardChartType>(() => props.data.chart_type)

// ------------------------------------------------------------------ KPI Rendering

const kpi = computed(() => props.data.kpi ?? null)

const kpiBadgeText = computed<string | null>(() => {
  const k = kpi.value
  if (k === null) return null
  if (k.target_rate !== null && k.target_rate !== undefined) {
    return `目标 ${k.target_rate.toFixed(1)}%`
  }
  if (k.delta_display !== null && k.delta_display !== undefined && k.delta_display !== '') {
    return k.delta_display
  }
  if (k.secondary_left !== null && k.secondary_left !== undefined && k.secondary_left.includes('笔')) {
    return k.secondary_left
  }
  return null
})

const kpiBadgeTone = computed<'brand' | 'success' | 'warning' | 'danger' | 'neutral'>(() => {
  const k = kpi.value
  if (k === null) return 'neutral'
  if (k.target_rate !== null && k.target_rate !== undefined) {
    if (k.target_rate >= 100) return 'success'
    if (k.target_rate >= 70) return 'brand'
    return 'warning'
  }
  if (k.delta_positive === true) return 'success'
  if (k.delta_positive === false) return 'danger'
  return 'neutral'
})

const kpiVizMode = computed<'none' | 'sparkline' | 'progress' | 'ring'>(() => {
  if (props.config.kpi_viz !== 'none') return props.config.kpi_viz
  const k = kpi.value
  if (k === null) return 'none'
  if (k.target_rate !== null && k.target_rate !== undefined) return 'progress'
  if (props.data.value_format === 'ratio') return 'ring'
  if (k.sparkline.length >= 2) return 'sparkline'
  return 'none'
})

const sparklinePath = computed<string>(() => {
  const vals = kpi.value?.sparkline ?? []
  if (vals.length < 2) return ''
  const w = 72
  const h = 28
  const pad = 3
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1
  return vals
    .map((v, idx) => {
      const x = pad + (idx / Math.max(1, vals.length - 1)) * (w - pad * 2)
      const y = h - pad - ((v - min) / span) * (h - pad * 2)
      return `${idx === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

const kpiProgressPercent = computed<number>(() => {
  const k = kpi.value
  if (k === null) return 0
  if (k.target_rate !== null && k.target_rate !== undefined) {
    return Math.max(0, Math.min(100, k.target_rate))
  }
  if (props.data.value_format === 'ratio' && k.value !== null && k.value !== undefined) {
    const pct = k.value <= 1 ? k.value * 100 : k.value
    return Math.max(0, Math.min(100, pct))
  }
  return 0
})
const ringCircumference = 2 * Math.PI * 15
const ringDashOffset = computed<number>(() => ringCircumference * (1 - kpiProgressPercent.value / 100))

// ------------------------------------------------------------------ XY Data Normalization

interface XYDatum {
  index: number
  bucketKey: string
  bucketLabel: string
  values: number[]
  displays: string[]
  previousValues: (number | null)[]
  previousDisplays: (string | null)[]
  total: number
}

const xyDatums = computed<XYDatum[]>(() => {
  const bucketKeys = props.data.bucket_keys
  const bucketLabels = props.data.bucket_labels
  const series = props.data.series
  return bucketKeys.map((bucketKey, idx) => {
    const values: number[] = []
    const displays: string[] = []
    const previousValues: (number | null)[] = []
    const previousDisplays: (string | null)[] = []
    let total = 0
    for (const s of series) {
      const pt = s.points[idx]
      const numeric = pt?.value !== null && pt?.value !== undefined && Number.isFinite(pt.value) ? pt.value : 0
      values.push(numeric)
      displays.push(pt?.display ?? '0')
      previousValues.push(
        pt?.previous_value !== null && pt?.previous_value !== undefined && Number.isFinite(pt.previous_value)
          ? pt.previous_value
          : null,
      )
      previousDisplays.push(pt?.previous_display ?? null)
      total += numeric
    }
    return {
      index: idx,
      bucketKey,
      bucketLabel: bucketLabels[idx] ?? bucketKey,
      values,
      displays,
      previousValues,
      previousDisplays,
      total,
    }
  })
})

const isStackedBar = computed<boolean>(
  () => effectiveChartType.value === 'bar' && props.config.stacked && props.data.series.length > 1,
)

const hasPreviousComparison = computed<boolean>(
  () =>
    props.config.compare_previous &&
    effectiveChartType.value === 'line' &&
    xyDatums.value.some((d) => d.previousValues[0] !== null),
)

const yMaxValue = computed<number>(() => {
  let maxVal = 0
  for (const d of xyDatums.value) {
    if (isStackedBar.value) {
      if (d.total > maxVal) maxVal = d.total
    } else {
      for (const v of d.values) {
        if (v > maxVal) maxVal = v
      }
      for (const pv of d.previousValues) {
        if (pv !== null && pv > maxVal) maxVal = pv
      }
    }
  }
  const rawTarget = props.data.target_value
  const target =
    rawTarget !== null && rawTarget !== undefined && props.data.value_format === 'ratio' && rawTarget > 1
      ? rawTarget / 100
      : rawTarget
  if (target !== null && target !== undefined && target > maxVal) {
    maxVal = target
  }
  if (maxVal <= 0) return props.data.value_format === 'ratio' ? 1 : 10
  if (props.data.value_format === 'number' && maxVal <= 4) {
    return Math.max(2, Math.ceil(maxVal))
  }
  return props.data.value_format === 'ratio' ? Math.min(1, maxVal * 1.12) : maxVal * 1.12
})

const yTickValues = computed<number[] | undefined>(() => {
  if (props.data.value_format === 'number' && yMaxValue.value <= 4) {
    const top = Math.max(2, Math.ceil(yMaxValue.value))
    return Array.from({ length: top + 1 }, (_, i) => i)
  }
  return undefined
})

const targetLinePercentFromTop = computed<number | null>(() => {
  const rawTarget = props.data.target_value
  if (rawTarget === null || rawTarget === undefined || rawTarget <= 0) return null
  if (effectiveChartType.value !== 'bar' && effectiveChartType.value !== 'line') return null
  const target = props.data.value_format === 'ratio' && rawTarget > 1 ? rawTarget / 100 : rawTarget
  const ratio = Math.max(0, Math.min(1, target / yMaxValue.value))
  // Matches VisXYContainer padding top 16px, bottom 32px
  return (1 - ratio) * 100
})
const chartConfig = computed<ChartConfig>(() => {
  const cfg: ChartConfig = {}
  props.data.series.forEach((s, idx) => {
    cfg[s.key] = { label: s.label, color: seriesColor(idx) }
  })
  return cfg
})

const xyYAccessors = computed<((d: XYDatum) => number)[]>(() =>
  props.data.series.map((_, sIdx) => (d: XYDatum): number => d.values[sIdx] ?? 0),
)

const xySeriesColors = computed<string[]>(() => props.data.series.map((_, idx) => seriesColor(idx)))

const lineYAccessors = computed<((d: XYDatum) => number | null)[]>(() => {
  const list: ((d: XYDatum) => number | null)[] = props.data.series.map(
    (_, sIdx) => (d: XYDatum): number | null => d.values[sIdx] ?? 0,
  )
  if (hasPreviousComparison.value) {
    list.push((d: XYDatum): number | null => d.previousValues[0] ?? null)
  }
  return list
})

const lineColors = computed<string[]>(() => {
  const list = props.data.series.map((_, idx) => seriesColor(idx))
  if (hasPreviousComparison.value) {
    list.push('hsl(var(--muted-foreground))')
  }
  return list
})

const lineDashArrays = computed<(number[] | undefined)[]>(() => {
  const list: (number[] | undefined)[] = props.data.series.map(() => undefined)
  if (hasPreviousComparison.value) {
    list.push([4, 4])
  }
  return list
})

const xTickValues = computed<number[]>(() => {
  const len = xyDatums.value.length
  if (len <= 8) return xyDatums.value.map((d) => d.index)
  const step = Math.ceil(len / 7)
  const ticks: number[] = []
  for (let i = 0; i < len; i += step) {
    ticks.push(i)
  }
  if (ticks[ticks.length - 1] !== len - 1) {
    ticks.push(len - 1)
  }
  return ticks
})

const allSameYearMonths = computed<boolean>(() => {
  const labels = props.data.bucket_labels
  if (labels.length < 2) return false
  const firstYear = /^(\d{4})-(\d{2})$/.exec(labels[0] ?? '')?.[1]
  if (firstYear === undefined) return false
  return labels.every((l) => {
    const m = /^(\d{4})-(\d{2})$/.exec(l)
    return m !== null && m[1] === firstYear
  })
})

const formatXTick = (val: number): string => {
  const datum = xyDatums.value[Math.round(val)]
  if (datum === undefined) return ''
  if (allSameYearMonths.value && props.height <= 240) {
    const m = /^\d{4}-(\d{2})$/.exec(datum.bucketLabel)
    if (m !== null && m[1] !== undefined) {
      return `${Number(m[1])}月`
    }
  }
  return datum.bucketLabel.length > 10 ? `${datum.bucketLabel.slice(0, 9)}…` : datum.bucketLabel
}

const formatYTick = (val: number): string => {
  if (!Number.isFinite(val)) return '0'
  if (props.data.value_format === 'ratio') return `${Math.round(val * 100)}%`
  if (Math.abs(val) >= 100000000) return `${(val / 100000000).toFixed(1)}亿`
  if (Math.abs(val) >= 10000) return `${Math.round(val / 10000)}万`
  return Math.round(val).toLocaleString('zh-CN')
}
const escapeHtml = (input: string): string =>
  input
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')

const buildXYTooltipHtml = (datum: XYDatum): string => {
  const rows = props.data.series
    .map((s, idx) => {
      const color = seriesColor(idx)
      const valText = datum.displays[idx] ?? '0'
      return `<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;line-height:1.6;">
        <span style="display:inline-flex;align-items:center;gap:6px;color:hsl(var(--muted-foreground));">
          <span style="width:7px;height:7px;border-radius:999px;background:${color};display:inline-block;"></span>
          ${escapeHtml(s.label)}
        </span>
        <strong style="font-variant-numeric:tabular-nums;color:hsl(var(--foreground));font-weight:600;">${escapeHtml(valText)}</strong>
      </div>`
    })
    .join('')

  const prevRow =
    hasPreviousComparison.value && datum.previousDisplays[0] !== null
      ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;line-height:1.6;margin-top:2px;">
          <span style="color:hsl(var(--muted-foreground));">上期</span>
          <span style="font-variant-numeric:tabular-nums;color:hsl(var(--muted-foreground));">${escapeHtml(datum.previousDisplays[0] ?? '—')}</span>
        </div>`
      : ''

  return `<div style="background:hsl(var(--popover));border:1px solid hsl(var(--border));border-radius:var(--radius-md);padding:8px 12px;box-shadow:var(--shadow-2);min-width:150px;font-size:var(--font-size-caption);">
    <div style="font-weight:600;color:hsl(var(--foreground));margin-bottom:4px;">${escapeHtml(datum.bucketLabel)}</div>
    ${rows}
    ${prevRow}
    ${props.interactive ? '<div style="margin-top:4px;font-size:var(--font-size-caption);color:hsl(var(--muted-foreground));">点击查看业务明细</div>' : ''}
  </div>`
}

const tooltipTriggers = computed(() => ({
  [GroupedBar.selectors.bar]: (d: XYDatum): string => buildXYTooltipHtml(d),
  [StackedBar.selectors.bar]: (d: XYDatum): string => buildXYTooltipHtml(d),
  [Scatter.selectors.point]: (d: XYDatum): string => buildXYTooltipHtml(d),
}))

const barEvents = computed(() => ({
  [GroupedBar.selectors.bar]: {
    click: (d: XYDatum): void => {
      if (!props.interactive) return
      emit('drilldown', {
        bucketKey: d.bucketKey,
        bucketLabel: d.bucketLabel,
        seriesKey: null,
        seriesLabel: null,
      })
    },
    mouseover: (d: XYDatum): void => {
      emit('hover-bucket', d.bucketKey)
    },
    mouseout: (): void => {
      emit('hover-bucket', null)
    },
  },
  [StackedBar.selectors.bar]: {
    click: (d: XYDatum): void => {
      if (!props.interactive) return
      emit('drilldown', {
        bucketKey: d.bucketKey,
        bucketLabel: d.bucketLabel,
        seriesKey: null,
        seriesLabel: null,
      })
    },
    mouseover: (d: XYDatum): void => {
      emit('hover-bucket', d.bucketKey)
    },
    mouseout: (): void => {
      emit('hover-bucket', null)
    },
  },
}))

const scatterEvents = computed(() => ({
  [Scatter.selectors.point]: {
    click: (d: XYDatum): void => {
      if (!props.interactive) return
      emit('drilldown', {
        bucketKey: d.bucketKey,
        bucketLabel: d.bucketLabel,
        seriesKey: null,
        seriesLabel: null,
      })
    },
    mouseover: (d: XYDatum): void => {
      emit('hover-bucket', d.bucketKey)
    },
    mouseout: (): void => {
      emit('hover-bucket', null)
    },
  },
}))

const highlightedIndex = computed<number>(() => {
  if (props.highlightedBucketKey === null || props.highlightedBucketKey === '') return -1
  return xyDatums.value.findIndex((d) => d.bucketKey === props.highlightedBucketKey)
})

const highlightBandStyle = computed<Record<string, string> | null>(() => {
  const idx = highlightedIndex.value
  const total = xyDatums.value.length
  if (idx < 0 || total <= 0) return null
  const slotPct = 100 / total
  return {
    left: `${idx * slotPct}%`,
    width: `${slotPct}%`,
  }
})

// ------------------------------------------------------------------ Donut Data

interface DonutSlice {
  index: number
  bucketKey: string
  bucketLabel: string
  value: number
  display: string
  percent: number
  color: string
}

const donutSlices = computed<DonutSlice[]>(() => {
  const primary = props.data.series[0]
  if (primary === undefined) return []
  const sum = primary.points.reduce((acc, pt) => acc + Math.max(0, pt.value ?? 0), 0)
  return primary.points.map((pt, idx) => {
    const val = Math.max(0, pt.value ?? 0)
    return {
      index: idx,
      bucketKey: pt.bucket_key,
      bucketLabel: pt.bucket_label,
      value: val,
      display: pt.display,
      percent: sum > 0 ? (val / sum) * 100 : 0,
      color: seriesColor(idx),
    }
  })
})

const donutTotalDisplay = computed<string>(() => {
  const kpiDisp = props.data.kpi?.display
  if (kpiDisp !== undefined && kpiDisp !== '') return kpiDisp
  const sum = donutSlices.value.reduce((acc, s) => acc + s.value, 0)
  return formatYTick(sum)
})

const hoveredDonutKey = ref<string | null>(null)

const donutTooltipTriggers = computed(() => ({
  [Donut.selectors.segment]: (d: { data: DonutSlice }): string => {
    const slice = d.data
    return `<div style="background:hsl(var(--popover));border:1px solid hsl(var(--border));border-radius:var(--radius-md);padding:8px 12px;box-shadow:var(--shadow-2);font-size:var(--font-size-caption);">
      <div style="display:flex;align-items:center;gap:6px;font-weight:600;color:hsl(var(--foreground));">
        <span style="width:8px;height:8px;border-radius:999px;background:${slice.color};display:inline-block;"></span>
        ${escapeHtml(slice.bucketLabel)}
      </div>
      <div style="margin-top:4px;font-variant-numeric:tabular-nums;color:hsl(var(--foreground));">${escapeHtml(slice.display)} (${slice.percent.toFixed(1)}%)</div>
    </div>`
  },
}))

const donutEvents = computed(() => ({
  [Donut.selectors.segment]: {
    click: (d: { data: DonutSlice }): void => {
      if (!props.interactive) return
      emit('drilldown', {
        bucketKey: d.data.bucketKey,
        bucketLabel: d.data.bucketLabel,
        seriesKey: null,
        seriesLabel: null,
      })
    },
    mouseover: (d: { data: DonutSlice }): void => {
      hoveredDonutKey.value = d.data.bucketKey
      emit('hover-bucket', d.data.bucketKey)
    },
    mouseout: (): void => {
      hoveredDonutKey.value = null
      emit('hover-bucket', null)
    },
  },
}))

// ------------------------------------------------------------------ Horizontal Bar Data

interface HorizontalBarRow {
  bucketKey: string
  bucketLabel: string
  value: number
  display: string
  percentOfMax: number
  sharePercent: number
  color: string
  segments: { seriesKey: string; seriesLabel: string; value: number; widthPct: number; color: string }[]
}

const horizontalRows = computed<HorizontalBarRow[]>(() => {
  const rows = xyDatums.value
  const maxVal = Math.max(1, ...rows.map((r) => r.total))
  const grandTotal = Math.max(1, rows.reduce((acc, r) => acc + r.total, 0))
  return rows.map((r) => {
    const total = Math.max(0, r.total)
    const segments = props.data.series.map((s, sIdx) => {
      const sv = Math.max(0, r.values[sIdx] ?? 0)
      return {
        seriesKey: s.key,
        seriesLabel: s.label,
        value: sv,
        widthPct: total > 0 ? (sv / total) * 100 : 0,
        color: seriesColor(sIdx),
      }
    })
    const primaryDisplay =
      props.data.series.length === 1 ? (r.displays[0] ?? '0') : formatYTick(total)
    return {
      bucketKey: r.bucketKey,
      bucketLabel: r.bucketLabel,
      value: total,
      display: primaryDisplay,
      percentOfMax: (total / maxVal) * 100,
      sharePercent: (total / grandTotal) * 100,
      color:
        r.bucketLabel === '已赢单' || r.bucketLabel === '已完成' || r.bucketLabel === '签约中'
          ? seriesColor(3)
          : seriesColor(0),
      segments,
    }
  })
})

function handleKpiClick(): void {
  if (!props.interactive) return
  emit('drilldown', {
    bucketKey: null,
    bucketLabel: null,
    seriesKey: null,
    seriesLabel: null,
  })
}

function handleRowDrilldown(bucketKey: string, bucketLabel: string): void {
  if (!props.interactive) return
  emit('drilldown', {
    bucketKey,
    bucketLabel,
    seriesKey: null,
    seriesLabel: null,
  })
}
</script>

<template>
  <!-- 1. KPI Single Value Card Body -->
  <div
    v-if="effectiveChartType === 'kpi' && kpi !== null"
    class="dashboard-kpi-body flex h-full flex-col justify-between gap-space-3"
    :class="interactive ? 'cursor-pointer' : ''"
    :role="interactive ? 'button' : undefined"
    :tabindex="interactive ? 0 : undefined"
    @click="handleKpiClick"
    @keydown.enter.prevent="handleKpiClick"
  >
    <div class="flex flex-col items-start gap-space-1.5 sm:flex-row sm:items-center sm:justify-between sm:gap-space-3">
      <div class="min-w-0 max-w-full">
        <div class="text-title font-display font-bold tabular-nums tracking-tight text-foreground sm:text-kpi truncate">
          {{ kpi.display }}
        </div>
      </div>

      <!-- Right-side micro visualization (sparkline / progress / ring) -->
      <div class="flex shrink-0 flex-row items-center gap-space-2 sm:flex-col sm:items-end sm:gap-space-1">
        <span
          v-if="kpiBadgeText !== null"
          class="tone-surface inline-flex whitespace-nowrap items-center rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
          :data-tone="kpiBadgeTone"
        >
          {{ kpiBadgeText }}
        </span>

        <svg
          v-if="kpiVizMode === 'sparkline' && sparklinePath !== ''"
          viewBox="0 0 72 28"
          class="h-7 w-16 overflow-visible"
          aria-hidden="true"
        >
          <path
            :d="sparklinePath"
            fill="none"
            stroke="hsl(var(--brand-indicator))"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>

        <div
          v-else-if="kpiVizMode === 'progress'"
          class="h-1.5 w-10 overflow-hidden rounded-pill bg-muted sm:w-16"
          aria-hidden="true"
        >
          <div
            class="h-full rounded-pill transition-all"
            :style="{
              width: `${kpiProgressPercent}%`,
              backgroundColor:
                kpiProgressPercent >= 100
                  ? 'hsl(var(--status-success-indicator))'
                  : 'hsl(var(--brand-indicator))',
            }"
          />
        </div>

        <svg
          v-else-if="kpiVizMode === 'ring'"
          viewBox="0 0 36 36"
          class="h-9 w-9 -rotate-90"
          aria-hidden="true"
        >
          <circle
            cx="18"
            cy="18"
            r="15"
            fill="none"
            stroke="hsl(var(--muted))"
            stroke-width="3.5"
          />
          <circle
            cx="18"
            cy="18"
            r="15"
            fill="none"
            stroke="hsl(var(--status-success-indicator))"
            stroke-width="3.5"
            stroke-linecap="round"
            :stroke-dasharray="ringCircumference"
            :stroke-dashoffset="ringDashOffset"
          />
        </svg>
      </div>
    </div>

    <div
      v-if="kpi.secondary_left !== null || kpi.secondary_right !== null"
      class="flex items-center justify-between gap-space-2 border-t border-hairline pt-space-2 text-caption text-muted-foreground"
    >
      <span class="truncate">{{ kpi.secondary_left ?? '' }}</span>
      <span class="shrink-0 tabular-nums">{{ kpi.secondary_right ?? '' }}</span>
    </div>
  </div>

  <!-- 2. Bar Chart (Grouped or Stacked) -->
  <div
    v-else-if="effectiveChartType === 'bar'"
    class="relative w-full"
    :style="{ height: `${height}px` }"
  >
    <!-- Hover/Table Highlight Band -->
    <div
      v-if="highlightBandStyle !== null"
      class="pointer-events-none absolute bottom-8 top-2 z-0 rounded-lg bg-brand/10 transition-all"
      :style="highlightBandStyle"
      aria-hidden="true"
    />

    <!-- Dashed Target Reference Line -->
    <div
      v-if="targetLinePercentFromTop !== null"
      class="pointer-events-none absolute left-14 right-3 z-10 border-t border-dashed border-brand"
      :style="{ top: `calc(16px + (100% - 48px) * ${targetLinePercentFromTop / 100})` }"
      aria-hidden="true"
    />

    <ChartContainer :config="chartConfig" class="h-full w-full">
      <VisXYContainer
        :data="xyDatums"
        :height="height"
        :duration="180"
        :y-domain="[0, yMaxValue]"
        :padding="{ top: 16, right: 12, bottom: 8, left: 4 }"
      >
        <VisStackedBar
          v-if="isStackedBar"
          :x="(d: XYDatum) => d.index"
          :y="xyYAccessors"
          :color="xySeriesColors"
          :duration="180"
          :rounded-corners="6"
          :bar-padding="0.28"
          :events="barEvents"
        />
        <VisGroupedBar
          v-else
          :x="(d: XYDatum) => d.index"
          :y="xyYAccessors"
          :color="xySeriesColors"
          :duration="180"
          :rounded-corners="6"
          :bar-padding="0.25"
          :group-padding="0.16"
          :events="barEvents"
        />
        <VisAxis
          type="x"
          :tick-values="xTickValues"
          :tick-format="formatXTick"
          :grid-line="false"
          :domain-line="false"
          :tick-line="false"
        />
        <VisAxis
          type="y"
          :tick-values="yTickValues"
          :tick-format="formatYTick"
          :num-ticks="4"
          :grid-line="true"
          :domain-line="false"
          :tick-line="false"
        />
        <ChartTooltip :triggers="tooltipTriggers" />
      </VisXYContainer>
    </ChartContainer>
  </div>

  <!-- 3. Line Chart (with optional previous-period dashed comparison) -->
  <div
    v-else-if="effectiveChartType === 'line'"
    class="relative w-full"
    :style="{ height: `${height}px` }"
  >
    <div
      v-if="highlightBandStyle !== null"
      class="pointer-events-none absolute bottom-8 top-2 z-0 rounded-lg bg-brand/10 transition-all"
      :style="highlightBandStyle"
      aria-hidden="true"
    />

    <div
      v-if="targetLinePercentFromTop !== null"
      class="pointer-events-none absolute left-14 right-3 z-10 border-t border-dashed border-brand"
      :style="{ top: `calc(16px + (100% - 48px) * ${targetLinePercentFromTop / 100})` }"
      aria-hidden="true"
    />

    <ChartContainer :config="chartConfig" class="h-full w-full">
      <VisXYContainer
        :data="xyDatums"
        :height="height"
        :duration="180"
        :y-domain="[0, yMaxValue]"
        :padding="{ top: 16, right: 16, bottom: 8, left: 4 }"
      >
        <VisArea
          v-if="data.series.length === 1"
          :x="(d: XYDatum) => d.index"
          :y="(d: XYDatum) => d.values[0] ?? 0"
          color="hsl(var(--brand-indicator) / 0.1)"
          :duration="180"
          :curve-type="CurveType.MonotoneX"
        />
        <VisLine
          :x="(d: XYDatum) => d.index"
          :y="lineYAccessors"
          :color="lineColors"
          :line-dash-array="lineDashArrays"
          :line-width="2.2"
          :duration="180"
          :curve-type="CurveType.MonotoneX"
        />
        <VisScatter
          :x="(d: XYDatum) => d.index"
          :y="xyYAccessors"
          :color="xySeriesColors"
          :size="6"
          :stroke-width="2"
          stroke-color="hsl(var(--card))"
          :duration="180"
          :events="scatterEvents"
        />
        <VisAxis
          type="x"
          :tick-values="xTickValues"
          :tick-format="formatXTick"
          :grid-line="false"
          :domain-line="false"
          :tick-line="false"
        />
        <VisAxis
          type="y"
          :tick-values="yTickValues"
          :tick-format="formatYTick"
          :num-ticks="4"
          :grid-line="true"
          :domain-line="false"
          :tick-line="false"
        />
        <ChartTooltip :triggers="tooltipTriggers" />
      </VisXYContainer>
    </ChartContainer>
  </div>

  <!-- 4. Donut Chart -->
  <div
    v-else-if="effectiveChartType === 'donut'"
    class="flex flex-col items-center gap-space-4 sm:flex-row sm:items-center"
    :style="{ minHeight: `${Math.min(height ?? 244, 220)}px` }"
  >
    <div class="relative h-44 w-44 shrink-0">
      <ChartContainer :config="chartConfig" class="h-full w-full">
        <VisSingleContainer :data="donutSlices" :height="176">
          <VisDonut
            :value="(d: DonutSlice) => d.value"
            :color="(d: DonutSlice) => d.color"
            :arc-width="26"
            :pad-angle="0.02"
            :corner-radius="4"
            :events="donutEvents"
          />
          <ChartTooltip :triggers="donutTooltipTriggers" />
        </VisSingleContainer>
      </ChartContainer>
      <div class="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
        <span class="text-caption text-muted-foreground">合计</span>
        <span class="text-title font-display tabular-nums text-foreground">{{ donutTotalDisplay }}</span>
      </div>
    </div>

    <ul class="flex min-w-0 flex-1 flex-col gap-space-1">
      <li v-for="slice in donutSlices" :key="slice.bucketKey">
        <button
          type="button"
          class="flex w-full items-center justify-between gap-space-2 rounded-md px-space-2 py-1 text-left text-caption transition-colors hover:bg-wash-hover"
          :class="{
            'bg-wash-selected':
              highlightedBucketKey === slice.bucketKey || hoveredDonutKey === slice.bucketKey,
          }"
          @mouseenter="emit('hover-bucket', slice.bucketKey)"
          @mouseleave="emit('hover-bucket', null)"
          @click="handleRowDrilldown(slice.bucketKey, slice.bucketLabel)"
        >
          <span class="flex min-w-0 items-center gap-space-2">
            <span
              class="h-2.5 w-2.5 shrink-0 rounded-pill"
              :style="{ backgroundColor: slice.color }"
              aria-hidden="true"
            />
            <span class="truncate text-foreground">{{ slice.bucketLabel }}</span>
          </span>
          <span class="shrink-0 tabular-nums text-muted-foreground">
            <strong class="font-medium text-foreground">{{ slice.display }}</strong>
            <span class="ml-space-1">{{ slice.percent.toFixed(1) }}%</span>
          </span>
        </button>
      </li>
    </ul>
  </div>

  <!-- 5. Horizontal Bar Chart -->
  <div v-else class="flex flex-col gap-space-2 py-space-1">
    <button
      v-for="row in horizontalRows"
      :key="row.bucketKey"
      type="button"
      class="group grid grid-cols-[minmax(76px,112px)_minmax(0,1fr)_auto] items-center gap-space-3 rounded-lg px-space-2 py-1.5 text-left transition-colors hover:bg-wash-hover"
      :class="{ 'bg-wash-selected': highlightedBucketKey === row.bucketKey }"
      @mouseenter="emit('hover-bucket', row.bucketKey)"
      @mouseleave="emit('hover-bucket', null)"
      @click="handleRowDrilldown(row.bucketKey, row.bucketLabel)"
    >
      <span class="truncate text-body text-foreground">{{ row.bucketLabel }}</span>
      <div class="h-6 w-full overflow-hidden rounded-md bg-muted/60">
        <div
          v-if="data.series.length > 1 && config.stacked"
          class="flex h-full overflow-hidden rounded-md transition-all"
          :style="{ width: `${Math.max(4, row.percentOfMax)}%` }"
        >
          <div
            v-for="seg in row.segments"
            :key="seg.seriesKey"
            class="h-full"
            :style="{ width: `${seg.widthPct}%`, backgroundColor: seg.color }"
          />
        </div>
        <div
          v-else
          class="flex h-full items-center rounded-md px-space-2 transition-all"
          :style="{
            width: `${Math.max(6, row.percentOfMax)}%`,
            backgroundColor: row.color,
          }"
        >
          <span
            v-if="row.percentOfMax >= 24"
            class="truncate text-caption font-medium tabular-nums text-brand-foreground"
          >
            {{ row.display }}
          </span>
        </div>
      </div>
      <div class="flex shrink-0 items-center justify-end gap-space-2 text-caption tabular-nums">
        <span
          v-if="(data.series.length > 1 && config.stacked) || row.percentOfMax < 24"
          class="font-medium text-foreground"
        >
          {{ row.display }}
        </span>
        <span class="w-11 text-right text-muted-foreground">{{ row.sharePercent.toFixed(1) }}%</span>
      </div>
    </button>
  </div>
</template>
