<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import { AmountText, AreaTrendChart, DataViewStatePanel, ListFilterPopover, MetricCard, SelectField, TableToolbarButton } from '@/components/crmwolf'
import FeedbackAlert from '@/components/crmwolf/FeedbackAlert.vue'
import type { ListFilterCondition, ListFilterField } from '@/components/crmwolf/listFilterTypes'
import { Progress } from '@/components/ui/progress'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import salesDashboardApi, {
  type SalesDashboardFollowUpTrendPoint,
  type SalesDashboardFollowUpTrendResponse,
  type SalesDashboardMetric,
  type SalesDashboardFunnelResponse
} from '@/api/salesDashboard'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getDateBounds, getDelimitedFilterValues } from '@/utils/listFilters'
import { logger } from '@/utils/logger'

usePageTitle()

const headerStore = useHeaderStore()
const isMobile = useMobileViewport()
const loading = ref(false)
// 两个接口都失败时只用 dashboardError 一条提示，分区提示置空，避免同一故障重复告警
const dashboardError = ref<FeedbackError | null>(null)
const funnelError = ref<FeedbackError | null>(null)
const trendError = ref<FeedbackError | null>(null)
const ownerFilterError = ref<FeedbackError | null>(null)
const dashboard = ref<SalesDashboardFunnelResponse | null>(null)
const followUpTrend = ref<SalesDashboardFollowUpTrendResponse | null>(null)
const activeFilters = ref<ListFilterCondition[]>([])
const ownerFilterOptions = ref<{ value: string; label: string }[]>([])
const trendRange = ref('30')

const trendRangeOptions = [
  { value: '7', label: '近 7 天' },
  { value: '30', label: '近 30 天' },
  { value: '90', label: '近 90 天' }
]

const filterFields = computed<ListFilterField[]>(() => [
  {
    key: 'created_time',
    label: '时间',
    type: 'date'
  },
  {
    key: 'owner_id',
    label: '销售成员',
    type: 'enum',
    options: ownerFilterOptions.value
  }
])

const metrics = computed<SalesDashboardMetric[]>(() => dashboard.value?.metrics ?? [])
const KPI_SKELETON_COUNT = 6
// Bento 指标网格：卡数由权限决定（4–6）。宽屏 4 张一行、6 张两行；5 张时前两张占半行，双列布局首卡独占一行避免末行单卡
const kpiCount = computed(() => metrics.value.length > 0 ? metrics.value.length : KPI_SKELETON_COUNT)
const kpiGridColumnsClass = computed(() => {
  if (kpiCount.value === 4) return 'md:grid-cols-4'
  if (kpiCount.value === 5) return 'md:grid-cols-6'
  return 'md:grid-cols-3'
})
const getKpiSpanClass = (index: number): string => {
  if (kpiCount.value !== 5) return ''
  if (index === 0) return 'col-span-2 md:col-span-3'
  return index === 1 ? 'md:col-span-3' : 'md:col-span-2'
}
const followUpTrendSeries = [
  {
    key: 'total',
    label: '跟进总数',
    color: 'hsl(var(--chart-1))',
    fillColor: 'hsl(var(--chart-1) / 0.14)'
  },
  {
    key: 'valid',
    label: '有效跟进',
    color: 'hsl(var(--chart-4))',
    fillColor: 'hsl(var(--chart-4) / 0.16)'
  }
]

const followUpTrendData = computed(() => {
  return (followUpTrend.value?.data ?? []).map((item) => ({
    label: formatTrendDate(item.date),
    date: item.date,
    total: item.total,
    valid: item.valid,
    members: item.members
  }))
})

const followUpTrendSummaries = computed(() => {
  const totals = followUpTrendData.value.reduce(
    (acc, item) => {
      acc.total += item.total
      acc.valid += item.valid
      return acc
    },
    { total: 0, valid: 0 }
  )

  return [
    {
      key: 'total',
      label: '跟进总数',
      value: formatCount(totals.total),
      color: followUpTrendSeries[0]?.color ?? 'hsl(var(--chart-1))'
    },
    {
      key: 'valid',
      label: '有效跟进',
      value: formatCount(totals.valid),
      color: followUpTrendSeries[1]?.color ?? 'hsl(var(--chart-4))'
    }
  ]
})

const formatCount = (value: number | null | undefined): string => {
  if (value === null || value === undefined) return '-'
  return new Intl.NumberFormat('zh-CN').format(value)
}

const formatPercent = (value: number | null | undefined): string => {
  if (value === null || value === undefined) return '-'
  return `${Number(value).toFixed(Number.isInteger(value) ? 0 : 1)}%`
}

const clampPercent = (value: number | null | undefined): number => {
  if (value === null || value === undefined) return 0
  return Math.min(100, Math.max(0, Number(value)))
}

// 看板是只读加载：未知错误也允许重试；权限、登录类错误保持不可重试
const toLoadError = (error: unknown, context: string): FeedbackError => {
  const feedback = toFeedbackError(error, context)
  return feedback.kind === 'unknown' ? { ...feedback, retryable: true } : feedback
}

const formatTrendDate = (value: string): string => {
  const [year, month, day] = value.split('-')
  if (year === undefined || month === undefined || day === undefined) return value
  return `${Number(month)}/${Number(day)}`
}

const formatLocalDate = (date: Date): string => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const getTrendDateBounds = (): { start_date: string; end_date: string } => {
  const days = Number(trendRange.value)
  const endDate = new Date()
  const startDate = new Date(endDate)
  startDate.setDate(endDate.getDate() - Math.max(days - 1, 0))

  return {
    start_date: formatLocalDate(startDate),
    end_date: formatLocalDate(endDate)
  }
}

const escapeHtml = (value: string): string => {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

const formatFollowUpTooltip = (datum: Record<string, unknown>): string => {
  const point = datum as unknown as SalesDashboardFollowUpTrendPoint & { label: string }
  const members = Array.isArray(point.members) ? point.members.slice(0, 6) : []
  const memberRows = members.map((member) => (
    `<div class="grid grid-cols-[minmax(0,1fr)_minmax(44px,max-content)] items-center gap-space-4 text-caption leading-[1.6] text-muted-foreground">
      <span class="min-w-0 truncate">${escapeHtml(member.name)}</span>
      <strong class="justify-self-end font-mono font-semibold tabular-nums text-foreground">${formatCount(member.total)}</strong>
    </div>`
  )).join('')
  const memberSection = memberRows
    ? `<div class="flex min-w-0 flex-col gap-0.5">${memberRows}</div>`
    : '<div class="text-caption text-muted-foreground">无成员明细</div>'

  return `<div class="area-trend-tooltip">
    <div class="area-trend-tooltip__title">${escapeHtml(point.date)}</div>
    <div class="area-trend-tooltip__row"><span><i style="background:hsl(var(--chart-1))"></i>跟进总数</span><strong>${formatCount(point.total)}</strong></div>
    <div class="area-trend-tooltip__row"><span><i style="background:hsl(var(--chart-4))"></i>有效跟进</span><strong>${formatCount(point.valid)}</strong></div>
    <div class="my-space-2 h-px bg-border/80"></div>
    ${memberSection}
  </div>`
}

const hasText = (value: string | null | undefined): value is string => {
  return value !== null && value !== undefined && value.trim() !== ''
}

const getMetricDescription = (metric: SalesDashboardMetric): string => {
  if (!hasText(metric.secondary_label)) return ''
  return `${metric.secondary_label}：`
}

const hasRate = (metric: SalesDashboardMetric): boolean => {
  return hasText(metric.rate_label) && metric.rate !== null && metric.rate !== undefined
}

const getMetricRateText = (metric: SalesDashboardMetric): string => {
  return `${metric.rate_label ?? ''} ${formatPercent(metric.rate)}`
}

const getMetricExtraFooter = (metric: SalesDashboardMetric): string => {
  if (!hasText(metric.extra_secondary_label)) return ''
  const value = metric.extra_secondary_type === 'amount'
    ? ''
    : formatCount(metric.extra_secondary_value)
  return `${metric.extra_secondary_label}：${value}`
}

const getDashboardParams = (): {
  funnel: { start_date: string | null; end_date: string | null; owner_id: string | null }
  trend: { start_date: string; end_date: string; owner_id: string | null }
} => {
  const createdTimeBounds = getDateBounds(activeFilters.value, 'created_time')
  const ownerId = getDelimitedFilterValues(activeFilters.value, 'owner_id')
  return {
    funnel: {
      start_date: createdTimeBounds.start ?? null,
      end_date: createdTimeBounds.end ?? null,
      owner_id: ownerId
    },
    trend: {
      ...getTrendDateBounds(),
      owner_id: ownerId
    }
  }
}

const loadDashboard = async (): Promise<void> => {
  loading.value = true
  dashboardError.value = null
  funnelError.value = null
  trendError.value = null
  const params = getDashboardParams()
  const [funnelResult, trendResult] = await Promise.allSettled([
    salesDashboardApi.getFunnel(params.funnel),
    salesDashboardApi.getFollowUpTrend(params.trend)
  ])

  if (funnelResult.status === 'fulfilled') {
    dashboard.value = funnelResult.value
  } else {
    logger.error('[SalesDashboard]', '加载销售漏斗失败', { error: String(funnelResult.reason) })
    funnelError.value = toLoadError(funnelResult.reason, '销售漏斗')
  }

  if (trendResult.status === 'fulfilled') {
    followUpTrend.value = trendResult.value
  } else {
    logger.error('[SalesDashboard]', '加载跟进趋势失败', { error: String(trendResult.reason) })
    trendError.value = toLoadError(trendResult.reason, '跟进趋势')
  }

  if (funnelResult.status === 'rejected' && trendResult.status === 'rejected') {
    dashboardError.value = toLoadError(funnelResult.reason, '销售看板')
    funnelError.value = null
    trendError.value = null
  }
  loading.value = false
}

const fetchOwnerFilterOptions = async (): Promise<void> => {
  ownerFilterError.value = null
  try {
    const response = await salesDashboardApi.getOwnerFilterOptions()
    ownerFilterOptions.value = response.data.map((owner) => ({
      value: owner.id,
      label: owner.name
    }))
  } catch (error) {
    logger.error('[SalesDashboard]', '获取销售成员筛选项失败', { error })
    ownerFilterError.value = toLoadError(error, '销售成员筛选项')
  }
}

const handleFilterApply = (filters: ListFilterCondition[]): void => {
  activeFilters.value = filters
  void loadDashboard()
}

const handleTrendRangeChange = (): void => {
  void loadDashboard()
}

onMounted(() => {
  headerStore.clear()
  void fetchOwnerFilterOptions()
  void loadDashboard()
})
</script>

<template>
  <div class="sales-dashboard-page box-border flex h-full min-h-0 flex-col overflow-hidden p-[var(--page-padding)] max-sm:h-auto max-sm:overflow-visible max-sm:pb-[calc(var(--page-padding)+var(--safe-bottom))]">
    <div class="mb-space-3 flex min-h-8 items-center justify-start gap-1.5 max-md:min-h-control md:justify-end" aria-label="销售漏斗工具栏">
      <ListFilterPopover
        :model-value="activeFilters"
        :fields="filterFields"
        @update:model-value="activeFilters = $event"
        @apply="handleFilterApply"
      />
      <span class="h-4 w-px mx-1 bg-border shrink-0" aria-hidden="true" />
      <TableToolbarButton
        icon-only
        tooltip="刷新"
        aria-label="刷新"
        :disabled="loading"
        @click="loadDashboard"
      >
        <RefreshCw
          class="size-4"
          :class="{ 'animate-spin motion-reduce:animate-none': loading }"
          aria-hidden="true"
        />
      </TableToolbarButton>
    </div>

    <FeedbackAlert
      :error="ownerFilterError"
      density="compact"
      class="-mt-space-2 mb-space-3 shrink-0"
      @retry="fetchOwnerFilterOptions"
      @refresh="fetchOwnerFilterOptions"
    />

    <div class="min-h-0 flex-1 overflow-y-auto pb-space-2 max-sm:overflow-visible">
      <section class="flex flex-col gap-space-4" aria-label="销售漏斗概览">
        <FeedbackAlert
          :error="dashboardError"
          @retry="loadDashboard"
          @refresh="loadDashboard"
        />
        <FeedbackAlert
          :error="funnelError"
          density="compact"
          @retry="loadDashboard"
          @refresh="loadDashboard"
        />
        <div class="grid grid-cols-2 gap-space-3 md:gap-space-4" :class="kpiGridColumnsClass">
          <template v-if="metrics.length > 0">
            <MetricCard
              v-for="(metric, index) in metrics"
              :key="metric.key"
              :class="getKpiSpanClass(index)"
              :title="metric.label"
              :value="formatCount(metric.count)"
              tone="positive"
              :aria-label="metric.label"
            >
              <template #description>
                <span>{{ getMetricDescription(metric) }}</span>
                <AmountText
                  v-if="metric.secondary_type === 'amount'"
                  :value="metric.secondary_value"
                  tone="success"
                  size="sm"
                />
                <strong v-else-if="hasText(metric.secondary_label)" class="font-mono font-semibold tabular-nums text-tone-success">
                  {{ formatCount(metric.secondary_value) }}
                </strong>
              </template>
              <template v-if="hasRate(metric)" #viz>
                <div class="flex items-center gap-space-2">
                  <Progress
                    :model-value="clampPercent(metric.rate)"
                    class="h-1.5 min-w-0 flex-1 rounded-pill bg-[var(--surface-segmented)]"
                    indicator-class="rounded-pill bg-brand"
                    :aria-label="getMetricRateText(metric)"
                  />
                  <span class="shrink-0 text-caption font-semibold tabular-nums text-foreground">
                    {{ getMetricRateText(metric) }}
                  </span>
                </div>
              </template>
              <template v-if="hasText(metric.extra_secondary_label)" #footer>
                <strong class="min-w-0 font-semibold text-foreground">
                  {{ getMetricExtraFooter(metric) }}
                </strong>
              </template>
            </MetricCard>
          </template>

          <template v-else-if="loading">
            <MetricCard
              v-for="item in KPI_SKELETON_COUNT"
              :key="item"
              title="加载中"
              loading
            />
          </template>
          <DataViewStatePanel v-else state="empty" empty-title="暂无销售漏斗数据" class="col-span-full" />
        </div>
      </section>

      <section class="mt-space-4" aria-label="客户活动趋势">
        <FeedbackAlert
          :error="trendError"
          density="compact"
          class="mb-space-2"
          @retry="loadDashboard"
          @refresh="loadDashboard"
        />
        <AreaTrendChart
          title="跟进趋势"
          :description="isMobile ? '每日客户活动与有效跟进' : ''"
          :data="followUpTrendData"
          :series="followUpTrendSeries"
          :summaries="followUpTrendSummaries"
          :loading="loading"
          :height="240"
          :tooltip-width="280"
          :tooltip-formatter="formatFollowUpTooltip"
        >
          <template #actions>
            <SelectField
              v-model="trendRange"
              :options="trendRangeOptions"
              placeholder="选择范围"
              aria-label="选择跟进趋势范围"
              trigger-class="trend-range-select border-border/95 text-caption leading-[var(--line-height-body)] text-muted-foreground"
              @update:model-value="handleTrendRangeChange"
            />
          </template>
        </AreaTrendChart>
      </section>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 覆盖 SelectTrigger 移动端 touch-target 高度，保持 32px
.trend-range-select {
  width: 104px;
  height: var(--control-h-md);
}

@media (max-width: $bp-sm - 1) {
  .sales-dashboard-page {
    padding: $space-3;
    padding-bottom: $space-2;
  }

  .trend-range-select {
    width: 100%;
  }
}
</style>
