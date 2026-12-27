<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, Repeat } from 'lucide-vue-next'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import DashboardFilterBuilder from './DashboardFilterBuilder.vue'
import type {
  DashboardAnalysisMode,
  DashboardChartType,
  DashboardDwellAgg,
  DashboardFieldMeta,
  DashboardFilterGroup,
  DashboardMetadataResponse,
  DashboardMetricOp,
  DashboardObjectKey,
  DashboardObjectMeta,
  DashboardSnapshotSplitMode,
  DashboardStageTrackMeta,
  DashboardStandardMetricMeta,
  DashboardTimeGrain,
  DashboardWidgetConfig,
} from '@/schemas/dashboard'
interface Props {
  modelValue: DashboardWidgetConfig
  metadata: DashboardMetadataResponse
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:modelValue': [value: DashboardWidgetConfig]
  'swap-template': []
}>()

const displaySectionOpen = ref(true)

const viewableObjects = computed<DashboardObjectMeta[]>(() =>
  props.metadata.objects.filter((o) => o.can_view),
)

const currentObject = computed<DashboardObjectMeta | undefined>(
  () =>
    props.metadata.objects.find((o) => o.key === props.modelValue.object_key) ??
    viewableObjects.value[0],
)

const aggregableFields = computed<DashboardFieldMeta[]>(() =>
  (currentObject.value?.fields ?? []).filter((f) => f.aggregable),
)

const standardMetrics = computed<DashboardStandardMetricMeta[]>(
  () => currentObject.value?.standard_metrics ?? [],
)

const primaryDimensions = computed<DashboardFieldMeta[]>(
  () => currentObject.value?.dimensions ?? [],
)

const secondaryDimensions = computed<DashboardFieldMeta[]>(() => {
  const prim = props.modelValue.primary_dimension
  const obj = currentObject.value
  return primaryDimensions.value.filter((d) => {
    if (d.key === prim) return false
    if (d.temporal) return false
    if (d.key === 'product_id' && obj !== undefined && !obj.supports_product_split) return false
    return true
  })
})

const ANALYSIS_MODE_LABELS: Record<DashboardAnalysisMode, string> = {
  current_distribution: '现状分布',
  conversion_funnel: '转化漏斗',
  stage_duration: '阶段停留天数',
  stage_advancement: '阶段推进量',
  historical_snapshot: '历史快照趋势',
}

const CHART_TYPE_LABELS: Record<DashboardChartType, string> = {
  kpi: '指标卡',
  bar: '柱图',
  line: '折线',
  donut: '环形',
  horizontal_bar: '横向条',
  funnel: '漏斗',
}

const CHART_TYPES_BY_MODE: Record<DashboardAnalysisMode, DashboardChartType[]> = {
  current_distribution: ['kpi', 'bar', 'line', 'donut', 'horizontal_bar'],
  conversion_funnel: ['funnel', 'bar', 'kpi'],
  stage_duration: ['horizontal_bar', 'bar'],
  stage_advancement: ['bar', 'line'],
  historical_snapshot: ['line', 'bar'],
}

const DWELL_AGG_OPTIONS: { value: DashboardDwellAgg; label: string }[] = [
  { value: 'avg', label: '平均停留天数' },
  { value: 'max', label: '最长停留天数' },
  { value: 'min', label: '最短停留天数' },
]

const TIME_GRAIN_OPTIONS: { value: DashboardTimeGrain; label: string }[] = [
  { value: 'week', label: '按周' },
  { value: 'month', label: '按月' },
  { value: 'quarter', label: '按季' },
]

const SNAPSHOT_SPLIT_OPTIONS: { value: DashboardSnapshotSplitMode; label: string }[] = [
  { value: 'none', label: '不拆分' },
  { value: 'historical_status', label: '按当时历史状态' },
  { value: 'current_status', label: '按当前最新状态' },
]

const AGG_OP_OPTIONS: { value: DashboardMetricOp; label: string }[] = [
  { value: 'sum', label: '求和' },
  { value: 'avg', label: '平均' },
  { value: 'max', label: '最大' },
  { value: 'min', label: '最小' },
]

const analysisMode = computed<DashboardAnalysisMode>(() => props.modelValue.analysis_mode ?? 'current_distribution')

const supportedAnalysisModes = computed<DashboardAnalysisMode[]>(() => {
  const modes = currentObject.value?.supported_analysis_modes
  if (modes !== undefined && modes.length > 0) return modes
  return ['current_distribution']
})

const availableChartTypes = computed<{ value: DashboardChartType; label: string }[]>(() => {
  const list = CHART_TYPES_BY_MODE[analysisMode.value] ?? CHART_TYPES_BY_MODE.current_distribution
  return list.map((value) => ({ value, label: CHART_TYPE_LABELS[value] }))
})

const stageTracks = computed<DashboardStageTrackMeta[]>(() => currentObject.value?.stage_tracks ?? [])

const activeStageTrack = computed<DashboardStageTrackMeta | undefined>(() => {
  const tracks = stageTracks.value
  if (tracks.length === 0) return undefined
  const currentField = props.modelValue.stage_field
  if (currentField !== null && currentField !== undefined && currentField !== '') {
    const found = tracks.find((t) => t.key === currentField)
    if (found !== undefined) return found
  }
  return tracks[0]
})

const allTrackStagesForAdvancement = computed(() => {
  const track = activeStageTrack.value
  if (track === undefined) return []
  return [...track.stages, ...track.terminals]
})

const selectedStageKeySet = computed<Set<string>>(() => {
  const explicit = props.modelValue.stage_keys ?? []
  if (explicit.length > 0) return new Set(explicit)
  if (analysisMode.value === 'stage_advancement') {
    const term = activeStageTrack.value?.default_terminal_key
    if (term !== null && term !== undefined && term !== '') return new Set([term])
    const stages = activeStageTrack.value?.stages ?? []
    const last = stages[stages.length - 1]
    return last !== undefined ? new Set([last.key]) : new Set()
  }
  return new Set(activeStageTrack.value?.default_stage_keys ?? [])
})

const showStandardMetrics = computed<boolean>(() => analysisMode.value === 'current_distribution')

const showMetricSelector = computed<boolean>(
  () =>
    analysisMode.value === 'current_distribution' ||
    analysisMode.value === 'stage_advancement' ||
    analysisMode.value === 'historical_snapshot',
)

const nonTemporalSecondaryDimensions = computed<DashboardFieldMeta[]>(() => {
  const obj = currentObject.value
  return primaryDimensions.value.filter((d) => {
    if (d.temporal) return false
    if (d.key === 'product_id' && obj !== undefined && !obj.supports_product_split) return false
    return true
  })
})

const selectedMetricValue = computed<string>(() => {
  if (
    showStandardMetrics.value &&
    props.modelValue.metric_op === 'standard' &&
    props.modelValue.standard_metric !== null
  ) {
    return `std:${props.modelValue.standard_metric}`
  }
  if (props.modelValue.metric_op === 'count') {
    return 'count:__records__'
  }
  return `field:${props.modelValue.metric_field ?? ''}`
})

const isFieldAggMode = computed<boolean>(
  () =>
    showMetricSelector.value &&
    props.modelValue.metric_op !== 'standard' &&
    props.modelValue.metric_op !== 'count',
)

const hasTemporalWindow = computed<boolean>(() => {
  if (analysisMode.value === 'stage_advancement' || analysisMode.value === 'historical_snapshot') {
    return true
  }
  const primDim = primaryDimensions.value.find((d) => d.key === props.modelValue.primary_dimension)
  if (primDim?.temporal === true) return true
  return props.modelValue.filters.conditions.some((c) => c.operator === 'relative_period')
})

const showStackedToggle = computed<boolean>(() => {
  if (analysisMode.value === 'current_distribution') {
    return (
      (props.modelValue.chart_type === 'bar' || props.modelValue.chart_type === 'horizontal_bar') &&
      props.modelValue.secondary_dimension !== null
    )
  }
  if (analysisMode.value === 'stage_advancement') {
    return props.modelValue.chart_type === 'bar' && props.modelValue.secondary_dimension !== null
  }
  if (analysisMode.value === 'historical_snapshot') {
    return (
      props.modelValue.chart_type === 'bar' &&
      (props.modelValue.snapshot_split_mode ?? 'none') !== 'none'
    )
  }
  return false
})

const showComparePreviousToggle = computed<boolean>(() => {
  if (analysisMode.value === 'stage_duration') return false
  if (analysisMode.value === 'conversion_funnel') return props.modelValue.chart_type === 'kpi'
  return true
})

const showTargetInput = computed<boolean>(() => {
  if (analysisMode.value === 'conversion_funnel') return props.modelValue.chart_type !== 'funnel'
  return true
})

function updateConfig(patch: Partial<DashboardWidgetConfig>): void {
  emit('update:modelValue', {
    ...props.modelValue,
    ...patch,
  })
}

function buildModeDefaults(
  mode: DashboardAnalysisMode,
  obj: DashboardObjectMeta | undefined,
): Partial<DashboardWidgetConfig> {
  const firstTrack = obj?.stage_tracks[0]
  const defaultAggField = obj?.fields.find((f) => f.aggregable)

  if (mode === 'conversion_funnel') {
    return {
      analysis_mode: 'conversion_funnel',
      chart_type: 'funnel',
      metric_op: 'count',
      metric_field: null,
      standard_metric: null,
      base_rule: null,
      primary_dimension: null,
      secondary_dimension: null,
      time_grain: null,
      stacked: false,
      compare_previous: false,
      kpi_viz: 'ring',
      stage_field: firstTrack?.key ?? 'board_stage',
      stage_keys: [...(firstTrack?.default_stage_keys ?? [])],
      funnel_terminal_stage: firstTrack?.default_terminal_key ?? null,
    }
  }

  if (mode === 'stage_duration') {
    return {
      analysis_mode: 'stage_duration',
      chart_type: 'horizontal_bar',
      metric_op: 'avg',
      metric_field: null,
      standard_metric: null,
      base_rule: null,
      primary_dimension: null,
      secondary_dimension: null,
      time_grain: null,
      stacked: false,
      compare_previous: false,
      stage_field: firstTrack?.key ?? 'board_stage',
      stage_keys: [...(firstTrack?.default_stage_keys ?? [])],
      funnel_terminal_stage: null,
      dwell_agg: props.modelValue.dwell_agg ?? 'avg',
      dwell_only_active: props.modelValue.dwell_only_active ?? false,
    }
  }

  if (mode === 'stage_advancement') {
    const trackStages = firstTrack?.stages ?? []
    const lastStage = trackStages[trackStages.length - 1]
    const defaultTarget =
      firstTrack?.default_terminal_key !== null && firstTrack?.default_terminal_key !== undefined
        ? [firstTrack.default_terminal_key]
        : lastStage !== undefined
          ? [lastStage.key]
          : []
    return {
      analysis_mode: 'stage_advancement',
      chart_type: 'bar',
      metric_op: defaultAggField !== undefined ? 'sum' : 'count',
      metric_field: defaultAggField?.key ?? null,
      standard_metric: null,
      base_rule: null,
      primary_dimension: null,
      secondary_dimension: null,
      time_grain: props.modelValue.time_grain ?? 'month',
      stacked: false,
      stage_field: firstTrack?.key ?? 'board_stage',
      stage_keys: defaultTarget,
      funnel_terminal_stage: null,
    }
  }

  if (mode === 'historical_snapshot') {
    return {
      analysis_mode: 'historical_snapshot',
      chart_type: 'line',
      metric_op: defaultAggField !== undefined ? 'sum' : 'count',
      metric_field: defaultAggField?.key ?? null,
      standard_metric: null,
      base_rule: null,
      primary_dimension: null,
      secondary_dimension: null,
      time_grain: props.modelValue.time_grain ?? 'month',
      stacked: false,
      snapshot_split_mode: 'none',
      stage_field: null,
      stage_keys: [],
      funnel_terminal_stage: null,
    }
  }

  // current_distribution
  const defaultStd = obj?.standard_metrics[0]
  const defaultDim = obj?.dimensions[0]
  return {
    analysis_mode: 'current_distribution',
    chart_type: props.modelValue.chart_type === 'funnel' ? 'bar' : props.modelValue.chart_type,
    metric_op: defaultStd !== undefined ? 'standard' : 'count',
    standard_metric: defaultStd?.key ?? null,
    metric_field: null,
    base_rule: defaultStd?.default_rule ?? null,
    primary_dimension: props.modelValue.chart_type === 'kpi' ? null : (defaultDim?.key ?? null),
    time_grain: defaultDim?.temporal === true ? 'month' : null,
    secondary_dimension: null,
    stage_field: null,
    stage_keys: [],
    funnel_terminal_stage: null,
    snapshot_split_mode: 'none',
  }
}

function handleAnalysisModeChange(rawMode: string): void {
  const nextMode = rawMode as DashboardAnalysisMode
  if (nextMode === analysisMode.value) return
  updateConfig(buildModeDefaults(nextMode, currentObject.value))
}

function handleObjectChange(rawKey: string): void {
  const objKey = rawKey as DashboardObjectKey
  const nextObj = props.metadata.objects.find((o) => o.key === objKey)
  const supported = nextObj?.supported_analysis_modes ?? ['current_distribution']
  const nextMode: DashboardAnalysisMode = supported.includes(analysisMode.value)
    ? analysisMode.value
    : 'current_distribution'
  updateConfig({
    object_key: objKey,
    ...buildModeDefaults(nextMode, nextObj),
    filters: { logic: 'and', conditions: [] },
  })
}

function handleStageFieldChange(rawTrackKey: string): void {
  const track = stageTracks.value.find((t) => t.key === rawTrackKey)
  if (analysisMode.value === 'stage_advancement') {
    const trackStages = track?.stages ?? []
    const lastStage = trackStages[trackStages.length - 1]
    const target =
      track?.default_terminal_key !== null && track?.default_terminal_key !== undefined
        ? [track.default_terminal_key]
        : lastStage !== undefined
          ? [lastStage.key]
          : []
    updateConfig({
      stage_field: rawTrackKey,
      stage_keys: target,
      funnel_terminal_stage: null,
    })
    return
  }
  updateConfig({
    stage_field: rawTrackKey,
    stage_keys: [...(track?.default_stage_keys ?? [])],
    funnel_terminal_stage:
      analysisMode.value === 'conversion_funnel' ? (track?.default_terminal_key ?? null) : null,
  })
}

function toggleStageKey(key: string): void {
  const track = activeStageTrack.value
  if (track === undefined) return
  const orderedSource =
    analysisMode.value === 'stage_advancement'
      ? [...track.stages, ...track.terminals]
      : track.stages
  const current = new Set(selectedStageKeySet.value)
  if (current.has(key)) {
    if (current.size <= 1) return
    current.delete(key)
  } else {
    current.add(key)
  }
  const ordered = orderedSource.map((s) => s.key).filter((k) => current.has(k))
  updateConfig({ stage_keys: ordered })
}

function handleFunnelTerminalChange(rawTerminal: string): void {
  const nextTerminal = rawTerminal === '__none__' ? null : rawTerminal
  updateConfig({ funnel_terminal_stage: nextTerminal })
}

function handleDwellAggChange(rawAgg: string): void {
  updateConfig({ dwell_agg: rawAgg as DashboardDwellAgg })
}

function handleSnapshotSplitChange(rawSplit: string): void {
  const nextSplit = rawSplit as DashboardSnapshotSplitMode
  updateConfig({
    snapshot_split_mode: nextSplit,
    stacked: nextSplit === 'none' ? false : props.modelValue.chart_type === 'bar',
  })
}

function handleTimeGrainChange(rawGrain: string): void {
  updateConfig({ time_grain: rawGrain as DashboardTimeGrain })
}
function handleMetricSelection(rawVal: string): void {
  if (rawVal.startsWith('std:')) {
    const key = rawVal.slice(4)
    const meta = standardMetrics.value.find((m) => m.key === key)
    updateConfig({
      metric_op: 'standard',
      standard_metric: key,
      metric_field: null,
      base_rule: meta?.default_rule ?? null,
    })
    return
  }
  if (rawVal === 'count:__records__') {
    updateConfig({
      metric_op: 'count',
      metric_field: null,
      standard_metric: null,
      base_rule: null,
    })
    return
  }
  if (rawVal.startsWith('field:')) {
    const fieldKey = rawVal.slice(6)
    const nextOp: DashboardMetricOp = isFieldAggMode.value ? props.modelValue.metric_op : 'sum'
    updateConfig({
      metric_op: nextOp,
      metric_field: fieldKey,
      standard_metric: null,
    })
  }
}

function handleAggOpChange(rawOp: string): void {
  const op = rawOp as DashboardMetricOp
  updateConfig({ metric_op: op })
}

function handlePrimaryDimChange(rawDim: string): void {
  if (rawDim === '__none__') {
    updateConfig({
      primary_dimension: null,
      secondary_dimension: null,
      time_grain: null,
    })
    return
  }
  const dimMeta = primaryDimensions.value.find((d) => d.key === rawDim)
  const nextSecondary =
    props.modelValue.secondary_dimension === rawDim ? null : props.modelValue.secondary_dimension
  updateConfig({
    primary_dimension: rawDim,
    secondary_dimension: nextSecondary,
    time_grain: dimMeta?.temporal === true ? (props.modelValue.time_grain ?? 'month') : null,
  })
}

function handleSecondaryDimChange(rawDim: string): void {
  if (rawDim === '__none__') {
    updateConfig({ secondary_dimension: null, stacked: false })
    return
  }
  updateConfig({
    secondary_dimension: rawDim,
    stacked:
      analysisMode.value === 'stage_duration'
        ? false
        : props.modelValue.chart_type === 'bar'
          ? true
          : props.modelValue.stacked,
  })
}

function handleChartTypeChange(nextType: DashboardChartType): void {
  if (analysisMode.value === 'conversion_funnel') {
    updateConfig({
      chart_type: nextType,
      kpi_viz: nextType === 'kpi' ? 'ring' : 'none',
      compare_previous: nextType === 'kpi' ? props.modelValue.compare_previous : false,
    })
    return
  }

  if (analysisMode.value === 'stage_duration') {
    updateConfig({ chart_type: nextType })
    return
  }

  if (analysisMode.value === 'stage_advancement') {
    updateConfig({
      chart_type: nextType,
      stacked: nextType === 'line' ? false : props.modelValue.stacked,
    })
    return
  }

  if (analysisMode.value === 'historical_snapshot') {
    updateConfig({
      chart_type: nextType,
      stacked: nextType === 'line' ? false : props.modelValue.stacked,
    })
    return
  }

  if (nextType === 'kpi') {
    updateConfig({
      chart_type: 'kpi',
      primary_dimension: null,
      secondary_dimension: null,
      stacked: false,
    })
    return
  }
  let prim = props.modelValue.primary_dimension
  let grain = props.modelValue.time_grain
  if (prim === null || prim === undefined || prim === '') {
    const firstDim =
      nextType === 'line'
        ? primaryDimensions.value.find((d) => d.temporal) ?? primaryDimensions.value[0]
        : primaryDimensions.value[0]
    prim = firstDim?.key ?? null
    grain = firstDim?.temporal === true ? 'month' : null
  }
  updateConfig({
    chart_type: nextType,
    primary_dimension: prim,
    time_grain: grain,
    secondary_dimension: nextType === 'donut' ? null : props.modelValue.secondary_dimension,
    stacked: nextType === 'donut' || nextType === 'line' ? false : props.modelValue.stacked,
  })
}
function handleTargetInput(raw: string | number): void {
  const str = String(raw).trim()
  if (str === '') {
    updateConfig({ target_value: null, target_label: null })
    return
  }
  const num = Number(str)
  if (Number.isFinite(num) && num >= 0) {
    updateConfig({ target_value: num })
  }
}

function handleFiltersUpdate(next: DashboardFilterGroup): void {
  updateConfig({ filters: next })
}
</script>

<template>
  <aside
    class="flex flex-col gap-space-4 rounded-xl border border-hairline bg-card p-space-4 shadow-1"
    aria-label="图表配置面板"
    data-testid="dashboard-chart-config-panel"
  >
    <!-- Section 1: 数据与指标 -->
    <section class="flex flex-col gap-space-2">
      <div class="flex items-center justify-between">
        <span class="text-caption font-medium text-muted-foreground">数据与指标</span>
        <button
          type="button"
          class="inline-flex items-center gap-1 text-caption font-medium text-brand hover:underline"
          data-testid="chart-editor-swap-template-btn"
          @click="emit('swap-template')"
        >
          <Repeat class="h-3 w-3" aria-hidden="true" />
          换模板
        </button>
      </div>

      <!-- Business Object Selector -->
      <Select :model-value="modelValue.object_key" @update:model-value="handleObjectChange(String($event))">
        <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-object-select">
          <SelectValue placeholder="选择业务对象" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem v-for="obj in viewableObjects" :key="obj.key" :value="obj.key">
            {{ obj.label }}
          </SelectItem>
        </SelectContent>
      </Select>

      <!-- Metric + Aggregation (current_distribution / stage_advancement / historical_snapshot) -->
      <div
        v-if="showMetricSelector"
        class="grid grid-cols-1 gap-space-2"
        :class="isFieldAggMode ? 'sm:grid-cols-[minmax(0,1fr)_96px]' : ''"
      >
        <Select :model-value="selectedMetricValue" @update:model-value="handleMetricSelection(String($event))">
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-metric-select">
            <SelectValue placeholder="选择统计指标" />
          </SelectTrigger>
          <SelectContent>
            <template v-if="showStandardMetrics">
              <SelectItem v-for="sm in standardMetrics" :key="sm.key" :value="`std:${sm.key}`">
                {{ sm.label }}（标准口径）
              </SelectItem>
            </template>
            <SelectItem value="count:__records__">记录数（计数）</SelectItem>
            <SelectItem v-for="f in aggregableFields" :key="f.key" :value="`field:${f.key}`">
              {{ f.label }}
            </SelectItem>
          </SelectContent>
        </Select>

        <Select
          v-if="isFieldAggMode"
          :model-value="modelValue.metric_op"
          @update:model-value="handleAggOpChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="op in AGG_OP_OPTIONS" :key="op.value" :value="op.value">
              {{ op.label }}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>

      <!-- Dwell aggregation metric (stage_duration only) -->
      <Select
        v-else-if="analysisMode === 'stage_duration'"
        :model-value="modelValue.dwell_agg ?? 'avg'"
        @update:model-value="handleDwellAggChange(String($event))"
      >
        <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-dwell-agg-select">
          <SelectValue placeholder="选择停留口径" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem v-for="opt in DWELL_AGG_OPTIONS" :key="opt.value" :value="opt.value">
            {{ opt.label }}
          </SelectItem>
        </SelectContent>
      </Select>
    </section>

    <!-- Section 2: 分组与分析 -->
    <section class="flex flex-col gap-space-2 border-t border-hairline pt-space-4">
      <span class="text-caption font-medium text-muted-foreground">分组与分析</span>

      <Select
        :model-value="analysisMode"
        :disabled="supportedAnalysisModes.length <= 1"
        @update:model-value="handleAnalysisModeChange(String($event))"
      >
        <SelectTrigger
          class="h-control-lg"
          :class="supportedAnalysisModes.length <= 1 ? 'bg-surface-inset text-muted-foreground' : 'bg-card'"
          data-testid="chart-editor-analysis-mode-select"
        >
          <SelectValue placeholder="分析方式" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem v-for="mode in supportedAnalysisModes" :key="mode" :value="mode">
            {{ ANALYSIS_MODE_LABELS[mode] }}
          </SelectItem>
        </SelectContent>
      </Select>

      <!-- Mode 1: current_distribution dimensions -->
      <div
        v-if="analysisMode === 'current_distribution' && modelValue.chart_type !== 'kpi'"
        class="grid grid-cols-1 gap-space-2 sm:grid-cols-2"
      >
        <Select
          :model-value="modelValue.primary_dimension ?? '__none__'"
          @update:model-value="handlePrimaryDimChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-primary-dim-select">
            <SelectValue placeholder="主分组维度" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="__none__">不分组</SelectItem>
            <SelectItem v-for="dim in primaryDimensions" :key="dim.key" :value="dim.key">
              {{ dim.label }}
            </SelectItem>
          </SelectContent>
        </Select>

        <Select
          v-if="modelValue.chart_type !== 'donut'"
          :model-value="modelValue.secondary_dimension ?? '__none__'"
          :disabled="modelValue.primary_dimension === null"
          @update:model-value="handleSecondaryDimChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-secondary-dim-select">
            <SelectValue placeholder="二级拆分（可选）" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="__none__">无二级拆分</SelectItem>
            <SelectItem v-for="dim in secondaryDimensions" :key="dim.key" :value="dim.key">
              {{ dim.label }}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>

      <!-- Modes 2, 3, 4: stage track selector -->
      <template
        v-if="
          (analysisMode === 'conversion_funnel' ||
            analysisMode === 'stage_duration' ||
            analysisMode === 'stage_advancement') &&
          stageTracks.length > 0
        "
      >
        <Select
          v-if="stageTracks.length > 1"
          :model-value="activeStageTrack?.key ?? stageTracks[0]?.key ?? ''"
          @update:model-value="handleStageFieldChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-stage-field-select">
            <SelectValue placeholder="选择阶段字段" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="track in stageTracks" :key="track.key" :value="track.key">
              {{ track.label }}
            </SelectItem>
          </SelectContent>
        </Select>

        <!-- Included stages (funnel / dwell) or target stages (advancement) -->
        <div class="flex flex-col gap-1.5">
          <span class="text-caption text-muted-foreground">
            {{ analysisMode === 'stage_advancement' ? '目标阶段' : '纳入阶段' }}
          </span>
          <div class="flex flex-wrap gap-1.5" data-testid="chart-editor-stage-chips">
            <button
              v-for="stage in analysisMode === 'stage_advancement'
                ? allTrackStagesForAdvancement
                : (activeStageTrack?.stages ?? [])"
              :key="stage.key"
              type="button"
              class="rounded-pill border px-2.5 py-1 text-caption font-medium transition-colors"
              :class="
                selectedStageKeySet.has(stage.key)
                  ? 'border-brand/40 bg-brand/10 text-brand'
                  : 'border-hairline bg-surface-inset text-muted-foreground hover:text-foreground'
              "
              :aria-pressed="selectedStageKeySet.has(stage.key)"
              :data-stage-chip="stage.key"
              @click="toggleStageKey(stage.key)"
            >
              {{ stage.label }}
            </button>
          </div>
        </div>

        <!-- Single mutually-exclusive terminal target (conversion_funnel) -->
        <div
          v-if="analysisMode === 'conversion_funnel' && (activeStageTrack?.terminals.length ?? 0) > 0"
          class="flex flex-col gap-1.5"
        >
          <span class="text-caption text-muted-foreground">目标终态</span>
          <Select
            :model-value="modelValue.funnel_terminal_stage ?? '__none__'"
            @update:model-value="handleFunnelTerminalChange(String($event))"
          >
            <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-funnel-terminal-select">
              <SelectValue placeholder="选择单一目标终态" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__">不设终态</SelectItem>
              <SelectItem
                v-for="term in activeStageTrack?.terminals ?? []"
                :key="term.key"
                :value="term.key"
              >
                {{ term.label }}
              </SelectItem>
            </SelectContent>
          </Select>
        </div>

        <!-- Dwell active-only switch + optional secondary grouping -->
        <template v-if="analysisMode === 'stage_duration'">
          <Select
            :model-value="modelValue.secondary_dimension ?? '__none__'"
            @update:model-value="handleSecondaryDimChange(String($event))"
          >
            <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-secondary-dim-select">
              <SelectValue placeholder="分组对比（可选）" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__">不分组对比</SelectItem>
              <SelectItem v-for="dim in nonTemporalSecondaryDimensions" :key="dim.key" :value="dim.key">
                {{ dim.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <div class="flex items-center justify-between gap-space-2 pt-1">
            <span class="text-body text-foreground">仅看当前仍停留中</span>
            <Switch
              :model-value="modelValue.dwell_only_active ?? false"
              data-testid="chart-editor-dwell-only-active-switch"
              @update:model-value="updateConfig({ dwell_only_active: Boolean($event) })"
            />
          </div>
        </template>

        <!-- Advancement time grain + optional secondary grouping -->
        <div
          v-if="analysisMode === 'stage_advancement'"
          class="grid grid-cols-1 gap-space-2 sm:grid-cols-2"
        >
          <Select
            :model-value="modelValue.time_grain ?? 'month'"
            @update:model-value="handleTimeGrainChange(String($event))"
          >
            <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-time-grain-select">
              <SelectValue placeholder="时间粒度" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem v-for="opt in TIME_GRAIN_OPTIONS" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <Select
            :model-value="modelValue.secondary_dimension ?? '__none__'"
            @update:model-value="handleSecondaryDimChange(String($event))"
          >
            <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-secondary-dim-select">
              <SelectValue placeholder="二级拆分（可选）" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__">无二级拆分</SelectItem>
              <SelectItem v-for="dim in nonTemporalSecondaryDimensions" :key="dim.key" :value="dim.key">
                {{ dim.label }}
              </SelectItem>
            </SelectContent>
          </Select>
        </div>
      </template>

      <!-- Mode 5: historical_snapshot grain + split mode -->
      <div
        v-if="analysisMode === 'historical_snapshot'"
        class="grid grid-cols-1 gap-space-2 sm:grid-cols-2"
      >
        <Select
          :model-value="modelValue.time_grain ?? 'month'"
          @update:model-value="handleTimeGrainChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-time-grain-select">
            <SelectValue placeholder="时间粒度" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="opt in TIME_GRAIN_OPTIONS" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </SelectItem>
          </SelectContent>
        </Select>

        <Select
          :model-value="modelValue.snapshot_split_mode ?? 'none'"
          @update:model-value="handleSnapshotSplitChange(String($event))"
        >
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-snapshot-split-select">
            <SelectValue placeholder="历史拆分" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="opt in SNAPSHOT_SPLIT_OPTIONS" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>
    </section>

    <!-- Section 3: 图表形态 -->
    <section class="flex flex-col gap-space-2 border-t border-hairline pt-space-4">
      <span class="text-caption font-medium text-muted-foreground">图表形态</span>
      <div
        class="grid gap-1 rounded-lg bg-[var(--surface-segmented)] p-1"
        :style="{ gridTemplateColumns: `repeat(${availableChartTypes.length}, minmax(0, 1fr))` }"
        role="radiogroup"
        aria-label="图表形态"
      >
        <button
          v-for="opt in availableChartTypes"
          :key="opt.value"
          type="button"
          role="radio"
          :aria-checked="modelValue.chart_type === opt.value"
          class="h-control-sm rounded-md px-1 text-caption font-medium transition-all"
          :class="
            modelValue.chart_type === opt.value
              ? 'bg-card text-foreground shadow-1'
              : 'text-muted-foreground hover:text-foreground'
          "
          :data-chart-type-option="opt.value"
          @click="handleChartTypeChange(opt.value)"
        >
          {{ opt.label }}
        </button>
      </div>
    </section>

    <!-- Section 4: 筛选条件 -->
    <section class="border-t border-hairline pt-space-4">
      <DashboardFilterBuilder
        :model-value="modelValue.filters"
        :fields="currentObject?.fields ?? []"
        :members="metadata.members"
        :products="metadata.products"
        :date-presets="metadata.date_presets"
        @update:model-value="handleFiltersUpdate"
      />
    </section>

    <!-- Section 5: Collapsible 显示与目标 -->
    <section class="border-t border-hairline pt-space-4">
      <button
        type="button"
        class="flex w-full items-center justify-between text-caption font-medium text-muted-foreground hover:text-foreground"
        @click="displaySectionOpen = !displaySectionOpen"
      >
        <span>显示与目标</span>
        <ChevronDown v-if="displaySectionOpen" class="h-4 w-4" aria-hidden="true" />
        <ChevronRight v-else class="h-4 w-4" aria-hidden="true" />
      </button>

      <div v-if="displaySectionOpen" class="mt-space-3 flex flex-col gap-space-3">
        <!-- Stacked toggle -->
        <div
          v-if="showStackedToggle"
          class="flex items-center justify-between gap-space-2"
        >
          <span class="text-body text-foreground">堆叠展示</span>
          <Switch
            :model-value="modelValue.stacked"
            @update:model-value="updateConfig({ stacked: Boolean($event) })"
          />
        </div>

        <!-- Compare previous toggle -->
        <div v-if="showComparePreviousToggle" class="flex flex-col gap-1">
          <div class="flex items-center justify-between gap-space-2">
            <span class="text-body text-foreground">对比上期</span>
            <Switch
              :model-value="modelValue.compare_previous"
              @update:model-value="updateConfig({ compare_previous: Boolean($event) })"
            />
          </div>
          <p
            v-if="modelValue.compare_previous && !hasTemporalWindow"
            class="m-0 text-caption text-muted-foreground"
          >
            请添加相对时间筛选条件（如本月/本季度）以启用上期环比对比
          </p>
        </div>

        <!-- Target Reference Line -->
        <div v-if="showTargetInput" class="flex items-center justify-between gap-space-3">
          <span class="shrink-0 text-body text-foreground">
            {{ analysisMode === 'stage_duration' ? '预警线（天）' : '目标线' }}
          </span>
          <Input
            type="number"
            min="0"
            step="any"
            :model-value="modelValue.target_value !== null && modelValue.target_value !== undefined ? String(modelValue.target_value) : ''"
            :placeholder="analysisMode === 'stage_duration' ? '输入天数（如 15）' : '输入目标值（如 4000000）'"
            class="h-control max-w-44 bg-card text-right tabular-nums text-body"
            data-testid="chart-editor-target-input"
            @update:model-value="handleTargetInput"
          />
        </div>
      </div>
    </section>
  </aside>
</template>
