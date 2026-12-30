<script setup lang="ts">
/**
 * PaymentRecords.vue - 回款管理页面
 *
 * 当前 /payments/records 路由页面：
 * - ✅ TopBar 集成（useHeaderStore）
 * - ✅ ContextTabs 组件（Segmented Control 模式）
 * - ✅ DataTable 标准筛选与分页
 * - ✅ V2 Design Tokens
 * - ✅ Flexbox 高度管理
 *
 * MASTER.md §6.6 布局架构：
 * - AppLayout 提供 TopBar（56px）
 * - 页面 padding: 24px
 * - gap: 24px（组件间距）
 */
import { ref, reactive, computed, unref, onMounted, watch, watchEffect } from 'vue'
import { useRouter } from 'vue-router'
import { handleApiError } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, Eye, Pencil, Trash2 } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import { confirmDialog } from '@/utils/confirmDialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import PaymentRecordDetailSheet from '@/components/panels/PaymentRecordDetailSheet.vue'
import EditRecordDialog from '@/components/dialogs/EditRecordDialog.vue'
import paymentApi, {
  type PaymentRecordWithDetails,
  type PaymentRecordListParams,
  type PaymentRecordUpdate,
  type PaymentRecordExportTab,
} from '@/api/payment'
import { type ListExportPayload } from '@/api/listExport'
import { usePermissionStore } from '@/stores/permissions'
import { useApprovalStore } from '@/stores/approval'
import { useHeaderStore } from '@/stores/header'
import { useUserStore } from '@/stores/user'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const router = useRouter()
const permissionStore = usePermissionStore()
const approvalStore = useApprovalStore()
const headerStore = useHeaderStore()
const userStore = useUserStore()
const isMobile = useMobileViewport()

// ==================== State ====================
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<PaymentRecordWithDetails[]>([])
const selectedRecord = ref<PaymentRecordWithDetails | null>(null)
const detailSheetVisible = ref(false)
const editDialogOpen = ref(false)
const editSubmitting = ref(false)
const deletingRecordIds = ref<Set<number>>(new Set())
const isResubmitMode = ref(false)
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
const search = ref('')
const ownRecordScope = ref(false)
const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '全部记录' },
  { key: 'pending_submit', label: '待提交' },
  { key: 'pending_approval', label: '审批中' },
  { key: 'rejected', label: '已驳回' },
  { key: 'confirmed', label: '已确认' }
]

const activeTab = ref('all')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })

// ==================== 列表字段注册表 ====================
const confirmationStatusOptions = [
  { value: 'PENDING', label: '待确认' },
  { value: 'CONFIRMED', label: '已确认' },
  { value: 'DISPUTED', label: '有争议' }
]
const approvalStatusOptions = [
  { value: 'pending_submit', label: '待提交' },
  { value: 'pending_approval', label: '审批中' },
  { value: 'rejected', label: '已驳回' },
  { value: 'approved', label: '已确认' }
]
const licenseTypeOptions = [
  { value: 'SUBSCRIPTION', label: '订阅' },
  { value: 'PERPETUAL', label: '买断' },
]
const purchaseTypeOptions = [
  { value: 'NEW', label: '新购' },
  { value: 'RENEWAL', label: '续购' },
  { value: 'EXPANSION', label: '增购' },
]

const fields: ListFieldDefinition[] = [
  { key: 'record_number', label: '回款 / 合同', type: 'text', column: { width: '122px' }, filter: true, sort: true, summary: true },
  { key: 'customer_name', label: '客户 / 付款方', type: 'text', column: { width: '122px' }, filter: true, sort: true, summary: true },
  { key: 'actual_payer_name', label: '实际付款方', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
  { key: 'invoice_title_text', label: '发票抬头', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
  { key: 'contract_name', label: '合同名称', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
  {
    key: 'license_type',
    label: '授权模式',
    type: 'enum',
    options: licenseTypeOptions,
    column: { align: 'center', width: '106px' },
    filter: true,
    sort: true,
    summary: true,
  },
  {
    key: 'purchase_type',
    label: '采购类型',
    type: 'enum',
    options: purchaseTypeOptions,
    column: { align: 'center', width: '94px' },
    filter: true,
    sort: true,
    summary: true,
  },
  {
    key: 'purchase_headcount',
    label: '采购人数',
    type: 'number',
    column: { align: 'right', width: '72px' },
    filter: false,
    sort: false,
    export: false,
    summary: false,
    filterDisabledReason: '采购人数由回款构成或历史合同投影派生，不提供筛选',
    sortDisabledReason: '采购人数由回款构成或历史合同投影派生，不提供排序',
  },
  {
    key: 'purchase_amount',
    label: '采购金额',
    type: 'number',
    column: { align: 'right', width: '98px' },
    filter: false,
    sort: false,
    export: false,
    summary: false,
    filterDisabledReason: '采购金额由回款构成或历史回款金额派生，不提供筛选',
    sortDisabledReason: '采购金额由回款构成或历史回款金额派生，不提供排序',
  },
  {
    key: 'actual_amount',
    label: '回款金额',
    type: 'number',
    column: { align: 'right', width: '168px' },
    filter: true,
    sort: true,
    summary: { kind: 'currency', defaultMetric: 'sum' },
  },
  {
    key: 'renewal_headcount',
    label: '续购人数',
    type: 'number',
    column: false,
    filter: false,
    sort: false,
    export: true,
    summary: { kind: 'number', defaultMetric: 'sum' },
    filterDisabledReason: '构成只在导出中保留，不提供筛选',
    sortDisabledReason: '构成只在导出中保留，不提供排序',
  },
  {
    key: 'renewal_amount',
    label: '续购金额',
    type: 'number',
    column: false,
    filter: false,
    sort: false,
    export: true,
    summary: { kind: 'currency', defaultMetric: 'sum' },
    filterDisabledReason: '构成只在导出中保留，不提供筛选',
    sortDisabledReason: '构成只在导出中保留，不提供排序',
  },
  {
    key: 'expansion_headcount',
    label: '增购人数',
    type: 'number',
    column: false,
    filter: false,
    sort: false,
    export: true,
    summary: { kind: 'number', defaultMetric: 'sum' },
    filterDisabledReason: '构成只在导出中保留，不提供筛选',
    sortDisabledReason: '构成只在导出中保留，不提供排序',
  },
  {
    key: 'expansion_amount',
    label: '增购金额',
    type: 'number',
    column: false,
    filter: false,
    sort: false,
    export: true,
    summary: { kind: 'currency', defaultMetric: 'sum' },
    filterDisabledReason: '构成只在导出中保留，不提供筛选',
    sortDisabledReason: '构成只在导出中保留，不提供排序',
  },
  { key: 'owner_name', label: '负责人', type: 'text', column: { width: '136px' }, filter: true, sort: true, summary: true },
  { key: 'commission_member_name', label: '团队成员', type: 'text', column: false, filter: true, sort: true, export: true, summary: true },
  {
    key: 'payment_date',
    label: '回款日期',
    type: 'date',
    column: { width: '112px' },
    filter: true,
    sort: true,
    summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true },
  },
  {
    key: 'confirmation_status',
    label: '状态',
    type: 'enum',
    options: confirmationStatusOptions,
    column: { align: 'center', width: '106px' },
    filter: true,
    sort: true,
    summary: true,
  },
  { key: 'created_time', label: '创建时间', type: 'date', column: false, filter: true, sort: true, export: true, summary: true },
  {
    key: 'approval_status',
    label: '审批状态',
    type: 'enum',
    options: approvalStatusOptions,
    filter: true,
    summary: true,
  },
]

const projectedFields = projectListFieldCatalog(fields)
const filterFields = computed(() => projectedFields.filterFields)
const sortFields = computed(() => projectedFields.sortFields)
const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'actual_amount', label: '实收金额合计', metric: 'sum', compact: true },
  { apiKey: 'actual_amount', label: '单笔均值', metric: 'avg', compact: true },
  { apiKey: 'payment_date', label: '未填回款日', metric: 'empty_count', unit: '笔', warnWhenPositive: true },
]
type PurchaseDisplayType = NonNullable<PaymentRecordWithDetails['purchase_type']>

interface PurchaseDisplaySegment {
  key: 'renewal' | 'expansion' | 'legacy'
  purchaseType: PurchaseDisplayType | null
  headcount: number | null
  amount: number
}

const isPositiveInteger = (value: unknown): value is number => (
  typeof value === 'number' && Number.isInteger(value) && value > 0
)

const purchaseSegments = (row: PaymentRecordWithDetails): PurchaseDisplaySegment[] => {
  if (row.composition !== null && row.composition !== undefined) {
    const segments: PurchaseDisplaySegment[] = [
      { key: 'renewal', purchaseType: 'RENEWAL', ...row.composition.renewal },
      { key: 'expansion', purchaseType: 'EXPANSION', ...row.composition.expansion },
    ]
    return segments.filter((segment) => segment.headcount !== 0 || segment.amount !== 0)
  }

  return [{
    key: 'legacy',
    purchaseType: row.purchase_type ?? null,
    headcount: isPositiveInteger(row.contract_user_count) ? row.contract_user_count : null,
    amount: row.actual_amount,
  }]
}

const purchaseSegmentsById = computed(() => new Map(
  tableData.value.map((row) => [row.id, purchaseSegments(row)]),
))

// ==================== 权限 ====================
const canCreateRecord = computed(() => permissionStore.hasPermission('payment:confirm'))
const canEditAnyRecord = computed(() => permissionStore.hasPermission('payment:record:edit'))
const canDeleteRecord = computed(() =>
  permissionStore.hasPermission('payment:record:delete')
)
const canExportRecords = computed(() => permissionStore.hasPermission('payment:record:export'))
const canViewAllPayments = computed(() => permissionStore.hasPermission('payment:view:all'))

interface PaymentRecordListExportContext {
  tab: PaymentRecordExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentPaymentRecordListContext = (): PaymentRecordListExportContext => ({
  tab: activeTab.value === 'pending_submit'
    || activeTab.value === 'pending_approval'
    || activeTab.value === 'rejected'
    || activeTab.value === 'confirmed'
    ? activeTab.value
    : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportPaymentRecordFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentPaymentRecordListContext()
    const payload: ListExportPayload<PaymentRecordExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return paymentApi.exportPaymentRecords(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '回款记录列表',
    tabs.find((tab) => tab.key === activeTab.value)?.label ?? '全部记录',
    new Date(),
  ),
})


const canEditRecordRow = (row: PaymentRecordWithDetails): boolean => {
  if (row.approval?.status === 'PENDING') return false
  if (row.approval_phase !== 'draft' && row.approval_phase !== 'rejected') return false
  if (row.confirmation_status === 'CONFIRMED') return false
  if (canEditAnyRecord.value) return true
  return row.creator_id === String(userStore.userInfo?.id ?? '')
}

const canDeleteRecordRow = (row: PaymentRecordWithDetails): boolean => {
  if (!canDeleteRecord.value) return false
  if (row.approval?.status === 'PENDING' || row.approval?.status === 'APPROVED') return false
  if (row.approval_phase === 'pending_review' || row.approval_phase === 'approved') return false
  if (row.confirmation_status === 'CONFIRMED') return false
  return true
}

// ==================== Methods ====================
const fetchPaymentRecords = async (options?: { append?: boolean }): Promise<boolean> => {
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
    const tabApprovalStatus = activeTab.value === 'confirmed'
      ? 'approved'
      : activeTab.value === 'pending_submit'
        || activeTab.value === 'pending_approval'
        || activeTab.value === 'rejected'
        ? activeTab.value
        : null
    const effectiveFilters = tabApprovalStatus === null
      ? activeFilters.value
      : withoutFilterFields(activeFilters.value, ['approval_status'])
    const params: PaymentRecordListParams = {
      page: pagination.current,
      page_size: pagination.pageSize,
      ...(tabApprovalStatus !== null ? { approval_status: tabApprovalStatus } : {}),
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value })
    }

    const data = await paymentApi.listPaymentRecords(params)
    if (requestId !== listRequestId.value) return false
    if (append) {
      const existingIds = new Set(tableData.value.map((item) => item.id))
      const nextItems = data.items.filter((item) => !existingIds.has(item.id))
      tableData.value = [...tableData.value, ...nextItems]
    } else {
      tableData.value = data.items
    }
    pagination.total = data.total
    return true
  } catch (error) {
    if (requestId !== listRequestId.value) return false
    if (append) {
      pagination.current = Math.max(1, pagination.current - 1)
      handleApiError(error, '加载更多回款记录')
    } else {
      loadError.value = toFeedbackError(error, '回款管理列表')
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

const recordTabApprovalStatus = computed<string | null>(() => (
  activeTab.value === 'confirmed'
    ? 'approved'
    : activeTab.value === 'pending_submit'
      || activeTab.value === 'pending_approval'
      || activeTab.value === 'rejected'
      ? activeTab.value
      : null
))

const recordEffectiveFilters = computed(() => (
  recordTabApprovalStatus.value === null
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['approval_status'])
))

const resolveSummaryTab = (): PaymentRecordExportTab => (
  activeTab.value === 'pending_submit'
    || activeTab.value === 'pending_approval'
    || activeTab.value === 'rejected'
    || activeTab.value === 'confirmed'
    ? activeTab.value
    : 'all'
)

const listSummary = useListSummary({
  resource: 'payment_records',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: recordEffectiveFilters.value,
  }),
})

const refreshActivePaymentRecordView = (options?: { forceSummary?: boolean }): Promise<boolean> => {
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return fetchPaymentRecords()
}

const refreshTableQuery = (): void => {
  void refreshActivePaymentRecordView()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'payment-records.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeSummaries,
  defaultBuiltInTabKey: 'all',
  filterFields,
  sortFields,
  sanitizeTeamViewFilters: (filters) => sanitizeTeamViewFiltersByPermission(filters, {
    fields,
    hasViewAll: canViewAllPayments.value,
    currentUserId: userStore.userInfo?.id,
  }),
  refresh: () => refreshActivePaymentRecordView(),
  onViewApplySuccess: (tabKey) => headerStore.setActiveTab(tabKey),
})
const allTabs = computed(() => customFilterViews.mergeTabs(tabs))
const effectiveFilters = computed(() => recordEffectiveFilters.value)
const customFilterViewSaving = computed(() => customFilterViews.saving.value)
const activeColumnPreferenceConfig = computed<ViewPreferenceConfig>(() => ({
  version: 1,
  columns: activeColumns.value,
}))
const columnPreferenceMode = computed<'default' | 'custom'>(() =>
  isCustomFilterViewTab(activeTab.value) ? 'custom' : 'default'
)

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  activeFilters.value = filters
  if (!isCustomFilterViewTab(activeTab.value) && filters.some((filter) => filter.field === 'approval_status')) {
    activeTab.value = 'all'
    headerStore.setActiveTab('all')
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
  void fetchPaymentRecords()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  void fetchPaymentRecords()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value) return
  if (tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchPaymentRecords({ append: true })
}

const handleCreateRecord = (): void => {
  // 需要先选择回款计划
  toast.info('请在回款计划列表中选择要登记的计划')
  router.push('/payments/plans')
}

const handleViewDetail = (record: PaymentRecordWithDetails): void => {
  selectedRecord.value = record
  detailSheetVisible.value = true
}

const handleEdit = (record: PaymentRecordWithDetails): void => {
  selectedRecord.value = record
  isResubmitMode.value = false
  editDialogOpen.value = true
}

const handleViewAction = (row: Record<string, unknown>): void => {
  handleViewDetail(row as unknown as PaymentRecordWithDetails)
}

const handleEditAction = (row: Record<string, unknown>): void => {
  handleEdit(row as unknown as PaymentRecordWithDetails)
}

const handleEditDialogOpenChange = (open: boolean): void => {
  editDialogOpen.value = open
  if (!open && !detailSheetVisible.value) {
    selectedRecord.value = null
  }
  if (!open) {
    isResubmitMode.value = false
  }
}

const handleDetailSheetVisibleChange = (visible: boolean): void => {
  detailSheetVisible.value = visible
  if (!visible && !editDialogOpen.value) {
    selectedRecord.value = null
  }
}

const refreshRecordsAndSyncSelection = async (options?: { forceSummary?: boolean }): Promise<boolean> => {
  const selectedId = selectedRecord.value?.id
  const refreshed = await refreshActivePaymentRecordView(options)
  if (selectedId !== undefined) {
    selectedRecord.value = tableData.value.find((record) => record.id === selectedId) ?? selectedRecord.value
  }
  return refreshed
}

const handleDetailApprovalChanged = async (): Promise<void> => {
  await refreshRecordsAndSyncSelection({ forceSummary: true })
}

const handleDetailResubmit = (): void => {
  if (selectedRecord.value === null) return
  isResubmitMode.value = true
  editDialogOpen.value = true
}

const handleDetailEdit = (): void => {
  if (selectedRecord.value === null) return
  isResubmitMode.value = false
  editDialogOpen.value = true
}

const handleEditSubmit = async (recordId: number, data: PaymentRecordUpdate): Promise<void> => {
  editSubmitting.value = true
  try {
    await paymentApi.updatePaymentRecord(recordId, data)
    let actionMessage: string
    if (isResubmitMode.value) {
      const res = await approvalStore.submitEntity('PAYMENT', recordId)
      actionMessage = res.approval_id === 0 ? '未配置审批流，已转为财务确认' : '已重新提交审批'
    } else {
      actionMessage = '回款记录更新成功'
    }
    editDialogOpen.value = false
    isResubmitMode.value = false
    const refreshed = await refreshRecordsAndSyncSelection({ forceSummary: true })
    toast.success(actionMessage, {
      description: refreshed
        ? '当前记录和列表已同步'
        : '操作已完成，但列表刷新失败，请稍后重试。',
    })
    if (!detailSheetVisible.value) {
      selectedRecord.value = null
    }
  } catch (error) {
    handleApiError(error, isResubmitMode.value ? '重新提交审批' : '更新回款记录')
  } finally {
    editSubmitting.value = false
  }
}

const isRecordDeleting = (recordId: number): boolean => deletingRecordIds.value.has(recordId)

const handleDelete = async (record: PaymentRecordWithDetails): Promise<void> => {
  if (isRecordDeleting(record.id)) return

  const hasRecordNumber = (record.record_number?.trim().length ?? 0) > 0
  const recordLabel = hasRecordNumber && record.record_number !== undefined
    ? record.record_number
    : String(record.id)
  const confirmed = await confirmDialog(
    `确定删除回款记录“${recordLabel}”吗？删除后会重新计算回款计划和合同的回款状态，审批中或已确认的记录可能无法删除。`,
    '删除回款记录',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingRecordIds.value = new Set(deletingRecordIds.value).add(record.id)
  try {
    await paymentApi.deletePaymentRecord(record.id)
    if (selectedRecord.value?.id === record.id) {
      detailSheetVisible.value = false
      editDialogOpen.value = false
      isResubmitMode.value = false
      selectedRecord.value = null
    }
    const refreshed = await refreshActivePaymentRecordView({ forceSummary: true })
    toast.success(`回款记录“${recordLabel}”已删除`, refreshed ? undefined : {
      description: '回款记录已删除，但列表刷新失败，请稍后重试。',
    })
  } catch (error) {
    handleApiError(error, '删除回款记录')
  } finally {
    const nextIds = new Set(deletingRecordIds.value)
    nextIds.delete(record.id)
    deletingRecordIds.value = nextIds
  }
}

const handleDeleteAction = (row: Record<string, unknown>): void => {
  void handleDelete(row as unknown as PaymentRecordWithDetails)
}

const getRowActions = (row: PaymentRecordWithDetails): TableRowActionSet => ({
  primaryActions: [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      handler: handleViewAction,
      icon: Eye
    },
    {
      id: 'edit',
      label: '编辑',
      desktopPrimary: true,
      resultType: 'entity-updated',
      handler: handleEditAction,
      visible: canEditRecordRow(row),
      icon: Pencil
    }
  ],
  secondaryActions: [
    {
      id: 'delete',
      label: '删除',
      handler: handleDeleteAction,
      disabled: isRecordDeleting(row.id),
      disabledReason: isRecordDeleting(row.id) ? '删除处理中' : undefined,
      risk: 'destructive',
      resultType: 'entity-deleted',
      visible: canDeleteRecordRow(row),
      icon: Trash2,
      destructive: true
    }
  ]
})

// ==================== 格式化函数 ====================
const mapPaymentRecordStatus = (status: string): string => {
  const map: Record<string, 'pending' | 'confirmed' | 'rejected'> = {
    'PENDING': 'pending',
    'CONFIRMED': 'confirmed',
    'DISPUTED': 'rejected'
  }
  return Object.prototype.hasOwnProperty.call(map, status) ? map[status] ?? status : status
}

// ==================== Lifecycle ====================
onMounted(() => {
  void customFilterViews.loadCustomViews()
  void refreshActivePaymentRecordView()
})

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateRecord],
  actions: () => [
    {
      id: 'create-record',
      label: '登记回款',
      icon: Plus,
      type: 'primary',
      handler: handleCreateRecord,
      visible: canCreateRecord.value,
      ariaLabel: '登记回款'
    }
  ]
})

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
      activeTab.value = headerStore.activeTab
      activeSorts.value = []
    }
    void refreshActivePaymentRecordView()
  }
})
defineExpose({
  activeTab,
  tabs,
  activeFilters,
  activeSorts,
  selectedRecord,
  detailSheetVisible,
  ownRecordScope,
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col gap-space-6 p-[var(--page-padding)] max-sm:gap-space-3 max-sm:pt-space-2">
    <!-- DataTable -->
    <DataTable
      v-model:filters="activeFilters"
      v-model:sorts="activeSorts"
      v-model:search="search"
      :export-enabled="canExportRecords"
      export-title="回款记录列表"
      :export-handler="exportPaymentRecordFields"
      :fields="fields"
      :data="tableData"
      :loading="loading"
      :load-error="loadError"
      :page="pagination.current"
      :page-size="pagination.pageSize"
      :total="pagination.total"
      view-key="payment-records.list"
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
      summary-unit="笔"
      :mobile-summary-metrics="mobileSummaryMetrics"
      search-enabled
      search-placeholder="搜索回款编号、客户、合同、阶段、付款方或发票抬头"
      :search-loading="loading"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无回款记录"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="record_number"
      :get-row-label="(row) => `回款记录 ${row.record_number || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="record_number"
      mobile-subtitle-key="customer_name"
      mobile-status-key="confirmation_status"
      :mobile-meta-keys="['actual_payer_name', 'invoice_title_text', 'contract_name', 'owner_name', 'commission_member_name', 'payment_date']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @filter-apply="handleFilterApply"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @retry="refreshActivePaymentRecordView"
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
          @change="headerStore.setActiveTab"
        />
      </template>
      <template #tableTools>
        <Button
          v-if="canCreateRecord && !isMobile"
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="handleCreateRecord"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          登记回款
        </Button>
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card__header">
          <MobileMonogram :name="row.customer_name || row.actual_payer_name || row.record_number" />
          <div class="crm-mobile-card__heading">
            <div class="crm-mobile-card__title">
              {{ row.customer_name || row.actual_payer_name || '-' }}
            </div>
            <div class="crm-mobile-card__subline">
              {{ row.contract_name || '-' }}
            </div>
          </div>
          <MobileStatusDot
            :label="getStatusPresentation('paymentRecord', mapPaymentRecordStatus(row.confirmation_status ?? 'PENDING')).label"
            :tone="getStatusPresentation('paymentRecord', mapPaymentRecordStatus(row.confirmation_status ?? 'PENDING')).tone"
          />
        </div>
        <div v-if="row.license_type" class="mt-space-2 flex flex-wrap gap-space-1">
          <StatusBadge
            :status="row.license_type"
            type="authorizationMode"
            size="small"
          />
        </div>
        <div class="crm-mobile-card__kpi crm-mobile-card__kpi--between">
          <AmountText class="crm-mobile-card__amount" :value="row.actual_amount" size="lg" />
          <span class="crm-mobile-card__number">{{ row.record_number || `#${row.id}` }}</span>
        </div>
        <div
          v-if="(purchaseSegmentsById.get(row.id)?.length ?? 0) > 0"
          class="payment-record-mobile-card-segments"
        >
          <div
            v-for="segment in purchaseSegmentsById.get(row.id)"
            :key="segment.key"
            class="payment-record-mobile-card-purchase"
          >
            <StatusBadge
              v-if="segment.purchaseType"
              :status="segment.purchaseType"
              type="procurementType"
              size="small"
            />
            <span v-else class="payment-record-mobile-card-muted">—</span>
            <span>{{ segment.headcount === null ? '—' : `${segment.headcount} 人` }}</span>
            <AmountText :value="segment.amount" size="sm" />
          </div>
        </div>
        <div class="crm-mobile-card__footer crm-mobile-card__footer--wrap">
          <span>付款方：{{ row.actual_payer_name || '-' }}</span>
          <span>负责人：{{ row.owner_name || '-' }}</span>
          <span>回款：{{ row.payment_date || '-' }}</span>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 回款编号（含合同名称） -->
      <template #cell-record_number="{ row }">
        <div class="data-table-stacked-cell">
          <span
            class="block min-w-0 max-w-full cursor-pointer truncate text-left font-mono font-semibold tabular-nums text-foreground"
            @click.stop="handleViewDetail(row as PaymentRecordWithDetails)"
          >
            {{ row.record_number || '-' }}
          </span>
          <span
            v-if="row.contract_name"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ row.contract_name }}
          </span>
        </div>
      </template>

      <!-- 客户名称（含实际付款方与发票抬头） -->
      <template #cell-customer_name="{ row }">
        <div class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full cursor-pointer truncate font-medium text-brand">{{ row.customer_name || '-' }}</span>
          <span
            v-if="row.actual_payer_name || row.invoice_title_text"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ [row.actual_payer_name, row.invoice_title_text].filter(Boolean).join(' · ') }}
          </span>
        </div>
      </template>
      <template #cell-license_type="{ row }">
        <StatusBadge
          v-if="row.license_type"
          :status="row.license_type"
          type="authorizationMode"
        />
        <span v-else class="text-muted-foreground">-</span>
      </template>

      <template #cell-purchase_type="{ row }">
        <div class="payment-record-purchase-lines grid min-w-0 gap-space-1">
          <div
            v-for="segment in purchaseSegmentsById.get(row.id)"
            :key="segment.key"
            class="min-h-space-4 min-w-0 content-center truncate"
          >
            <StatusBadge
              v-if="segment.purchaseType"
              :status="segment.purchaseType"
              type="procurementType"
            />
            <span v-else class="text-muted-foreground">—</span>
          </div>
        </div>
      </template>

      <template #cell-purchase_headcount="{ row }">
        <div class="payment-record-purchase-lines grid min-w-0 gap-space-1">
          <div
            v-for="segment in purchaseSegmentsById.get(row.id)"
            :key="segment.key"
            class="min-h-space-4 min-w-0 content-center truncate"
          >
            {{ segment.headcount === null ? '—' : `${segment.headcount} 人` }}
          </div>
        </div>
      </template>

      <template #cell-purchase_amount="{ row }">
        <div class="payment-record-purchase-lines grid min-w-0 gap-space-1">
          <div
            v-for="segment in purchaseSegmentsById.get(row.id)"
            :key="segment.key"
            class="min-h-space-4 min-w-0 content-center truncate"
          >
            <AmountText :value="segment.amount" />
          </div>
        </div>
      </template>

      <!-- 负责人（含团队成员） -->
      <template #cell-owner_name="{ row }">
        <PersonAvatar
          :name="row.owner_name"
          :seed="row.owner_id ?? row.owner_name"
          :companions="row.commission_member_name ? row.commission_member_name.split(/[,，、]+/) : undefined"
        />
      </template>

      <!-- 回款金额 -->
      <template #cell-actual_amount="{ row }">
        <AmountText :value="row.actual_amount" />
      </template>

      <!-- 回款日期（含创建时间） -->
      <template #cell-payment_date="{ row }">
        <div class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full truncate tabular-nums text-body text-foreground">{{ row.payment_date || '-' }}</span>
          <span
            v-if="row.created_time"
            class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
          >
            {{ row.created_time.slice(0, 10) }}
          </span>
        </div>
      </template>
      <!-- 状态 -->
      <template #cell-confirmation_status="{ row }">
        <StatusBadge :status="mapPaymentRecordStatus(row.confirmation_status ?? 'PENDING')" type="paymentRecord" />
      </template>

    </DataTable>

    <PaymentRecordDetailSheet
      :record-id="selectedRecord?.id ?? null"
      :visible="detailSheetVisible"
      :elevated="false"
      :record="selectedRecord"
      :stage-name="selectedRecord?.stage_name ?? ''"
      :approval="selectedRecord?.approval ?? null"
      @update:visible="handleDetailSheetVisibleChange"
      @refresh="handleDetailApprovalChanged"
      @edit="handleDetailEdit"
      @resubmit="handleDetailResubmit"
    />

    <EditRecordDialog
      :open="editDialogOpen"
      :record="selectedRecord"
      :submitting="editSubmitting"
      @update:open="handleEditDialogOpenChange"
      @submit="handleEditSubmit"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.payment-record-mobile-card-segments {
  margin-top: $space-2;
  display: grid;
  gap: $space-1;
}

.payment-record-mobile-card-purchase {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: $space-2;
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  color: hsl(var(--muted-foreground));
}

.payment-record-mobile-card-muted {
  color: hsl(var(--muted-foreground));
}

</style>
