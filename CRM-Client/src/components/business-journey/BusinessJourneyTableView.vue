<script setup lang="ts">
import { computed, useSlots } from 'vue'
import { Copy, Eye } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, StatusBadge, TableRowActions, type TableRowActionSet } from '@/components/crmwolf'
import { Progress, type ProgressTone } from '@/components/ui/progress'
import ListDisplayModeSwitcher from '@/components/crmwolf/ListDisplayModeSwitcher.vue'
import type { SummaryMetric, ViewDisplayMode, ViewPreferenceConfig } from '@/api/viewPreference'
import type { ListSummaryResponse } from '@/api/listSummary'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { BusinessJourneyListItem } from '@/schemas/dealJourney'
import type { FeedbackError } from '@/types/feedback'
import { businessJourneyProgressTone, businessJourneyStageTone } from './businessJourneyStagePresentation'
import JourneyPaymentMetricsSection from './JourneyPaymentMetricsSection.vue'
import { hasJourneyPaymentMetricsSection, resolveJourneyPaymentMetrics, type JourneyPaymentMetrics } from './businessJourneyMetrics'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { DEAL_JOURNEY_BOARD_STAGE_LABELS } from '@/utils/dealJourney'

import { useMobileViewport } from '@/composables/useMobileViewport'
interface Props {
  fields: ListFieldDefinition[]
  data: BusinessJourneyListItem[]
  total: number
  page: number
  pageSize: number
  loading?: boolean
  loadError?: FeedbackError | null
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
  columns: ViewPreferenceConfig['columns']
  search: string
  displayMode: ViewDisplayMode
  viewApplying?: boolean
  viewApplyError?: FeedbackError | null
  filterViewSaveLoading?: boolean
  contentHidden?: boolean
  viewSaveLoading?: boolean
  mobileInfiniteScroll?: boolean
  mobileLoadingMore?: boolean
  canCopyOpportunity?: boolean
  columnPreferenceMode?: 'default' | 'custom'
  activeViewScope?: 'built-in' | 'team' | 'personal' | undefined
  activeViewName?: string | undefined
  canManageTeamView?: boolean | undefined
  teamViewDirty?: boolean | undefined
  teamViewDirtySummary?: string | undefined
  updateTeamViewLoading?: boolean | undefined
  summaryEnabled?: boolean | undefined
  summaryData?: ListSummaryResponse | null | undefined
  summaryLoading?: boolean | undefined
  summaryError?: string | null | undefined
  summaryPreferences?: Record<string, SummaryMetric> | undefined
  summaryUnit?: string | undefined
  mobileSummaryMetrics?: readonly MobileSummaryMetricConfig[] | undefined
  selectable?: boolean | undefined
  selectedRowKeys?: (string | number)[] | undefined
  maxSelectedCount?: number | undefined
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  loadError: null,
  viewApplying: false,
  viewApplyError: null,
  filterViewSaveLoading: false,
  viewSaveLoading: false,
  mobileInfiniteScroll: false,
  mobileLoadingMore: false,
  canCopyOpportunity: false,
  columnPreferenceMode: 'custom',
  activeViewScope: 'built-in',
  activeViewName: '',
  canManageTeamView: false,
  teamViewDirty: false,
  teamViewDirtySummary: '',
  updateTeamViewLoading: false,
  summaryEnabled: false,
  summaryData: null,
  summaryLoading: false,
  summaryError: null,
  summaryPreferences: undefined,
  summaryUnit: '条',
  mobileSummaryMetrics: () => [],
  selectable: false,
  selectedRowKeys: () => [],
  maxSelectedCount: 50,
})

const emit = defineEmits<{
  'update:page': [value: number]
  'update:page-size': [value: number]
  retry: []
  'row-click': [payload: { customerId: string; journeyPublicId: string }]
  'update:filters': [value: ListFilterCondition[]]
  'filter-apply': [value: ListFilterCondition[]]
  'filter-reset': []
  'update:sorts': [value: ListSortCondition[]]
  'sort-apply': [value: ListSortCondition[]]
  'sort-reset': []
  'column-config-current-change': [value: ViewPreferenceConfig]
  'column-config-save': [value: ViewPreferenceConfig]
  'column-config-reset': []
  'update:view-display-mode': [value: ViewDisplayMode]
  'save-current-view': []
  'retry-view-apply': []
  'update:search': [value: string]
  'search-apply': [value: string]
  'search-clear': []
  'load-more': []
  'copy-row': [row: BusinessJourneyListItem]
  'update-team-view': []
  'restore-team-view': []
  'save-personal-view': []
  'summary-retry': []
  'summary-change': [summaries: Record<string, SummaryMetric>]
  'update:selected-row-keys': [keys: (string | number)[]]
  'selection-limit-exceeded': []
}>()

const activeColumnPreferenceConfig = computed<ViewPreferenceConfig>(() => ({
  version: 1,
  columns: props.columns,
  ...(props.summaryPreferences !== undefined ? { summaries: props.summaryPreferences } : {}),
}))

const getStageLabel = (stage: BusinessJourneyListItem['current_board_stage'], serverLabel?: string): string => {
  if (serverLabel !== undefined && serverLabel !== '') return serverLabel
  const stageLabel = stage === 'approval_rejected'
    ? getStatusPresentation('businessJourney', stage).label
    : DEAL_JOURNEY_BOARD_STAGE_LABELS[stage]
  return stageLabel ?? '-'
}
const formatDate = (value: string | null | undefined): string => value?.slice(0, 10) ?? '-'
const handleRowClick = (row: BusinessJourneyListItem): void => {
  emit('row-click', { customerId: row.customer_id, journeyPublicId: row.public_id })
}
const getRowActions = (row: BusinessJourneyListItem): TableRowActionSet => ({
  primaryActions: [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      icon: Eye,
      handler: () => handleRowClick(row),
    },
    {
      id: 'copy',
      label: '复制商机',
      desktopPrimary: true,
      icon: Copy,
      handler: () => emit('copy-row', row),
      visible: props.canCopyOpportunity && row.primary_opportunity !== null,
    },
  ],
  secondaryActions: [],
})
const getJourneyProgressPercent = (row: BusinessJourneyListItem): number =>
  row.cumulative_progress_percent

const slots = useSlots()
const isMobile = useMobileViewport()

const sortControlsEnabled = computed(() => true)
const columnConfigEnabled = computed(() => props.displayMode === 'table')
const summaryShowsSorts = computed(() => true)
const summaryShowsHiddenColumns = computed(() => props.displayMode === 'table')
const summaryClearScope = computed(() => (
  props.displayMode === 'board' ? 'filters-and-sorts' as const : 'all' as const
))

const getJourneyProgressLabel = (row: BusinessJourneyListItem): string =>
  `${row.name} 累计进度 ${getJourneyProgressPercent(row)}%`

const getJourneyProgressTone = (row: BusinessJourneyListItem): ProgressTone =>
  businessJourneyProgressTone(row.current_board_stage)

const getJourneyPaymentMetrics = (row: BusinessJourneyListItem): JourneyPaymentMetrics =>
  resolveJourneyPaymentMetrics(row)
const getJourneyPaymentProgress = (row: BusinessJourneyListItem): number =>
  getJourneyPaymentMetrics(row).paymentProgress ?? 0
const hasJourneyPaymentProgress = (row: BusinessJourneyListItem): boolean =>
  getJourneyPaymentMetrics(row).paymentProgress !== null
const getJourneyPaymentProgressLabel = (row: BusinessJourneyListItem): string =>
  `${row.name} 回款进度 ${getJourneyPaymentProgress(row)}%`

function setDisplayMode(value: string): void {
  if (value !== 'table' && value !== 'board') return
  if (value === props.displayMode) return
  emit('update:view-display-mode', value)
}
</script>

<template>
  <DataTable
    :fields="fields"
    :data="data"
    row-key="public_id"
    :total="total"
    :page="page"
    :page-size="pageSize"
    :loading="loading ?? false"
    :load-error="loadError ?? null"
    height="calc(100vh - 65px)"
    height-strategy="fill"
    scroll-mode="contained"
    row-interactive
    detail-column-key="name"
    :get-row-label="(row: BusinessJourneyListItem) => row.name"
    :get-row-actions="getRowActions"
    view-key="business-journeys.list"
    :column-config-enabled="columnConfigEnabled"
    :sort-controls-enabled="sortControlsEnabled"
    :summary-shows-sorts="summaryShowsSorts"
    :summary-shows-hidden-columns="summaryShowsHiddenColumns"
    :summary-clear-scope="summaryClearScope"
    :column-preference-config="activeColumnPreferenceConfig"
    :column-preference-mode="columnPreferenceMode ?? 'custom'"
    :active-view-scope="activeViewScope"
    :active-view-name="activeViewName"
    :can-manage-team-view="canManageTeamView"
    :team-view-dirty="teamViewDirty"
    :team-view-dirty-summary="teamViewDirtySummary"
    :update-team-view-loading="updateTeamViewLoading"
    :summary-enabled="summaryEnabled"
    :summary-data="summaryData"
    :summary-loading="summaryLoading"
    :summary-error="summaryError"
    :summary-preferences="summaryPreferences"
    :summary-unit="summaryUnit"
    :mobile-summary-metrics="mobileSummaryMetrics"
    :selectable="selectable ?? false"
    :selected-row-keys="selectedRowKeys ?? []"
    :max-selected-count="maxSelectedCount ?? 50"
    @update:selected-row-keys="emit('update:selected-row-keys', $event)"
    @selection-limit-exceeded="emit('selection-limit-exceeded')"
    search-enabled
    :search="search"
    search-placeholder="搜索旅程、客户或商机"
    :search-loading="loading ?? false"
    :filter-view-save-loading="filterViewSaveLoading ?? false"
    :filters="filters"
    :sorts="sorts"
    :view-display-mode="displayMode"
    view-config-trigger-label="字段配置"
    view-config-panel-title="字段配置"
    can-save-current-view
    :view-save-loading="viewSaveLoading ?? false"
    :view-applying="viewApplying ?? false"
    :view-apply-error="viewApplyError ?? null"
    :content-hidden="contentHidden ?? false"
    @update:page="emit('update:page', $event)"
    :mobile-infinite-scroll="mobileInfiniteScroll"
    :mobile-loading-more="mobileLoadingMore"
    @update:page-size="emit('update:page-size', $event)"
    @retry="emit('retry')"
    @row-click="handleRowClick"
    @update:filters="emit('update:filters', $event)"
    @filter-apply="emit('filter-apply', $event)"
    @filter-reset="emit('filter-reset')"
    @update:sorts="emit('update:sorts', $event)"
    @sort-apply="emit('sort-apply', $event)"
    @sort-reset="emit('sort-reset')"
    @column-config-current-change="emit('column-config-current-change', $event)"
    @column-config-save="emit('column-config-save', $event)"
    @column-config-reset="emit('column-config-reset')"
    @save-current-view="emit('save-current-view')"
    @retry-view-apply="emit('retry-view-apply')"
    @update:search="emit('update:search', $event)"
    @search-apply="emit('search-apply', $event)"
    @search-clear="emit('search-clear')"
    @load-more="emit('load-more')"
    @update-team-view="emit('update-team-view')"
    @restore-team-view="emit('restore-team-view')"
    @save-personal-view="emit('save-personal-view')"
    @summary-retry="emit('summary-retry')"
    @summary-change="emit('summary-change', $event)"
  >
    <template v-if="slots['toolbarLeft']" #toolbarLeft>
      <slot name="toolbarLeft" />
    </template>

    <template #tableTools>
      <slot name="tableTools" />
      <span
        v-if="slots['tableTools'] && !isMobile"
        class="h-4 w-px mx-1 bg-border shrink-0"
        aria-hidden="true"
      />
      <ListDisplayModeSwitcher
        v-if="!isMobile"
        :model-value="displayMode"
        :modes="['table', 'board']"
        aria-label="展示模式"
        @update:model-value="setDisplayMode"
      />
    </template>
    <template v-if="slots['replacement']" #replacement>
      <slot name="replacement" />
    </template>
    <template v-if="slots['batch-bar']" #batch-bar>
      <slot name="batch-bar" />
    </template>
    <template #mobile-card="{ row }">
      <div class="business-journey-mobile-card">
        <div class="business-journey-mobile-card__header">
          <MobileMonogram :name="row.customer_name || row.name" />
          <div class="business-journey-mobile-card__heading">
            <div class="business-journey-mobile-card__title">
              {{ row.name }}
            </div>
            <div class="business-journey-mobile-card__subline">
              {{ row.customer_name || '-' }}
            </div>
          </div>
          <MobileStatusDot
            data-testid="business-journey-mobile-stage-badge"
            :label="getStageLabel(row.current_board_stage, row.current_board_stage_label)"
            :tone="businessJourneyStageTone(row.current_board_stage)"
          />
        </div>

        <div class="business-journey-mobile-card__kpi">
          <AmountText
            v-if="row.amount !== null && row.amount !== undefined"
            :value="row.amount"
            size="lg"
            tone="primary"
          />
          <div
            class="business-journey-mobile-card__progress"
            data-testid="business-journey-progress"
            role="group"
            :aria-label="getJourneyProgressLabel(row)"
          >
            <Progress
              :model-value="getJourneyProgressPercent(row)"
              :tone="getJourneyProgressTone(row)"
              class="h-1.5 min-w-0 flex-1"
              :aria-label="getJourneyProgressLabel(row)"
            />
            <span class="shrink-0 tabular-nums text-xs text-muted-foreground">
              {{ getJourneyProgressPercent(row) }}%
            </span>
          </div>
        </div>

        <JourneyPaymentMetricsSection
          v-if="hasJourneyPaymentMetricsSection(row)"
          :source="row"
          :label-prefix="row.name"
        />

        <div class="business-journey-mobile-card__footer">
          <div class="business-journey-mobile-card__meta">
            <span>主商机：{{ row.primary_opportunity_name || '-' }}</span>
            <span v-if="row.owner?.name">负责人：{{ row.owner.name }}</span>
            <span v-if="row.expected_closing_date || row.last_event_at" class="tabular-nums">
              {{ formatDate(row.expected_closing_date || row.last_event_at) }}
            </span>
          </div>
        </div>
      </div>
    </template>
    <template #mobile-actions="{ row }">
      <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
    </template>
    <template #cell-name="{ row }">
      <div class="data-table-stacked-cell">
        <span
          class="business-journey-name-link block min-w-0 max-w-full truncate"
          data-testid="business-journey-name-link"
          @click.stop="handleRowClick(row)"
        >
          {{ row.name }}
        </span>
        <span
          v-if="row.primary_opportunity_name || row.product_name"
          class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
        >
          {{ [row.primary_opportunity_name, row.product_name].filter(Boolean).join(' · ') }}
        </span>
      </div>
    </template>
    <template #cell-current_board_stage="{ row }">
      <StatusBadge
        type="businessJourney"
        :status="row.current_board_stage"
        :label="getStageLabel(row.current_board_stage, row.current_board_stage_label)"
        data-testid="business-journey-stage-badge"
      />
    </template>
    <template #cell-progress="{ row }">
      <div
        class="flex min-w-0 items-center gap-2"
        data-testid="business-journey-progress"
        role="group"
        :aria-label="getJourneyProgressLabel(row)"
      >
        <Progress
          :model-value="getJourneyProgressPercent(row)"
          :tone="getJourneyProgressTone(row)"
          class="h-1.5 min-w-[48px] flex-1"
          :aria-label="getJourneyProgressLabel(row)"
        />
        <span class="shrink-0 tabular-nums text-xs text-muted-foreground">
          {{ getJourneyProgressPercent(row) }}%
        </span>
      </div>
    </template>
    <template #cell-amount="{ row }">
      <AmountText :value="row.amount" />
    </template>
    <template #cell-contract_amount="{ row }">
      <AmountText :value="getJourneyPaymentMetrics(row).contractAmount" />
    </template>
    <template #cell-payment_remaining_amount="{ row }">
      <AmountText :value="getJourneyPaymentMetrics(row).remainingAmount" />
    </template>
    <template #cell-payment_progress="{ row }">
      <div
        v-if="hasJourneyPaymentProgress(row)"
        class="flex min-w-0 items-center gap-2"
        data-testid="business-journey-payment-progress"
        role="group"
        :aria-label="getJourneyPaymentProgressLabel(row)"
      >
        <Progress
          :model-value="getJourneyPaymentProgress(row)"
          indicator-class="bg-primary"
          class="h-1.5 min-w-[48px] flex-1"
          :aria-label="getJourneyPaymentProgressLabel(row)"
        />
        <span class="shrink-0 tabular-nums text-xs text-muted-foreground">
          {{ getJourneyPaymentProgress(row) }}%
        </span>
      </div>
      <span v-else class="text-body text-muted-foreground">-</span>
    </template>
    <template #cell-owner_id="{ row }">
      <PersonAvatar
        :name="row.owner?.name"
        :avatar-url="row.owner?.avatar_url"
        :seed="row.owner?.id"
      />
    </template>
    <template #cell-last_event_at="{ row }">
      <div class="data-table-stacked-cell">
        <span class="block min-w-0 max-w-full truncate tabular-nums text-body text-foreground">{{ formatDate(row.last_event_at) }}</span>
        <span
          v-if="row.expected_closing_date"
          class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
        >
          预计 {{ formatDate(row.expected_closing_date) }}
        </span>
      </div>
    </template>
  </DataTable>

</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.business-journey-name-link {
  color: hsl(var(--foreground));
  font-weight: 600;
  cursor: pointer;
}
@media (max-width: $bp-sm - 1) {
  .business-journey-mobile-card {
    display: flex;
    flex-direction: column;
    gap: $space-2;
  }

  .business-journey-mobile-card__header {
    display: flex;
    align-items: flex-start;
    gap: $space-3;
  }

  .business-journey-mobile-card__heading {
    min-width: 0;
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .business-journey-mobile-card__title {
    font-size: var(--font-size-body-strong);
    font-weight: 600;
    line-height: 1.4;
    color: hsl(var(--foreground));
    overflow-wrap: anywhere;
  }

  .business-journey-mobile-card__subline {
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
    overflow-wrap: anywhere;
  }

  .business-journey-mobile-card__kpi {
    display: flex;
    align-items: center;
    gap: $space-3;
  }

  .business-journey-mobile-card__progress {
    display: flex;
    min-width: 0;
    flex: 1;
    align-items: center;
    gap: $space-2;
  }

  .business-journey-mobile-card__footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: $space-2;
    padding-top: $space-1;
    border-top: 1px solid hsl(var(--border) / 0.5);
  }

  .business-journey-mobile-card__meta {
    display: flex;
    flex-wrap: wrap;
    gap: $space-1 $space-2;
    min-width: 0;
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
  }
}
</style>
