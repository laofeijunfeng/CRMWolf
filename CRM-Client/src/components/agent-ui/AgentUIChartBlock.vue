<script setup lang="ts">
import { computed } from 'vue'
import { CurveType, Donut, GroupedBar, Scatter } from '@unovis/ts'
import {
  VisArea,
  VisAxis,
  VisDonut,
  VisGroupedBar,
  VisLine,
  VisScatter,
  VisSingleContainer,
  VisXYContainer,
} from '@unovis/vue'
import { ChevronRight } from 'lucide-vue-next'

import {
  ChartContainer,
  ChartCrosshair,
  ChartTooltip,
  type ChartConfig,
} from '@/components/ui/chart'
import type { AgentUIValue } from '@/schemas/agent-contracts'
import type { ChartBlock, ChartDatum, VerifyRoute } from '@/types/agentUi'

import { formatAgentUIValue } from './agentUIFormatting'
import AgentUIProvenanceBar from './AgentUIProvenanceBar.vue'

const SERIES_COLORS = [
  'hsl(var(--chart-1))',
  'hsl(var(--chart-2))',
  'hsl(var(--chart-3))',
  'hsl(var(--chart-4))',
  'hsl(var(--chart-5))',
] as const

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

const barYAccessors = computed(() => (
  props.block.series.map((s) => (datum: ChartDatum): number => datum.values[s.key] ?? 0)
))

const barColors = computed(() => (
  props.block.series.map((_, index) => seriesColor(index))
))

const lineYAccessors = computed(() => (
  props.block.series.map((s) => (datum: ChartDatum): number => datum.values[s.key] ?? 0)
))

const lineColors = computed(() => (
  props.block.series.map((_, index) => seriesColor(index))
))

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
  return `<div class="grid min-w-[148px] gap-1 rounded-md border border-hairline bg-popover px-2.5 py-2 shadow-2"><div class="text-caption font-medium text-foreground">${escapeHtml(datum.label)}</div>${rows}</div>`
}

const buildDonutTooltipHtml = (datum: ChartDatum | undefined): string => {
  if (datum === undefined) return ''
  const pct = donutTotal.value > 0 ? Math.round((Math.max(0, datum.value) / donutTotal.value) * 1000) / 10 : 0
  const color = seriesColor(datum.index)
  return `<div class="grid min-w-[140px] gap-1 rounded-md border border-hairline bg-popover px-2.5 py-2 shadow-2"><div class="inline-flex items-center gap-1.5 text-caption font-medium text-foreground"><span class="inline-block size-2 rounded-full" style="background:${color}"></span>${escapeHtml(datum.label)}</div><div class="flex items-center justify-between gap-3 text-caption tabular-nums"><span class="font-semibold text-foreground">${escapeHtml(datum.display)}</span><span class="text-muted-foreground">${pct}%</span></div></div>`
}

const barTooltipTriggers = computed(() => ({
  [GroupedBar.selectors.bar]: (datum: ChartDatum): string => buildSeriesTooltipHtml(datum),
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

const funnelMaxValue = computed(() => (
  Math.max(...datums.value.map((item) => Math.max(0, item.value)), 0)
))

interface FunnelStage {
  datum: ChartDatum
  widthPercent: number
  topShareLabel: string
  stepConversionLabel: string | null
  color: string
}

const funnelStages = computed<FunnelStage[]>(() => {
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
    class="overflow-hidden rounded-lg border border-hairline bg-card shadow-1"
    :data-agent-ui-chart="block.chart_type"
    :aria-label="block.title"
  >
    <header class="flex flex-wrap items-center justify-between gap-x-space-3 gap-y-space-1.5 border-b border-hairline px-space-4 py-space-3">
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
        v-if="block.series.length > 1"
        class="flex flex-wrap items-center gap-space-3 text-caption text-muted-foreground"
        data-chart-legend
      >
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
      </div>
    </header>

    <div class="px-space-4 py-space-3">
      <div
        v-if="isEmpty"
        class="flex min-h-[160px] flex-col items-center justify-center gap-space-1 rounded-md border border-dashed border-hairline bg-muted/25 px-space-4 py-space-6 text-center"
        data-chart-empty
      >
        <p class="m-0 text-body font-medium text-foreground">暂无可展示的图表数据</p>
        <p class="m-0 text-caption text-muted-foreground">当前筛选条件下没有符合口径的数值记录。</p>
      </div>

      <!-- Bar chart -->
      <div v-else-if="block.chart_type === 'bar'" class="grid gap-space-3">
        <ChartContainer
          :config="chartConfig"
          class="aspect-auto h-56 w-full"
        >
          <VisXYContainer
            :data="datums"
            :height="212"
            :margin="{ top: 12, right: 12, bottom: 28, left: 48 }"
            :auto-margin="false"
          >
            <VisGroupedBar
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
          v-if="hasDrilldown"
          class="flex flex-wrap items-center gap-1.5"
          data-chart-drilldown-bar
        >
          <span class="text-caption text-muted-foreground">
            {{ block.drilldown_action_template?.label ?? '点击下钻' }}：
          </span>
          <button
            v-for="item in drilldownDatums"
            :key="item.key"
            type="button"
            class="inline-flex min-h-7 items-center gap-1 rounded-pill border border-hairline bg-muted/40 px-2.5 py-0.5 text-caption font-medium text-foreground transition-colors hover:border-brand/30 hover:bg-brand/10 hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
            :disabled="disabled === true"
            :data-chart-drilldown-key="item.key"
            @click="triggerDrilldown(item.drilldownActionId)"
          >
            <span>{{ item.label }}</span>
            <ChevronRight class="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>
        </div>
      </div>

      <!-- Line chart -->
      <div v-else-if="block.chart_type === 'line'" class="grid gap-space-2">
        <ChartContainer
          :config="chartConfig"
          :cursor="!isSinglePointLine"
          class="aspect-auto h-56 w-full"
        >
          <VisXYContainer
            :data="datums"
            :height="212"
            :margin="{ top: 12, right: 16, bottom: 28, left: 48 }"
            :auto-margin="false"
          >
            <VisArea
              v-if="!isSinglePointLine"
              :x="(datum: ChartDatum) => datum.index"
              :y="(datum: ChartDatum) => datum.value"
              :color="() => seriesColor(0)"
              :opacity="0.12"
              :curve-type="CurveType.MonotoneX"
            />
            <VisLine
              v-if="!isSinglePointLine"
              :x="(datum: ChartDatum) => datum.index"
              :y="lineYAccessors"
              :color="lineColors"
              :line-width="2"
              :curve-type="CurveType.MonotoneX"
            />
            <VisScatter
              v-if="showLineScatter"
              :x="(datum: ChartDatum) => datum.index"
              :y="(datum: ChartDatum) => datum.value"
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

        <ul class="m-0 grid list-none gap-space-1.5 p-0" data-chart-donut-list>
          <li
            v-for="item in datums"
            :key="item.key"
            class="min-w-0"
          >
            <button
              v-if="item.drilldownActionId"
              type="button"
              class="flex w-full min-h-9 items-center justify-between gap-space-2 rounded-md border border-transparent px-space-2 py-1 text-left transition-colors hover:border-hairline hover:bg-wash-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50"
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
              class="flex min-h-8 items-center justify-between gap-space-2 rounded-md px-space-2 py-1"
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
              ? 'cursor-pointer hover:border-brand/30 hover:bg-wash-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:pointer-events-none disabled:opacity-50'
              : ''"
            :data-chart-drilldown-key="stage.datum.drilldownActionId ? stage.datum.key : undefined"
            @click="stage.datum.drilldownActionId ? triggerDrilldown(stage.datum.drilldownActionId) : undefined"
          >
            <div class="flex flex-wrap items-center justify-between gap-x-space-2 gap-y-0.5 text-caption">
              <span class="font-medium text-foreground">{{ stage.datum.label }}</span>
              <span class="flex items-center gap-2 tabular-nums">
                <span class="font-semibold text-foreground">{{ stage.datum.display }}</span>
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
                class="h-full rounded-pill transition-all"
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
