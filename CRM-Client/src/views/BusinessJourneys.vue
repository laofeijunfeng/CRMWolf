<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch, watchEffect } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import type { ViewDisplayMode, ViewPreferenceConfig } from '@/api/viewPreference'
import { dealJourneyApi, type BusinessJourneyTab } from '@/api/dealJourney'
import { opportunityApi, type Opportunity } from '@/api/opportunity'
import BusinessJourneyBoardView from '@/components/business-journey/BusinessJourneyBoardView.vue'
import BusinessJourneyChartView from '@/components/business-journey/BusinessJourneyChartView.vue'
import { TableToolbarButton, TopBarTabs } from '@/components/crmwolf'
import BusinessJourneyTableView from '@/components/business-journey/BusinessJourneyTableView.vue'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import { createBusinessJourneyListFields } from '@/components/business-journey/businessJourneyListFields'
import { ensureBusinessJourneyMetricColumns } from '@/components/business-journey/businessJourneyMetrics'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type {
  BusinessJourneyBoardResponse,
  BusinessJourneyChartCard,
  BusinessJourneyChartPreview,
  BusinessJourneyChartResponse,
  BusinessJourneyChartSegment,
  BusinessJourneyListItem
} from '@/schemas/dealJourney'
import { useHeaderStore } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import type { FeedbackError } from '@/types/feedback'
import { serializeListQuery } from '@/utils/listQuery'
import { handleApiError } from '@/utils/errorHandler'
import { logger } from '@/utils/logger'

usePageTitle()

const headerStore = useHeaderStore()
const permissionStore = usePermissionStore()
const canCreateOpportunity = computed(() => permissionStore.hasPermission('opportunity:create'))
const copyDialogOpen = ref(false)
const copySourceOpportunity = ref<Opportunity | null>(null)
const activeTab = ref<string>('all')
const displayMode = ref<ViewDisplayMode>('table')
const isMobile = useMobileViewport()
const effectiveDisplayMode = computed<ViewDisplayMode>(() => (isMobile.value ? 'table' : displayMode.value))
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const search = ref('')
const ownerOptions = ref<{ value: string; label: string }[]>([])

const tableLoading = ref(false)
const tableLoadingMore = ref(false)
const tableError = ref<FeedbackError | null>(null)
const tableItems = ref<BusinessJourneyListItem[]>([])
const tableRequestSequence = ref(0)
const tableHasSuccess = ref(false)
const pagination = reactive({ current: 1, pageSize: 20, total: 0 })

const boardLoading = ref(false)
const boardErrorMessage = ref('')
const board = ref<BusinessJourneyBoardResponse | null>(null)
const boardRequestSequence = ref(0)
const boardHasSuccess = ref(false)
const chartLoading = ref(false)
const chartErrorMessage = ref('')
const chart = ref<BusinessJourneyChartResponse | null>(null)
const chartRequestSequence = ref(0)
const chartHasSuccess = ref(false)
const segmentOpen = ref(false)
const segmentLoading = ref(false)
const segmentError = ref('')
const segmentLabel = ref('')
const segmentTotal = ref(0)
const segmentItems = ref<BusinessJourneyChartPreview[]>([])
const segmentRequestSequence = ref(0)
const selectedChartCard = ref<BusinessJourneyChartCard | null>(null)
const selectedChartSegment = ref<BusinessJourneyChartSegment | null>(null)
const selectedJourneyCustomerId = ref<string | null>(null)
const selectedJourneyCustomerName = ref<string | undefined>(undefined)
const selectedJourneyName = ref<string | undefined>(undefined)
const selectedJourneyId = ref<string | null>(null)
const journeyDetailVisible = ref(false)
let journeyDetailTrigger: HTMLElement | null = null
const selectedCustomerId = ref<string | null>(null)
const customerDetailVisible = ref(false)

const builtInFilters: Record<string, ListFilterCondition[]> = {
  all: [],
  active: [{ field: 'status', op: 'in', value: ['ACTIVE', 'WON'] }],
  completed: [{ field: 'status', op: 'eq', value: 'COMPLETED' }],
  lost: [{ field: 'status', op: 'eq', value: 'LOST' }],
  approval_rejected: [{ field: 'stage', op: 'eq', value: 'approval_rejected' }]
}

const builtInTabs = [
  { key: 'all', label: '全部旅程' },
  { key: 'active', label: '进行中' },
  { key: 'completed', label: '已完成' },
  { key: 'lost', label: '已流失' },
  { key: 'approval_rejected', label: '已驳回' }
]

const fields = computed(() =>
  createBusinessJourneyListFields(ownerOptions.value, {
    // 没有对应查看权限的人看不到这些金额（显示「-」），筛选、排序入口同样关闭；接口侧也会拒绝。
    contractView: permissionStore.hasAnyPermission(['contract:view:own', 'contract:view:all']),
    paymentView: permissionStore.hasAnyPermission(['payment:view:own', 'payment:view:all'])
  })
)
// 已保存的视图里没有新增的三个金额列时，展示时补在「商机金额」之后；不回写视图。
const tableColumns = computed<ViewPreferenceConfig['columns']>(() =>
  ensureBusinessJourneyMetricColumns(activeColumns.value)
)

// DataTable 在列配置对象变化时会把同一份列回显回来；回显不是用户修改，不写回 activeColumns，
// 否则视图应用期间的快照比较会把它当成一次字段配置修改。
function handleColumnConfigCurrentChange(config: ViewPreferenceConfig): void {
  if (config.columns === tableColumns.value) return
  activeColumns.value = config.columns
}
const requestTab = computed<BusinessJourneyTab>(() =>
  isCustomFilterViewTab(activeTab.value)
    ? 'all'
    : (activeTab.value as BusinessJourneyTab)
)

function projectionQuery(): {
  tab: BusinessJourneyTab
  search?: string
  filters: string
  sorts: string
} {
  const keyword = search.value.trim()
  return {
    tab: requestTab.value,
    ...(keyword === '' ? {} : { search: keyword }),
    ...serializeListQuery({ filters: activeFilters.value, sorts: activeSorts.value })
  }
}

function tableFailure(error: unknown): FeedbackError {
  logger.error('[BusinessJourneys]', '加载业务旅程列表失败', { error })
  return tableHasSuccess.value
    ? {
        title: '业务旅程列表刷新失败',
        description: '当前显示上次成功加载的数据，你可以重试。',
        kind: 'unknown',
        retryable: true,
        variant: 'error'
      }
    : {
        title: '业务旅程列表加载失败',
        description: '请检查网络连接后重试。',
        kind: 'unknown',
        retryable: true,
        variant: 'error'
      }
}

async function loadTable(options?: { append?: boolean }): Promise<boolean> {
  const append = options?.append === true
  const requestId = ++tableRequestSequence.value
  tableError.value = null
  if (append) {
    tableLoadingMore.value = true
  } else {
    tableLoading.value = true
    tableLoadingMore.value = false
  }
  try {
    const response = await dealJourneyApi.list({
      skip: (pagination.current - 1) * pagination.pageSize,
      limit: pagination.pageSize,
      ...projectionQuery()
    })
    if (requestId !== tableRequestSequence.value || effectiveDisplayMode.value !== 'table') return false
    if (append) {
      const seen = new Set(tableItems.value.map(item => item.public_id))
      tableItems.value = [...tableItems.value, ...response.items.filter(item => !seen.has(item.public_id))]
    } else {
      tableItems.value = response.items
    }
    pagination.total = response.total
    tableHasSuccess.value = true
    return true
  } catch (error) {
    if (requestId !== tableRequestSequence.value || effectiveDisplayMode.value !== 'table') return false
    if (append && pagination.current > 1) {
      pagination.current -= 1
    }
    tableError.value = tableFailure(error)
    return false
  } finally {
    if (requestId === tableRequestSequence.value) {
      tableLoading.value = false
      tableLoadingMore.value = false
    }
  }
}

async function loadBoard(): Promise<boolean> {
  const requestId = ++boardRequestSequence.value
  boardLoading.value = true
  boardErrorMessage.value = ''
  try {
    const response = await dealJourneyApi.getBoard(projectionQuery())
    if (requestId !== boardRequestSequence.value || effectiveDisplayMode.value !== 'board') return false
    board.value = response
    boardHasSuccess.value = true
    return true
  } catch (error) {
    if (requestId !== boardRequestSequence.value || effectiveDisplayMode.value !== 'board') return false
    logger.error('[BusinessJourneys]', '加载业务旅程看板失败', { error })
    boardErrorMessage.value = boardHasSuccess.value
      ? '旅程看板刷新失败，当前显示上次成功加载的数据'
      : '旅程看板加载失败，请重试'
    return false
  } finally {
    if (requestId === boardRequestSequence.value) boardLoading.value = false
  }
}

async function loadChart(): Promise<boolean> {
  const requestId = ++chartRequestSequence.value
  chartLoading.value = true
  chartErrorMessage.value = ''
  try {
    const response = await dealJourneyApi.getChart(projectionQuery())
    if (requestId !== chartRequestSequence.value || effectiveDisplayMode.value !== 'chart') return false
    chart.value = response
    chartHasSuccess.value = true
    return true
  } catch (error) {
    if (requestId !== chartRequestSequence.value || effectiveDisplayMode.value !== 'chart') return false
    logger.error('[BusinessJourneys]', '加载业务旅程图表失败', { error })
    chartErrorMessage.value = chartHasSuccess.value
      ? '旅程图表刷新失败，当前显示上次成功加载的数据'
      : '旅程图表加载失败，请重试'
    return false
  } finally {
    if (requestId === chartRequestSequence.value) chartLoading.value = false
  }
}

function invalidateInactiveProjection(nextMode: ViewDisplayMode): void {
  if (nextMode !== 'table') {
    tableRequestSequence.value += 1
    tableLoading.value = false
  }
  if (nextMode !== 'board') {
    boardRequestSequence.value += 1
    boardLoading.value = false
  }
  if (nextMode !== 'chart') {
    chartRequestSequence.value += 1
    chartLoading.value = false
    segmentRequestSequence.value += 1
    segmentOpen.value = false
  }
}

function refreshActiveProjection(): Promise<boolean> {
  if (effectiveDisplayMode.value === 'board') return loadBoard()
  if (effectiveDisplayMode.value === 'chart') return loadChart()
  return loadTable()
}


function rememberChartSegment(card: BusinessJourneyChartCard, segment: BusinessJourneyChartSegment): void {
  selectedChartCard.value = card
  selectedChartSegment.value = segment
  void openChartSegment(card, segment, false)
}

async function openChartSegment(card: BusinessJourneyChartCard, segment: BusinessJourneyChartSegment, append = false): Promise<void> {
  const requestId = ++segmentRequestSequence.value
  segmentOpen.value = true
  segmentLoading.value = true
  segmentError.value = ''
  if (!append) {
    segmentLabel.value = segment.label
    segmentTotal.value = segment.count
    segmentItems.value = []
  }
  const skip = append ? segmentItems.value.length : 0
  try {
    const response = await dealJourneyApi.getChartSegment({
      ...projectionQuery(),
      card: card.key,
      segment: segment.key,
      skip,
      limit: 10,
    })
    if (requestId !== segmentRequestSequence.value) return
    segmentLabel.value = response.label
    segmentTotal.value = response.total
    segmentItems.value = append ? [...segmentItems.value, ...response.items] : response.items
  } catch (error) {
    if (requestId !== segmentRequestSequence.value) return
    segmentError.value = '这一段旅程加载失败，请重试'
    logger.error('[BusinessJourneys]', '加载图表分段失败', { error })
  } finally {
    if (requestId === segmentRequestSequence.value) segmentLoading.value = false
  }
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'business-journeys.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeDisplayMode: displayMode,
  persistDisplayMode: false,
  builtInDisplayMode: 'table',
  getBuiltInPreset: tabKey => ({ filters: builtInFilters[tabKey] ?? [] }),
  refresh: refreshActiveProjection,
  onViewApplySuccess: tabKey => headerStore.setActiveTab(tabKey)
})

watch(effectiveDisplayMode, (nextMode, previousMode) => {
  if (nextMode !== previousMode) invalidateInactiveProjection(nextMode)
}, { flush: 'sync' })

watch(isMobile, (mobile) => {
  if (mobile && displayMode.value !== 'table' && tableItems.value.length === 0) {
    void loadTable()
  }
})
const allTabs = computed(() => customFilterViews.mergeTabs(builtInTabs))
const activeProjectionLoading = computed(() => (
  effectiveDisplayMode.value === 'table'
    ? tableLoading.value
    : effectiveDisplayMode.value === 'board'
      ? boardLoading.value
      : chartLoading.value
))

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actions: () => []
})

async function fetchOwnerOptions(): Promise<void> {
  try {
    const response = await dealJourneyApi.getOwnerFilterOptions()
    ownerOptions.value = response.data.map(owner => ({ value: owner.id, label: owner.name }))
  } catch (error) {
    logger.error('[BusinessJourneys]', '加载负责人筛选项失败', { error })
  }
}

async function handleDisplayModeChange(mode: ViewDisplayMode): Promise<void> {
  if (mode === displayMode.value) return
  displayMode.value = mode
  const projectionRefresh = refreshActiveProjection()
  await Promise.all([
    customFilterViews.updateActiveCustomViewConfig(),
    projectionRefresh,
  ])
}


function loadMoreChartSegment(): void {
  const card = selectedChartCard.value
  const segment = selectedChartSegment.value
  if (card === null || segment === null) return
  void openChartSegment(card, segment, true)
}


async function handleFilterApply(filters: ListFilterCondition[]): Promise<void> {
  activeFilters.value = filters
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  await refreshActiveProjection()
}

function handleFilterReset(): void {
  activeFilters.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshActiveProjection()
}

async function handleSortApply(sorts: ListSortCondition[]): Promise<void> {
  activeSorts.value = sorts
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  await refreshActiveProjection()
}

function handleSortReset(): void {
  activeSorts.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshActiveProjection()
}

function handleSearchApply(value: string): void {
  search.value = value.trim()
  pagination.current = 1
  void refreshActiveProjection()
}

function handleSearchClear(): void {
  search.value = ''
  pagination.current = 1
  void refreshActiveProjection()
}

function handleColumnConfigSave(config: ViewPreferenceConfig): void {
  activeColumns.value = config.columns
  void customFilterViews.saveActiveCustomViewColumns(config.columns)
}

function handleColumnConfigReset(): void {
  activeColumns.value = []
  void customFilterViews.saveActiveCustomViewColumns([])
}

function handlePageChange(page: number): void {
  pagination.current = page
  void loadTable()
}

function handlePageSizeChange(pageSize: number): void {
  pagination.pageSize = pageSize
  pagination.current = 1
  void loadTable()
}

function handleLoadMore(): void {
  if (!isMobile.value || tableLoading.value || tableLoadingMore.value || tableItems.value.length >= pagination.total) return
  pagination.current += 1
  void loadTable({ append: true })
}

function findCustomerName(customerId: string, journeyPublicId: string): string | undefined {
  const tableMatch = tableItems.value.find(item => item.customer_id === customerId && item.public_id === journeyPublicId)
  if (tableMatch !== undefined) return tableMatch.customer_name

  const boardMatch = board.value?.columns
    .flatMap(column => column.cards)
    .find(card => 'public_id' in card && card.customer_id === customerId && card.public_id === journeyPublicId)
  return boardMatch?.customer_name
}

function findJourneyName(customerId: string, journeyPublicId: string): string | undefined {
  const tableMatch = tableItems.value.find(item => item.customer_id === customerId && item.public_id === journeyPublicId)
  if (tableMatch !== undefined) return tableMatch.name

  return board.value?.columns
    .flatMap(column => column.cards)
    .find(card => card.customer_id === customerId && card.public_id === journeyPublicId)
    ?.journey_name
}

function handleRowClick(payload: { customerId: string; journeyPublicId: string }): void {
  journeyDetailTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
  selectedJourneyCustomerId.value = payload.customerId
  selectedJourneyCustomerName.value = findCustomerName(payload.customerId, payload.journeyPublicId)
  selectedJourneyName.value = findJourneyName(payload.customerId, payload.journeyPublicId)
  selectedJourneyId.value = payload.journeyPublicId
  journeyDetailVisible.value = true
}

function clearJourneyDetailSelection(): void {
  journeyDetailVisible.value = false
  selectedJourneyCustomerId.value = null
  selectedJourneyCustomerName.value = undefined
  selectedJourneyName.value = undefined
  selectedJourneyId.value = null
}

async function restoreJourneyTriggerFocus(): Promise<void> {
  const trigger = journeyDetailTrigger
  journeyDetailTrigger = null
  await nextTick()
  if (trigger?.isConnected === true) trigger.focus()
}

async function handleJourneyDetailVisibleChange(visible: boolean): Promise<void> {
  journeyDetailVisible.value = visible
  if (visible) return

  clearJourneyDetailSelection()
  if (customerDetailVisible.value) return
  await restoreJourneyTriggerFocus()
}

function handleViewCustomer(customerId: string): void {
  clearJourneyDetailSelection()
  selectedCustomerId.value = customerId
  customerDetailVisible.value = true
}

async function handleCustomerDetailVisibleChange(visible: boolean): Promise<void> {
  customerDetailVisible.value = visible
  if (visible) return

  selectedCustomerId.value = null
  await restoreJourneyTriggerFocus()
}

function refreshJourneyProjection(): void {
  void refreshActiveProjection()
}

async function handleCopyJourney(row: BusinessJourneyListItem): Promise<void> {
  if (!canCreateOpportunity.value || row.primary_opportunity === null) return
  try {
    copySourceOpportunity.value = await opportunityApi.getOpportunity(row.primary_opportunity.public_id)
    copyDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取商机详情')
  }
}

function handleCopyDialogOpenChange(open: boolean): void {
  copyDialogOpen.value = open
  if (!open) {
    copySourceOpportunity.value = null
  }
}

function handleCopySuccess(): void {
  copyDialogOpen.value = false
  copySourceOpportunity.value = null
  refreshJourneyProjection()
}

watchEffect(() => {
  const nextTab = headerStore.activeTab
  if (nextTab === '' || nextTab === activeTab.value) return
  pagination.current = 1
  if (customFilterViews.consumeFailedViewApply(nextTab)) {
    headerStore.activeTab = activeTab.value
    return
  }
  if (customFilterViews.applyCustomViewTab(nextTab)) return
  customFilterViews.applyBuiltInTab(nextTab)
  void refreshActiveProjection()
})

onMounted(() => {
  void fetchOwnerOptions()
  void customFilterViews.loadCustomViews()
  void loadTable()
})
</script>

<template>
  <div class="business-journeys-page box-border flex flex-col min-h-0 gap-3 md:gap-4 h-auto md:h-full overflow-visible md:overflow-hidden">
    <BusinessJourneyTableView
      :fields="fields"
      :data="tableItems"
      :total="pagination.total"
      :page="pagination.current"
      :page-size="pagination.pageSize"
      :loading="activeProjectionLoading"
      :load-error="effectiveDisplayMode === 'table' ? tableError : null"
      :filters="activeFilters"
      :sorts="activeSorts"
      :columns="tableColumns"
      :search="search"
      :display-mode="effectiveDisplayMode"
      :content-hidden="effectiveDisplayMode !== 'table'"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="tableLoadingMore"
      :view-apply-error="customFilterViews.applyError.value"
      :filter-view-save-loading="customFilterViews.saving.value"
      :view-save-loading="customFilterViews.saving.value"
      :can-copy-opportunity="canCreateOpportunity"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @retry="loadTable"
      @row-click="handleRowClick"
      @copy-row="handleCopyJourney"
      @load-more="handleLoadMore"
      @update:filters="activeFilters = $event"
      @filter-apply="handleFilterApply"
      @filter-reset="handleFilterReset"
      @update:sorts="activeSorts = $event"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @update:view-display-mode="handleDisplayModeChange"
      @save-current-view="customFilterViews.saveCurrentAsCustomView"
      @retry-view-apply="customFilterViews.retryViewApply"
      @update:search="search = $event"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
    >
      <template #toolbarLeft>
        <TopBarTabs
          :tabs="allTabs"
          :active-tab="activeTab"
          can-add-view
          @add-view="customFilterViews.createBlankCustomView"
          @change="headerStore.setActiveTab($event)"
        />
      </template>

      <template #tableTools>
        <TableToolbarButton
          icon-only
          tooltip="刷新"
          aria-label="刷新"
          :disabled="activeProjectionLoading"
          @click="refreshActiveProjection"
        >
          <RefreshCw
            class="size-4"
            :class="{ 'animate-spin motion-reduce:animate-none': activeProjectionLoading }"
            aria-hidden="true"
          />
        </TableToolbarButton>
      </template>

      <template v-if="effectiveDisplayMode === 'board'" #replacement>
        <BusinessJourneyBoardView
          :board="board"
          :loading="boardLoading"
          :error-message="boardErrorMessage"
          @retry="loadBoard"
          @row-click="handleRowClick"
        />
      </template>

      <template v-else-if="effectiveDisplayMode === 'chart'" #replacement>
        <BusinessJourneyChartView
          :chart="chart"
          :loading="chartLoading"
          :error-message="chartErrorMessage"
          :segment-open="segmentOpen"
          :segment-loading="segmentLoading"
          :segment-error="segmentError"
          :segment-label="segmentLabel"
          :segment-total="segmentTotal"
          :segment-items="segmentItems"
          @retry="loadChart"
          @open-segment="rememberChartSegment($event.card, $event.segment)"
          @load-more="loadMoreChartSegment"
          @update:segment-open="segmentOpen = $event"
          @open-journey="handleRowClick({ customerId: $event.customerId, journeyPublicId: $event.journeyPublicId })"
        />
      </template>
    </BusinessJourneyTableView>
  </div>

  <DealJourneyDetailSheet
    :customer-id="selectedJourneyCustomerId"
    :elevated="segmentOpen"
    :customer-name="selectedJourneyCustomerName"
    :journey-id="selectedJourneyId"
    :journey-name="selectedJourneyName"
    :visible="journeyDetailVisible"
    @update:visible="handleJourneyDetailVisibleChange"
    @refresh="refreshJourneyProjection"
    @view-customer="handleViewCustomer"
  />

  <CustomerDetailSheet
    :customer-id="selectedCustomerId"
    :visible="customerDetailVisible"
    @update:visible="handleCustomerDetailVisibleChange"
    @refresh="refreshJourneyProjection"
    @view-customer="handleViewCustomer"
  />

  <OpportunityFormDialog
    :open="copyDialogOpen"
    :copy-source="copySourceOpportunity"
    @update:open="handleCopyDialogOpenChange"
    @success="handleCopySuccess"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.business-journeys-page {
  padding: var(--page-padding);
}

@media (max-width: 900px) {
  .business-journeys-page {
    padding-bottom: calc(var(--page-padding) + var(--safe-bottom));
  }
}

@media (max-width: $bp-sm - 1) {
  .business-journeys-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
  }
}
</style>
