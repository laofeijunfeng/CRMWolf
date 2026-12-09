<script lang="ts">
let areaChartUidCounter = 0
</script>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CurveType } from '@unovis/ts'
import { VisArea, VisAxis, VisXYContainer } from '@unovis/vue'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle
} from '@/components/ui/card'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import RefreshProgressBar from './RefreshProgressBar.vue'

export interface AreaTrendSeries {
  key: string
  label: string
  color: string
  fillColor?: string
}

export interface AreaTrendSummary {
  key: string
  label: string
  value: string
  color: string
}

export type AreaTrendDatum = Record<string, unknown>

interface Props {
  title: string
  description?: string
  data: AreaTrendDatum[]
  series: AreaTrendSeries[]
  summaries?: AreaTrendSummary[]
  xKey?: string
  loading?: boolean
  emptyText?: string
  height?: number
  tooltipWidth?: number
  tooltipFormatter?: ((datum: AreaTrendDatum, series: AreaTrendSeries[]) => string) | undefined
  xTickFormatter?: ((datum: AreaTrendDatum, index: number) => string) | undefined
}

const props = withDefaults(defineProps<Props>(), {
  description: '',
  summaries: () => [],
  xKey: 'label',
  loading: false,
  emptyText: '暂无数据',
  height: 260,
  tooltipWidth: 220,
  tooltipFormatter: undefined,
  xTickFormatter: undefined
})

const chartUid = `area-trend-${++areaChartUidCounter}`
const getSeriesGradientId = (key: string): string => `${chartUid}-${key.replace(/[^a-zA-Z0-9_-]/g, '_')}`
const areaSvgDefs = computed<string>(() => props.series.map((item) => (
  `<linearGradient id="${getSeriesGradientId(item.key)}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="${item.color}" stop-opacity="0.22" />
    <stop offset="100%" stop-color="${item.color}" stop-opacity="0.01" />
  </linearGradient>`
)).join(''))

const hasData = computed(() => props.data.length > 0)
const isInitialLoading = computed(() => props.loading && !hasData.value)
const isRefreshing = computed(() => props.loading && hasData.value)
const normalizedSummaries = computed(() => props.summaries ?? [])
const chartMargin = { top: 12, right: 18, bottom: 28, left: 42 }
const chartWrapRef = ref<HTMLElement | null>(null)
const tooltipVisible = ref(false)
const tooltipContent = ref('')
const tooltipStyle = ref<Record<string, string>>({})
const tooltipGuideStyle = ref<Record<string, string>>({})
const xAccessor = (_datum: AreaTrendDatum, index: number): number => index

const getSeriesValue = (datum: AreaTrendDatum, key: string): number => {
  const value = datum[key]
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value)
  return 0
}

const makeYAccessor = (key: string) => (datum: AreaTrendDatum): number => getSeriesValue(datum, key)

const formatXAxisTick = (value: number): string => {
  const index = Math.round(value)
  const datum = props.data[index]
  if (!datum) return ''
  if (props.xTickFormatter !== undefined) return props.xTickFormatter(datum, index)
  const label = datum[props.xKey]
  return typeof label === 'string' || typeof label === 'number' ? String(label) : ''
}

const formatYAxisTick = (value: number): string => {
  if (!Number.isFinite(value)) return ''
  return Math.round(value).toLocaleString('zh-CN')
}

const defaultTooltipFormatter = (datum: AreaTrendDatum): string => {
  const label = datum[props.xKey]
  const title = typeof label === 'string' || typeof label === 'number' ? String(label) : ''
  const rows = props.series.map((item) => {
    const value = getSeriesValue(datum, item.key).toLocaleString('zh-CN')
    return `<div class="area-trend-tooltip__row"><span><i style="background:${item.color}"></i>${item.label}</span><strong>${value}</strong></div>`
  }).join('')
  return `<div class="area-trend-tooltip"><div class="area-trend-tooltip__title">${title}</div>${rows}</div>`
}

const getTooltipContent = (
  datum: AreaTrendDatum | undefined,
  _x?: number | Date,
  data?: AreaTrendDatum[],
  leftNearestDatumIndex?: number
): string => {
  const resolvedDatum = datum ?? (leftNearestDatumIndex !== undefined ? data?.[leftNearestDatumIndex] : undefined)
  if (!resolvedDatum) return ''
  return props.tooltipFormatter?.(resolvedDatum, props.series) ?? defaultTooltipFormatter(resolvedDatum)
}

const hideTooltip = (): void => {
  tooltipVisible.value = false
}

interface NearestDatum {
  index: number
  guideX: number
  rect: DOMRect
}

const findNearestDatum = (clientX: number): NearestDatum | null => {
  if (!hasData.value || chartWrapRef.value === null) return null
  const rect = chartWrapRef.value.getBoundingClientRect()
  const plotLeft = chartMargin.left
  const plotRight = rect.width - chartMargin.right
  const plotWidth = Math.max(plotRight - plotLeft, 1)
  const pointerX = Math.min(Math.max(clientX - rect.left, plotLeft), plotRight)
  const lastIndex = props.data.length - 1
  const ratio = lastIndex <= 0 ? 0 : (pointerX - plotLeft) / plotWidth
  const index = Math.min(Math.max(Math.round(ratio * lastIndex), 0), lastIndex)
  const datumRatio = lastIndex <= 0 ? 0 : index / lastIndex
  return { index, guideX: plotLeft + datumRatio * plotWidth, rect }
}

const setGuide = (guideX: number): void => {
  tooltipGuideStyle.value = {
    left: `${guideX}px`,
    top: `${chartMargin.top}px`,
    bottom: `${chartMargin.bottom}px`
  }
}

/** 触屏点选的数据点；摘要条固定在图表上方，避免手指遮挡与越界。 */
const selectedIndex = ref<number | null>(null)

interface SelectedSummary {
  title: string
  rows: { key: string; label: string; color: string; value: string }[]
}

const selectedSummary = computed<SelectedSummary | null>(() => {
  if (selectedIndex.value === null) return null
  const datum = props.data[selectedIndex.value]
  if (datum === undefined) return null
  const label = datum[props.xKey]
  return {
    title: typeof label === 'string' || typeof label === 'number' ? String(label) : '',
    rows: props.series.map(item => ({
      key: item.key,
      label: item.label,
      color: item.color,
      value: getSeriesValue(datum, item.key).toLocaleString('zh-CN')
    }))
  }
})

watch(() => props.data, () => {
  selectedIndex.value = null
})

const handleChartPointerUp = (event: PointerEvent): void => {
  if (event.pointerType === 'mouse') return
  const nearest = findNearestDatum(event.clientX)
  if (nearest === null || nearest.index === selectedIndex.value) {
    selectedIndex.value = null
    return
  }
  hideTooltip()
  selectedIndex.value = nearest.index
  setGuide(nearest.guideX)
}

const handleChartPointerMove = (event: PointerEvent): void => {
  if (event.pointerType !== 'mouse') return
  const nearest = findNearestDatum(event.clientX)
  if (nearest === null) return
  const { index: datumIndex, guideX, rect } = nearest
  const content = getTooltipContent(props.data[datumIndex], datumIndex, props.data, datumIndex)

  if (content === '') {
    hideTooltip()
    return
  }

  const tooltipWidth = Math.min(props.tooltipWidth, Math.max(rect.width - 16, 160))
  const tooltipGap = 12
  const leftOffset = guideX + tooltipGap
  const topOffset = event.clientY - rect.top + 12
  const shouldFlipX = leftOffset + tooltipWidth > rect.width

  tooltipContent.value = content
  tooltipStyle.value = {
    width: `${tooltipWidth}px`,
    left: shouldFlipX ? 'auto' : `${leftOffset}px`,
    right: shouldFlipX ? `${Math.max(rect.width - guideX + tooltipGap, 8)}px` : 'auto',
    top: `${Math.min(topOffset, Math.max(rect.height - 32, 0))}px`
  }
  setGuide(guideX)
  selectedIndex.value = null
  tooltipVisible.value = true
}
</script>

<template>
  <Card class="area-trend-card" :aria-busy="loading ? 'true' : undefined">
    <RefreshProgressBar :active="isRefreshing" :label="`正在刷新${title}…`" />
    <CardHeader class="area-trend-card__header">
      <div class="area-trend-card__title-group">
        <CardTitle class="area-trend-card__title">{{ title }}</CardTitle>
        <CardDescription v-if="description" class="area-trend-card__description">
          {{ description }}
        </CardDescription>
      </div>
      <div v-if="$slots['actions']" class="area-trend-card__actions">
        <slot name="actions"></slot>
      </div>
      <div v-else class="area-trend-card__legend" aria-hidden="true">
        <span v-for="item in series" :key="item.key" class="area-trend-card__legend-item">
          <i :style="{ backgroundColor: item.color }"></i>
          {{ item.label }}
        </span>
      </div>
    </CardHeader>

    <CardContent class="area-trend-card__content">
      <div v-if="isInitialLoading" class="area-trend-card__skeleton" :style="{ height: `${height}px` }">
        <span></span>
      </div>
      <Empty
        v-else-if="!hasData"
        density="compact"
        class="area-trend-card__empty"
        role="status"
        :style="{ minHeight: `${height}px` }"
      >
        <EmptyHeader>
          <EmptyTitle>{{ emptyText }}</EmptyTitle>
        </EmptyHeader>
      </Empty>
      <div
        v-else
        ref="chartWrapRef"
        class="area-trend-chart-wrap"
        @pointermove="handleChartPointerMove"
        @pointerleave="hideTooltip"
        @pointerup="handleChartPointerUp"
      >
        <VisXYContainer
          class="area-trend-chart"
          :data="data"
          :height="height"
          :margin="chartMargin"
          :auto-margin="false"
          :svg-defs="areaSvgDefs"
        >
          <VisArea
            v-for="item in series"
            :key="item.key"
            :x="xAccessor"
            :y="makeYAccessor(item.key)"
            :color="`url(#${getSeriesGradientId(item.key)})`"
            :line-color="item.color"
            :curve-type="CurveType.MonotoneX"
            :line="true"
            :line-width="2"
            :opacity="1"
          />
          <VisAxis type="x" :tick-format="formatXAxisTick" :grid-line="false" :tick-line="false" :domain-line="false" />
          <VisAxis type="y" :tick-format="formatYAxisTick" :tick-line="false" :domain-line="false" />
        </VisXYContainer>
        <div
          v-if="tooltipVisible || selectedSummary !== null"
          class="area-trend-tooltip-guide"
          :style="tooltipGuideStyle"
          aria-hidden="true"
        ></div>
        <div
          v-if="tooltipVisible"
          class="area-trend-tooltip-host"
          :style="tooltipStyle"
          v-html="tooltipContent"
        ></div>
      </div>
      <div
        v-if="selectedSummary !== null"
        class="area-trend-selection"
        role="status"
        aria-live="polite"
      >
        <span class="area-trend-selection__title">{{ selectedSummary.title }}</span>
        <span v-for="row in selectedSummary.rows" :key="row.key" class="area-trend-selection__row">
          <i :style="{ backgroundColor: row.color }" aria-hidden="true"></i>
          {{ row.label }}
          <strong>{{ row.value }}</strong>
        </span>
      </div>
      <div v-if="normalizedSummaries.length > 0" class="area-trend-card__summaries" aria-label="趋势汇总">
        <div v-for="item in normalizedSummaries" :key="item.key" class="area-trend-card__summary">
          <i :style="{ backgroundColor: item.color }" aria-hidden="true"></i>
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
        </div>
      </div>
    </CardContent>
  </Card>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.area-trend-card {
  position: relative;
  overflow: hidden;
  min-width: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
}

.area-trend-card__header {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  justify-content: space-between;
  gap: $space-4;
  padding: 16px 18px 8px;
}

.area-trend-card__title-group {
  min-width: 0;
}

.area-trend-card__title {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body-strong);
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: 0;
}

.area-trend-card__description {
  margin-top: 2px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.4;
}

.area-trend-card__legend {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px 12px;
  max-width: 45%;
  padding-top: 2px;
}

.area-trend-card__legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.4;
  white-space: nowrap;
}

.area-trend-card__legend-item i {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 9999px;
}

.area-trend-card__actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.area-trend-card__content {
  padding: 4px 10px 12px;
}

.area-trend-card__summaries {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 8px 18px;
  padding: 0 16px 4px;
}

.area-trend-card__summary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.4;
  white-space: nowrap;
}

.area-trend-card__summary i {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 9999px;
}

.area-trend-card__summary strong {
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-size: var(--font-size-caption);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.area-trend-chart-wrap {
  position: relative;
  min-width: 0;
}

.area-trend-selection {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  margin: 6px 8px 0;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  background: hsl(var(--muted) / 0.6);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.4;
}

.area-trend-selection__title {
  color: hsl(var(--foreground));
  font-weight: 600;
}

.area-trend-selection__row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.area-trend-selection__row i {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 9999px;
}

.area-trend-selection__row strong {
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.area-trend-chart {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);

  :deep([class*='grid-line']) {
    stroke: var(--hairline);
    stroke-dasharray: 3 4;
  }
}

.area-trend-tooltip-host {
  position: absolute;
  z-index: 10;
  max-width: calc(100% - 16px);
  pointer-events: none;
}

.area-trend-tooltip-guide {
  position: absolute;
  z-index: 1;
  width: 1px;
  background: color-mix(in srgb, hsl(var(--muted-foreground)) 26%, transparent);
  pointer-events: none;
}

.area-trend-card__empty {
  border-radius: var(--radius-md);
}

.area-trend-card__skeleton {
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.area-trend-card__skeleton {
  overflow: hidden;
  background: linear-gradient(90deg, color-mix(in srgb, hsl(var(--muted)) 55%, transparent), color-mix(in srgb, hsl(var(--muted)) 95%, transparent), color-mix(in srgb, hsl(var(--muted)) 55%, transparent));
  background-size: 200% 100%;
  animation: areaTrendLoading 1.2s ease-in-out infinite;
}

@keyframes areaTrendLoading {
  to {
    background-position: -200% 0;
  }
}

:global(.area-trend-tooltip) {
  box-sizing: border-box;
  width: 100%;
  min-width: 184px;
  padding: 10px 12px;
  border: 1px solid var(--surface-glass-border);
  border-radius: var(--radius-lg);
  color: hsl(var(--muted-foreground));
  background: var(--surface-glass);
  box-shadow: var(--shadow-2);
  backdrop-filter: blur(var(--surface-glass-blur));
}

:global(.area-trend-tooltip__title) {
  margin-bottom: 8px;
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1.4;
}

:global(.area-trend-tooltip__row) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  font-size: var(--font-size-caption);
  line-height: 1.6;
}

:global(.area-trend-tooltip__row span) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

:global(.area-trend-tooltip__row i) {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 9999px;
}

:global(.area-trend-tooltip__row strong) {
  flex: 0 0 auto;
  color: hsl(var(--foreground));
  font-family: var(--font-mono);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

@media (max-width: $bp-sm - 1) {
  .area-trend-card {
    min-width: 0;
    overflow: hidden;
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
  }

  .area-trend-card__header {
    flex-direction: column;
    gap: $space-2;
    padding: 14px 14px 8px;
  }

  .area-trend-card__legend {
    justify-content: flex-start;
    max-width: none;
  }

  .area-trend-card__actions {
    width: 100%;
    justify-content: flex-start;
  }

  .area-trend-card__content {
    padding: 2px 6px 10px;
  }

  .area-trend-card__summaries {
    padding: 0 8px 4px;
  }
}

</style>
