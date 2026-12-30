<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch, watchEffect } from 'vue'
import { useRoute, type LocationQueryValue } from 'vue-router'
import { RefreshCw } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import type { SummaryMetric, ViewDisplayMode, ViewPreferenceConfig } from '@/api/viewPreference'
import { dealJourneyApi, type BusinessJourneyTab } from '@/api/dealJourney'
import { opportunityApi, type Opportunity } from '@/api/opportunity'
import BusinessJourneyBoardView from '@/components/business-journey/BusinessJourneyBoardView.vue'
import { BatchActionBar, TableToolbarButton, TopBarTabs, type BatchActionBarItem } from '@/components/crmwolf'
import BusinessJourneyTableView from '@/components/business-journey/BusinessJourneyTableView.vue'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import { createBusinessJourneyListFields } from '@/components/business-journey/businessJourneyListFields'
import { ensureBusinessJourneyMetricColumns } from '@/components/business-journey/businessJourneyMetrics'
import { projectListFieldCatalog } from '@/components/crmwolf/listFieldCatalog'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type {
  BusinessJourneyBoardResponse,
  BusinessJourneyListItem
} from '@/schemas/dealJourney'
import { useHeaderStore } from '@/stores/header'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import type { FeedbackError } from '@/types/feedback'
import { serializeListQuery } from '@/utils/listQuery'
import { handleApiError } from '@/utils/errorHandler'
import { logger } from '@/utils/logger'
import { isCustomerPublicId } from '@/utils/customerRoutes'
import { isDealJourneyPublicId } from '@/utils/dealJourney'
import { BATCH_ACTION_MAX_ITEMS } from '@/schemas/batchAction'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'

usePageTitle()

const headerStore = useHeaderStore()
const route = useRoute()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const canCreateOpportunity = computed(() => permissionStore.hasPermission('opportunity:create'))
const canViewAllBusinessJourneys = computed(() =>
  permissionStore.hasAnyPermission(['opportunity:view:all', 'customer:view:all']),
)
const copyDialogOpen = ref(false)
const copySourceOpportunity = ref<Opportunity | null>(null)
const activeTab = ref<string>('all')
const displayMode = ref<ViewDisplayMode>('table')
const isMobile = useMobileViewport()
const effectiveDisplayMode = computed<ViewDisplayMode>(() => (isMobile.value ? 'table' : displayMode.value))
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
const search = ref('')
const ownerOptions = ref<{ value: string; label: string }[]>([])

const tableLoading = ref(false)
const tableLoadingMore = ref(false)
const tableError = ref<FeedbackError | null>(null)
const tableItems = ref<BusinessJourneyListItem[]>([])
const tableRequestSequence = ref(0)
const tableHasSuccess = ref(false)
const pagination = reactive({ current: 1, pageSize: 20, total: 0 })

const selectedJourneyIds = ref<(string | number)[]>([])
const addToCampaignDialogOpen = ref(false)
const canBatchSelectJourneys = computed<boolean>(
  () => !isMobile.value && effectiveDisplayMode.value === 'table',
)
const selectedJourneys = computed<BusinessJourneyListItem[]>(() => {
  const selectedSet = new Set(selectedJourneyIds.value.map(String))
  return tableItems.value.filter(item => selectedSet.has(item.public_id))
})
const clearSelectedJourneys = (): void => {
  selectedJourneyIds.value = []
}
const journeyBatchBarActions = computed<BatchActionBarItem[]>(() => [
  { key: 'campaign', label: '+ 加入专题清单', variant: 'primary' },
])
const handleJourneyBatchAction = (key: string): void => {
  if (selectedJourneys.value.length === 0) return
  if (key === 'campaign') {
    addToCampaignDialogOpen.value = true
  }
}
const handleJourneySelectionLimitExceeded = (): void => {
  toast.warning('单次批量操作上限 50 条，请分批处理')
}
watch(
  () => [effectiveDisplayMode.value, activeTab.value, isMobile.value] as const,
  () => {
    clearSelectedJourneys()
  },
)

const boardLoading = ref(false)
const boardErrorMessage = ref('')
const board = ref<BusinessJourneyBoardResponse | null>(null)
const boardRequestSequence = ref(0)
const boardHasSuccess = ref(false)
const selectedJourneyCustomerId = ref<string | null>(null)
const selectedJourneyCustomerName = ref<string | undefined>(undefined)
const selectedJourneyName = ref<string | undefined>(undefined)
const selectedJourneyId = ref<string | null>(null)
let routeJourneyRequestSequence = 0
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
const projectedFields = computed(() => projectListFieldCatalog(fields.value))
const filterFields = computed(() => projectedFields.value.filterFields)
const sortFields = computed(() => projectedFields.value.sortFields)
const columnPreferenceMode = computed<'default' | 'custom'>(() =>
  isCustomFilterViewTab(activeTab.value) ? 'custom' : 'default'
)
// 已保存的视图里没有新增的三个金额列时，展示时补在「商机金额」之后；不回写视图。
const tableColumns = computed<ViewPreferenceConfig['columns']>(() =>
  ensureBusinessJourneyMetricColumns(activeColumns.value)
)

// DataTable 在列配置对象变化时会把同一份列回显回来；回显不是用户修改，不写回 activeColumns，
// 否则视图应用期间的快照比较会把它当成一次字段配置修改。
function handleColumnConfigCurrentChange(config: ViewPreferenceConfig): void {
  if (isCustomFilterViewTab(activeTab.value)) return
  if (config.columns !== tableColumns.value) {
    activeColumns.value = config.columns
  }
  activeSummaries.value = { ...(config.summaries ?? {}) }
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
      if (selectedJourneyIds.value.length > 0) {
        const visibleIds = new Set(response.items.map(item => item.public_id))
        selectedJourneyIds.value = selectedJourneyIds.value.filter(id => visibleIds.has(String(id)))
      }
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


function invalidateInactiveProjection(nextMode: ViewDisplayMode): void {
  if (nextMode !== 'table') {
    tableRequestSequence.value += 1
    tableLoading.value = false
  }
  if (nextMode !== 'board') {
    boardRequestSequence.value += 1
    boardLoading.value = false
  }
}

const listSummaryEnabled = computed(() => effectiveDisplayMode.value === 'table')
const listSummary = useListSummary({
  resource: 'business_journeys',
  enabled: listSummaryEnabled,
  getRequest: () => ({
    tab: requestTab.value,
    search: search.value.trim() || null,
    filters: activeFilters.value,
  }),
})

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'amount', label: '商机金额合计', metric: 'sum', compact: true },
  { apiKey: 'contract_amount', label: '合同金额合计', metric: 'sum', compact: true },
  { apiKey: 'cumulative_progress_percent', label: '平均累计进度', metric: 'avg' },
]

function refreshActiveProjection(options?: { forceSummary?: boolean }): Promise<boolean> {
  if (effectiveDisplayMode.value === 'board') return loadBoard()
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return loadTable()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'business-journeys.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeSummaries,
  activeDisplayMode: displayMode,
  persistDisplayMode: false,
  builtInDisplayMode: 'table',
  defaultBuiltInTabKey: 'all',
  filterFields,
  sortFields,
  sanitizeTeamViewFilters: (filters) => sanitizeTeamViewFiltersByPermission(filters, {
    fields: fields.value,
    hasViewAll: canViewAllBusinessJourneys.value,
    currentUserId: userStore.userInfo?.id,
    ownerFieldKey: 'owner_id',
  }),
  getBuiltInPreset: tabKey => ({ filters: builtInFilters[tabKey] ?? [] }),
  refresh: refreshActiveProjection,
  onViewApplySuccess: tabKey => headerStore.setActiveTab(tabKey)
})

watch(effectiveDisplayMode, (nextMode, previousMode) => {
  if (nextMode !== previousMode) {
    invalidateInactiveProjection(nextMode)
    if (nextMode === 'table') {
      void listSummary.refresh()
    }
  }
}, { flush: 'sync' })
watch(isMobile, (mobile) => {
  if (mobile && displayMode.value !== 'table' && tableItems.value.length === 0) {
    void loadTable()
  }
})
const allTabs = computed(() => customFilterViews.mergeTabs(builtInTabs))
const activeProjectionLoading = computed(() => (
  effectiveDisplayMode.value === 'table' ? tableLoading.value : boardLoading.value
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



async function handleFilterApply(filters: ListFilterCondition[]): Promise<void> {
  activeFilters.value = filters
  pagination.current = 1
  clearSelectedJourneys()
  await customFilterViews.updateActiveCustomViewConfig()
  await refreshActiveProjection()
}

function handleFilterReset(): void {
  activeFilters.value = []
  pagination.current = 1
  clearSelectedJourneys()
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshActiveProjection()
}

async function handleSortApply(sorts: ListSortCondition[]): Promise<void> {
  activeSorts.value = sorts
  pagination.current = 1
  clearSelectedJourneys()
  await customFilterViews.updateActiveCustomViewConfig()
  await refreshActiveProjection()
}

function handleSortReset(): void {
  activeSorts.value = []
  pagination.current = 1
  clearSelectedJourneys()
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshActiveProjection()
}

function handleSearchApply(value: string): void {
  search.value = value.trim()
  pagination.current = 1
  clearSelectedJourneys()
  void refreshActiveProjection()
}

function handleSearchClear(): void {
  search.value = ''
  pagination.current = 1
  clearSelectedJourneys()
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

function handleSummaryChange(summaries: Record<string, SummaryMetric>): void {
  if (isCustomFilterViewTab(activeTab.value)) {
    void customFilterViews.saveActiveCustomViewSummaries(summaries)
  } else {
    activeSummaries.value = { ...summaries }
  }
}

function handleTableRetry(): void {
  void refreshActiveProjection({ forceSummary: true })
}
function handlePageChange(page: number): void {
  pagination.current = page
  clearSelectedJourneys()
  void loadTable()
}

function handlePageSizeChange(pageSize: number): void {
  pagination.pageSize = pageSize
  pagination.current = 1
  clearSelectedJourneys()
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
  routeJourneyRequestSequence += 1
  selectedJourneyCustomerId.value = payload.customerId
  selectedJourneyCustomerName.value = findCustomerName(payload.customerId, payload.journeyPublicId)
  selectedJourneyName.value = findJourneyName(payload.customerId, payload.journeyPublicId)
  selectedJourneyId.value = payload.journeyPublicId
  journeyDetailVisible.value = true
}

function clearJourneyDetailSelection(): void {
  journeyDetailVisible.value = false
  routeJourneyRequestSequence += 1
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

function firstQueryValue(value: LocationQueryValue | LocationQueryValue[] | undefined): string {
  if (typeof value === 'string') return value.trim()
  if (Array.isArray(value)) {
    const first = value[0]
    return typeof first === 'string' ? first.trim() : ''
  }
  return ''
}

async function resolveRouteJourneyContext(
  journeyPublicId: string,
  queryCustomerId: string,
): Promise<{ customerId: string; customerName?: string | undefined; journeyName?: string | undefined } | null> {
  if (isCustomerPublicId(queryCustomerId)) {
    return {
      customerId: queryCustomerId,
      customerName: findCustomerName(queryCustomerId, journeyPublicId),
      journeyName: findJourneyName(queryCustomerId, journeyPublicId),
    }
  }

  const tableMatch = tableItems.value.find(item => item.public_id === journeyPublicId)
  if (tableMatch !== undefined && isCustomerPublicId(tableMatch.customer_id)) {
    return {
      customerId: tableMatch.customer_id,
      customerName: tableMatch.customer_name,
      journeyName: tableMatch.name,
    }
  }

  const boardMatch = board.value?.columns
    .flatMap(column => column.cards)
    .find(card => card.public_id === journeyPublicId)
  if (boardMatch !== undefined && isCustomerPublicId(boardMatch.customer_id)) {
    return {
      customerId: boardMatch.customer_id,
      customerName: boardMatch.customer_name,
      journeyName: boardMatch.journey_name,
    }
  }

  try {
    const detail = await dealJourneyApi.getDetail(journeyPublicId)
    const customerId = detail.primary_opportunity?.customer_id ?? ''
    if (!isCustomerPublicId(customerId)) return null
    return {
      customerId,
      customerName: detail.primary_opportunity?.customer_info?.account_name
        ?? detail.primary_opportunity?.customer_name,
      journeyName: detail.journey.name,
    }
  } catch (error) {
    logger.warn('[BusinessJourneys]', '根据路由参数加载业务旅程详情失败', { journeyPublicId, error })
    return null
  }
}

async function openJourneyFromRoute(): Promise<void> {
  const journeyId = firstQueryValue(route.query['journeyId'])
  if (!isDealJourneyPublicId(journeyId)) return

  const requestId = ++routeJourneyRequestSequence
  const queryCustomerId = firstQueryValue(route.query['customerId'])

  const resolved = await resolveRouteJourneyContext(journeyId, queryCustomerId)
  if (requestId !== routeJourneyRequestSequence || resolved === null) return

  selectedJourneyCustomerId.value = resolved.customerId
  selectedJourneyCustomerName.value = resolved.customerName
  selectedJourneyName.value = resolved.journeyName
  selectedJourneyId.value = journeyId
  journeyDetailVisible.value = true
}

watch(
  () => [route.query['journeyId'], route.query['customerId']] as const,
  () => {
    void openJourneyFromRoute()
  },
  { immediate: true },
)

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
  void refreshActiveProjection({ forceSummary: true })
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
  void refreshActiveProjection()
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
      :column-preference-mode="columnPreferenceMode"
      :search="search"
      :display-mode="effectiveDisplayMode"
      :content-hidden="effectiveDisplayMode !== 'table'"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="tableLoadingMore"
      :view-apply-error="customFilterViews.applyError.value"
      :filter-view-save-loading="customFilterViews.saving.value"
      :view-save-loading="customFilterViews.saving.value"
      :can-copy-opportunity="canCreateOpportunity"
      :active-view-scope="customFilterViews.activeViewScope.value"
      :active-view-name="customFilterViews.activeViewName.value"
      :can-manage-team-view="customFilterViews.canManageTeamView.value"
      :team-view-dirty="customFilterViews.isTeamViewDirty.value"
      :team-view-dirty-summary="customFilterViews.teamViewDirtySummary.value"
      :update-team-view-loading="customFilterViews.updatingTeamView.value"
      :summary-enabled="effectiveDisplayMode === 'table'"
      :summary-data="listSummary.data.value"
      :summary-loading="listSummary.loading.value"
      :summary-error="listSummary.error.value"
      :summary-preferences="isCustomFilterViewTab(activeTab) ? activeSummaries : undefined"
      summary-unit="条"
      :mobile-summary-metrics="mobileSummaryMetrics"
      :selectable="canBatchSelectJourneys"
      v-model:selected-row-keys="selectedJourneyIds"
      :max-selected-count="BATCH_ACTION_MAX_ITEMS"
      @selection-limit-exceeded="handleJourneySelectionLimitExceeded"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @retry="handleTableRetry"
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
      @update-team-view="void customFilterViews.updateActiveTeamViewConfig()"
      @restore-team-view="void customFilterViews.restoreTeamViewOriginal()"
      @save-personal-view="void customFilterViews.saveTeamViewAsPersonal()"
      @summary-retry="void listSummary.retry()"
      @summary-change="handleSummaryChange"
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
          @click="refreshActiveProjection({ forceSummary: true })"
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

      <template v-if="canBatchSelectJourneys" #batch-bar>
        <BatchActionBar
          :selected-count="selectedJourneys.length"
          entity-label="个业务旅程"
          :actions="journeyBatchBarActions"
          @action="handleJourneyBatchAction"
          @clear="clearSelectedJourneys"
        />
      </template>
    </BusinessJourneyTableView>
  </div>

  <DealJourneyDetailSheet
    :customer-id="selectedJourneyCustomerId"
    :elevated="false"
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

  <AddToCampaignDialog
    v-model:open="addToCampaignDialogOpen"
    entity-type="DEAL_JOURNEY"
    :entity-ids="selectedJourneys.map(item => item.public_id)"
    @added="clearSelectedJourneys()"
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
