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
  DashboardChartType,
  DashboardFieldMeta,
  DashboardFilterGroup,
  DashboardMetadataResponse,
  DashboardMetricOp,
  DashboardObjectKey,
  DashboardObjectMeta,
  DashboardStandardMetricMeta,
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

const CHART_TYPE_OPTIONS: { value: DashboardChartType; label: string }[] = [
  { value: 'kpi', label: '指标卡' },
  { value: 'bar', label: '柱图' },
  { value: 'line', label: '折线' },
  { value: 'donut', label: '环形' },
  { value: 'horizontal_bar', label: '横向条' },
]

const AGG_OP_OPTIONS: { value: DashboardMetricOp; label: string }[] = [
  { value: 'sum', label: '求和' },
  { value: 'avg', label: '平均' },
  { value: 'max', label: '最大' },
  { value: 'min', label: '最小' },
]

const selectedMetricValue = computed<string>(() => {
  if (props.modelValue.metric_op === 'standard' && props.modelValue.standard_metric !== null) {
    return `std:${props.modelValue.standard_metric}`
  }
  if (props.modelValue.metric_op === 'count') {
    return 'count:__records__'
  }
  return `field:${props.modelValue.metric_field ?? ''}`
})

const isFieldAggMode = computed<boolean>(
  () =>
    props.modelValue.metric_op !== 'standard' && props.modelValue.metric_op !== 'count',
)

const hasTemporalWindow = computed<boolean>(() => {
  const primDim = primaryDimensions.value.find((d) => d.key === props.modelValue.primary_dimension)
  if (primDim?.temporal === true) return true
  return props.modelValue.filters.conditions.some((c) => c.operator === 'relative_period')
})

function updateConfig(patch: Partial<DashboardWidgetConfig>): void {
  emit('update:modelValue', {
    ...props.modelValue,
    ...patch,
  })
}

function handleObjectChange(rawKey: string): void {
  const objKey = rawKey as DashboardObjectKey
  const nextObj = props.metadata.objects.find((o) => o.key === objKey)
  const defaultStd = nextObj?.standard_metrics[0]
  const defaultDim = nextObj?.dimensions[0]
  updateConfig({
    object_key: objKey,
    metric_op: defaultStd !== undefined ? 'standard' : 'count',
    standard_metric: defaultStd?.key ?? null,
    metric_field: null,
    base_rule: defaultStd?.default_rule ?? null,
    primary_dimension: props.modelValue.chart_type === 'kpi' ? null : (defaultDim?.key ?? null),
    time_grain: defaultDim?.temporal === true ? 'month' : null,
    secondary_dimension: null,
    filters: { logic: 'and', conditions: [] },
  })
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
    stacked: props.modelValue.chart_type === 'bar' ? true : props.modelValue.stacked,
  })
}

function handleChartTypeChange(nextType: DashboardChartType): void {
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

      <!-- Metric + Aggregation -->
      <div class="grid grid-cols-1 gap-space-2" :class="isFieldAggMode ? 'sm:grid-cols-[minmax(0,1fr)_96px]' : ''">
        <Select :model-value="selectedMetricValue" @update:model-value="handleMetricSelection(String($event))">
          <SelectTrigger class="h-control-lg bg-card" data-testid="chart-editor-metric-select">
            <SelectValue placeholder="选择统计指标" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem v-for="sm in standardMetrics" :key="sm.key" :value="`std:${sm.key}`">
              {{ sm.label }}（标准口径）
            </SelectItem>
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
    </section>

    <!-- Section 2: 分组与分析 -->
    <section class="flex flex-col gap-space-2 border-t border-hairline pt-space-4">
      <span class="text-caption font-medium text-muted-foreground">分组与分析</span>

      <Select model-value="current_distribution" disabled>
        <SelectTrigger class="h-control-lg bg-surface-inset text-muted-foreground">
          <SelectValue placeholder="现状分布" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="current_distribution">现状分布</SelectItem>
        </SelectContent>
      </Select>

      <div v-if="modelValue.chart_type !== 'kpi'" class="grid grid-cols-1 gap-space-2 sm:grid-cols-2">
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
    </section>

    <!-- Section 3: 图表形态 -->
    <section class="flex flex-col gap-space-2 border-t border-hairline pt-space-4">
      <span class="text-caption font-medium text-muted-foreground">图表形态</span>
      <div
        class="grid grid-cols-5 gap-1 rounded-lg bg-[var(--surface-segmented)] p-1"
        role="radiogroup"
        aria-label="图表形态"
      >
        <button
          v-for="opt in CHART_TYPE_OPTIONS"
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
          v-if="(modelValue.chart_type === 'bar' || modelValue.chart_type === 'horizontal_bar') && modelValue.secondary_dimension !== null"
          class="flex items-center justify-between gap-space-2"
        >
          <span class="text-body text-foreground">堆叠展示</span>
          <Switch
            :model-value="modelValue.stacked"
            @update:model-value="updateConfig({ stacked: Boolean($event) })"
          />
        </div>

        <!-- Compare previous toggle -->
        <div class="flex flex-col gap-1">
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
        <div class="flex items-center justify-between gap-space-3">
          <span class="shrink-0 text-body text-foreground">目标线</span>
          <Input
            type="number"
            min="0"
            step="any"
            :model-value="modelValue.target_value !== null && modelValue.target_value !== undefined ? String(modelValue.target_value) : ''"
            placeholder="输入目标值（如 4000000）"
            class="h-control max-w-44 bg-card text-right tabular-nums text-body"
            data-testid="chart-editor-target-input"
            @update:model-value="handleTargetInput"
          />
        </div>
      </div>
    </section>
  </aside>
</template>
