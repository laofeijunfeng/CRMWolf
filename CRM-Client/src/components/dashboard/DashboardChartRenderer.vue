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
  DashboardFunnelStep,
  DashboardQueryResponse,
  DashboardTone,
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

function toneIndicatorColor(tone: DashboardTone | null | undefined): string {
  if (tone === 'danger') return 'hsl(var(--status-danger-indicator))'
  if (tone === 'warning') return 'hsl(var(--status-warning-indicator))'
  if (tone === 'success') return 'hsl(var(--status-success-indicator))'
  if (tone === 'brand') return 'hsl(var(--brand-indicator))'
  return 'hsl(var(--muted-foreground) / 0.55)'
}

const effectiveChartType = computed<DashboardChartType>(() => props.data.chart_type)
const analysisMode = computed(() => props.data.analysis_mode ?? props.config.analysis_mode ?? 'current_distribution')
const isStageDuration = computed<boolean>(() => analysisMode.value === 'stage_duration')
const isHistoricalSnapshot = computed<boolean>(() => analysisMode.value === 'historical_snapshot')
const isHistoricalSnapshotLine = computed<boolean>(
  () => isHistoricalSnapshot.value && effectiveChartType.value === 'line',
)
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
  nullableValues: (number | null)[]
  displays: string[]
  previousValues: (number | null)[]
  previousDisplays: (string | null)[]
  total: number
  isPreSnapshot: boolean
  isCurrentPeriod: boolean
  tone: DashboardTone | null
}

const xyDatums = computed<XYDatum[]>(() => {
  const bucketKeys = props.data.bucket_keys
  const bucketLabels = props.data.bucket_labels
  const series = props.data.series
  const tones = props.data.bucket_tones ?? []
  const preCount = props.data.pre_snapshot_count ?? 0
  const currIdx = props.data.current_bucket_index ?? null
  return bucketKeys.map((bucketKey, idx) => {
    const values: number[] = []
    const nullableValues: (number | null)[] = []
    const displays: string[] = []
    const previousValues: (number | null)[] = []
    const previousDisplays: (string | null)[] = []
    let total = 0
    let isPreSnapshot = idx < preCount
    let isCurrentPeriod = currIdx !== null && idx === currIdx
    for (const s of series) {
      const pt = s.points[idx]
      if (pt?.is_pre_snapshot === true) isPreSnapshot = true
      if (pt?.is_current_period === true) isCurrentPeriod = true
      const hasVal = pt?.value !== null && pt?.value !== undefined && Number.isFinite(pt.value)
      const numeric = hasVal && !isPreSnapshot ? (pt.value as number) : 0
      values.push(numeric)
      nullableValues.push(hasVal && !isPreSnapshot ? (pt.value as number) : null)
      displays.push(isPreSnapshot ? '无历史快照' : (pt?.display ?? '0'))
      previousValues.push(
        !isPreSnapshot &&
          pt?.previous_value !== null &&
          pt?.previous_value !== undefined &&
          Number.isFinite(pt.previous_value)
          ? pt.previous_value
          : null,
      )
      previousDisplays.push(isPreSnapshot ? null : (pt?.previous_display ?? null))
      total += numeric
    }
    return {
      index: idx,
      bucketKey,
      bucketLabel: bucketLabels[idx] ?? bucketKey,
      values,
      nullableValues,
      displays,
      previousValues,
      previousDisplays,
      total,
      isPreSnapshot,
      isCurrentPeriod,
      tone: tones[idx] ?? null,
    }
  })
})

const isStackedBar = computed<boolean>(
  () =>
    effectiveChartType.value === 'bar' &&
    props.config.stacked &&
    props.data.series.length > 1 &&
    !isStageDuration.value,
)

const hasPreviousComparison = computed<boolean>(
  () =>
    props.config.compare_previous &&
    effectiveChartType.value === 'line' &&
    props.data.series.length === 1 &&
    xyDatums.value.some((d) => d.previousValues[0] !== null),
)

const hasBarPreviousComparison = computed<boolean>(
  () =>
    props.config.compare_previous &&
    effectiveChartType.value === 'bar' &&
    props.data.series.length === 1 &&
    xyDatums.value.some((d) => d.previousValues[0] !== null),
)

const yMaxValue = computed<number>(() => {
  let maxVal = 0
  for (const d of xyDatums.value) {
    if (d.isPreSnapshot) continue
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
  if (props.data.value_format === 'number' && !isStageDuration.value && maxVal <= 4) {
    return Math.max(2, Math.ceil(maxVal))
  }
  return props.data.value_format === 'ratio' ? Math.min(1, maxVal * 1.12) : maxVal * 1.15
})

const yTickValues = computed<number[] | undefined>(() => {
  if (props.data.value_format === 'number' && !isStageDuration.value && yMaxValue.value <= 4) {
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
  return (1 - ratio) * 100
})

const chartConfig = computed<ChartConfig>(() => {
  const cfg: ChartConfig = {}
  props.data.series.forEach((s, idx) => {
    cfg[s.key] = { label: s.label, color: seriesColor(idx) }
  })
  return cfg
})

const xyYAccessors = computed<((d: XYDatum) => number)[]>(() => {
  if (hasBarPreviousComparison.value) {
    return [
      (d: XYDatum): number => d.values[0] ?? 0,
      (d: XYDatum): number => d.previousValues[0] ?? 0,
    ]
  }
  return props.data.series.map((_, sIdx) => (d: XYDatum): number => d.values[sIdx] ?? 0)
})

const hasToneColoredBars = computed<boolean>(
  () =>
    effectiveChartType.value === 'bar' &&
    props.data.series.length === 1 &&
    !hasBarPreviousComparison.value &&
    (props.data.bucket_tones?.length ?? 0) > 0,
)

const xyBarColors = computed<string[] | ((d: XYDatum) => string)>(() => {
  if (hasBarPreviousComparison.value) {
    return ['hsl(var(--brand-indicator))', 'hsl(var(--muted-foreground) / 0.4)']
  }
  if (hasToneColoredBars.value) {
    return (d: XYDatum): string => toneIndicatorColor(d.tone)
  }
  return props.data.series.map((_, idx) => seriesColor(idx))
})

const xySeriesColors = computed<string[]>(() => props.data.series.map((_, idx) => seriesColor(idx)))

const lineYAccessors = computed<((d: XYDatum) => number | null)[]>(() => {
  const list: ((d: XYDatum) => number | null)[] = props.data.series.map(
    (_, sIdx) => (d: XYDatum): number | null => d.nullableValues[sIdx] ?? null,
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
  if (isStageDuration.value) return `${Number(val.toFixed(1))}天`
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
  if (datum.isPreSnapshot) {
    return `<div style="background:hsl(var(--popover));border:1px solid hsl(var(--border));border-radius:var(--radius-md);padding:8px 12px;box-shadow:var(--shadow-2);min-width:140px;font-size:var(--font-size-caption);">
      <div style="font-weight:600;color:hsl(var(--foreground));margin-bottom:2px;">${escapeHtml(datum.bucketLabel)}</div>
      <div style="color:hsl(var(--muted-foreground));">无历史快照</div>
    </div>`
  }
  const showCompare = hasPreviousComparison.value || hasBarPreviousComparison.value
  const rows = props.data.series
    .map((s, idx) => {
      const color = hasToneColoredBars.value ? toneIndicatorColor(datum.tone) : seriesColor(idx)
      const labelText = showCompare && s.key === '__single__' ? '本期' : s.label
      const valText = datum.displays[idx] ?? '0'
      return `<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;line-height:1.6;">
        <span style="display:inline-flex;align-items:center;gap:6px;color:hsl(var(--muted-foreground));">
          <span style="width:7px;height:7px;border-radius:999px;background:${color};display:inline-block;"></span>
          ${escapeHtml(labelText)}
        </span>
        <strong style="font-variant-numeric:tabular-nums;color:hsl(var(--foreground));font-weight:600;">${escapeHtml(valText)}</strong>
      </div>`
    })
    .join('')

  const prevRow =
    showCompare && datum.previousDisplays[0] !== null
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
      if (!props.interactive || d.isPreSnapshot) return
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
      if (!props.interactive || d.isPreSnapshot) return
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
      if (!props.interactive || d.isPreSnapshot) return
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
  tone: DashboardTone | null
  segments: { seriesKey: string; seriesLabel: string; value: number; display: string; widthPct: number; percentOfMax: number; color: string }[]
}

const horizontalMaxVal = computed<number>(() => {
  const rows = xyDatums.value
  let maxVal = 0
  for (const r of rows) {
    if (isStageDuration.value && props.data.series.length > 1) {
      for (const v of r.values) {
        if (v > maxVal) maxVal = v
      }
    } else if (r.total > maxVal) {
      maxVal = r.total
    }
  }
  const target = props.data.target_value
  if (isStageDuration.value && target !== null && target !== undefined && target > maxVal) {
    maxVal = target
  }
  return Math.max(1, maxVal)
})

const dwellTargetLeftPercent = computed<number | null>(() => {
  if (!isStageDuration.value) return null
  const target = props.data.target_value
  if (target === null || target === undefined || target <= 0) return null
  return Math.max(0, Math.min(100, (target / horizontalMaxVal.value) * 100))
})

const horizontalRows = computed<HorizontalBarRow[]>(() => {
  const rows = xyDatums.value
  const maxVal = horizontalMaxVal.value
  const grandTotal = Math.max(1, rows.reduce((acc, r) => acc + r.total, 0))
  return rows.map((r) => {
    const total = Math.max(0, r.total)
    const segments = props.data.series.map((s, sIdx) => {
      const sv = Math.max(0, r.values[sIdx] ?? 0)
      return {
        seriesKey: s.key,
        seriesLabel: s.label,
        value: sv,
        display: r.displays[sIdx] ?? '0',
        widthPct: total > 0 ? (sv / total) * 100 : 0,
        percentOfMax: (sv / maxVal) * 100,
        color: seriesColor(sIdx),
      }
    })
    const primaryDisplay =
      props.data.series.length === 1 ? (r.displays[0] ?? '0') : formatYTick(total)
    const barColor = isStageDuration.value
      ? toneIndicatorColor(r.tone)
      : r.bucketLabel === '已赢单' || r.bucketLabel === '已完成' || r.bucketLabel === '签约中'
        ? seriesColor(3)
        : seriesColor(0)
    return {
      bucketKey: r.bucketKey,
      bucketLabel: r.bucketLabel,
      value: total,
      display: primaryDisplay,
      percentOfMax: (total / maxVal) * 100,
      sharePercent: (total / grandTotal) * 100,
      color: barColor,
      tone: r.tone,
      segments,
    }
  })
})

// ------------------------------------------------------------------ Conversion Funnel SVG Model (Figure 1)

interface FunnelRenderStep {
  index: number
  key: string
  label: string
  count: number
  display: string
  stepRateText: string
  overallRateText: string
  dropoffCount: number
  barWidthPx: number
  color: string
  isTerminal: boolean
  y: number
}

const hoveredFunnelKey = ref<string | null>(null)

const funnelStepsNormalized = computed<DashboardFunnelStep[]>(() => {
  if ((props.data.funnel_steps?.length ?? 0) > 0) {
    return props.data.funnel_steps ?? []
  }
  const primary = props.data.series[0]
  if (primary === undefined) return []
  const firstVal = Math.max(0, primary.points[0]?.value ?? 0)
  return primary.points.map((pt, idx) => {
    const cnt = Math.max(0, pt.value ?? 0)
    const prev = idx === 0 ? cnt : Math.max(0, primary.points[idx - 1]?.value ?? 0)
    return {
      key: pt.bucket_key,
      label: pt.bucket_label,
      count: cnt,
      display: pt.display,
      step_rate: idx === 0 ? 100 : prev > 0 ? (cnt / prev) * 100 : 0,
      overall_rate: firstVal > 0 ? (cnt / firstVal) * 100 : 0,
      dropoff_count: idx === 0 ? 0 : Math.max(0, prev - cnt),
      is_terminal: false,
      terminal_polarity: null,
    }
  })
})

const FUNNEL_BLUE_OPACITIES = [1, 0.84, 0.68, 0.56, 0.46, 0.38] as const
const FUNNEL_SVG_WIDTH = 480
const FUNNEL_TRACK_X = 94
const FUNNEL_TRACK_WIDTH = 312
const FUNNEL_ROW_HEIGHT = 44
const FUNNEL_BAR_HEIGHT = 30

const funnelSvgHeight = computed<number>(() =>
  Math.max(176, funnelStepsNormalized.value.length * FUNNEL_ROW_HEIGHT + 16),
)

const funnelRenderSteps = computed<FunnelRenderStep[]>(() => {
  const steps = funnelStepsNormalized.value
  const maxCount = Math.max(1, ...steps.map((s) => s.count))
  return steps.map((step, idx) => {
    let color: string
    if (step.is_terminal && step.terminal_polarity === 'positive') {
      color = 'hsl(var(--status-success-indicator))'
    } else if (step.is_terminal && step.terminal_polarity === 'negative') {
      color = 'hsl(var(--status-danger-indicator))'
    } else {
      const alpha = FUNNEL_BLUE_OPACITIES[idx] ?? 0.38
      color = alpha >= 1 ? 'hsl(var(--brand-indicator))' : `hsl(var(--brand-indicator) / ${alpha})`
    }
    const ratio = step.count / maxCount
    const barWidthPx = step.count > 0 ? Math.max(38, Math.round(ratio * FUNNEL_TRACK_WIDTH)) : 0
    return {
      index: idx,
      key: step.key,
      label: step.label,
      count: step.count,
      display: step.display,
      stepRateText: idx === 0 ? '100%' : `${step.step_rate.toFixed(1)}%`,
      overallRateText: `${step.overall_rate.toFixed(1)}%`,
      dropoffCount: step.dropoff_count,
      barWidthPx,
      color,
      isTerminal: step.is_terminal,
      y: 10 + idx * FUNNEL_ROW_HEIGHT,
    }
  })
})

const hoveredFunnelStep = computed<FunnelRenderStep | null>(
  () => funnelRenderSteps.value.find((s) => s.key === hoveredFunnelKey.value) ?? null,
)

// ------------------------------------------------------------------ Historical Snapshot SVG Model (Figure 1)

const hoveredSnapshotIdx = ref<number | null>(null)

interface SnapshotPlotPoint {
  index: number
  x: number
  y: number
  bucketKey: string
  bucketLabel: string
  display: string
  value: number
  previousY: number | null
  previousDisplay: string | null
  isCurrentPeriod: boolean
}

interface SnapshotPlotSeries {
  key: string
  label: string
  color: string
  points: SnapshotPlotPoint[]
  linePath: string
  areaPath: string
}

const snapshotSvgModel = computed(() => {
  const datums = xyDatums.value
  const n = datums.length
  const W = 540
  const H = Math.max(200, props.height)
  const padLeft = 54
  const padRight = 24
  const padTop = 18
  const padBottom = 34
  const plotW = W - padLeft - padRight
  const plotH = H - padTop - padBottom
  const baseline = H - padBottom
  const yMax = yMaxValue.value

  const xAt = (idx: number): number => (n <= 1 ? padLeft + plotW / 2 : padLeft + (idx / (n - 1)) * plotW)
  const yAt = (val: number): number => padTop + (1 - Math.max(0, Math.min(1, val / yMax))) * plotH

  const yTicks = [0, 1 / 3, 2 / 3, 1].map((frac) => {
    const v = yMax * frac
    return {
      y: yAt(v),
      label: formatYTick(v),
    }
  })

  const preCount = Math.min(n, Math.max(0, props.data.pre_snapshot_count ?? 0))
  const hasPreZone = preCount > 0 && n > 0
  const cutoffIndex = preCount < n ? preCount : null
  const cutoffX = cutoffIndex !== null ? xAt(cutoffIndex) : hasPreZone ? padLeft + plotW : null
  const preZoneWidth = hasPreZone && cutoffX !== null ? Math.max(0, cutoffX - padLeft) : 0

  const startAnchorShort =
    props.data.snapshot_start_date !== null && props.data.snapshot_start_date !== undefined
      ? props.data.snapshot_start_date.slice(5, 10)
      : null

  const xTicks = datums.map((d, idx) => {
    const isCutoff = cutoffIndex !== null && idx === cutoffIndex
    const isVisible =
      !d.isPreSnapshot &&
      (isCutoff ||
        d.isCurrentPeriod ||
        n <= 7 ||
        idx === n - 1 ||
        idx % Math.max(1, Math.ceil(n / 6)) === 0)
    let label = formatXTick(idx)
    if (isCutoff && startAnchorShort !== null && !d.isCurrentPeriod) {
      label = startAnchorShort
    }
    return {
      index: idx,
      x: xAt(idx),
      label,
      isCutoff,
      isCurrent: d.isCurrentPeriod,
      isVisible,
    }
  })

  const seriesList: SnapshotPlotSeries[] = props.data.series.map((s, sIdx) => {
    const pts: SnapshotPlotPoint[] = []
    for (const d of datums) {
      if (d.isPreSnapshot) continue
      const val = d.nullableValues[sIdx]
      if (val === null || val === undefined) continue
      const prevVal = sIdx === 0 ? d.previousValues[0] ?? null : null
      pts.push({
        index: d.index,
        x: xAt(d.index),
        y: yAt(val),
        bucketKey: d.bucketKey,
        bucketLabel: d.bucketLabel,
        display: d.displays[sIdx] ?? '0',
        value: val,
        previousY: prevVal !== null ? yAt(prevVal) : null,
        previousDisplay: sIdx === 0 ? (d.previousDisplays[0] ?? null) : null,
        isCurrentPeriod: d.isCurrentPeriod,
      })
    }
    const linePath = pts
      .map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`)
      .join(' ')
    const first = pts[0]
    const last = pts[pts.length - 1]
    const areaPath =
      props.data.series.length === 1 && first !== undefined && last !== undefined && pts.length >= 2
        ? `${linePath} L${last.x.toFixed(1)},${baseline.toFixed(1)} L${first.x.toFixed(1)},${baseline.toFixed(1)} Z`
        : ''
    return {
      key: s.key,
      label: hasPreviousComparison.value && s.key === '__single__' ? '本期' : s.label,
      color: seriesColor(sIdx),
      points: pts,
      linePath,
      areaPath,
    }
  })

  const previousLinePath = hasPreviousComparison.value
    ? (seriesList[0]?.points ?? [])
        .filter((p) => p.previousY !== null)
        .map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${(p.previousY as number).toFixed(1)}`)
        .join(' ')
    : ''

  const rawTarget = props.data.target_value
  const targetY =
    rawTarget !== null && rawTarget !== undefined && rawTarget > 0
      ? yAt(props.data.value_format === 'ratio' && rawTarget > 1 ? rawTarget / 100 : rawTarget)
      : null

  return {
    W,
    H,
    padLeft,
    padRight,
    padTop,
    padBottom,
    plotW,
    plotH,
    baseline,
    yTicks,
    xTicks,
    hasPreZone,
    preZoneWidth,
    cutoffX,
    seriesList,
    previousLinePath,
    targetY,
  }
})

const snapshotPreZoneStyle = computed<Record<string, string> | null>(() => {
  const preCount = props.data.pre_snapshot_count ?? 0
  const total = xyDatums.value.length
  if (!isHistoricalSnapshot.value || preCount <= 0 || total <= 0) return null
  const pct = (preCount / total) * 100
  return {
    left: '52px',
    width: `calc((100% - 64px) * ${Math.min(1, pct / 100)})`,
  }
})

const hoveredSnapshotDatum = computed<XYDatum | null>(() => {
  const idx = hoveredSnapshotIdx.value
  if (idx === null) return null
  return xyDatums.value[idx] ?? null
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

  <!-- 2. Conversion Funnel Chart (pure semantic SVG matching Figure 1 + 2x Retina PNG export) -->
  <div
    v-else-if="effectiveChartType === 'funnel'"
    class="relative flex w-full flex-col justify-center"
    data-testid="dashboard-funnel-chart"
  >
    <svg
      :viewBox="`0 0 ${FUNNEL_SVG_WIDTH} ${funnelSvgHeight}`"
      class="w-full"
      :style="{ maxHeight: `${Math.max(height ?? 248, funnelSvgHeight)}px` }"
      role="img"
      aria-label="转化漏斗图"
    >
      <g
        v-for="step in funnelRenderSteps"
        :key="step.key"
        :class="interactive ? 'cursor-pointer' : ''"
        :role="interactive ? 'button' : undefined"
        :tabindex="interactive ? 0 : undefined"
        :aria-label="`${step.label} ${step.display}，步进转化 ${step.stepRateText}`"
        :data-funnel-step="step.key"
        @mouseenter="() => { hoveredFunnelKey = step.key; emit('hover-bucket', step.key) }"
        @mouseleave="() => { hoveredFunnelKey = null; emit('hover-bucket', null) }"
        @click="handleRowDrilldown(step.key, step.label)"
        @keydown.enter.prevent="handleRowDrilldown(step.key, step.label)"
      >
        <rect
          v-if="hoveredFunnelKey === step.key || highlightedBucketKey === step.key"
          x="0"
          :y="step.y - 4"
          :width="FUNNEL_SVG_WIDTH"
          :height="FUNNEL_BAR_HEIGHT + 8"
          rx="8"
          fill="hsl(var(--foreground) / 0.04)"
        />
        <text
          x="6"
          :y="step.y + FUNNEL_BAR_HEIGHT / 2"
          dominant-baseline="central"
          font-size="13"
          font-weight="500"
          fill="hsl(var(--foreground))"
        >
          {{ step.label.length > 6 ? `${step.label.slice(0, 5)}…` : step.label }}
        </text>
        <rect
          :x="FUNNEL_TRACK_X"
          :y="step.y"
          :width="FUNNEL_TRACK_WIDTH"
          :height="FUNNEL_BAR_HEIGHT"
          rx="8"
          fill="hsl(var(--muted) / 0.72)"
        />
        <rect
          v-if="step.barWidthPx > 0"
          :x="FUNNEL_TRACK_X"
          :y="step.y"
          :width="step.barWidthPx"
          :height="FUNNEL_BAR_HEIGHT"
          rx="8"
          :fill="step.color"
        />
        <text
          :x="FUNNEL_TRACK_X + 12"
          :y="step.y + FUNNEL_BAR_HEIGHT / 2"
          dominant-baseline="central"
          font-size="13"
          font-weight="600"
          :fill="step.barWidthPx >= 38 ? 'hsl(var(--brand-foreground))' : 'hsl(var(--muted-foreground))'"
        >
          {{ step.count.toLocaleString('zh-CN') }}
        </text>
        <text
          :x="FUNNEL_SVG_WIDTH - 6"
          :y="step.y + FUNNEL_BAR_HEIGHT / 2"
          text-anchor="end"
          dominant-baseline="central"
          font-size="13"
          font-weight="600"
          fill="hsl(var(--foreground))"
        >
          {{ step.stepRateText }}
        </text>
      </g>
    </svg>

    <div
      v-if="hoveredFunnelStep !== null"
      class="pointer-events-none mt-space-1 flex flex-wrap items-center justify-between gap-space-2 rounded-md border border-hairline bg-popover px-space-3 py-1.5 text-caption shadow-1"
    >
      <span class="font-medium text-foreground">{{ hoveredFunnelStep.label }}：{{ hoveredFunnelStep.display }}</span>
      <span class="tabular-nums text-muted-foreground">
        步进转化 {{ hoveredFunnelStep.stepRateText }} · 总转化 {{ hoveredFunnelStep.overallRateText }}
        <template v-if="hoveredFunnelStep.index > 0"> · 流失 {{ hoveredFunnelStep.dropoffCount }}</template>
      </span>
    </div>
  </div>

  <!-- 3. Historical Snapshot Line Chart (matches Figure 1: gray 无历史快照 zone + blue dashed cutoff + bold 当前) -->
  <div
    v-else-if="isHistoricalSnapshotLine"
    class="relative w-full"
    :style="{ height: `${height}px` }"
    data-testid="dashboard-historical-snapshot-chart"
  >
    <svg
      :viewBox="`0 0 ${snapshotSvgModel.W} ${snapshotSvgModel.H}`"
      class="h-full w-full overflow-visible"
      role="img"
      aria-label="历史快照趋势图"
    >
      <defs>
        <linearGradient :id="`snap-area-${data.fingerprint || 'default'}`" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="hsl(var(--brand-indicator))" stop-opacity="0.18" />
          <stop offset="100%" stop-color="hsl(var(--brand-indicator))" stop-opacity="0.01" />
        </linearGradient>
      </defs>

      <g v-for="(tick, idx) in snapshotSvgModel.yTicks" :key="idx">
        <line
          :x1="snapshotSvgModel.padLeft"
          :y1="tick.y"
          :x2="snapshotSvgModel.W - snapshotSvgModel.padRight"
          :y2="tick.y"
          stroke="hsl(var(--border))"
          stroke-opacity="0.7"
          stroke-width="1"
        />
        <text
          :x="snapshotSvgModel.padLeft - 8"
          :y="tick.y"
          text-anchor="end"
          dominant-baseline="central"
          font-size="11"
          fill="hsl(var(--muted-foreground))"
        >
          {{ tick.label }}
        </text>
      </g>

      <g v-if="snapshotSvgModel.hasPreZone">
        <rect
          :x="snapshotSvgModel.padLeft"
          :y="snapshotSvgModel.padTop"
          :width="snapshotSvgModel.preZoneWidth"
          :height="snapshotSvgModel.plotH"
          fill="hsl(var(--muted) / 0.72)"
        />
        <text
          v-if="snapshotSvgModel.preZoneWidth >= 56"
          :x="snapshotSvgModel.padLeft + snapshotSvgModel.preZoneWidth / 2"
          :y="snapshotSvgModel.baseline + 20"
          text-anchor="middle"
          font-size="11"
          fill="hsl(var(--muted-foreground))"
        >
          无历史快照
        </text>
        <line
          v-if="snapshotSvgModel.cutoffX !== null"
          :x1="snapshotSvgModel.cutoffX"
          :y1="snapshotSvgModel.padTop"
          :x2="snapshotSvgModel.cutoffX"
          :y2="snapshotSvgModel.baseline"
          stroke="hsl(var(--brand-indicator))"
          stroke-width="1.5"
          stroke-dasharray="4 3"
        />
      </g>

      <line
        v-if="snapshotSvgModel.targetY !== null"
        :x1="snapshotSvgModel.padLeft"
        :y1="snapshotSvgModel.targetY"
        :x2="snapshotSvgModel.W - snapshotSvgModel.padRight"
        :y2="snapshotSvgModel.targetY"
        stroke="hsl(var(--brand-indicator))"
        stroke-width="1.2"
        stroke-dasharray="4 3"
      />

      <path
        v-if="snapshotSvgModel.previousLinePath !== ''"
        :d="snapshotSvgModel.previousLinePath"
        fill="none"
        stroke="hsl(var(--muted-foreground))"
        stroke-width="1.6"
        stroke-dasharray="4 4"
      />

      <g v-for="seriesLine in snapshotSvgModel.seriesList" :key="seriesLine.key">
        <path
          v-if="seriesLine.areaPath !== ''"
          :d="seriesLine.areaPath"
          :fill="`url(#snap-area-${data.fingerprint || 'default'})`"
        />
        <path
          v-if="seriesLine.linePath !== ''"
          :d="seriesLine.linePath"
          fill="none"
          :stroke="seriesLine.color"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
        <circle
          v-for="pt in seriesLine.points"
          :key="`${seriesLine.key}-${pt.bucketKey}`"
          :cx="pt.x"
          :cy="pt.y"
          :r="hoveredSnapshotIdx === pt.index || highlightedBucketKey === pt.bucketKey ? 5.5 : 3.8"
          :fill="seriesLine.color"
          stroke="hsl(var(--card))"
          stroke-width="2"
          :class="interactive ? 'cursor-pointer' : ''"
          @mouseenter="() => { hoveredSnapshotIdx = pt.index; emit('hover-bucket', pt.bucketKey) }"
          @mouseleave="() => { hoveredSnapshotIdx = null; emit('hover-bucket', null) }"
          @click="handleRowDrilldown(pt.bucketKey, pt.bucketLabel)"
        />
      </g>

      <g v-for="xt in snapshotSvgModel.xTicks" :key="xt.index">
        <text
          v-if="xt.isVisible"
          :x="xt.x"
          :y="snapshotSvgModel.baseline + 20"
          text-anchor="middle"
          font-size="11"
          :font-weight="xt.isCurrent || xt.isCutoff ? '600' : '400'"
          :fill="
            xt.isCutoff
              ? 'hsl(var(--brand))'
              : xt.isCurrent
                ? 'hsl(var(--foreground))'
                : 'hsl(var(--muted-foreground))'
          "
        >
          {{ xt.label }}
        </text>
      </g>
    </svg>

    <div
      v-if="hoveredSnapshotDatum !== null && !hoveredSnapshotDatum.isPreSnapshot"
      class="pointer-events-none absolute right-2 top-2 z-20 min-w-36 rounded-md border border-hairline bg-popover px-space-3 py-2 text-caption shadow-2"
    >
      <div class="mb-1 font-semibold text-foreground">{{ hoveredSnapshotDatum.bucketLabel }}</div>
      <div
        v-for="(s, idx) in data.series"
        :key="s.key"
        class="flex items-center justify-between gap-space-3 leading-5"
      >
        <span class="inline-flex items-center gap-1.5 text-muted-foreground">
          <span
            class="inline-block h-2 w-2 rounded-pill"
            :style="{ backgroundColor: seriesColor(idx) }"
            aria-hidden="true"
          />
          {{ hasPreviousComparison && s.key === '__single__' ? '本期' : s.label }}
        </span>
        <strong class="font-semibold tabular-nums text-foreground">
          {{ hoveredSnapshotDatum.displays[idx] ?? '0' }}
        </strong>
      </div>
      <div
        v-if="hasPreviousComparison && hoveredSnapshotDatum.previousDisplays[0] !== null"
        class="mt-0.5 flex items-center justify-between gap-space-3 text-muted-foreground"
      >
        <span>上期</span>
        <span class="tabular-nums">{{ hoveredSnapshotDatum.previousDisplays[0] }}</span>
      </div>
    </div>
  </div>

  <!-- 4. Bar Chart (Grouped, Stacked, Compare-Previous, or Tone-Colored) -->
  <div
    v-else-if="effectiveChartType === 'bar'"
    class="relative w-full"
    :style="{ height: `${height}px` }"
  >
    <div
      v-if="snapshotPreZoneStyle !== null"
      class="pointer-events-none absolute bottom-8 top-4 z-0 flex items-center justify-center border-r border-dashed border-brand bg-muted/65 text-caption text-muted-foreground"
      :style="snapshotPreZoneStyle"
      aria-hidden="true"
    >
      <span>无历史快照</span>
    </div>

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
          :color="xyBarColors"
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

  <!-- 6. Stage Duration Horizontal Bar Chart (strict stagnation scale matching Figure 1 & AC #3) -->
  <div
    v-else-if="isStageDuration"
    class="flex flex-col gap-space-2.5 py-space-1"
    data-testid="dashboard-dwell-horizontal-chart"
  >
    <button
      v-for="row in horizontalRows"
      :key="row.bucketKey"
      type="button"
      class="group grid grid-cols-[minmax(72px,96px)_minmax(0,1fr)_auto] items-center gap-space-3 rounded-lg px-space-2 py-1.5 text-left transition-colors hover:bg-wash-hover"
      :class="{ 'bg-wash-selected': highlightedBucketKey === row.bucketKey }"
      :data-dwell-stage="row.bucketKey"
      :data-dwell-tone="row.tone ?? 'neutral'"
      @mouseenter="emit('hover-bucket', row.bucketKey)"
      @mouseleave="emit('hover-bucket', null)"
      @click="handleRowDrilldown(row.bucketKey, row.bucketLabel)"
    >
      <span
        class="truncate text-body"
        :class="row.tone === 'danger' || row.tone === 'warning' ? 'font-semibold' : 'text-foreground'"
        :data-tone="row.tone === 'danger' || row.tone === 'warning' ? row.tone : undefined"
      >
        {{ row.bucketLabel }}
      </span>

      <div v-if="data.series.length > 1" class="relative flex flex-col gap-1">
        <div
          v-for="seg in row.segments"
          :key="seg.seriesKey"
          class="relative h-2.5 w-full overflow-hidden rounded-pill bg-muted/60"
        >
          <div
            class="h-full rounded-pill transition-all"
            :style="{ width: `${Math.max(seg.value > 0 ? 6 : 0, seg.percentOfMax)}%`, backgroundColor: seg.color }"
          />
        </div>
        <div
          v-if="dwellTargetLeftPercent !== null"
          class="pointer-events-none absolute inset-y-0 z-10 border-l border-dashed border-brand"
          :style="{ left: `${dwellTargetLeftPercent}%` }"
          aria-hidden="true"
        />
      </div>

      <div v-else class="relative h-3 w-full overflow-hidden rounded-pill bg-muted/60">
        <div
          class="h-full rounded-pill transition-all"
          :style="{
            width: `${Math.max(row.value > 0 ? 6 : 0, row.percentOfMax)}%`,
            backgroundColor: row.color,
          }"
        />
        <div
          v-if="dwellTargetLeftPercent !== null"
          class="pointer-events-none absolute inset-y-0 z-10 border-l border-dashed border-brand"
          :style="{ left: `${dwellTargetLeftPercent}%` }"
          aria-hidden="true"
        />
      </div>

      <span
        class="w-16 shrink-0 text-right text-body tabular-nums"
        :class="row.tone === 'danger' || row.tone === 'warning' ? 'font-semibold' : 'font-medium text-foreground'"
        :data-tone="row.tone === 'danger' || row.tone === 'warning' ? row.tone : undefined"
      >
        {{ row.display }}
      </span>
    </button>
  </div>

  <!-- 7. Standard Horizontal Bar Chart -->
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
