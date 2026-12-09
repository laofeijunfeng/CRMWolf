<script setup lang="ts">
/**
 * Opportunities.vue - 商机管理页面
 *
 * 基于 MASTER.md §6.6 布局架构：
 * - AppLayout 提供 TopBar（56px）
 * - 页面 padding: 24px
 * - gap: 24px（组件间距）
 *
 * 组件替换：
 * - ✅ TopBar 集成（useHeaderStore）
 * - ✅ ContextTabs 组件（Segmented Control 模式）
 * - ✅ ListFilterPopover 筛选
 * - ✅ DataTable 组件
 * - ✅ V2 Design Tokens
 * - ✅ Flexbox 高度管理
 */
import { ref, reactive, computed, onMounted, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { handleApiError } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, Eye, Pencil, Copy, ArrowRight, Trophy, XCircle, Trash2 } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import ListDisplayModeSwitcher from '@/components/crmwolf/ListDisplayModeSwitcher.vue'
import type { ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import { normalizeListChartDisplayMode, type ViewPreferenceConfig } from '@/api/viewPreference'
import { confirmDialog } from '@/utils/confirmDialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { opportunityApi, type Opportunity, type OpportunityChartParams, type OpportunityListParams, type OpportunityListResponse, type OwnerFilterOption, type OpportunityExportTab } from '@/api/opportunity'
import type { OpportunityChartBucket, OpportunityChartBucketOpportunities, OpportunityChartCard, OpportunityChartResponse } from '@/schemas/opportunity'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import procurementApi from '@/api/procurement'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { formatOpportunityModuleNames, formatOpportunityProductName, formatOpportunityProductSummary } from '@/utils/opportunityProduct'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { normalizePaginatedResponse } from '@/types/pagination'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { customerDetailRoute } from '@/utils/customerRoutes'
import { isOpportunityPublicId } from '@/utils/opportunityRoutes'
import type { FormSuccessPayload } from '@/types/actionOutcome'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import OpportunityWinDialog from '@/components/dialogs/OpportunityWinDialog.vue'
import OpportunityLoseDialog from '@/components/dialogs/OpportunityLoseDialog.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import OpportunityChartPage from '@/components/opportunity/OpportunityChartPage.vue'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'

interface OpportunityDetailSheetExpose {
  refresh: () => Promise<boolean>
}

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const router = useRouter()
const route = useRoute()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const headerStore = useHeaderStore()

// ==================== State ====================
const loading = ref(false)
const isMobile = useMobileViewport()
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<OpportunityListResponse[]>([])
const ownerFilterOptions = ref<OwnerFilterOption[]>([])
const displayMode = ref<'table' | 'chart'>('table')
const effectiveDisplayMode = computed<'table' | 'chart'>(() => (isMobile.value ? 'table' : displayMode.value))

watch(isMobile, (mobile) => {
  if (mobile && displayMode.value === 'chart' && tableData.value.length === 0) {
    void fetchOpportunities()
  }
})
const chart = ref<OpportunityChartResponse | null>(null)
const chartLoading = ref(false)
const chartError = ref('')
const chartBucket = ref<OpportunityChartBucketOpportunities | null>(null)
const chartBucketLoading = ref(false)
const chartBucketError = ref('')
const chartBucketResetToken = ref(0)
const chartBucketRequest = ref<{ card: OpportunityChartCard, bucket: OpportunityChartBucket } | null>(null)
let chartRequestId = 0
let chartBucketRequestId = 0
const CHART_PAGE_SIZE = 10


// 抽屉状态
const sheetVisible = ref(false)
const selectedOpportunityId = ref<string | null>(null)
const opportunityDetailSheetRef = ref<OpportunityDetailSheetExpose | null>(null)

// 新建商机弹窗状态
const opportunityDialogOpen = ref(false)

// 编辑商机弹窗状态
const editDialogOpen = ref(false)
const editingOpportunity = ref<Opportunity | null>(null)

// 复制商机弹窗状态
const copyDialogOpen = ref(false)
const copySourceOpportunity = ref<Opportunity | null>(null)

// 赢单弹窗
const winDialogOpen = ref(false)
const selectedOpportunityIdForWin = ref<string | null>(null)

// 输单弹窗
const loseDialogOpen = ref(false)
const selectedOpportunityIdForLose = ref<string | null>(null)
const deletingOpportunityIds = ref<Set<string>>(new Set())
const advancingOpportunityIds = ref<Set<string>>(new Set())

const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '所有商机' },
  { key: 'active', label: '跟进中' },
  { key: 'won', label: '已赢单' },
  { key: 'lost', label: '已输单' }
]

const tabLabel = (key: string): string => tabs.find((tab) => tab.key === key)?.label ?? '全部商机'

const activeTab = ref('all')
const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })

// ==================== 列表字段注册表 ====================
const opportunityStatusOptions = [
  { value: '0', label: '跟进中' },
  { value: '1', label: '已赢单' },
  { value: '2', label: '已输单' }
]
const licenseTypeOptions = [
  { value: 'SUBSCRIPTION', label: '订阅' },
  { value: 'PERPETUAL', label: '买断' }
]
const purchaseTypeOptions = [
  { value: 'NEW', label: '新购' },
  { value: 'RENEWAL', label: '续购' },
  { value: 'EXPANSION', label: '增购' }
]

const fields = computed<ListFieldDefinition[]>(() => {
  const catalog: ListFieldDefinition[] = [
    { key: 'public_id', label: '业务 ID', type: 'text', export: true },
    { key: 'opportunity_name', label: '商机名称', type: 'text', column: { width: '176px' }, filter: true, sort: true },
    { key: 'customer_name', label: '客户名称', type: 'text', column: { width: '138px' }, filter: true, sort: true },
    { key: 'product_name', label: '产品', type: 'text', column: false, filter: true, sort: true, export: true },
    {
      key: 'total_amount',
      label: '预计金额',
      type: 'number',
      column: { align: 'right', width: '136px' },
      filter: true,
      sort: true
    },
    { key: 'user_count', label: '用户数', type: 'number', column: false, filter: true, sort: true, export: true },
    {
      key: 'license_type',
      label: '授权模式',
      type: 'enum',
      options: licenseTypeOptions,
      column: false,
      filter: true,
      sort: true,
      export: true
    },
    {
      key: 'purchase_type',
      label: '采购类型',
      type: 'enum',
      options: purchaseTypeOptions,
      column: false,
      filter: true,
      sort: true,
      export: true
    },
    {
      key: 'stage',
      label: '销售阶段',
      type: 'text',
      column: { width: '100px' },
      filter: { apiKey: 'stage_name' },
      sort: { apiKey: 'stage_name' }
    },
    { key: 'win_probability', label: '赢率', type: 'number', column: false, filter: true, sort: true, export: true },
    {
      key: 'expected_closing_date',
      label: '预计成交日期',
      type: 'date',
      column: { width: '116px' },
      filter: true,
      sort: true
    },
    {
      key: 'status',
      label: '状态',
      type: 'enum',
      options: opportunityStatusOptions,
      column: { align: 'center', width: '108px' },
      filter: true,
      sort: true
    },
    {
      key: 'approval_phase',
      label: '审批',
      type: 'enum',
      options: [
        { value: 'draft', label: '草稿' },
        { value: 'pending_review', label: '审批中' },
        { value: 'approved', label: '已通过' },
        { value: 'rejected', label: '已驳回' }
      ],
      column: false,
      filter: true,
      sort: true,
      export: true
    },
    {
      key: 'owner',
      label: '负责人',
      type: 'enum',
      options: ownerFilterOptions.value.map((owner) => ({
        value: owner.id,
        label: owner.name
      })),
      column: { width: '116px' },
      filter: { apiKey: 'owner_id' },
      sort: { apiKey: 'owner_id' }
    },
    { key: 'created_time', label: '创建时间', type: 'date', column: false, filter: true, sort: true, export: true },
  ]
  return catalog
})

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const tabStatus = computed<number | null>(() => {
  if (activeTab.value === 'active') return 0
  if (activeTab.value === 'won') return 1
  if (activeTab.value === 'lost') return 2
  return null
})

const effectiveFilters = computed<ListFilterCondition[]>(() => (
  tabStatus.value === null
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status'])
))
watch(
  [tabStatus, search, effectiveFilters, activeSorts],
  () => {
    if (effectiveDisplayMode.value === 'chart' || chartBucketRequest.value !== null) closeOpportunityChartBucket()
  },
  { deep: true, flush: 'sync' },
)


// ==================== 权限 ====================
const canCreateOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:create')
)
const canEditAllOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:edit:all')
)
const canEditOwnOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:edit:own')
)
const canDeleteAllOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:delete:all')
)
const canDeleteOwnOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:delete:own')
)
const canLoseOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:lose')
)

const canExportOpportunities = computed(() =>
  permissionStore.hasPermission('opportunity:export')
)

interface OpportunityListExportContext {
  tab: OpportunityExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentOpportunityListContext = (): OpportunityListExportContext => ({
  tab: activeTab.value === 'active' || activeTab.value === 'won' || activeTab.value === 'lost' ? activeTab.value : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportOpportunityFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentOpportunityListContext()
    const payload: ListExportPayload<OpportunityExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return opportunityApi.exportOpportunities(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '商机列表',
    activeTab.value === 'all' ? '全部商机' : tabLabel(activeTab.value),
    new Date(),
  ),
})

type ApprovalPhaseLike = OpportunityListResponse['approval_phase'] | string | null | undefined

const normalizeApprovalPhase = (phase: ApprovalPhaseLike): string => {
  const normalized = String(phase ?? '').trim().toLowerCase()
  if (!normalized.includes('.')) return normalized
  const parts = normalized.split('.')
  const lastPart = parts[parts.length - 1]
  return lastPart === undefined || lastPart === '' ? normalized : lastPart
}

const isLockedApprovalPhase = (phase: ApprovalPhaseLike): boolean => {
  const normalized = normalizeApprovalPhase(phase)
  return normalized === 'pending_review' || normalized === 'pending' || normalized === 'approved'
}

// 行级权限检查函数
const canEditRow = (row: OpportunityListResponse): boolean => {
  if (canEditAllOpportunity.value) return true
  if (canEditOwnOpportunity.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canDeleteRow = (row: OpportunityListResponse): boolean => {
  if (isLockedApprovalPhase(row.approval_phase)) return false
  if (canDeleteAllOpportunity.value) return true
  if (canDeleteOwnOpportunity.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const isApprovalPending = (row: OpportunityListResponse): boolean => {
  const normalized = normalizeApprovalPhase(row.approval_phase)
  return normalized === 'pending_review' || normalized === 'pending'
}

const isApprovalApproved = (row: OpportunityListResponse): boolean => normalizeApprovalPhase(row.approval_phase) === 'approved'

const getOpportunityStageName = (row: OpportunityListResponse): string => {
  return row.current_stage_snapshot?.stage_name
    ?? row.stage?.stage_name
    ?? row.stage_info?.stage_name
    ?? row.stage_name
    ?? '-'
}

const getOpportunityModuleNames = (row: OpportunityListResponse): string =>
  formatOpportunityModuleNames(row)

const getOpportunityProductName = (row: OpportunityListResponse): string =>
  formatOpportunityProductName(row)

const getOpportunityProductSummary = (row: OpportunityListResponse): string =>
  formatOpportunityProductSummary(row)

const fetchOwnerFilterOptions = async (): Promise<void> => {
  try {
    const response = await opportunityApi.getOwnerFilterOptions()
    ownerFilterOptions.value = response.data
  } catch (error) {
    handleApiError(error, '获取负责人筛选项')
  }
}

// ==================== Methods ====================
const chartQuery = (): OpportunityChartParams => {
  const params: OpportunityChartParams = {
    status: tabStatus.value,
    ...serializeListQuery({ filters: effectiveFilters.value, sorts: activeSorts.value }),
  }
  const keyword = search.value.trim()
  if (keyword !== '') params.search = keyword
  return params
}

const fetchOpportunityChart = async (): Promise<boolean> => {
  const requestId = ++chartRequestId
  chartError.value = ''
  chartLoading.value = true
  try {
    const response = await opportunityApi.getOpportunityChart(chartQuery())
    if (requestId !== chartRequestId) return false
    chart.value = response
    return true
  } catch (error) {
    if (requestId !== chartRequestId) return false
    chartError.value = toFeedbackError(error, '商机图表').description || '商机图表加载失败，请重试'
    return false
  } finally {
    if (requestId === chartRequestId) chartLoading.value = false
  }
}

const loadOpportunityChartBucket = async (card: OpportunityChartCard, bucket: OpportunityChartBucket, append: boolean): Promise<void> => {
  const requestId = ++chartBucketRequestId
  chartBucketRequest.value = { card, bucket }
  chartBucketError.value = ''
  chartBucketLoading.value = true
  const skip = append ? (chartBucket.value?.opportunities.length ?? 0) : 0
  if (!append) chartBucket.value = null
  try {
    const response = await opportunityApi.getOpportunityChartBucket({
      ...chartQuery(),
      chart: card.key,
      bucket: bucket.key,
      skip,
      limit: CHART_PAGE_SIZE,
    })
    if (requestId !== chartBucketRequestId) return
    chartBucket.value = append && chartBucket.value !== null
      ? { ...response, opportunities: [...chartBucket.value.opportunities, ...response.opportunities] }
      : response
  } catch (error) {
    if (requestId !== chartBucketRequestId) return
    chartBucketError.value = toFeedbackError(error, '商机图表').description || '这一段商机加载失败，请重试'
  } finally {
    if (requestId === chartBucketRequestId) chartBucketLoading.value = false
  }
}

const openOpportunityChartBucket = (card: OpportunityChartCard, bucket: OpportunityChartBucket): Promise<void> => (
  loadOpportunityChartBucket(card, bucket, false)
)

const loadMoreOpportunityChartBucket = (): Promise<void> => {
  const request = chartBucketRequest.value
  if (request === null) return Promise.resolve()
  return loadOpportunityChartBucket(request.card, request.bucket, true)
}

const closeOpportunityChartBucket = (): void => {
  chartBucketRequestId += 1
  chartBucketResetToken.value += 1
  chartBucketRequest.value = null
  chartBucket.value = null
  chartBucketError.value = ''
  chartBucketLoading.value = false
}

const fetchOpportunities = async (options?: { append?: boolean }): Promise<boolean> => {
  const append = options?.append === true
  const requestId = ++listRequestId.value
  loadError.value = null
  if (append) {
    loadingMore.value = true
  } else {
    loading.value = true
    loadingMore.value = false
  }
  try {
    const params: OpportunityListParams = {
      skip: (pagination.current - 1) * pagination.pageSize,
      limit: pagination.pageSize,
      status: tabStatus.value,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters.value, sorts: activeSorts.value })
    }

    const response = await opportunityApi.getOpportunities(params)
    const normalized = normalizePaginatedResponse(response)
    if (requestId !== listRequestId.value) return false
    if (append) {
      const seen = new Set(tableData.value.map(item => item.id))
      tableData.value = [...tableData.value, ...normalized.items.filter(item => !seen.has(item.id))]
    } else {
      tableData.value = normalized.items
    }
    pagination.total = normalized.total
    return true
  } catch (error) {
    if (requestId !== listRequestId.value) return false
    if (append && pagination.current > 1) {
      pagination.current -= 1
    }
    loadError.value = toFeedbackError(error, '商机列表')
    return false
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

const refreshActiveOpportunityView = (): Promise<boolean> => {
  if (effectiveDisplayMode.value === 'chart') {
    closeOpportunityChartBucket()
    return fetchOpportunityChart()
  }
  return fetchOpportunities()
}

const handleDisplayModeChange = (mode: string): void => {
  if (mode !== 'table' && mode !== 'chart') return
  if (mode === displayMode.value) return
  displayMode.value = mode
  closeOpportunityChartBucket()
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshActiveOpportunityView()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'opportunities.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeDisplayMode: displayMode,
  normalizeDisplayMode: normalizeListChartDisplayMode,
  refresh: refreshActiveOpportunityView,
  onViewApplySuccess: (tabKey) => headerStore.setActiveTab(tabKey),
})
const allTabs = computed(() => customFilterViews.mergeTabs(tabs))
const customFilterViewSaving = computed(() => customFilterViews.saving.value)
const activeColumnPreferenceConfig = computed<ViewPreferenceConfig>(() => ({
  version: 1,
  columns: activeColumns.value,
}))
const columnPreferenceMode = computed<'default' | 'custom'>(() =>
  isCustomFilterViewTab(activeTab.value) ? 'custom' : 'default'
)

const refreshTableQuery = (): void => {
  void refreshActiveOpportunityView()
}

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  activeFilters.value = filters
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleReset = (): void => {
  activeFilters.value = []
  pagination.current = 1
  refreshTableQuery()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  pagination.current = 1
  refreshTableQuery()
}

const handleSearchClear = (): void => {
  search.value = ''
  pagination.current = 1
  refreshTableQuery()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleSortReset = (): void => {
  activeSorts.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleSaveCurrentView = async (): Promise<void> => {
  await customFilterViews.saveCurrentAsCustomView()
}

const handleColumnConfigSave = (config: ViewPreferenceConfig): void => {
  activeColumns.value = config.columns
  void customFilterViews.saveActiveCustomViewColumns(config.columns)
}

const handleColumnConfigReset = (): void => {
  activeColumns.value = []
  void customFilterViews.saveActiveCustomViewColumns([])
}

const handleColumnConfigCurrentChange = (config: ViewPreferenceConfig): void => {
  if (!isCustomFilterViewTab(activeTab.value)) {
    activeColumns.value = config.columns
  }
}

const handlePageChange = (page: number): void => {
  pagination.current = page
  if (effectiveDisplayMode.value === 'table') void fetchOpportunities()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  if (effectiveDisplayMode.value === 'table') void fetchOpportunities()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value || tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchOpportunities({ append: true })
}

const handleViewCustomer = (customerId: string): void => {
  router.push(customerDetailRoute(customerId))
}

// 打开商机详情抽屉
const openOpportunitySheet = (id: string): void => {
  selectedOpportunityId.value = id
  sheetVisible.value = true
}

const handleViewDetail = (row: OpportunityListResponse): void => {
  openOpportunitySheet(row.id)
}

const openOpportunityFromRoute = (): void => {
  const opportunityId = typeof route.query['opportunityId'] === 'string' ? route.query['opportunityId'] : ''
  if (isOpportunityPublicId(opportunityId)) {
    openOpportunitySheet(opportunityId)
  }
}

async function refreshOpportunityDetailIfOpen(opportunityId: string | null): Promise<boolean> {
  if (!sheetVisible.value || opportunityId === null || selectedOpportunityId.value !== opportunityId) return true
  return opportunityDetailSheetRef.value?.refresh() ?? false
}

function opportunityViewLabel(): string {
  return effectiveDisplayMode.value === 'chart' ? '商机图表' : '商机列表'
}

function getRefreshFailureDescription(viewRefreshed: boolean, detailRefreshed: boolean): string | undefined {
  const viewLabel = opportunityViewLabel()
  if (viewRefreshed && detailRefreshed) return undefined
  if (!viewRefreshed && !detailRefreshed) return `${viewLabel}和详情刷新失败，请稍后重试。`
  if (!viewRefreshed) return `${viewLabel}刷新失败，请稍后重试。`
  return '详情刷新失败，请稍后重试。'
}

function warnIfRefreshFailed(actionMessage: string, listRefreshed: boolean, detailRefreshed: boolean): void {
  const description = getRefreshFailureDescription(listRefreshed, detailRefreshed)
  if (description !== undefined) {
    toast.warning(`${actionMessage}，但${description}`)
  }
}

// 抽屉刷新后刷新列表
const handleSheetRefresh = async (): Promise<void> => {
  const refreshed = await refreshActiveOpportunityView()
  if (!refreshed) {
    toast.warning(`商机详情已更新，但${opportunityViewLabel()}刷新失败，请稍后重试。`)
  }
}

// 新建商机成功回调
const handleOpportunitySuccess = async (payload?: FormSuccessPayload): Promise<void> => {
  opportunityDialogOpen.value = false
  toast.success(payload?.operation === 'update' ? '商机更新成功' : '商机已创建并提交审批')
  const refreshed = await refreshActiveOpportunityView()
  if (!refreshed) {
    toast.warning(`商机已保存，但${opportunityViewLabel()}刷新失败，请稍后重试。`)
  }
}

// 编辑商机成功回调
const handleEditSuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  const editedOpportunityId = editingOpportunity.value?.id ?? null
  editDialogOpen.value = false
  editingOpportunity.value = null
  const refreshed = await refreshActiveOpportunityView()
  const detailRefreshed = await refreshOpportunityDetailIfOpen(editedOpportunityId)
  warnIfRefreshFailed('商机已保存', refreshed, detailRefreshed)
}

// 打开编辑商机弹窗
const openEditDialog = async (row: OpportunityListResponse): Promise<void> => {
  try {
    editingOpportunity.value = await opportunityApi.getOpportunity(row.id)
    editDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取商机详情')
  }
}

// 打开复制商机弹窗
const openCopyDialog = async (row: OpportunityListResponse): Promise<void> => {
  if (!canCreateOpportunity.value) return
  try {
    copySourceOpportunity.value = await opportunityApi.getOpportunity(row.id)
    copyDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取商机详情')
  }
}

const handleCopyDialogOpenChange = (open: boolean): void => {
  copyDialogOpen.value = open
  if (!open) {
    copySourceOpportunity.value = null
  }
}

const handleCopySuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  copyDialogOpen.value = false
  copySourceOpportunity.value = null
  const refreshed = await refreshActiveOpportunityView()
  warnIfRefreshFailed('商机已创建', refreshed, true)
}

const isOpportunityDeleting = (opportunityId: string): boolean => deletingOpportunityIds.value.has(opportunityId)

const handleDelete = async (record: OpportunityListResponse): Promise<void> => {
  if (isOpportunityDeleting(record.id)) return

  const confirmed = await confirmDialog(
    `确定删除商机“${record.opportunity_name}”吗？删除后该商机将从列表中移除，关联客户信息不会被删除。`,
    '删除商机',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingOpportunityIds.value = new Set(deletingOpportunityIds.value).add(record.id)
  try {
    await opportunityApi.deleteOpportunity(record.id)
    if (selectedOpportunityId.value === record.id) {
      sheetVisible.value = false
      selectedOpportunityId.value = null
    }
    const refreshed = await refreshActiveOpportunityView()
    toast.success(`商机“${record.opportunity_name}”已删除`, refreshed ? undefined : {
      description: `商机已删除，但${opportunityViewLabel()}刷新失败，请稍后重试。`,
    })
  } catch (error) {
    handleApiError(error, '删除商机')
  } finally {
    const nextIds = new Set(deletingOpportunityIds.value)
    nextIds.delete(record.id)
    deletingOpportunityIds.value = nextIds
  }
}

const handleAdvanceStage = async (record: OpportunityListResponse): Promise<void> => {
  if (advancingOpportunityIds.value.has(record.id)) return

  advancingOpportunityIds.value = new Set(advancingOpportunityIds.value).add(record.id)
  try {
    // 1. 获取可推进阶段
    const stages = await procurementApi.getOpportunityProcurementStages(record.id)

    if (stages.length === 0) {
      toast.warning('未配置采购阶段')
      return
    }

    // 2. 找到当前阶段
    const currentStage = stages.find(s => s.is_current)

    // 3. 新商机：设置起始阶段
    if (!currentStage) {
      const defaultStage = stages.find(s => s.is_default_start)
      if (!defaultStage) {
        toast.warning('未配置默认起始阶段')
        return
      }

      const confirmed = await confirmDialog(
        `确定将商机的起始阶段设置为「${defaultStage.stage_name}」？赢率将从 0% 变为 ${defaultStage.win_probability}%`,
        '设置起始阶段'
      )

      if (!confirmed) return

      await procurementApi.moveOpportunityStage(record.id, {
        stage_template_id: defaultStage.id
      })

      const refreshed = await refreshActiveOpportunityView()
      const detailRefreshed = await refreshOpportunityDetailIfOpen(record.id)
      const refreshFailure = getRefreshFailureDescription(refreshed, detailRefreshed)
      toast.success('起始阶段已设置', {
        description: refreshFailure !== undefined
          ? `阶段已写入为“${defaultStage.stage_name}”，但${refreshFailure}`
          : `当前阶段：${defaultStage.stage_name}`,
      })
      return
    }

    // 4. 找到下一阶段
    const nextStage = stages.find(s =>
      s.sort_order > currentStage.sort_order && !s.is_current
    )

    if (!nextStage) {
      toast.warning('已是最终阶段')
      return
    }

    // 5. 确认推进
    const confirmed = await confirmDialog(
      `确定将商机推进到「${nextStage.stage_name}」？赢率将从 ${currentStage.win_probability}% 变为 ${nextStage.win_probability}%`,
      '推进阶段'
    )

    if (!confirmed) return

    // 6. 执行推进
    await procurementApi.moveOpportunityStage(record.id, {
      stage_template_id: nextStage.id
    })

    const refreshed = await refreshActiveOpportunityView()
    const detailRefreshed = await refreshOpportunityDetailIfOpen(record.id)
    const refreshFailure = getRefreshFailureDescription(refreshed, detailRefreshed)
    toast.success('阶段已推进', {
      description: refreshFailure !== undefined
        ? `阶段已写入为“${nextStage.stage_name}”，但${refreshFailure}`
        : `当前阶段：${nextStage.stage_name}`,
    })
  } catch (error) {
    handleApiError(error, '推进阶段')
  } finally {
    const nextIds = new Set(advancingOpportunityIds.value)
    nextIds.delete(record.id)
    advancingOpportunityIds.value = nextIds
  }
}

const handleMarkAsWon = (record: OpportunityListResponse): void => {
  selectedOpportunityIdForWin.value = record.id
  winDialogOpen.value = true
}

const handleMarkAsLost = (record: OpportunityListResponse): void => {
  selectedOpportunityIdForLose.value = record.id
  loseDialogOpen.value = true
}

const handleWinSuccess = async (): Promise<void> => {
  const opportunityId = selectedOpportunityIdForWin.value
  winDialogOpen.value = false
  selectedOpportunityIdForWin.value = null
  const refreshed = await refreshActiveOpportunityView()
  const detailRefreshed = await refreshOpportunityDetailIfOpen(opportunityId)
  warnIfRefreshFailed('商机已标记为赢单', refreshed, detailRefreshed)
}

const handleLoseSuccess = async (): Promise<void> => {
  const opportunityId = selectedOpportunityIdForLose.value
  loseDialogOpen.value = false
  selectedOpportunityIdForLose.value = null
  const refreshed = await refreshActiveOpportunityView()
  const detailRefreshed = await refreshOpportunityDetailIfOpen(opportunityId)
  warnIfRefreshFailed('商机已标记为输单', refreshed, detailRefreshed)
}

// ==================== TableRowActions 配置 ====================
const getRowActions = (row: OpportunityListResponse): TableRowActionSet => ({
  primaryActions: [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      icon: Eye,
      handler: () => handleViewDetail(row)
    },
    {
      id: 'edit',
      label: '编辑',
      desktopPrimary: true,
      resultType: 'entity-updated',
      icon: Pencil,
      handler: () => openEditDialog(row),
      visible: canEditRow(row) && !isApprovalPending(row)
    },
    {
      id: 'advance-stage',
      label: '推进阶段',
      desktopPrimary: true,
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: ArrowRight,
      handler: () => handleAdvanceStage(row),
      disabled: advancingOpportunityIds.value.has(row.id),
      disabledReason: advancingOpportunityIds.value.has(row.id) ? '推进处理中' : undefined,
      visible: row.status === 0 && isApprovalApproved(row)
    }
  ],
  secondaryActions: [
    {
      id: 'copy',
      label: '复制商机',
      icon: Copy,
      handler: (): void => { void openCopyDialog(row) },
      visible: canCreateOpportunity.value
    },
    {
      id: 'win',
      label: '赢单',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: Trophy,
      handler: () => handleMarkAsWon(row),
      visible: row.status === 0 && isApprovalApproved(row)
    },
    {
      id: 'lose',
      label: '输单',
      risk: 'destructive',
      resultType: 'status-changed',
      icon: XCircle,
      handler: () => handleMarkAsLost(row),
      disabled: row.status === 1 && (row.loss_unavailable_reason?.trim() ?? '') !== '',
      disabledReason: row.status === 1 ? row.loss_unavailable_reason ?? undefined : undefined,
      visible: (row.status === 0 || row.status === 1)
        && isApprovalApproved(row)
        && canEditRow(row)
        && canLoseOpportunity.value
    },
    {
      id: 'delete',
      label: '删除',
      icon: Trash2,
      handler: (): void => { void handleDelete(row) },
      disabled: isOpportunityDeleting(row.id),
      disabledReason: isOpportunityDeleting(row.id) ? '删除处理中' : undefined,
      risk: 'destructive',
      resultType: 'entity-deleted',
      visible: canDeleteRow(row),
      destructive: true,
      separator: true
    }
  ]
})

// ==================== 格式化函数 ====================
const formatDate = (dateStr: string): string => {
  if (!dateStr) return '-'
  const date = new Date(dateStr)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const mapOpportunityStatus = (status: number): string => {
  const map: Record<number, 'active' | 'won' | 'lost'> = {
    0: 'active',
    1: 'won',
    2: 'lost'
  }
  return map[status] ?? String(status)
}

const getStageClass = (winProbability: number | undefined): string => {
  if (winProbability === undefined) return 'status-default'
  if (winProbability >= 80) return 'status-success'
  if (winProbability >= 50) return 'status-warning'
  return 'status-info'
}

const getApprovalPhaseText = (phase: string | undefined): string => {
  const map: Record<string, string> = {
    draft: '待提交',
    pending_review: '审批中',
    pending: '审批中',
    approved: '已通过',
    rejected: '已驳回'
  }
  const normalized = normalizeApprovalPhase(phase)
  return normalized === '' ? '-' : (map[normalized] ?? String(phase))
}

const getOpportunityTermsMeta = (row: OpportunityListResponse): string => {
  const licenseLabel = licenseTypeOptions.find((item) => item.value === row.license_type)?.label ?? ''
  const purchaseLabel = purchaseTypeOptions.find((item) => item.value === row.purchase_type)?.label ?? ''
  const usersLabel = row.user_count ? `${row.user_count}人` : ''
  return [licenseLabel, purchaseLabel, usersLabel].filter(Boolean).join(' · ')
}

const getOpportunityProductLine = (row: OpportunityListResponse): string => {
  const product = getOpportunityProductName(row)
  const modules = getOpportunityModuleNames(row)
  return [product && product !== '-' ? product : '', modules].filter(Boolean).join(' · ')
}

// ==================== Lifecycle ====================
onMounted(async () => {
  await Promise.all([
    refreshActiveOpportunityView(),
    fetchOwnerFilterOptions(),
    customFilterViews.loadCustomViews()
  ])
  openOpportunityFromRoute()
})

watch(
  () => route.query['opportunityId'],
  () => {
    openOpportunityFromRoute()
  }
)

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateOpportunity],
  actions: () => [
    {
      id: 'create-opportunity',
      label: '新建商机',
      icon: Plus,
      type: 'primary',
      handler: (): void => { opportunityDialogOpen.value = true },
      visible: canCreateOpportunity.value,
      ariaLabel: '新建商机'
    }
  ]
})

const handleTabChange = (key: string): void => {
  headerStore.setActiveTab(key)
}

// Watch activeTab changes from headerStore
watchEffect(() => {
  if (headerStore.activeTab && headerStore.activeTab !== activeTab.value) {
    pagination.current = 1
    if (customFilterViews.consumeFailedViewApply(headerStore.activeTab)) {
      headerStore.activeTab = activeTab.value
      return
    }
    if (customFilterViews.applyCustomViewTab(headerStore.activeTab)) {
      return
    }
    const restoredBuiltInState = customFilterViews.applyBuiltInTab(headerStore.activeTab)
    if (!restoredBuiltInState) {
      activeSorts.value = []
    }
    void refreshActiveOpportunityView()
  }
})

defineExpose({
  activeTab,
  activeFilters,
  activeSorts,
  displayMode,
  selectedOpportunityId,
  sheetVisible,
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="opportunities-page">
    <!-- DataTable -->
    <DataTable
      :export-enabled="canExportOpportunities"
      export-title="商机列表"
      :export-handler="exportOpportunityFields"
      :fields="fields"
      :data="tableData"
      :loading="loading"
      :load-error="loadError"
      :page="pagination.current"
      :page-size="pagination.pageSize"
      :total="pagination.total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      empty-title="暂无商机"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="opportunity_name"
      :get-row-label="(row) => `商机 ${row.opportunity_name || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="opportunity_name"
      mobile-subtitle-key="customer_name"
      mobile-status-key="status"
      :mobile-meta-keys="['stage', 'win_probability', 'owner']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @load-more="handleLoadMore"
      v-model:filters="activeFilters"
      v-model:sorts="activeSorts"
      view-key="opportunities.list"
      :view-display-mode="effectiveDisplayMode"
      :effective-filters="effectiveFilters"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      column-config-enabled
      :column-preference-config="activeColumnPreferenceConfig"
      :column-preference-mode="columnPreferenceMode"
      filter-view-save-enabled
      :filter-view-save-loading="customFilterViewSaving"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      v-model:search="search"
      search-enabled
      search-placeholder="搜索商机名称、客户、产品或阶段"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @row-click="handleViewDetail"
      @retry="refreshActiveOpportunityView"
    >
      <template #toolbarLeft>
        <TopBarTabs
          :tabs="allTabs"
          :active-tab="activeTab"
          can-add-view
          @add-view="customFilterViews.createBlankCustomView"
          @change="handleTabChange"
        />
      </template>
      <template v-if="!isMobile" #tableTools>
        <Button
          v-if="canCreateOpportunity"
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          @click="opportunityDialogOpen = true"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新增商机
        </Button>
        <span
          v-if="canCreateOpportunity"
          class="h-4 w-px mx-1 bg-border shrink-0"
          aria-hidden="true"
        />
        <ListDisplayModeSwitcher
          :model-value="displayMode"
          aria-label="商机展示"
          @update:model-value="handleDisplayModeChange"
        />
      </template>
      <template v-if="effectiveDisplayMode === 'chart'" #replacement>
        <OpportunityChartPage
          :chart="chart"
          :loading="chartLoading"
          :error="chartError"
          :bucket-opportunities="chartBucket"
          :bucket-loading="chartBucketLoading"
          :bucket-error="chartBucketError"
          :bucket-reset-token="chartBucketResetToken"
          @retry="refreshActiveOpportunityView"
          @retry-bucket="openOpportunityChartBucket"
          @open-opportunity="openOpportunitySheet"
          @view-bucket="openOpportunityChartBucket"
          @load-more="loadMoreOpportunityChartBucket"
          @close-bucket="closeOpportunityChartBucket"
        />
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card">
          <div class="crm-mobile-card__header">
            <MobileMonogram :name="row.opportunity_name || row.customer_name" />
            <div class="crm-mobile-card__heading">
              <div class="crm-mobile-card__title">
                {{ row.opportunity_name }}
              </div>
              <div class="crm-mobile-card__subline">
                <span>{{ row.customer_name || '-' }}</span>
                <span aria-hidden="true">·</span>
                <span>{{ getOpportunityStageName(row) }}</span>
              </div>
            </div>
            <MobileStatusDot
              :label="getStatusPresentation('opportunity', mapOpportunityStatus(row.status)).label"
              :tone="getStatusPresentation('opportunity', mapOpportunityStatus(row.status)).tone"
            />
          </div>

          <div class="crm-mobile-card__kpi">
            <AmountText class="crm-mobile-card__amount" :value="row.total_amount" size="lg" tone="primary" />
            <span class="crm-mobile-card__kpi-item crm-mobile-card__kpi-item--num">
              赢率 {{ row.win_probability !== undefined ? `${row.win_probability}%` : '-' }}
            </span>
            <span v-if="row.owner_info?.name" class="crm-mobile-card__kpi-item">
              负责人：{{ row.owner_info.name }}
            </span>
          </div>

          <div class="crm-mobile-card__footer">
            <div class="crm-mobile-card__meta">
              <span class="tabular-nums">预计 {{ formatDate(row.expected_closing_date) }}</span>
              <span v-if="getOpportunityProductSummary(row) !== '-'">{{ getOpportunityProductSummary(row) }}</span>
              <span v-if="getApprovalPhaseText(row.approval_phase) !== '-'">
                {{ getApprovalPhaseText(row.approval_phase) }}
              </span>
            </div>
            <Button
              v-if="row.customer_id"
              type="button"
              variant="outline"
              size="sm"
              class="crm-mobile-card__action"
              @click.stop="handleViewCustomer(row.customer_id)"
            >
              查看客户
            </Button>
          </div>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 商机名称（含产品与模块） -->
      <template #cell-opportunity_name="{ row }">
        <div class="data-table-stacked-cell">
          <span class="opportunity-name block min-w-0 max-w-full truncate" @click.stop="openOpportunitySheet(row.id)">
            {{ row.opportunity_name }}
          </span>
          <span
            v-if="getOpportunityProductLine(row)"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ getOpportunityProductLine(row) }}
          </span>
        </div>
      </template>

      <!-- 客户名称 -->
      <template #cell-customer_name="{ row }">
        <span class="link-text block min-w-0 max-w-full truncate" @click.stop="handleViewCustomer(row.customer_id)">
          {{ row.customer_name || '-' }}
        </span>
      </template>

      <!-- 预计金额（含授权模式、采购类型与用户数） -->
      <template #cell-total_amount="{ row }">
        <div class="data-table-stacked-cell">
          <AmountText :value="row.total_amount" tone="primary" />
          <span
            v-if="getOpportunityTermsMeta(row)"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ getOpportunityTermsMeta(row) }}
          </span>
        </div>
      </template>

      <!-- 预计成交日期 -->
      <template #cell-expected_closing_date="{ row }">
        <span class="tabular-nums">{{ formatDate(row.expected_closing_date) }}</span>
      </template>

      <!-- 销售阶段（含赢率） -->
      <template #cell-stage="{ row }">
        <div class="data-table-stacked-cell">
          <span :class="['status-badge w-fit', getStageClass(row.win_probability)]">
            {{ getOpportunityStageName(row) }}
          </span>
          <span
            v-if="row.win_probability !== undefined"
            class="text-caption tabular-nums text-muted-foreground"
          >
            赢率 {{ row.win_probability }}%
          </span>
        </div>
      </template>

      <!-- 负责人（含创建时间） -->
      <template #cell-owner="{ row }">
        <div class="data-table-stacked-cell">
          <PersonAvatar
            :name="row.owner_info?.name"
            :avatar-url="row.owner_info?.avatar_url"
            :seed="row.owner_info?.id ?? row.owner_id"
          />
          <span
            v-if="row.created_time"
            class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
          >
            {{ formatDate(row.created_time) }}
          </span>
        </div>
      </template>

      <!-- 状态（含审批状态） -->
      <template #cell-status="{ row }">
        <div class="data-table-stacked-cell">
          <StatusBadge :status="mapOpportunityStatus(row.status)" type="opportunity" />
          <span
            v-if="row.approval_phase"
            class="text-caption text-muted-foreground"
          >
            审批：{{ getApprovalPhaseText(row.approval_phase) }}
          </span>
        </div>
      </template>

      <!-- 操作 -->
    </DataTable>

    <!-- 商机详情抽屉 -->
    <OpportunityDetailSheet
      v-model:visible="sheetVisible"
      ref="opportunityDetailSheetRef"
      :opportunity-id="selectedOpportunityId"
      :elevated="chartBucket !== null"
      @refresh="handleSheetRefresh"
    />

    <!-- 新建商机弹窗 -->
    <OpportunityFormDialog
      :open="opportunityDialogOpen"
      :success-message="null"
      @update:open="opportunityDialogOpen = $event"
      @success="handleOpportunitySuccess"
    />

    <!-- 编辑商机弹窗 -->
    <OpportunityFormDialog
      :open="editDialogOpen"
      :opportunity="editingOpportunity"
      customer-locked
      :success-message="null"
      @update:open="editDialogOpen = $event"
      @success="handleEditSuccess"
    />

    <!-- 复制商机弹窗 -->
    <OpportunityFormDialog
      :open="copyDialogOpen"
      :copy-source="copySourceOpportunity"
      @update:open="handleCopyDialogOpenChange"
      @success="handleCopySuccess"
    />

    <!-- 赢单弹窗 -->
    <OpportunityWinDialog
      :opportunity-id="selectedOpportunityIdForWin"
      :open="winDialogOpen"
      @update:open="winDialogOpen = $event"
      @success="handleWinSuccess"
    />

    <!-- 输单弹窗 -->
    <OpportunityLoseDialog
      :opportunity-id="selectedOpportunityIdForLose"
      :open="loseDialogOpen"
      @update:open="loseDialogOpen = $event"
      @success="handleLoseSuccess"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.opportunities-page {
  padding: var(--page-padding) var(--page-padding) var(--page-padding);
  display: flex;
  flex-direction: column;
  gap: $space-6;
  min-height: 0;
  flex: 1;
}

@media (max-width: $bp-sm - 1) {
  .opportunities-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
    gap: $space-3;
  }
}

// 链接样式
.opportunity-name {
  color: hsl(var(--foreground));
  font-weight: 600;
  cursor: pointer;
}

.link-text {
  color: hsl(var(--brand));
  font-weight: 500;
  cursor: pointer;

  &:hover {
    color: hsl(var(--brand));
  }
}

.opportunity-product-cell {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.opportunity-product-name {
  min-width: 0;
  overflow-wrap: anywhere;
}

.opportunity-product-modules {
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: 1.4;
  color: hsl(var(--muted-foreground));
  overflow-wrap: anywhere;
}

</style>
