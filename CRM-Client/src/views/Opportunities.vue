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
import { AmountText, BatchActionBar, DataTable, InlineEditCell, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs, type BatchActionBarItem, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { confirmDialog } from '@/utils/confirmDialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { opportunityApi, type Opportunity, type OpportunityListParams, type OpportunityListResponse, type OpportunityUpdate, type OwnerFilterOption, type OpportunityExportTab, type PurchaseType } from '@/api/opportunity'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import procurementApi from '@/api/procurement'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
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
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { BATCH_ACTION_MAX_ITEMS } from '@/schemas/batchAction'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'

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

const selectedOpportunityIds = ref<(string | number)[]>([])
const addToCampaignDialogOpen = ref(false)
const selectedOpportunities = computed<OpportunityListResponse[]>(() => {
  const selectedSet = new Set(selectedOpportunityIds.value.map(String))
  return tableData.value.filter((item) => selectedSet.has(String(item.id)))
})
const clearSelectedOpportunities = (): void => {
  selectedOpportunityIds.value = []
}
const opportunityBatchBarActions = computed<BatchActionBarItem[]>(() => [
  { key: 'campaign', label: '+ 加入专题清单', variant: 'primary' },
])
const handleOpportunityBatchAction = (key: string): void => {
  if (selectedOpportunities.value.length === 0) return
  if (key === 'campaign') {
    addToCampaignDialogOpen.value = true
  }
}
const handleOpportunitySelectionLimitExceeded = (): void => {
  toast.warning('单次批量操作上限 50 条，请分批处理')
}

// 抽屉状态
const sheetVisible = ref(false)
const selectedOpportunityId = ref<string | null>(null)
const targetDiscussionId = ref<string | null>(null)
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
  clearSelectedOpportunities()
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
    { key: 'public_id', label: '业务 ID', type: 'text', export: true, summary: false },
    { key: 'opportunity_name', label: '商机名称', type: 'text', column: { width: '176px' }, filter: true, sort: true, summary: { kind: 'text', defaultMetric: 'none' } },
    { key: 'customer_name', label: '客户名称', type: 'text', column: { width: '138px' }, filter: true, sort: true, summary: { kind: 'text', defaultMetric: 'none' } },
    { key: 'product_name', label: '产品', type: 'text', column: false, filter: true, sort: true, export: true, summary: { kind: 'text', defaultMetric: 'none' } },
    {
      key: 'total_amount',
      label: '预计金额',
      type: 'number',
      column: { align: 'right', width: '164px', inlineEditable: true },
      filter: true,
      sort: true,
      summary: { kind: 'currency', defaultMetric: 'sum' }
    },
    {
      key: 'user_count',
      label: '用户数',
      type: 'number',
      column: { align: 'right', width: '92px', inlineEditable: true },
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'number', defaultMetric: 'avg' }
    },
    {
      key: 'license_type',
      label: '授权模式',
      type: 'enum',
      options: licenseTypeOptions,
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'enum', defaultMetric: 'none' }
    },
    {
      key: 'purchase_type',
      label: '采购类型',
      type: 'enum',
      options: purchaseTypeOptions,
      column: { width: '96px', inlineEditable: true },
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'enum', defaultMetric: 'none' }
    },
    {
      key: 'stage',
      label: '销售阶段',
      type: 'text',
      column: { width: '100px' },
      filter: { apiKey: 'stage_name' },
      sort: { apiKey: 'stage_name' },
      summary: { apiKey: 'stage_name', kind: 'text', defaultMetric: 'none' }
    },
    {
      key: 'win_probability',
      label: '赢率',
      type: 'number',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'percent', defaultMetric: 'avg' }
    },
    {
      key: 'expected_closing_date',
      label: '预计成交日期',
      type: 'date',
      column: { width: '124px', inlineEditable: true },
      filter: true,
      sort: true,
      summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true }
    },
    {
      key: 'status',
      label: '状态',
      type: 'enum',
      options: opportunityStatusOptions,
      column: { align: 'center', width: '108px' },
      filter: true,
      sort: true,
      summary: { kind: 'enum', defaultMetric: 'none' }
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
      export: true,
      summary: { kind: 'enum', defaultMetric: 'none' }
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
      sort: { apiKey: 'owner_id' },
      summary: { apiKey: 'owner_id', kind: 'enum', defaultMetric: 'none' }
    },
    {
      key: 'created_time',
      label: '创建时间',
      type: 'date',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'date', defaultMetric: 'none' }
    },
  ]
  return catalog
})

const projectedFields = computed(() => projectListFieldCatalog(fields.value))
const filterFields = computed(() => projectedFields.value.filterFields)
const sortFields = computed(() => projectedFields.value.sortFields)

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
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


// ==================== 权限 ====================
const canViewAllOpportunity = computed(() =>
  permissionStore.hasPermission('opportunity:view:all')
)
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

const getOpportunityInlineGuard = (row: OpportunityListResponse): { editable: boolean; locked: boolean; reason: string } => {
  if (!canEditRow(row)) {
    return { editable: false, locked: false, reason: '仅商机负责人或管理员可编辑' }
  }
  if (isApprovalPending(row)) {
    return { editable: false, locked: true, reason: '审批中的商机暂不支持行内修改' }
  }
  if (row.status === 1) {
    return { editable: false, locked: false, reason: '已赢单商机暂不支持行内修改' }
  }
  if (row.status === 2) {
    return { editable: false, locked: false, reason: '已输单商机暂不支持行内修改' }
  }
  return { editable: true, locked: false, reason: '' }
}

const PURCHASE_TYPE_LABELS: Record<string, string> = {
  NEW: '新购',
  RENEWAL: '续购',
  EXPANSION: '增购',
}

const handleInlineUpdateOpportunity = async (
  row: OpportunityListResponse,
  patch: OpportunityUpdate,
): Promise<void> => {
  const updated = await opportunityApi.updateOpportunity(row.id, {
    ...patch,
    expected_version: row.version,
  })
  const index = tableData.value.findIndex((item) => item.id === row.id)
  if (index >= 0) {
    const current = tableData.value[index]
    if (current !== undefined) {
      tableData.value[index] = {
        ...current,
        total_amount: updated.total_amount,
        user_count: updated.user_count,
        unit_price: updated.unit_price,
        purchase_type: updated.purchase_type,
        expected_closing_date: updated.expected_closing_date,
        version: updated.version,
        last_modified_time: updated.updated_time || current.last_modified_time,
      }
    }
  }
  void refreshOpportunityDetailIfOpen(row.id)
  void listSummary.refresh({ force: true })
}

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
      if (selectedOpportunityIds.value.length > 0) {
        const visibleIds = new Set(normalized.items.map((item) => String(item.id)))
        selectedOpportunityIds.value = selectedOpportunityIds.value.filter((id) => visibleIds.has(String(id)))
      }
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

const resolveSummaryTab = (): OpportunityExportTab => (
  activeTab.value === 'active' || activeTab.value === 'won' || activeTab.value === 'lost'
    ? activeTab.value
    : 'all'
)

const listSummary = useListSummary({
  resource: 'opportunities',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: effectiveFilters.value,
  }),
})

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'total_amount', label: '预计金额合计', metric: 'sum', compact: true },
  { apiKey: 'win_probability', label: '平均赢率', metric: 'avg' },
  { apiKey: 'expected_closing_date', label: '未填日期', metric: 'empty_count', unit: '单', warnWhenPositive: true },
]

const refreshActiveOpportunityView = (options?: { forceSummary?: boolean }): Promise<boolean> => {
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return fetchOpportunities()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'opportunities.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeSummaries,
  defaultBuiltInTabKey: 'all',
  filterFields,
  sortFields,
  sanitizeTeamViewFilters: (filters) => sanitizeTeamViewFiltersByPermission(filters, {
    fields: fields.value,
    hasViewAll: canViewAllOpportunity.value,
    currentUserId: userStore.userInfo?.id,
    ownerFieldKey: 'owner_id',
  }),
  refresh: refreshActiveOpportunityView,
  onViewApplySuccess: (tabKey) => headerStore.setActiveTab(tabKey),
})
const allTabs = computed(() => customFilterViews.mergeTabs(tabs))
const customFilterViewSaving = computed(() => customFilterViews.saving.value)
const activeColumnPreferenceConfig = computed<ViewPreferenceConfig>(() => ({
  version: 1,
  columns: activeColumns.value,
  summaries: activeSummaries.value,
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
  clearSelectedOpportunities()
  await customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleReset = (): void => {
  activeFilters.value = []
  pagination.current = 1
  clearSelectedOpportunities()
  void customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  pagination.current = 1
  clearSelectedOpportunities()
  refreshTableQuery()
}

const handleSearchClear = (): void => {
  search.value = ''
  pagination.current = 1
  clearSelectedOpportunities()
  refreshTableQuery()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  pagination.current = 1
  clearSelectedOpportunities()
  void customFilterViews.updateActiveCustomViewConfig()
  refreshTableQuery()
}

const handleSortReset = (): void => {
  activeSorts.value = []
  pagination.current = 1
  clearSelectedOpportunities()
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
    activeSummaries.value = { ...(config.summaries ?? {}) }
  }
}

const handleSummaryChange = (summaries: Record<string, SummaryMetric>): void => {
  if (isCustomFilterViewTab(activeTab.value)) {
    void customFilterViews.saveActiveCustomViewSummaries(summaries)
  } else {
    activeSummaries.value = { ...summaries }
  }
}

const handlePageChange = (page: number): void => {
  pagination.current = page
  clearSelectedOpportunities()
  void fetchOpportunities()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  clearSelectedOpportunities()
  void fetchOpportunities()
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
const openOpportunitySheet = (id: string, discussionId: string | null = null): void => {
  targetDiscussionId.value = discussionId
  selectedOpportunityId.value = id
  sheetVisible.value = true
}

const handleViewDetail = (row: OpportunityListResponse): void => {
  openOpportunitySheet(row.id)
}

const openOpportunityFromRoute = (): void => {
  const opportunityId = typeof route.query['opportunityId'] === 'string' ? route.query['opportunityId'] : ''
  const discussionId = typeof route.query['discussionId'] === 'string' && route.query['discussionId'].length > 0
    ? route.query['discussionId']
    : null
  if (isOpportunityPublicId(opportunityId)) {
    openOpportunitySheet(opportunityId, discussionId)
  }
}

async function refreshOpportunityDetailIfOpen(opportunityId: string | null): Promise<boolean> {
  if (!sheetVisible.value || opportunityId === null || selectedOpportunityId.value !== opportunityId) return true
  return opportunityDetailSheetRef.value?.refresh() ?? false
}

function opportunityViewLabel(): string {
  return '商机列表'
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
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
  if (!refreshed) {
    toast.warning(`商机详情已更新，但${opportunityViewLabel()}刷新失败，请稍后重试。`)
  }
}

// 新建商机成功回调
const handleOpportunitySuccess = async (payload?: FormSuccessPayload): Promise<void> => {
  opportunityDialogOpen.value = false
  toast.success(payload?.operation === 'update' ? '商机更新成功' : '商机已创建并提交审批')
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
  if (!refreshed) {
    toast.warning(`商机已保存，但${opportunityViewLabel()}刷新失败，请稍后重试。`)
  }
}

// 编辑商机成功回调
const handleEditSuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  const editedOpportunityId = editingOpportunity.value?.id ?? null
  editDialogOpen.value = false
  editingOpportunity.value = null
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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
    const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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

      const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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

    const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
  const detailRefreshed = await refreshOpportunityDetailIfOpen(opportunityId)
  warnIfRefreshFailed('商机已标记为赢单', refreshed, detailRefreshed)
}

const handleLoseSuccess = async (): Promise<void> => {
  const opportunityId = selectedOpportunityIdForLose.value
  loseDialogOpen.value = false
  selectedOpportunityIdForLose.value = null
  const refreshed = await refreshActiveOpportunityView({ forceSummary: true })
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
  () => [route.query['opportunityId'], route.query['discussionId']],
  () => {
    openOpportunityFromRoute()
  }
)

watch(sheetVisible, (visible) => {
  if (!visible) {
    targetDiscussionId.value = null
  }
})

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
    clearSelectedOpportunities()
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
      :effective-filters="effectiveFilters"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      column-config-enabled
      :column-preference-config="activeColumnPreferenceConfig"
      :column-preference-mode="columnPreferenceMode"
      filter-view-save-enabled
      :filter-view-save-loading="customFilterViewSaving"
      :active-view-scope="customFilterViews.activeViewScope.value"
      :active-view-name="customFilterViews.activeViewName.value"
      :can-manage-team-view="customFilterViews.canManageTeamView.value"
      :team-view-dirty="customFilterViews.isTeamViewDirty.value"
      :team-view-dirty-summary="customFilterViews.teamViewDirtySummary.value"
      :update-team-view-loading="customFilterViews.updatingTeamView.value"
      summary-enabled
      :summary-data="listSummary.data.value"
      :summary-loading="listSummary.loading.value"
      :summary-error="listSummary.error.value"
      :summary-preferences="isCustomFilterViewTab(activeTab) ? activeSummaries : undefined"
      summary-unit="单"
      :mobile-summary-metrics="mobileSummaryMetrics"
      toolbar-hint="点击可改格子直接编辑 · 回车保存 · Esc 取消"
      selectable
      v-model:selected-row-keys="selectedOpportunityIds"
      :max-selected-count="BATCH_ACTION_MAX_ITEMS"
      selection-scope-hint="仅限当前页勾选，单次批量上限 50 条"
      @selection-limit-exceeded="handleOpportunitySelectionLimitExceeded"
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
      @update-team-view="void customFilterViews.updateActiveTeamViewConfig()"
      @restore-team-view="void customFilterViews.restoreTeamViewOriginal()"
      @save-personal-view="void customFilterViews.saveTeamViewAsPersonal()"
      @summary-retry="void listSummary.retry()"
      @summary-change="handleSummaryChange"
      @row-click="handleViewDetail"
      @retry="refreshActiveOpportunityView({ forceSummary: true })"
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
      </template>
      <template #batch-bar>
        <BatchActionBar
          :selected-count="selectedOpportunities.length"
          entity-label="个商机"
          :actions="opportunityBatchBarActions"
          @action="handleOpportunityBatchAction"
          @clear="clearSelectedOpportunities"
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

      <!-- 预计金额（行内即改，自动联动单价与页脚汇总） -->
      <template #cell-total_amount="{ row }">
        <InlineEditCell
          type="currency"
          align="right"
          field-label="预计金额"
          :model-value="row.total_amount"
          :editable="getOpportunityInlineGuard(row).editable"
          :locked="getOpportunityInlineGuard(row).locked"
          :disabled-reason="getOpportunityInlineGuard(row).reason"
          invalid-number-message="预计金额须大于 0"
          :test-id="`opp-inline-total_amount-${row.id}`"
          :on-save="(val) => handleInlineUpdateOpportunity(row, { total_amount: Number(val) })"
        >
          <AmountText :value="row.total_amount" tone="primary" />
        </InlineEditCell>
      </template>

      <!-- 用户数（行内即改，自动联动单价） -->
      <template #cell-user_count="{ row }">
        <InlineEditCell
          type="number"
          align="right"
          field-label="用户数"
          :model-value="row.user_count"
          :editable="getOpportunityInlineGuard(row).editable"
          :locked="getOpportunityInlineGuard(row).locked"
          :disabled-reason="getOpportunityInlineGuard(row).reason"
          invalid-number-message="用户数须为大于 0 的整数"
          :test-id="`opp-inline-user_count-${row.id}`"
          :on-save="(val) => handleInlineUpdateOpportunity(row, { user_count: Number(val) })"
        >
          <span class="tabular-nums">{{ row.user_count ? `${row.user_count} 人` : '-' }}</span>
        </InlineEditCell>
      </template>

      <!-- 采购类型（行内即改） -->
      <template #cell-purchase_type="{ row }">
        <InlineEditCell
          type="select"
          field-label="采购类型"
          :model-value="row.purchase_type"
          :options="purchaseTypeOptions"
          :editable="getOpportunityInlineGuard(row).editable"
          :locked="getOpportunityInlineGuard(row).locked"
          :disabled-reason="getOpportunityInlineGuard(row).reason"
          :test-id="`opp-inline-purchase_type-${row.id}`"
          :on-save="(val) => handleInlineUpdateOpportunity(row, { purchase_type: String(val) as PurchaseType })"
        >
          <span>{{ PURCHASE_TYPE_LABELS[row.purchase_type] ?? row.purchase_type ?? '-' }}</span>
        </InlineEditCell>
      </template>

      <!-- 预计成交日期（行内即改） -->
      <template #cell-expected_closing_date="{ row }">
        <InlineEditCell
          type="date"
          field-label="预计成交日期"
          :model-value="row.expected_closing_date"
          :editable="getOpportunityInlineGuard(row).editable"
          :locked="getOpportunityInlineGuard(row).locked"
          :disabled-reason="getOpportunityInlineGuard(row).reason"
          :test-id="`opp-inline-expected_closing_date-${row.id}`"
          :on-save="(val) => handleInlineUpdateOpportunity(row, { expected_closing_date: String(val) })"
        >
          <span class="tabular-nums">{{ formatDate(row.expected_closing_date) }}</span>
        </InlineEditCell>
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
      :target-discussion-id="targetDiscussionId"
      :elevated="false"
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

    <!-- 批量加入专题清单弹窗 -->
    <AddToCampaignDialog
      v-model:open="addToCampaignDialogOpen"
      entity-type="OPPORTUNITY"
      :entity-ids="selectedOpportunities.map((item) => String(item.id))"
      @added="clearSelectedOpportunities()"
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
