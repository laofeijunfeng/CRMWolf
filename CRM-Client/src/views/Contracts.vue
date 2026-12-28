<script setup lang="ts">
/**
 * Contracts.vue - 合同管理页面
 *
 * 基于 MASTER.md §6.6 布局架构：
 * - AppLayout 提供 TopBar（56px）
 * - 页面 padding: 24px
 * - gap: 24px（组件间距）
 *
 * 改动清单：
 * - ✅ TopBar 集成（useHeaderStore）
 * - ✅ ContextTabs 组件（方案 A：显示常用状态）
 * - ✅ ListFilterPopover 筛选
 * - ✅ DataTable 组件
 * - ✅ V2 Design Tokens
 * - ✅ Flexbox 高度管理
 */
import { ref, reactive, computed, unref, onMounted, watch, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { handleApiError } from '@/utils/errorHandler'
import { LICENSE_PERMANENT_TEXT } from '@/utils/licenseStatus'
import { toast } from 'vue-sonner'
import { Plus, Eye, Pencil, Send, Trash2 } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import { confirmDialog } from '@/utils/confirmDialog'
import contractApi, {
  type ContractListResponse,
  type ContractQueryParams,
  type OwnerFilterOption,
  type ContractExportTab,
} from '@/api/contract'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import approvalGenericApi from '@/api/approvalGeneric'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { normalizePaginatedResponse } from '@/types/pagination'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import type { FormSuccessPayload } from '@/types/actionOutcome'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'

interface ContractDetailSheetExpose {
  refresh: () => Promise<boolean>
}

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const route = useRoute()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const headerStore = useHeaderStore()
const isMobile = useMobileViewport()

// ==================== State ====================
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<ContractListResponse[]>([])
const ownerFilterOptions = ref<OwnerFilterOption[]>([])
const activeTab = ref('all')

const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })
const showCreateDialog = ref(false)
const showEditDialog = ref(false)
const editingContract = ref<ContractListResponse | null>(null)
const viewingContractId = ref<number | null>(null)
const targetDiscussionId = ref<string | null>(null)
const contractDetailSheetRef = ref<ContractDetailSheetExpose | null>(null)
const deletingContractIds = ref<Set<number>>(new Set())
const submittingApprovalIds = ref<Set<number>>(new Set())

const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// ==================== ContextTabs 配置（方案 A：显示常用状态）====================
const tabs = [
  { key: 'all', label: '全部合同' },
  { key: 'DRAFT', label: '草稿' },
  { key: 'PENDING_REVIEW', label: '审批中' },
  { key: 'SIGNED', label: '已签署' }
]

// ==================== 列表字段注册表 ====================
const licenseTypeOptions = [
  { value: 'SUBSCRIPTION', label: '订阅' },
  { value: 'PERPETUAL', label: '买断' }
]
const purchaseTypeOptions = [
  { value: 'NEW', label: '新购' },
  { value: 'RENEWAL', label: '续购' },
  { value: 'EXPANSION', label: '增购' }
]
const contractStatusOptions = [
  { value: 'DRAFT', label: '草稿' },
  { value: 'PENDING_REVIEW', label: '审批中' },
  { value: 'SIGNED', label: '已签署' },
  { value: 'EXPIRED', label: '已到期' },
  { value: 'TERMINATED', label: '已终止' },
  { value: 'REVOKED', label: '已撤销' }
]

const fields = computed<ListFieldDefinition[]>(() => {
  const catalog: ListFieldDefinition[] = [
    { key: 'contract_number', label: '合同', type: 'text', column: { width: '216px' }, filter: true, sort: true, summary: true },
    { key: 'contract_name', label: '合同名称', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
    { key: 'customer_name', label: '客户 / 商机', type: 'text', column: { width: '180px' }, filter: true, sort: true, summary: true },
    { key: 'opportunity_name', label: '商机名称', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
    {
      key: 'total_amount',
      label: '合同金额',
      type: 'number',
      column: { align: 'right', width: '168px' },
      filter: true,
      sort: true,
      summary: { kind: 'currency', defaultMetric: 'sum' }
    },
    {
      key: 'license_type',
      label: '授权方案',
      type: 'enum',
      options: licenseTypeOptions,
      column: { width: '176px' },
      filter: true,
      sort: true,
      summary: true
    },
    {
      key: 'purchase_type',
      label: '采购类型',
      type: 'enum',
      options: purchaseTypeOptions,
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: true
    },
    {
      key: 'subscription_years',
      label: '采购年限',
      type: 'number',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'number', defaultMetric: 'avg' }
    },
    {
      key: 'license_authorized_users',
      label: '授权数量',
      type: 'number',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'number', defaultMetric: 'sum' }
    },
    {
      key: 'standard_unit_price',
      label: '客单价',
      type: 'number',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'currency', defaultMetric: 'avg' }
    },
    {
      key: 'license_expiry_date',
      label: '授权时间',
      type: 'date',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true }
    },
    {
      key: 'status',
      label: '状态',
      type: 'enum',
      options: contractStatusOptions,
      filter: true,
      sort: true,
      summary: true
    },
    { key: 'signing_date', label: '签署日期', type: 'date', column: { width: '124px' }, filter: true, sort: true, summary: { kind: 'date', defaultMetric: 'empty_count' } },
    { key: 'effective_date', label: '生效日期', type: 'date', filter: true, sort: true, summary: true },
    { key: 'expiry_date', label: '到期日期', type: 'date', filter: true, sort: true, summary: true },
    { key: 'created_time', label: '创建时间', type: 'date', column: false, filter: true, sort: true, export: true, summary: true },
    {
      key: 'owner_id',
      label: '负责人',
      type: 'enum',
      options: ownerFilterOptions.value.map((owner) => ({
        value: owner.id,
        label: owner.name
      })),
      column: { width: '96px' },
      filter: true,
      sort: true,
      export: { key: 'owner', label: '负责人' },
      summary: true,
    }
  ]
  return catalog
})

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
const projectedFields = computed(() => projectListFieldCatalog(fields.value))
const filterFields = computed(() => projectedFields.value.filterFields)
const sortFields = computed(() => projectedFields.value.sortFields)
const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'total_amount', label: '合同金额合计', metric: 'sum', compact: true },
  { apiKey: 'license_authorized_users', label: '授权人数合计', metric: 'sum', unit: '人' },
  { apiKey: 'license_expiry_date', label: '未填到期日', metric: 'empty_count', unit: '份', warnWhenPositive: true },
]

// ==================== 权限 ====================
const canCreateContract = computed(() => permissionStore.hasPermission('contract:create'))
const canEditAllContract = computed(() => permissionStore.hasPermission('contract:edit:all'))
const canEditOwnContract = computed(() => permissionStore.hasPermission('contract:edit:own'))
const canDeleteAllContract = computed(() => permissionStore.hasPermission('contract:delete:all'))
const canDeleteOwnContract = computed(() => permissionStore.hasPermission('contract:delete:own'))
const canExportContracts = computed(() => permissionStore.hasPermission('contract:export'))
const canViewAllContracts = computed(() => permissionStore.hasPermission('contract:view:all'))

interface ContractListExportContext {
  tab: ContractExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentContractListContext = (): ContractListExportContext => ({
  tab: activeTab.value === 'DRAFT' || activeTab.value === 'PENDING_REVIEW' || activeTab.value === 'SIGNED' ? activeTab.value : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportContractFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentContractListContext()
    const payload: ListExportPayload<ContractExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return contractApi.exportContracts(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '合同列表',
    tabs.find((tab) => tab.key === activeTab.value)?.label ?? '全部合同',
    new Date(),
  ),
})
// 行级权限检查函数
const canEditRow = (row: ContractListResponse): boolean => {
  if (row['status'] !== 'DRAFT') return false
  if (canEditAllContract.value) return true
  if (canEditOwnContract.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canDeleteRow = (row: ContractListResponse): boolean => {
  if (row.approval_phase === 'pending_review' || row.approval_phase === 'approved') return false
  if (row['status'] !== 'DRAFT') return false
  if (canDeleteAllContract.value) return true
  if (canDeleteOwnContract.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canSubmitApproval = (row: ContractListResponse): boolean => {
  return row['status'] === 'DRAFT'
}

// ==================== Methods ====================
const fetchOwnerFilterOptions = async (): Promise<void> => {
  try {
    const response = await contractApi.getOwnerFilterOptions()
    ownerFilterOptions.value = response.data
  } catch (error) {
    handleApiError(error, '获取负责人筛选项')
  }
}

const fetchContractList = async (options?: { append?: boolean }): Promise<boolean> => {
  const append = options?.append === true
  if (!append && isMobile.value) {
    pagination.current = 1
  }
  const requestId = ++listRequestId.value
  if (append) {
    loadingMore.value = true
  } else {
    loadError.value = null
    loading.value = true
    loadingMore.value = false
  }
  try {
    const tabStatus = ['DRAFT', 'PENDING_REVIEW', 'SIGNED'].includes(activeTab.value)
      ? activeTab.value
      : null
    const effectiveFilters = tabStatus === null
      ? activeFilters.value
      : withoutFilterFields(activeFilters.value, ['status'])
    const params: ContractQueryParams = {
      skip: (pagination.current - 1) * pagination.pageSize,
      limit: pagination.pageSize,
      status: tabStatus,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value })
    }

    const response = await contractApi.getContracts(params)
    const normalized = normalizePaginatedResponse(response)
    if (requestId !== listRequestId.value) return false
    if (append) {
      const existingIds = new Set(tableData.value.map((item) => item.id))
      const nextItems = normalized.items.filter((item) => !existingIds.has(item.id))
      tableData.value = [...tableData.value, ...nextItems]
    } else {
      tableData.value = normalized.items
    }
    pagination.total = normalized.total
    return true
  } catch (error) {
    if (requestId !== listRequestId.value) return false
    if (append) {
      pagination.current = Math.max(1, pagination.current - 1)
      handleApiError(error, '加载更多合同')
    } else {
      loadError.value = toFeedbackError(error, '合同列表')
    }
    return false
  } finally {
    if (requestId === listRequestId.value) {
      if (append) {
        loadingMore.value = false
      } else {
        loading.value = false
      }
    }
  }
}

const resolveSummaryTab = (): ContractExportTab => (
  activeTab.value === 'DRAFT' || activeTab.value === 'PENDING_REVIEW' || activeTab.value === 'SIGNED'
    ? activeTab.value
    : 'all'
)

const effectiveFilters = computed(() => {
  const tabStatus = ['DRAFT', 'PENDING_REVIEW', 'SIGNED'].includes(activeTab.value)
    ? activeTab.value
    : null
  return tabStatus === null
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status'])
})

const listSummary = useListSummary({
  resource: 'contracts',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: effectiveFilters.value,
  }),
})

const refreshActiveContractView = (options?: { forceSummary?: boolean }): Promise<boolean> => {
  if (isMobile.value) {
    pagination.current = 1
  }
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return fetchContractList()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'contracts.list',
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
    hasViewAll: canViewAllContracts.value,
    currentUserId: userStore.userInfo?.id,
    ownerFieldKey: 'owner_id',
  }),
  refresh: () => refreshActiveContractView(),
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
  void refreshActiveContractView()
}

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  activeFilters.value = filters
  // 使用筛选弹层状态条件时，清除 Tab 状态
  if (!isCustomFilterViewTab(activeTab.value) && filters.some((filter) => filter.field === 'status')) {
    activeTab.value = 'all'
  }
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
  fetchContractList()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  fetchContractList()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value) return
  if (tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchContractList({ append: true })
}

const handleCreate = (): void => {
  showCreateDialog.value = true
}

const handleCreateSuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  const refreshed = await refreshActiveContractView({ forceSummary: true })
  if (!refreshed) {
    toast.warning(`合同已保存，但${contractViewLabel()}刷新失败，请稍后重试。`)
  }
}

const parsePositiveIntQuery = (raw: unknown): number | null => {
  const value: unknown = Array.isArray(raw) ? raw[0] : raw
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  if (!/^\d+$/.test(trimmed)) return null
  const parsed = Number.parseInt(trimmed, 10)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

const parseNonEmptyQuery = (raw: unknown): string | null => {
  const value: unknown = Array.isArray(raw) ? raw[0] : raw
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

const openContractFromRoute = (): void => {
  const contractId = parsePositiveIntQuery(route.query['contractId'])
  if (contractId === null) return
  viewingContractId.value = contractId
  targetDiscussionId.value = parseNonEmptyQuery(route.query['discussionId'])
}

watch(
  () => [route.query['contractId'], route.query['discussionId']] as const,
  () => {
    openContractFromRoute()
  },
  { immediate: true },
)

const handleContractSheetVisibleChange = (visible: boolean): void => {
  if (!visible) {
    viewingContractId.value = null
    targetDiscussionId.value = null
  }
}

const handleViewDetail = (record: ContractListResponse): void => {
  targetDiscussionId.value = null
  viewingContractId.value = record.id
}

async function refreshContractDetailIfOpen(contractId: number | null): Promise<boolean> {
  if (contractId === null || viewingContractId.value !== contractId) return true
  return contractDetailSheetRef.value?.refresh() ?? false
}

function contractViewLabel(): string {
  return '合同列表'
}

function getRefreshFailureDescription(viewRefreshed: boolean, detailRefreshed: boolean): string | undefined {
  const viewLabel = contractViewLabel()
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

const handleContractSheetRefresh = async (): Promise<void> => {
  const refreshed = await refreshActiveContractView({ forceSummary: true })
  if (!refreshed) {
    toast.warning(`合同详情已更新，但${contractViewLabel()}刷新失败，请稍后重试。`)
  }
}

const handleEdit = (record: ContractListResponse): void => {
  editingContract.value = record
  showEditDialog.value = true
}

const handleEditSuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  const editedContractId = editingContract.value?.id ?? null
  showEditDialog.value = false
  editingContract.value = null
  const refreshed = await refreshActiveContractView({ forceSummary: true })
  const detailRefreshed = await refreshContractDetailIfOpen(editedContractId)
  warnIfRefreshFailed('合同已保存', refreshed, detailRefreshed)
}

const isContractDeleting = (contractId: number): boolean => deletingContractIds.value.has(contractId)

const handleDelete = async (record: ContractListResponse): Promise<void> => {
  if (isContractDeleting(record.id)) return

  const confirmed = await confirmDialog(
    `确定删除合同“${record.contract_name}”吗？删除仅适用于草稿合同，审批中或已签署的合同不能删除。删除后合同将从列表中移除。`,
    '删除合同',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingContractIds.value = new Set(deletingContractIds.value).add(record.id)
  try {
    await contractApi.deleteContract(record.id)
    if (viewingContractId.value === record.id) {
      viewingContractId.value = null
      targetDiscussionId.value = null
    }
    const refreshed = await refreshActiveContractView({ forceSummary: true })
    toast.success(`合同“${record.contract_name}”已删除`, refreshed ? undefined : {
      description: `合同已删除，但${contractViewLabel()}刷新失败，请稍后重试。`,
    })
  } catch (error) {
    handleApiError(error, '删除合同')
  } finally {
    const nextIds = new Set(deletingContractIds.value)
    nextIds.delete(record.id)
    deletingContractIds.value = nextIds
  }
}

const handleSubmitApproval = async (record: ContractListResponse): Promise<void> => {
  if (submittingApprovalIds.value.has(record.id)) return

  submittingApprovalIds.value = new Set(submittingApprovalIds.value).add(record.id)
  try {
    await approvalGenericApi.submitApproval('CONTRACT', record.id)
    const refreshed = await refreshActiveContractView({ forceSummary: true })
    const detailRefreshed = await refreshContractDetailIfOpen(record.id)
    const refreshFailure = getRefreshFailureDescription(refreshed, detailRefreshed)
    toast.success('合同已提交审批', {
      description: refreshFailure !== undefined
        ? `审批提交已完成，但${refreshFailure}`
        : '当前状态：审批中',
    })
  } catch (error) {
    handleApiError(error, '提交审批')
  } finally {
    const nextIds = new Set(submittingApprovalIds.value)
    nextIds.delete(record.id)
    submittingApprovalIds.value = nextIds
  }
}

// ==================== TableRowActions 配置 ====================
const getRowActions = (row: ContractListResponse): TableRowActionSet => ({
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
      handler: () => handleEdit(row),
      icon: Pencil,
      visible: canEditRow(row)
    },
    {
      id: 'submit-approval',
      label: '提交审批',
      desktopPrimary: true,
      risk: 'approval',
      resultType: 'status-changed',
      handler: () => handleSubmitApproval(row),
      disabled: submittingApprovalIds.value.has(row.id),
      disabledReason: submittingApprovalIds.value.has(row.id) ? '提交审批处理中' : undefined,
      icon: Send,
      visible: canSubmitApproval(row)
    }
  ],
  secondaryActions: [
    {
      id: 'delete',
      label: '删除',
      handler: (): void => { void handleDelete(row) },
      disabled: isContractDeleting(row.id),
      disabledReason: isContractDeleting(row.id) ? '删除处理中' : undefined,
      risk: 'destructive',
      resultType: 'entity-deleted',
      icon: Trash2,
      destructive: true,
      separator: true,
      visible: canDeleteRow(row)
    }
  ]
})

// ==================== 格式化函数 ====================
const mapContractStatus = (status: string): string => {
  const map: Record<string, 'draft' | 'pending_review' | 'signed' | 'expired' | 'terminated' | 'revoked'> = {
    'DRAFT': 'draft',
    'PENDING_REVIEW': 'pending_review',
    'SIGNED': 'signed',
    'EFFECTIVE': 'signed',
    'EXPIRED': 'expired',
    'TERMINATED': 'terminated',
    'REVOKED': 'revoked'
  }
  return Object.prototype.hasOwnProperty.call(map, status) ? map[status] ?? status : status
}

const getPurchaseYearsText = (row: ContractListResponse): string => {
  if (row.license_type === 'PERPETUAL') return '-'
  return row.subscription_years !== null && row.subscription_years !== undefined
    ? `${row.subscription_years}年`
    : '-'
}

const formatDate = (dateStr?: string | null): string => {
  if (dateStr === null || dateStr === undefined || dateStr === '') return '-'
  const datePart = dateStr.split('T')[0]
  return datePart === undefined || datePart === '' ? '-' : datePart
}
const getContractLicensePrimary = (row: ContractListResponse): string => {
  const licenseLabel = licenseTypeOptions.find((item) => item.value === row.license_type)?.label ?? ''
  const purchaseLabel = purchaseTypeOptions.find((item) => item.value === row.purchase_type)?.label ?? ''
  const yearsText = getPurchaseYearsText(row)
  return [licenseLabel, purchaseLabel, yearsText !== '-' ? yearsText : ''].filter(Boolean).join(' · ')
}

const getContractLicenseSecondary = (row: ContractListResponse): string => {
  const users = row.license_authorized_users ?? row.user_count
  const usersLabel = users !== null && users !== undefined ? `${users}人` : ''
  const expiryLabel = row.license_is_permanent === true
    ? LICENSE_PERMANENT_TEXT
    : (row.license_expiry_date !== null && row.license_expiry_date !== undefined && row.license_expiry_date !== ''
      ? `至 ${formatDate(row.license_expiry_date)}`
      : '')
  return [usersLabel, expiryLabel].filter(Boolean).join(' · ')
}

// ==================== Lifecycle ====================
onMounted(() => {
  void fetchOwnerFilterOptions()
  void customFilterViews.loadCustomViews()
  void refreshActiveContractView()
})

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateContract],
  actions: () => [
    {
      id: 'create-contract',
      label: '新建合同',
      icon: Plus,
      type: 'primary',
      handler: handleCreate,
      visible: canCreateContract.value,
      ariaLabel: '新建合同'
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
      // 切换 Tab 时清除状态筛选
      activeFilters.value = activeFilters.value.filter((filter) => filter.field !== 'status')
      activeSorts.value = []
    }
    void refreshActiveContractView()
  }
})

defineExpose({
  activeTab,
  activeFilters,
  activeSorts,
  viewingContractId,
  targetDiscussionId,
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="contracts-page">
    <!-- DataTable -->
    <DataTable
      :export-enabled="canExportContracts"
      export-title="合同列表"
      :export-handler="exportContractFields"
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
      compact-pagination
      empty-title="暂无合同"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="contract_name"
      :get-row-label="(row) => `合同 ${row.contract_name || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="contract_name"
      mobile-subtitle-key="customer_name"
      mobile-status-key="status"
      :mobile-meta-keys="['contract_number', 'opportunity_name', 'license_expiry_date']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      v-model:filters="activeFilters"
      :sorts="activeSorts"
      view-key="contracts.list"
      :effective-filters="effectiveFilters"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      column-config-enabled
      :column-preference-config="activeColumnPreferenceConfig"
      :column-preference-mode="columnPreferenceMode"
      filter-view-save-enabled
      :filter-view-save-loading="customFilterViewSaving"
      :active-view-scope="unref(customFilterViews.activeViewScope)"
      :active-view-name="unref(customFilterViews.activeViewName)"
      :can-manage-team-view="unref(customFilterViews.canManageTeamView)"
      :team-view-dirty="unref(customFilterViews.isTeamViewDirty)"
      :team-view-dirty-summary="unref(customFilterViews.teamViewDirtySummary)"
      :update-team-view-loading="unref(customFilterViews.updatingTeamView)"
      summary-enabled
      :summary-data="listSummary.data.value"
      :summary-loading="listSummary.loading.value"
      :summary-error="listSummary.error.value"
      :summary-preferences="isCustomFilterViewTab(activeTab) ? activeSummaries : undefined"
      summary-unit="份"
      :mobile-summary-metrics="mobileSummaryMetrics"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      v-model:search="search"
      search-enabled
      search-placeholder="搜索合同编号、合同名称、客户或商机"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @update:sorts="activeSorts = $event"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @retry="refreshActiveContractView"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @row-click="handleViewDetail"
      @load-more="handleLoadMore"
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
          @change="handleTabChange"
        />
      </template>
      <template v-if="!isMobile" #tableTools>
        <Button
          v-if="canCreateContract"
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          @click="handleCreate"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新增合同
        </Button>
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card__header">
          <MobileMonogram :name="row.customer_name || row.customer_info?.account_name || row.contract_name" />
          <div class="crm-mobile-card__heading">
            <div class="crm-mobile-card__title">
              {{ row.contract_name }}
            </div>
            <div class="crm-mobile-card__subline">
              {{ row.customer_name || row.customer_info?.account_name || '-' }}
            </div>
          </div>
          <MobileStatusDot
            :label="getStatusPresentation('contract', mapContractStatus(row.status)).label"
            :tone="getStatusPresentation('contract', mapContractStatus(row.status)).tone"
          />
        </div>
        <div class="crm-mobile-card__kpi crm-mobile-card__kpi--between">
          <AmountText class="crm-mobile-card__amount" :value="row.total_amount" size="lg" />
          <span class="crm-mobile-card__number">{{ row.contract_number || '-' }}</span>
        </div>
        <div class="crm-mobile-card__footer crm-mobile-card__footer--wrap">
          <span>负责人：{{ row.owner_info?.name || '-' }}</span>
          <span>签署：{{ formatDate(row.signing_date) }}</span>
          <span>授权：{{ row.license_is_permanent === true ? LICENSE_PERMANENT_TEXT : formatDate(row.license_expiry_date) }}</span>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 合同名称与编号 -->
      <template #cell-contract_number="{ row }">
        <div class="data-table-stacked-cell">
          <span class="contract-number block min-w-0 max-w-full truncate" @click.stop="handleViewDetail(row)">
            {{ row.contract_name || row.contract_number || '-' }}
          </span>
          <span
            v-if="row.contract_number"
            class="block min-w-0 max-w-full truncate font-mono text-caption tabular-nums text-muted-foreground"
          >
            {{ row.contract_number }}
          </span>
        </div>
      </template>

      <!-- 客户名称（含关联商机） -->
      <template #cell-customer_name="{ row }">
        <div class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full truncate text-body text-foreground">
            {{ row.customer_name || row.customer_info?.account_name || '-' }}
          </span>
          <span
            v-if="row.opportunity_name || row.opportunity_info?.opportunity_name"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ row.opportunity_name || row.opportunity_info?.opportunity_name }}
          </span>
        </div>
      </template>

      <!-- 负责人 -->
      <template #cell-owner_id="{ row }">
        <PersonAvatar
          :name="row.owner_info?.name"
          :avatar-url="row.owner_info?.avatar_url"
          :seed="row.owner_info?.id"
        />
      </template>

      <!-- 合同金额（含客单价） -->
      <template #cell-total_amount="{ row }">
        <div class="data-table-stacked-cell">
          <AmountText :value="row.total_amount" />
          <span
            v-if="row.standard_unit_price !== null && row.standard_unit_price !== undefined"
            class="inline-flex items-center gap-0.5 text-caption text-muted-foreground"
          >
            <span>客单价</span>
            <AmountText :value="row.standard_unit_price" size="sm" />
          </span>
        </div>
      </template>

      <!-- 授权方案（授权模式 / 采购类型 / 年限 + 数量 / 授权时间） -->
      <template #cell-license_type="{ row }">
        <div v-if="getContractLicensePrimary(row) || getContractLicenseSecondary(row)" class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full truncate text-body text-foreground">
            {{ getContractLicensePrimary(row) || '-' }}
          </span>
          <span
            v-if="getContractLicenseSecondary(row)"
            class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
          >
            {{ getContractLicenseSecondary(row) }}
          </span>
        </div>
        <span v-else class="text-muted-foreground">-</span>
      </template>

      <!-- 签署日期（含创建时间） -->
      <template #cell-signing_date="{ row }">
        <div class="data-table-stacked-cell">
          <span class="tabular-nums text-body text-foreground">{{ formatDate(row.signing_date) }}</span>
          <span
            v-if="row.created_time"
            class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
          >
            创建 {{ formatDate(row.created_time) }}
          </span>
        </div>
      </template>

    </DataTable>

    <!-- Contract Create Dialog -->
    <ContractFormDialog
      v-model:open="showCreateDialog"
      @success="handleCreateSuccess"
    />

    <!-- Contract Edit Dialog -->
    <ContractFormDialog
      v-model:open="showEditDialog"
      :contract="editingContract"
      @success="handleEditSuccess"
    />

    <!-- Contract Detail Sheet -->
    <ContractDetailSheet
      ref="contractDetailSheetRef"
      :contract-id="viewingContractId"
      :visible="viewingContractId !== null"
      :target-discussion-id="targetDiscussionId"
      :elevated="false"
      @update:visible="handleContractSheetVisibleChange"
      @refresh="handleContractSheetRefresh"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.contracts-page {
  padding: var(--page-padding) var(--page-padding) var(--page-padding);
  display: flex;
  flex-direction: column;
  gap: $space-6;
  min-height: 0;
  flex: 1;
}

@media (max-width: $bp-sm - 1) {
  .contracts-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
    gap: $space-3;
  }
}

.contract-number {
  color: hsl(var(--foreground));
  font-weight: 600;
  cursor: pointer;
}

</style>
