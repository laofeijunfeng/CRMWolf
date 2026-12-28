<script setup lang="ts">
import { computed } from 'vue'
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
import { ChevronRight } from 'lucide-vue-next'
import DashboardSaveFromChatPopover from '@/components/dashboard/DashboardSaveFromChatPopover.vue'
import {
  ChartContainer,
  ChartCrosshair,
  ChartTooltip,
  type ChartConfig,
} from '@/components/ui/chart'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { AgentUIValue } from '@/schemas/agent-contracts'
import type { ChartBlock, ChartDatum, ChartTone, VerifyRoute } from '@/types/agentUi'
import { formatAgentUIValue } from './agentUIFormatting'
import AgentUIProvenanceBar from './AgentUIProvenanceBar.vue'

const SERIES_COLORS = [
  'hsl(var(--brand-indicator))',
  'hsl(var(--status-info-indicator))',
  'hsl(var(--muted-foreground))',
  'hsl(var(--status-success-indicator))',
  'hsl(var(--status-warning-indicator))',
  'hsl(var(--status-danger-indicator))',
] as const

const toneIndicatorColor = (tone: ChartTone | null | undefined): string => {
  if (tone === 'danger') return 'hsl(var(--status-danger-indicator))'
  if (tone === 'warning') return 'hsl(var(--status-warning-indicator))'
  if (tone === 'success') return 'hsl(var(--status-success-indicator))'
  if (tone === 'brand') return 'hsl(var(--brand-indicator))'
  return 'hsl(var(--muted-foreground) / 0.55)'
}

const UNIT_LABELS: Readonly<Record<string, string>> = {
  CNY: '人民币 (元)',
  USD: '美元 (USD)',
  '%': '百分比 (%)',
}

const props = defineProps<{
  block: ChartBlock
  disabled?: boolean
}>()

const emit = defineEmits<{
  action: [actionId: string]
  'verify-route': [route: VerifyRoute]
}>()

const escapeHtml = (input: string): string => (
  input
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
)

const toNumericValue = (item: AgentUIValue | undefined): number => {
  if (item === undefined || item.value === null) return 0
  if (typeof item.value === 'number' && Number.isFinite(item.value)) return item.value
  return 0
}

const seriesColor = (index: number): string => SERIES_COLORS[index % SERIES_COLORS.length] ?? 'hsl(var(--chart-1))'

const primarySeries = computed(() => props.block.series[0])
const comparisonSeries = computed(() => props.block.series.slice(1))

const datums = computed<ChartDatum[]>(() => {
  const primary = primarySeries.value
  if (primary === undefined) return []
  const comparison = comparisonSeries.value[0]
  if (props.block.chart_type === 'line') {
    const points = props.block.points ?? []
    return points.map((point, index) => {
      const rawValue = primary.values[index] ?? { kind: 'number' as const, value: null }
      const comparisonRaw = comparison?.values[index]
      const values: Record<string, number> = {}
      const displays: Record<string, string> = {}
      for (const s of props.block.series) {
        const cell = s.values[index]
        values[s.key] = toNumericValue(cell)
        displays[s.key] = cell !== undefined ? formatAgentUIValue(cell) : '-'
      }
      return {
        index,
        key: point.key,
        label: point.label,
        value: toNumericValue(rawValue),
        display: formatAgentUIValue(rawValue),
        rawValue,
        comparisonValue: comparisonRaw !== undefined ? toNumericValue(comparisonRaw) : null,
        comparisonDisplay: comparisonRaw !== undefined ? formatAgentUIValue(comparisonRaw) : null,
        drilldownActionId: null,
        values,
        displays,
      }
    })
  }
  const categories = props.block.categories ?? []
  return categories.map((category, index) => {
    const rawValue = primary.values[index] ?? { kind: 'number' as const, value: null }
    const comparisonRaw = comparison?.values[index]
    const values: Record<string, number> = {}
    const displays: Record<string, string> = {}
    for (const s of props.block.series) {
      const cell = s.values[index]
      values[s.key] = toNumericValue(cell)
      displays[s.key] = cell !== undefined ? formatAgentUIValue(cell) : '-'
    }
    return {
      index,
      key: category.key,
      label: category.label,
      value: toNumericValue(rawValue),
      display: formatAgentUIValue(rawValue),
      rawValue,
      comparisonValue: comparisonRaw !== undefined ? toNumericValue(comparisonRaw) : null,
      comparisonDisplay: comparisonRaw !== undefined ? formatAgentUIValue(comparisonRaw) : null,
      drilldownActionId: category.drilldown_action_id ?? null,
      values,
      displays,
    }
  })
})

const hasAnyNonNullValue = computed(() => (
  props.block.series.some((s) => s.values.some((v) => v.value !== null))
))

const donutTotal = computed(() => (
  datums.value.reduce((sum, item) => sum + Math.max(0, item.value), 0)
))

const isEmpty = computed(() => {
  if (datums.value.length === 0 || !hasAnyNonNullValue.value) return true
  if (props.block.chart_type === 'donut' && donutTotal.value <= 0) return true
  return false
})

const unitText = computed(() => {
  const unit = props.block.unit
  if (unit == null || unit.trim() === '') return null
  return UNIT_LABELS[unit] ?? unit
})

const chartConfig = computed<ChartConfig>(() => {
  const entries: ChartConfig = {}
  props.block.series.forEach((s, index) => {
    entries[s.key] = {
      label: s.label,
      color: seriesColor(index),
    }
  })
  return entries
})

const drilldownDatums = computed(() => (
  datums.value.filter((item): item is ChartDatum & { drilldownActionId: string } => (
    typeof item.drilldownActionId === 'string' && item.drilldownActionId.length > 0
  ))
))

const hasDrilldown = computed(() => drilldownDatums.value.length > 0)

const triggerDrilldown = (actionId: string | null | undefined): void => {
  if (props.disabled === true || actionId == null || actionId.trim() === '') return
  emit('action', actionId)
}

const formatCompactNumber = (value: number): string => {
  if (!Number.isFinite(value)) return ''
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${(value / 1e8).toFixed(abs >= 1e9 ? 0 : 1)}亿`
  if (abs >= 1e4) return `${(value / 1e4).toFixed(abs >= 1e5 ? 0 : 1)}万`
  return Math.round(value).toLocaleString('zh-CN')
}

const formatXAxisTick = (value: number): string => {
  const index = Math.round(value)
  const item = datums.value[index]
  if (item === undefined) return ''
  return item.label.length > 10 ? `${item.label.slice(0, 9)}…` : item.label
}

const xTickCount = computed(() => Math.min(datums.value.length, 6))

const isStackedBar = computed<boolean>(() => (
  props.block.chart_type === 'bar'
  && props.block.stacked === true
  && props.block.series.length > 1
))

const hasTargetLine = computed<boolean>(() => (
  props.block.target_value != null
  && props.block.target_display != null
))

const targetLegendText = computed<string | null>(() => {
  if (!hasTargetLine.value || props.block.target_display == null) return null
  const label = props.block.target_label?.trim() ?? ''
  if (label === '') return `目标 ${props.block.target_display}`
  const normLabel = label.replace(/\s+/g, '')
  const normDisplay = props.block.target_display.replace(/\s+/g, '')
  const displayCore = normDisplay.replace(/^[¥$]/, '')
  if (normLabel.includes(normDisplay) || (displayCore !== '' && normLabel.includes(displayCore))) {
    return label
  }
  return `${label} ${props.block.target_display}`
})

const snapshotMeta = computed(() => props.block.snapshot_meta ?? null)
const preSnapshotCount = computed<number>(() => snapshotMeta.value?.pre_snapshot_count ?? 0)
const currentBucketIndex = computed<number | null>(() => snapshotMeta.value?.current_bucket_index ?? null)

const barYAccessors = computed(() => (
  props.block.series.map((s) => (datum: ChartDatum): number => datum.values[s.key] ?? 0)
))

const hasToneColoredBars = computed<boolean>(() => (
  props.block.chart_type === 'bar'
  && props.block.series.length === 1
  && (props.block.bucket_tones?.length ?? 0) > 0
))

const barColors = computed<string[] | ((datum: ChartDatum) => string)>(() => {
  if (hasToneColoredBars.value) {
    return (datum: ChartDatum): string => toneIndicatorColor(props.block.bucket_tones?.[datum.index])
  }
  return props.block.series.map((_, index) => seriesColor(index))
})

const lineYAccessors = computed(() => (
  props.block.series.map((s) => (datum: ChartDatum): number | null => {
    const cell = s.values[datum.index]
    if (cell === undefined || cell.value === null) return null
    return typeof cell.value === 'number' && Number.isFinite(cell.value) ? cell.value : null
  })
))

const lineColors = computed(() => (
  props.block.series.map((s, index) => (
    s.role === 'comparison' && (s.comparison_kind === 'previous_period' || s.comparison_kind === 'year_over_year')
      ? 'hsl(var(--muted-foreground))'
      : seriesColor(index)
  ))
))

const lineDashArrays = computed<(number[] | undefined)[]>(() => (
  props.block.series.map((s) => (
    s.role === 'comparison' && (s.comparison_kind === 'previous_period' || s.comparison_kind === 'year_over_year')
      ? [4, 4]
      : undefined
  ))
))

const xyYMax = computed<number>(() => {
  let maxVal = 0
  for (const datum of datums.value) {
    if (isStackedBar.value) {
      let sum = 0
      for (const s of props.block.series) {
        sum += Math.max(0, datum.values[s.key] ?? 0)
      }
      if (sum > maxVal) maxVal = sum
    } else {
      for (const s of props.block.series) {
        const v = datum.values[s.key] ?? 0
        if (v > maxVal) maxVal = v
      }
    }
  }
  if (props.block.target_value != null && props.block.target_value > maxVal) {
    maxVal = props.block.target_value
  }
  return maxVal > 0 ? maxVal * 1.15 : 10
})

const xyYDomain = computed<[number, number] | undefined>(() => (
  hasTargetLine.value || isStackedBar.value ? [0, xyYMax.value] : undefined
))

const XY_PLOT_TOP_PX = 12
const XY_PLOT_HEIGHT_PX = 172

const targetLineTopPx = computed<number | null>(() => {
  if (!hasTargetLine.value || props.block.target_value == null) return null
  if (props.block.chart_type !== 'bar' && props.block.chart_type !== 'line') return null
  const ratio = Math.max(0, Math.min(1, props.block.target_value / xyYMax.value))
  return Math.round(XY_PLOT_TOP_PX + (1 - ratio) * XY_PLOT_HEIGHT_PX)
})

const snapshotPreZoneWidthPercent = computed<number | null>(() => {
  if (props.block.chart_type !== 'line' || preSnapshotCount.value <= 0 || datums.value.length <= 1) {
    return null
  }
  const clamped = Math.min(preSnapshotCount.value, datums.value.length - 1)
  return Math.round((clamped / (datums.value.length - 1)) * 1000) / 10
})

const isSinglePointLine = computed(() => (
  props.block.chart_type === 'line' && datums.value.length === 1
))

const showLineScatter = computed(() => (
  props.block.chart_type === 'line' && datums.value.length <= 12
))

const buildSeriesTooltipHtml = (datum: ChartDatum | undefined): string => {
  if (datum === undefined) return ''
  const rows = props.block.series.map((s, index) => {
    const color = seriesColor(index)
    const display = escapeHtml(datum.displays[s.key] ?? '-')
    const label = escapeHtml(s.label)
    return `<div class="flex items-center justify-between gap-3 text-caption"><span class="inline-flex items-center gap-1.5 text-muted-foreground"><span class="inline-block size-2 rounded-full" style="background:${color}"></span>${label}</span><span class="font-medium tabular-nums text-foreground">${display}</span></div>`
  }).join('')
  let totalRow = ''
  if (isStackedBar.value && props.block.series.length > 1) {
    const sum = props.block.series.reduce((acc, s) => acc + (datum.values[s.key] ?? 0), 0)
    const firstKind = primarySeries.value?.values[0]?.kind
    const sumDisplay = firstKind === 'money' ? `¥${formatCompactNumber(sum)}` : formatCompactNumber(sum)
    totalRow = `<div class="mt-0.5 flex items-center justify-between gap-3 border-t border-hairline pt-1 text-caption"><span class="font-medium text-foreground">合计</span><span class="font-semibold tabular-nums text-foreground">${escapeHtml(sumDisplay)}</span></div>`
  }
  return `<div class="grid min-w-[148px] gap-1 rounded-md border border-hairline bg-popover px-2.5 py-2 shadow-2"><div class="text-caption font-medium text-foreground">${escapeHtml(datum.label)}</div>${rows}${totalRow}</div>`
}
const buildDonutTooltipHtml = (datum: ChartDatum | undefined): string => {
  if (datum === undefined) return ''
  const pct = donutTotal.value > 0 ? Math.round((Math.max(0, datum.value) / donutTotal.value) * 1000) / 10 : 0
  const color = seriesColor(datum.index)
  return `<div class="grid min-w-[140px] gap-1 rounded-md border border-hairline bg-popover px-2.5 py-2 shadow-2"><div class="inline-flex items-center gap-1.5 text-caption font-medium text-foreground"><span class="inline-block size-2 rounded-full" style="background:${color}"></span>${escapeHtml(datum.label)}</div><div class="flex items-center justify-between gap-3 text-caption tabular-nums"><span class="font-semibold text-foreground">${escapeHtml(datum.display)}</span><span class="text-muted-foreground">${pct}%</span></div></div>`
}

const barTooltipTriggers = computed(() => ({
  [GroupedBar.selectors.bar]: (datum: ChartDatum): string => buildSeriesTooltipHtml(datum),
  [StackedBar.selectors.bar]: (datum: ChartDatum): string => buildSeriesTooltipHtml(datum),
}))

const donutTooltipTriggers = computed(() => ({
  [Donut.selectors.segment]: (datum: ChartDatum): string => buildDonutTooltipHtml(datum),
}))

const scatterTooltipTriggers = computed(() => ({
  [Scatter.selectors.point]: (datum: ChartDatum): string => buildSeriesTooltipHtml(datum),
}))

const barEvents = computed(() => ({
  [GroupedBar.selectors.bar]: {
    click: (datum: ChartDatum): void => {
      triggerDrilldown(datum.drilldownActionId)
    },
  },
  [StackedBar.selectors.bar]: {
    click: (datum: ChartDatum): void => {
      triggerDrilldown(datum.drilldownActionId)
    },
  },
}))
const donutEvents = computed(() => ({
  [Donut.selectors.segment]: {
    click: (datum: ChartDatum): void => {
      triggerDrilldown(datum.drilldownActionId)
    },
  },
}))

const donutCentralLabel = computed(() => {
  const firstKind = primarySeries.value?.values[0]?.kind
  if (firstKind === 'money') {
    return formatCompactNumber(donutTotal.value)
  }
  return donutTotal.value.toLocaleString('zh-CN')
})

const donutCentralSubLabel = computed(() => primarySeries.value?.label ?? '合计')

const donutShare = (value: number): string => {
  if (donutTotal.value <= 0) return '0%'
  const pct = (Math.max(0, value) / donutTotal.value) * 100
  return `${pct >= 10 || pct === 0 ? Math.round(pct) : pct.toFixed(1)}%`
}

interface HorizontalRow {
  datum: ChartDatum
  widthPercent: number
  color: string
  tone: ChartTone | null
}

const horizontalMaxValue = computed<number>(() => {
  let maxVal = Math.max(...datums.value.map((item) => Math.max(0, item.value)), 0)
  if (props.block.target_value != null && props.block.target_value > maxVal) {
    maxVal = props.block.target_value
  }
  return maxVal > 0 ? maxVal : 1
})

const horizontalTargetPercent = computed<number | null>(() => {
  if (!hasTargetLine.value || props.block.target_value == null) return null
  if (props.block.chart_type !== 'horizontal_bar') return null
  return Math.max(0, Math.min(100, (props.block.target_value / horizontalMaxValue.value) * 100))
})

const horizontalRows = computed<HorizontalRow[]>(() => {
  const maxVal = horizontalMaxValue.value
  return datums.value.map((datum, index) => {
    const tone = props.block.bucket_tones?.[index] ?? null
    const safeVal = Math.max(0, datum.value)
    const widthPercent = safeVal > 0 ? Math.max(6, Math.round((safeVal / maxVal) * 100)) : 0
    const color = tone !== null ? toneIndicatorColor(tone) : seriesColor(0)
    return {
      datum,
      widthPercent,
      color,
      tone,
    }
  })
})

const funnelMaxValue = computed(() => (
  Math.max(...datums.value.map((item) => Math.max(0, item.value)), 0)
))

interface FunnelStage {
  datum: ChartDatum
  display: string
  widthPercent: number
  topShareLabel: string
  stepConversionLabel: string | null
  color: string
}

const FUNNEL_BLUE_ALPHAS = [1, 0.84, 0.68, 0.56, 0.46, 0.38] as const

const funnelStages = computed<FunnelStage[]>(() => {
  const serverSteps = props.block.funnel_steps
  if (serverSteps != null && serverSteps.length === datums.value.length) {
    const maxCount = Math.max(1, ...serverSteps.map((s) => s.count))
    const built: FunnelStage[] = []
    serverSteps.forEach((step, index) => {
      const datum = datums.value[index]
      if (datum === undefined) return
      const widthPercent = step.count > 0 ? Math.max(12, Math.round((step.count / maxCount) * 100)) : 0
      let color: string
      if (step.is_terminal && step.terminal_polarity === 'positive') {
        color = 'hsl(var(--status-success-indicator))'
      } else if (step.is_terminal && step.terminal_polarity === 'negative') {
        color = 'hsl(var(--status-danger-indicator))'
      } else {
        const alpha = FUNNEL_BLUE_ALPHAS[index] ?? 0.38
        color = alpha >= 1 ? 'hsl(var(--brand-indicator))' : `hsl(var(--brand-indicator) / ${alpha})`
      }
      built.push({
        datum,
        display: step.display,
        widthPercent,
        topShareLabel: `总转化 ${step.overall_rate.toFixed(1)}%`,
        stepConversionLabel: index === 0 ? null : `较上阶 ${step.step_rate.toFixed(1)}%`,
        color,
      })
    })
    return built
  }

  const maxVal = funnelMaxValue.value
  return datums.value.map((datum, index) => {
    const safeVal = Math.max(0, datum.value)
    const widthPercent = maxVal > 0 ? Math.max(12, Math.round((safeVal / maxVal) * 100)) : 0
    const topShare = maxVal > 0 ? Math.round((safeVal / maxVal) * 1000) / 10 : 0
    const prev = index > 0 ? datums.value[index - 1] : undefined
    let stepConversionLabel: string | null = null
    if (prev !== undefined && prev.value > 0) {
      const rate = Math.round((safeVal / prev.value) * 1000) / 10
      stepConversionLabel = `较上阶 ${rate}%`
    }
    return {
      datum,
      display: datum.display,
      widthPercent,
      topShareLabel: `${topShare}%`,
      stepConversionLabel,
      color: seriesColor(index),
    }
  })
})
</script>

<template>
  <section
    class="overflow-hidden rounded-lg border border-hairline bg-card"
    :data-agent-ui-chart="block.chart_type"
    :aria-label="block.title"
  >
    <header class="flex flex-wrap items-center justify-between gap-x-space-3 gap-y-space-2 border-b border-hairline px-space-4 py-space-3">
      <div class="flex min-w-0 flex-wrap items-center gap-x-space-3 gap-y-1">
        <div class="flex min-w-0 flex-wrap items-baseline gap-x-space-2 gap-y-1">
          <h3 class="m-0 text-body-strong font-semibold text-foreground" data-chart-title>
            {{ block.title }}
          </h3>
          <span
            v-if="unitText"
            class="text-caption text-muted-foreground"
            data-chart-unit
          >
            单位：{{ unitText }}
          </span>
        </div>
        <div
          v-if="block.series.length > 1 || targetLegendText !== null"
          class="flex flex-wrap items-center gap-space-3 text-caption text-muted-foreground"
          data-chart-legend
        >
          <template v-if="block.series.length > 1">
            <span
              v-for="(item, index) in block.series"
              :key="item.key"
              class="inline-flex items-center gap-1.5"
            >
              <span
                class="inline-block size-2 rounded-full"
                :style="{ backgroundColor: seriesColor(index) }"
                aria-hidden="true"
              />
              <span>{{ item.label }}</span>
            </span>
          </template>
          <span
            v-if="targetLegendText !== null"
            class="inline-flex items-center gap-1.5 text-brand"
            data-chart-target-legend
          >
            <span class="inline-block w-3 border-t border-dashed border-brand" aria-hidden="true" />
            <span>{{ targetLegendText }}</span>
          </span>
        </div>
      </div>

      <div class="ml-auto flex shrink-0 items-center gap-space-2">
        <span
          v-if="block.header_badge != null"
          class="tone-surface inline-flex items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-caption font-medium"
          :data-tone="block.header_badge.tone"
          data-chart-header-badge
        >
          <span
            v-if="block.header_badge.dot"
            class="inline-block size-2 rounded-full"
            :style="{ backgroundColor: toneIndicatorColor(block.header_badge.tone) }"
            aria-hidden="true"
          />
          <span>{{ block.header_badge.label }}</span>
        </span>
        <DashboardSaveFromChatPopover
          v-if="block.dashboard_save != null"
          :spec="block.dashboard_save"
          :disabled="disabled === true"
        />
      </div>
    </header>
    <div class="px-space-4 py-space-3">
      <div
        v-if="isEmpty"
        class="flex min-h-[160px] flex-col items-center justify-center gap-space-1 rounded-md border border-dashed border-hairline bg-muted/25 px-space-4 py-space-6 text-center"
        data-chart-empty
      >
        <p class="m-0 text-body font-medium text-foreground">暂无可展示的图表数据</p>
        <p class="m-0 text-caption text-muted-foreground">当前条件下暂无数据。</p>
      </div>

      <!-- Bar chart -->
      <div v-else-if="block.chart_type === 'bar'" class="grid gap-space-3">
        <div class="relative">
          <ChartContainer
            :config="chartConfig"
            class="aspect-auto h-56 w-full"
          >
            <VisXYContainer
              :data="datums"
              :height="212"
              :y-domain="xyYDomain"
              :margin="{ top: 12, right: 12, bottom: 28, left: 48 }"
              :auto-margin="false"
            >
              <VisStackedBar
                v-if="isStackedBar"
                :x="(datum: ChartDatum) => datum.index"
                :y="barYAccessors"
                :color="barColors"
                :bar-max-width="38"
                :rounded-corners="4"
                :events="barEvents"
              />
              <VisGroupedBar
                v-else
                :x="(datum: ChartDatum) => datum.index"
                :y="barYAccessors"
                :color="barColors"
                :group-max-width="48"
                :bar-min-height="2"
                :rounded-corners="4"
                :events="barEvents"
              />
              <VisAxis
                type="x"
                :num-ticks="xTickCount"
                :tick-format="formatXAxisTick"
                :grid-line="false"
                :domain-line="false"
              />
              <VisAxis
                type="y"
                :num-ticks="4"
                :tick-format="formatCompactNumber"
                :grid-line="true"
                :domain-line="false"
              />
              <ChartTooltip :triggers="barTooltipTriggers" />
            </VisXYContainer>
          </ChartContainer>
          <div
            v-if="targetLineTopPx !== null"
            class="pointer-events-none absolute border-t border-dashed border-brand"
            :style="{ top: `${targetLineTopPx}px`, left: '48px', right: '12px' }"
            data-chart-target-line
          />
        </div>
        <div
          v-if="hasDrilldown"
          class="flex flex-wrap items-center gap-1.5"
          data-chart-drilldown-bar
        >
          <span class="text-caption text-muted-foreground">
            {{ block.drilldown_action_template?.label ?? '点击查看明细' }}：
          </span>
          <button
            v-for="item in drilldownDatums"
            :key="item.key"
            type="button"
            class="inline-flex h-control-sm items-center gap-1 rounded-pill border border-hairline bg-muted/40 px-2.5 py-0.5 text-caption font-medium text-foreground transition-colors hover:bg-wash-hover hover:text-tone-brand disabled:pointer-events-none disabled:opacity-disabled max-[767px]:h-auto max-[767px]:min-h-touch-target"
            :disabled="disabled === true"
            :data-chart-drilldown-key="item.key"
            @click="triggerDrilldown(item.drilldownActionId)"
          >
            <span>{{ item.label }}</span>
            <ChevronRight class="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>
        </div>
      </div>

      <!-- Horizontal bar chart (stage dwell bottlenecks & categorical ranking) -->
      <div
        v-else-if="block.chart_type === 'horizontal_bar'"
        class="grid gap-space-2"
        data-chart-horizontal-list
      >
        <div
          v-for="row in horizontalRows"
          :key="row.datum.key"
          class="grid grid-cols-[minmax(4.5rem,7rem)_minmax(0,1fr)_auto] items-center gap-space-3"
        >
          <Tooltip>
            <TooltipTrigger as-child>
              <span class="truncate text-caption font-medium text-foreground">
                {{ row.datum.label }}
              </span>
            </TooltipTrigger>
            <TooltipContent>{{ row.datum.label }}</TooltipContent>
          </Tooltip>
          <div class="relative h-3 w-full overflow-hidden rounded-pill bg-muted/60">
            <div
              class="h-full rounded-pill transition-[width]"
              :style="{ width: `${row.widthPercent}%`, backgroundColor: row.color }"
            />
            <div
              v-if="horizontalTargetPercent !== null"
              class="pointer-events-none absolute inset-y-0 border-l border-dashed border-brand"
              :style="{ left: `${horizontalTargetPercent}%` }"
              data-chart-target-line
            />
          </div>
          <span
            class="text-caption font-semibold tabular-nums"
            :class="
              row.tone === 'danger'
                ? 'text-tone-danger'
                : row.tone === 'warning'
                  ? 'text-tone-warning'
                  : 'text-foreground'
            "
          >
            {{ row.datum.display }}
          </span>
        </div>
      </div>

      <!-- Line chart -->
      <div v-else-if="block.chart_type === 'line'" class="grid gap-space-2">
        <div class="relative">
          <ChartContainer
            :config="chartConfig"
            :cursor="!isSinglePointLine"
            class="aspect-auto h-56 w-full"
          >
            <VisXYContainer
              :data="datums"
              :height="212"
              :y-domain="xyYDomain"
              :margin="{ top: 12, right: 16, bottom: 28, left: 48 }"
              :auto-margin="false"
            >
              <VisArea
                v-if="!isSinglePointLine"
                :x="(datum: ChartDatum) => datum.index"
                :y="(datum: ChartDatum) => lineYAccessors[0]?.(datum) ?? null"
                :color="() => seriesColor(0)"
                :opacity="0.12"
                :curve-type="CurveType.MonotoneX"
              />
              <VisLine
                v-if="!isSinglePointLine"
                :x="(datum: ChartDatum) => datum.index"
                :y="lineYAccessors"
                :color="lineColors"
                :line-dash-array="lineDashArrays"
                :line-width="2"
                :curve-type="CurveType.MonotoneX"
              />
              <VisScatter
                v-if="showLineScatter"
                :x="(datum: ChartDatum) => datum.index"
                :y="(datum: ChartDatum) => lineYAccessors[0]?.(datum) ?? null"
                :color="() => seriesColor(0)"
                :size="isSinglePointLine ? 8 : 5"
              />
              <VisAxis
                type="x"
                :num-ticks="xTickCount"
                :tick-format="formatXAxisTick"
                :grid-line="false"
                :domain-line="false"
              />
              <VisAxis
                type="y"
                :num-ticks="4"
                :tick-format="formatCompactNumber"
                :grid-line="true"
                :domain-line="false"
              />
              <ChartCrosshair
                v-if="!isSinglePointLine"
                :template="buildSeriesTooltipHtml"
                :color="lineColors"
              />
              <ChartTooltip :triggers="isSinglePointLine ? scatterTooltipTriggers : {}" />
            </VisXYContainer>
          </ChartContainer>
          <div
            v-if="snapshotPreZoneWidthPercent !== null"
            class="pointer-events-none absolute flex items-center justify-center border-r border-dashed border-brand/60 bg-muted/60"
            :style="{
              top: '12px',
              bottom: '28px',
              left: '48px',
              width: `calc((100% - 64px) * ${snapshotPreZoneWidthPercent / 100})`,
            }"
            data-chart-pre-snapshot-zone
          >
            <span class="rounded-pill bg-card/90 px-2 py-0.5 text-caption text-muted-foreground">
              无历史快照
            </span>
          </div>
          <div
            v-if="targetLineTopPx !== null"
            class="pointer-events-none absolute border-t border-dashed border-brand"
            :style="{ top: `${targetLineTopPx}px`, left: '48px', right: '16px' }"
            data-chart-target-line
          />
        </div>
        <div
          v-if="snapshotMeta != null && (snapshotMeta.snapshot_start_date != null || currentBucketIndex !== null)"
          class="flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground"
          data-chart-snapshot-note
        >
          <span v-if="snapshotMeta.snapshot_start_date != null">
            自 {{ snapshotMeta.snapshot_start_date }} 起每日留底（之前周期不倒推）
          </span>
          <span
            v-if="currentBucketIndex !== null && datums[currentBucketIndex] != null"
            class="tone-surface rounded-pill px-2 py-0.5 font-medium"
            data-tone="brand"
          >
            当前：{{ datums[currentBucketIndex]?.label }}
          </span>
        </div>
        <p
          v-if="isSinglePointLine"
          class="m-0 text-caption text-muted-foreground"
          data-chart-single-point
        >
          当前时间窗口仅包含 1 个数据点（{{ datums[0]?.label }}：{{ datums[0]?.display }}）。
        </p>
      </div>

      <!-- Donut chart -->
      <div
        v-else-if="block.chart_type === 'donut'"
        class="grid items-center gap-space-4 sm:grid-cols-[12rem_minmax(0,1fr)]"
      >
        <ChartContainer
          :config="chartConfig"
          class="mx-auto aspect-square h-48 w-48"
        >
          <VisSingleContainer :data="datums" :margin="{ top: 8, bottom: 8 }">
            <VisDonut
              :value="(datum: ChartDatum) => Math.max(0, datum.value)"
              :color="(datum: ChartDatum) => seriesColor(datum.index)"
              :arc-width="26"
              :central-label="donutCentralLabel"
              :central-sub-label="donutCentralSubLabel"
              :events="donutEvents"
            />
            <ChartTooltip :triggers="donutTooltipTriggers" />
          </VisSingleContainer>
        </ChartContainer>

        <ul class="m-0 grid list-none gap-space-1 p-0" data-chart-donut-list>
          <li
            v-for="item in datums"
            :key="item.key"
            class="min-w-0"
          >
            <button
              v-if="item.drilldownActionId"
              type="button"
              class="flex w-full min-h-control items-center justify-between gap-space-2 rounded-md border border-transparent px-space-2 py-1 text-left transition-colors hover:border-hairline hover:bg-wash-hover disabled:pointer-events-none disabled:opacity-disabled max-[767px]:min-h-touch-target"
              :disabled="disabled === true"
              :data-chart-drilldown-key="item.key"
              @click="triggerDrilldown(item.drilldownActionId)"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="size-2.5 shrink-0 rounded-full"
                  :style="{ backgroundColor: seriesColor(item.index) }"
                  aria-hidden="true"
                />
                <span class="truncate text-body text-foreground">{{ item.label }}</span>
              </span>
              <span class="flex shrink-0 items-center gap-2 text-caption tabular-nums">
                <span class="font-medium text-foreground">{{ item.display }}</span>
                <span class="text-muted-foreground">{{ donutShare(item.value) }}</span>
                <ChevronRight class="size-3.5 text-muted-foreground" aria-hidden="true" />
              </span>
            </button>
            <div
              v-else
              class="flex min-h-control items-center justify-between gap-space-2 rounded-md px-space-2 py-1"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span
                  class="size-2.5 shrink-0 rounded-full"
                  :style="{ backgroundColor: seriesColor(item.index) }"
                  aria-hidden="true"
                />
                <span class="truncate text-body text-foreground">{{ item.label }}</span>
              </span>
              <span class="flex shrink-0 items-center gap-2 text-caption tabular-nums">
                <span class="font-medium text-foreground">{{ item.display }}</span>
                <span class="text-muted-foreground">{{ donutShare(item.value) }}</span>
              </span>
            </div>
          </li>
        </ul>
      </div>

      <!-- Funnel chart -->
      <ol
        v-else
        class="m-0 grid list-none gap-space-2 p-0"
        data-chart-funnel-list
      >
        <li
          v-for="stage in funnelStages"
          :key="stage.datum.key"
          class="min-w-0"
        >
          <component
            :is="stage.datum.drilldownActionId ? 'button' : 'div'"
            :type="stage.datum.drilldownActionId ? 'button' : undefined"
            :disabled="stage.datum.drilldownActionId ? disabled === true : undefined"
            class="grid w-full gap-1.5 rounded-md border border-hairline bg-card px-space-3 py-space-2 text-left transition-colors"
            :class="stage.datum.drilldownActionId
              ? 'cursor-pointer hover:bg-wash-hover disabled:pointer-events-none disabled:opacity-disabled'
              : ''"
            :data-chart-drilldown-key="stage.datum.drilldownActionId ? stage.datum.key : undefined"
            @click="stage.datum.drilldownActionId ? triggerDrilldown(stage.datum.drilldownActionId) : undefined"
          >
            <div class="flex flex-wrap items-center justify-between gap-x-space-2 gap-y-0.5 text-caption">
              <span class="font-medium text-foreground">{{ stage.datum.label }}</span>
              <span class="flex items-center gap-2 tabular-nums">
                <span class="font-semibold text-foreground">{{ stage.display }}</span>
                <span class="text-muted-foreground">{{ stage.topShareLabel }}</span>
                <span
                  v-if="stage.stepConversionLabel"
                  class="rounded-pill bg-muted px-1.5 py-0.5 text-caption text-muted-foreground"
                >
                  {{ stage.stepConversionLabel }}
                </span>
                <ChevronRight
                  v-if="stage.datum.drilldownActionId"
                  class="size-3.5 text-muted-foreground"
                  aria-hidden="true"
                />
              </span>
            </div>
            <div class="h-2.5 w-full overflow-hidden rounded-pill bg-muted/60">
              <div
                class="h-full rounded-pill transition-[width]"
                :style="{ width: `${stage.widthPercent}%`, backgroundColor: stage.color }"
              />
            </div>
          </component>
        </li>
      </ol>
    </div>

    <AgentUIProvenanceBar
      :provenance="block.provenance"
      :disabled="disabled"
      @verify-route="emit('verify-route', $event)"
    />
  </section>
</template>
