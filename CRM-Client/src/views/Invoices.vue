<script setup lang="ts">
/**
 * Invoices.vue - 发票管理页面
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
import { useRoute } from 'vue-router'
import { handleApiError } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, Eye, Pencil, Trash2, Send, RotateCcw, Stamp, Download } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs, type MobileSummaryMetricConfig, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { confirmDialog } from '@/utils/confirmDialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { getStatusOptions, getStatusPresentation } from '@/utils/statusPresentation'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import InvoiceMarkIssuedDialog from '@/components/dialogs/InvoiceMarkIssuedDialog.vue'
import { downloadResolvedInvoice, hasDownloadableInvoiceFile, resolveInvoiceDownload } from '@/utils/invoiceDownload'
import invoiceApi, {
  type InvoiceApplicationResponse,
  type InvoiceApplicationQueryParams,
  type InvoiceExportTab,
} from '@/api/invoice'
import { type ListExportPayload } from '@/api/listExport'
import customerApi from '@/api/customer'
import type { CustomerResponse } from '@/api/customer'
import { normalizePaginatedResponse } from '@/types/pagination'
import approvalGenericApi from '@/api/approvalGeneric'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const permissionStore = usePermissionStore()
const userStore = useUserStore()
const headerStore = useHeaderStore()
const isMobile = useMobileViewport()

// ==================== State ====================
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<InvoiceApplicationResponse[]>([])
const customerOptions = ref<CustomerResponse[]>([])
const invoiceApplicationDialogOpen = ref(false)
const invoiceApplicationDialogMode = ref<'create' | 'edit'>('create')
const editingInvoiceApplication = ref<InvoiceApplicationResponse | null>(null)
const selectedInvoiceId = ref<number | null>(null)
const invoiceDetailSheetVisible = ref(false)
const deletingInvoiceIds = ref<Set<number>>(new Set())

const markIssuedDialogOpen = ref(false)
const issuingInvoiceApplication = ref<InvoiceApplicationResponse | null>(null)

const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '全部申请' },
  { key: 'pending', label: getStatusPresentation('invoiceApplication', 'PENDING_REVIEW').label },
  { key: 'approved', label: getStatusPresentation('invoiceApplication', 'APPROVED').label },
  { key: 'invoiced', label: getStatusPresentation('invoiceApplication', 'ISSUED').label }
]

const activeTab = ref('all')

const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })

// ==================== 列表字段注册表 ====================
const invoiceTypeOptions = [
  { value: 'VAT_SPECIAL', label: '增值税专用发票' },
  { value: 'VAT_NORMAL', label: '增值税普通发票' }
]
const invoiceStatusOptions = getStatusOptions('invoiceApplication')
const invoiceEffectiveStatusOptions = getStatusOptions('invoiceEffectiveStatus')

const fields: ListFieldDefinition[] = [
  { key: 'keyword', label: '关键字', type: 'text', role: 'keyword', filter: true, summary: false },
  { key: 'application_number', label: '申请单号', type: 'text', column: { width: '188px' }, summary: { kind: 'text', defaultMetric: 'none' } },
  { key: 'customer_name', label: '客户 / 抬头', type: 'text', column: { width: '200px' }, summary: { kind: 'text', defaultMetric: 'none' } },
  { key: 'contract_name', label: '合同名称', type: 'text', column: { width: '168px' }, summary: { kind: 'text', defaultMetric: 'none' } },
  {
    key: 'invoice_type',
    label: '发票类型',
    type: 'enum',
    options: invoiceTypeOptions,
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'invoice_amount',
    label: '开票金额',
    type: 'number',
    column: { align: 'right', width: '168px' },
    filter: true,
    sort: true,
    summary: { kind: 'currency', defaultMetric: 'sum' },
  },
  {
    key: 'invoice_title_text',
    label: '开票抬头',
    type: 'text',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    options: invoiceStatusOptions,
    column: { align: 'center', width: '116px' },
    filter: true,
    sort: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'invoice_effective_status',
    label: '发票状态',
    type: 'enum',
    options: invoiceEffectiveStatusOptions,
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  { key: 'applicant_name', label: '申请人', type: 'text', column: { width: '144px' }, summary: { kind: 'text', defaultMetric: 'none' } },
  { key: 'created_time', label: '创建时间', type: 'date', column: false, filter: true, sort: true, export: true, summary: { kind: 'date', defaultMetric: 'none' } },
  { key: 'issued_time', label: '开票时间', type: 'date', filter: true, sort: true, summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true } },
]

const projectedFields = projectListFieldCatalog(fields)
const filterFieldsRef = computed(() => projectedFields.filterFields)
const sortFieldsRef = computed(() => projectedFields.sortFields)

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'invoice_amount', label: '开票金额合计', metric: 'sum', compact: true },
  { apiKey: 'invoice_amount', label: '单张均值', metric: 'avg', compact: true },
  { apiKey: 'issued_time', label: '未开票', metric: 'empty_count', unit: '张', warnWhenPositive: true },
]

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})

// ==================== 权限 ====================
const canCreateInvoice = computed(() => permissionStore.hasPermission('invoice:create'))
const canCreateInvoiceTitle = computed(() => permissionStore.hasPermission('invoice:title:create'))
const canMarkInvoiced = computed(() => permissionStore.hasPermission('invoice:mark_issued'))
const canExportInvoices = computed(() => permissionStore.hasPermission('invoice:export'))

interface InvoiceListExportContext {
  tab: InvoiceExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const resolveSummaryTab = (): InvoiceExportTab => (
  activeTab.value === 'pending' || activeTab.value === 'approved' || activeTab.value === 'invoiced'
    ? activeTab.value
    : 'all'
)

const effectiveFilters = computed(() => {
  const tabStatus = activeTab.value === 'pending'
    ? 'PENDING_REVIEW'
    : activeTab.value === 'approved'
      ? 'APPROVED'
      : activeTab.value === 'invoiced'
        ? 'ISSUED'
        : null
  return tabStatus === null
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status'])
})

const listSummary = useListSummary({
  resource: 'invoices',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: effectiveFilters.value,
  }),
})

const currentInvoiceListContext = (): InvoiceListExportContext => ({
  tab: activeTab.value === 'pending' || activeTab.value === 'approved' || activeTab.value === 'invoiced'
    ? activeTab.value
    : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportInvoiceFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentInvoiceListContext()
    const payload: ListExportPayload<InvoiceExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return invoiceApi.exportInvoiceApplications(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '发票申请列表',
    tabs.find((tab) => tab.key === activeTab.value)?.label ?? '全部申请',
    new Date(),
  ),
})


const canDeleteInvoiceApplicationRow = (row: InvoiceApplicationResponse): boolean => {
  if (!canCreateInvoice.value) return false
  if (row.approval_phase === 'pending_review' || row.approval_phase === 'approved') return false
  return row.status === 'DRAFT' || row.status === 'REJECTED'
}

// ==================== Methods ====================
const fetchCustomers = async (): Promise<void> => {
  try {
    const response = await customerApi.getCustomers({ skip: 0, limit: 100 })
    customerOptions.value = normalizePaginatedResponse(response).items
  } catch (error) {
    handleApiError(error, '获取客户列表')
  }
}

const fetchInvoiceApplications = async (options?: { append?: boolean }): Promise<boolean> => {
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
    const tabStatus = activeTab.value === 'pending'
      ? 'PENDING_REVIEW'
      : activeTab.value === 'approved'
        ? 'APPROVED'
        : activeTab.value === 'invoiced'
          ? 'ISSUED'
          : null
    const effectiveFilters = tabStatus === null
      ? activeFilters.value
      : withoutFilterFields(activeFilters.value, ['status'])
    const params: InvoiceApplicationQueryParams = {
      page: pagination.current,
      page_size: pagination.pageSize,
      ...(tabStatus !== null ? { status: tabStatus } : {}),
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value })
    }

    const response = await invoiceApi.getInvoiceApplications(params)
    if (requestId !== listRequestId.value) return false
    const items = response.items ?? []
    if (append) {
      const existingIds = new Set(tableData.value.map((item) => item.id))
      const nextItems = items.filter((item) => !existingIds.has(item.id))
      tableData.value = [...tableData.value, ...nextItems]
    } else {
      tableData.value = items
    }
    pagination.total = response.total ?? 0
    return true
  } catch (error) {
    if (requestId !== listRequestId.value) return false
    if (append) {
      pagination.current = Math.max(1, pagination.current - 1)
      handleApiError(error, '加载更多发票申请')
    } else {
      loadError.value = toFeedbackError(error, '发票申请列表')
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
const refreshInvoiceListAfterMutation = async (operationLabel: string): Promise<boolean> => {
  void listSummary.refresh({ force: true })
  const refreshed = await fetchInvoiceApplications()
  if (!refreshed) {
    toast.warning(`${operationLabel}已成功，但发票申请列表刷新失败，请稍后重试。`)
  }
  return refreshed
}

const handleInvoiceMutationSuccess = async (operationLabel = '发票申请保存'): Promise<void> => {
  await refreshInvoiceListAfterMutation(operationLabel)
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'invoices.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeSummaries,
  defaultBuiltInTabKey: 'all',
  filterFields: filterFieldsRef,
  sortFields: sortFieldsRef,
  sanitizeTeamViewFilters: (filters) =>
    sanitizeTeamViewFiltersByPermission(filters, {
      fields,
      hasViewAll: permissionStore.hasPermission('invoice:view:all'),
      currentUserId: userStore.userInfo?.id,
    }),
  refresh: () => {
    void listSummary.refresh()
    return fetchInvoiceApplications()
  },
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

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  activeFilters.value = filters
  if (!isCustomFilterViewTab(activeTab.value) && filters.some((filter) => filter.field === 'status')) {
    activeTab.value = 'all'
  }
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  void listSummary.refresh()
  fetchInvoiceApplications()
}

const handleReset = (): void => {
  activeFilters.value = []
  pagination.current = 1
  void listSummary.refresh()
  fetchInvoiceApplications()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  pagination.current = 1
  void listSummary.refresh()
  void fetchInvoiceApplications()
}

const handleSearchClear = (): void => {
  search.value = ''
  pagination.current = 1
  void listSummary.refresh()
  void fetchInvoiceApplications()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  fetchInvoiceApplications()
}

const handleSortReset = (): void => {
  activeSorts.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  fetchInvoiceApplications()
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
  fetchInvoiceApplications()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  fetchInvoiceApplications()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value) return
  if (tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchInvoiceApplications({ append: true })
}

const handleCreate = (): void => {
  invoiceApplicationDialogMode.value = 'create'
  editingInvoiceApplication.value = null
  invoiceApplicationDialogOpen.value = true
}

const handleViewDetail = (record: InvoiceApplicationResponse): void => {
  selectedInvoiceId.value = record.id
  invoiceDetailSheetVisible.value = true
}

const handleEdit = (record: InvoiceApplicationResponse): void => {
  invoiceApplicationDialogMode.value = 'edit'
  editingInvoiceApplication.value = record
  invoiceApplicationDialogOpen.value = true
}

const handleInvoiceApplicationDialogClose = (open: boolean): void => {
  invoiceApplicationDialogOpen.value = open
  if (!open) {
    editingInvoiceApplication.value = null
  }
}

const handleInvoiceApplicationSuccess = async (): Promise<void> => {
  invoiceApplicationDialogOpen.value = false
  editingInvoiceApplication.value = null
  await handleInvoiceMutationSuccess('发票申请保存')
}

const handleInvoiceDetailSheetVisibleChange = (visible: boolean): void => {
  invoiceDetailSheetVisible.value = visible
  if (!visible) {
    selectedInvoiceId.value = null
  }
}

const handleInvoiceDetailRefresh = async (): Promise<void> => {
  await handleInvoiceMutationSuccess('发票申请更新')
}

const handleSubmitApproval = async (record: InvoiceApplicationResponse): Promise<void> => {
  try {
    const result = await approvalGenericApi.submitApproval('INVOICE', record.id)

    if (result.approval_id === 0 && result.status === 'APPROVED') {
      toast.success('发票申请已自动批准')
    } else {
      toast.success('发票申请已提交审批')
    }

    await refreshInvoiceListAfterMutation('发票申请提交')
  } catch (error) {
    handleApiError(error, '提交审批')
  }
}

const handleWithdraw = async (record: InvoiceApplicationResponse): Promise<void> => {
  const confirmed = await confirmDialog('确定要撤回该发票申请吗？撤回后可以重新编辑。', '撤回确认')
  if (!confirmed) return

  try {
    await approvalGenericApi.cancelApproval('INVOICE', record.id)
    toast.success('发票申请已撤回')
    await refreshInvoiceListAfterMutation('发票申请撤回')
  } catch (error) {
    handleApiError(error, '撤回审批')
  }
}

const isInvoiceDeleting = (invoiceId: number): boolean => deletingInvoiceIds.value.has(invoiceId)

const handleDelete = async (record: InvoiceApplicationResponse): Promise<void> => {
  if (isInvoiceDeleting(record.id)) return

  const confirmed = await confirmDialog(
    `确定删除发票申请“${record.application_number}”吗？仅草稿或已驳回的申请可以删除，删除后无法恢复。`,
    '删除发票申请',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingInvoiceIds.value = new Set(deletingInvoiceIds.value).add(record.id)
  try {
    await invoiceApi.deleteInvoiceApplication(record.id)
    toast.success(`发票申请“${record.application_number}”已删除`)
    await refreshInvoiceListAfterMutation('发票申请删除')
  } catch (error) {
    handleApiError(error, '删除发票申请')
  } finally {
    const nextIds = new Set(deletingInvoiceIds.value)
    nextIds.delete(record.id)
    deletingInvoiceIds.value = nextIds
  }
}

const handleMarkInvoiced = (record: InvoiceApplicationResponse): void => {
  issuingInvoiceApplication.value = record
  markIssuedDialogOpen.value = true
}

const toInvoiceRow = (row: Record<string, unknown>): InvoiceApplicationResponse => {
  return row as unknown as InvoiceApplicationResponse
}

const viewInvoiceRow = (row: Record<string, unknown>): void => {
  handleViewDetail(toInvoiceRow(row))
}

const editInvoiceRow = (row: Record<string, unknown>): void => {
  handleEdit(toInvoiceRow(row))
}

const submitInvoiceRow = (row: Record<string, unknown>): void => {
  void handleSubmitApproval(toInvoiceRow(row))
}

const withdrawInvoiceRow = (row: Record<string, unknown>): void => {
  void handleWithdraw(toInvoiceRow(row))
}

const markIssuedInvoiceRow = (row: Record<string, unknown>): void => {
  handleMarkInvoiced(toInvoiceRow(row))
}

const downloadInvoiceRow = (row: Record<string, unknown>): void => {
  void downloadInvoiceFile(toInvoiceRow(row))
}

const deleteInvoiceRow = (row: Record<string, unknown>): void => {
  void handleDelete(toInvoiceRow(row))
}

const getRowActions = (row: InvoiceApplicationResponse): TableRowActionSet => ({
  primaryActions: [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      handler: viewInvoiceRow,
      icon: Eye
    },
    {
      id: 'edit',
      label: '编辑',
      desktopPrimary: true,
      resultType: 'entity-updated',
      handler: editInvoiceRow,
      visible: (row.status === 'DRAFT' || row.status === 'REJECTED') && canCreateInvoice.value,
      icon: Pencil
    },
    {
      id: 'download',
      label: '下载',
      desktopPrimary: true,
      resultType: 'none',
      handler: downloadInvoiceRow,
      visible: hasDownloadableInvoiceFile(row),
      icon: Download
    }
  ],
  secondaryActions: [
    {
      id: 'submit',
      label: '提交',
      desktopPrimary: true,
      risk: 'approval',
      resultType: 'status-changed',
      handler: submitInvoiceRow,
      visible: row.status === 'DRAFT' && canCreateInvoice.value,
      icon: Send
    },
    {
      id: 'withdraw',
      label: '撤回',
      desktopPrimary: true,
      risk: 'state-transition',
      resultType: 'status-changed',
      handler: withdrawInvoiceRow,
      visible: row.status === 'PENDING_REVIEW',
      icon: RotateCcw
    },
    {
      id: 'issue-invoice',
      label: '开票',
      desktopPrimary: true,
      risk: 'state-transition',
      resultType: 'status-changed',
      handler: markIssuedInvoiceRow,
      visible: row.status === 'APPROVED' && canMarkInvoiced.value,
      icon: Stamp
    },
    {
      id: 'delete',
      label: '删除',
      handler: deleteInvoiceRow,
      disabled: isInvoiceDeleting(row.id),
      disabledReason: isInvoiceDeleting(row.id) ? '删除处理中' : undefined,
      risk: 'destructive',
      resultType: 'entity-deleted',
      visible: canDeleteInvoiceApplicationRow(row),
      icon: Trash2,
      destructive: true,
      separator: true
    }
  ]
})

const handleMarkIssuedDialogOpenChange = (open: boolean): void => {
  markIssuedDialogOpen.value = open
  if (!open) {
    issuingInvoiceApplication.value = null
  }
}

const handleInvoiceIssued = async (): Promise<void> => {
  markIssuedDialogOpen.value = false
  issuingInvoiceApplication.value = null
  await handleInvoiceMutationSuccess('发票开票状态更新')
}

const downloadInvoiceFile = async (row: InvoiceApplicationResponse): Promise<void> => {
  const download = resolveInvoiceDownload(row)
  if (typeof download === 'string') {
    toast.warning(download)
    return
  }

  try {
    toast.info('正在下载发票文件')
    await downloadResolvedInvoice(download)
  } catch (error) {
    handleApiError(error, '下载发票文件')
  }
}

// ==================== 格式化函数 ====================

const getInvoiceTypeText = (type: string): string => {
  const map: Record<string, string> = {
    'VAT_SPECIAL': '增值税专用发票',
    'VAT_NORMAL': '增值税普通发票',
    'VAT_GENERAL': '增值税普通发票',
    'COMMON': '普通发票'
  }
  return map[type] ?? type
}

const formatDateTime = (dateStr: string): string => {
  const date = new Date(dateStr)
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  })
}

// ==================== Lifecycle ====================
const route = useRoute()
watch(
  () => route.query['invoiceId'],
  (raw) => {
    const text = Array.isArray(raw) ? raw[0] : raw
    const id = typeof text === 'string' ? Number.parseInt(text, 10) : Number.NaN
    if (Number.isFinite(id) && id > 0) {
      selectedInvoiceId.value = id
      invoiceDetailSheetVisible.value = true
    }
  },
  { immediate: true },
)
onMounted(() => {
  void customFilterViews.loadCustomViews()
  fetchCustomers()
  void listSummary.refresh()
  fetchInvoiceApplications()
})

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateInvoice],
  actions: () => [
    {
      id: 'create-invoice',
      label: '新建发票',
      icon: Plus,
      type: 'primary',
      handler: handleCreate,
      visible: canCreateInvoice.value,
      ariaLabel: '新建发票申请'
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
      activeSorts.value = []
    }
    void listSummary.refresh()
    fetchInvoiceApplications()
  }
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="invoices-page">
    <!-- DataTable -->
    <DataTable
      :export-enabled="canExportInvoices"
      export-title="发票申请列表"
      :export-handler="exportInvoiceFields"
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
      empty-title="暂无发票申请"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="application_number"
      :get-row-label="(row) => `发票申请 ${row.application_number || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="application_number"
      mobile-subtitle-key="customer_name"
      mobile-status-key="status"
      :mobile-meta-keys="['contract_name', 'applicant_name', 'created_time']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      v-model:filters="activeFilters"
      v-model:sorts="activeSorts"
      view-key="invoices.list"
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
      search-placeholder="搜索申请编号、客户、合同、抬头、税号或发票号码"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @retry="fetchInvoiceApplications"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @row-click="handleViewDetail"
      @load-more="handleLoadMore"
      :active-view-scope="customFilterViews.activeViewScope.value"
      :active-view-name="customFilterViews.activeViewName.value"
      :can-manage-team-view="customFilterViews.canManageTeamView.value"
      :team-view-dirty="customFilterViews.isTeamViewDirty.value"
      :team-view-dirty-summary="customFilterViews.teamViewDirtySummary.value"
      :update-team-view-loading="customFilterViews.updatingTeamView.value"
      @update-team-view="void customFilterViews.updateActiveTeamViewConfig()"
      @restore-team-view="void customFilterViews.restoreTeamViewOriginal()"
      @save-personal-view="void customFilterViews.saveTeamViewAsPersonal()"
      summary-enabled
      :summary-data="listSummary.data.value"
      :summary-loading="listSummary.loading.value"
      :summary-error="listSummary.error.value"
      :summary-preferences="isCustomFilterViewTab(activeTab) ? activeSummaries : undefined"
      summary-unit="张"
      :mobile-summary-metrics="mobileSummaryMetrics"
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
      <template v-if="canCreateInvoice && !isMobile" #tableTools>
        <Button
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          @click="handleCreate"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建发票
        </Button>
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card__header">
          <MobileMonogram :name="row.customer_name || row.invoice_title_text || row.application_number" />
          <div class="crm-mobile-card__heading">
            <div class="crm-mobile-card__title">
              {{ row.customer_name || row.invoice_title_text || row.application_number }}
            </div>
            <div class="crm-mobile-card__subline">
              {{ row.contract_name || row.invoice_title_text || '-' }}
            </div>
          </div>
          <MobileStatusDot
            :label="getStatusPresentation('invoiceApplication', row.status).label"
            :tone="getStatusPresentation('invoiceApplication', row.status).tone"
          />
        </div>
        <div class="crm-mobile-card__kpi crm-mobile-card__kpi--between">
          <AmountText class="crm-mobile-card__amount" :value="row.invoice_amount" size="lg" tone="warning" />
          <span class="crm-mobile-card__number">{{ row.application_number }}</span>
        </div>
        <div class="crm-mobile-card__footer crm-mobile-card__footer--wrap">
          <span>{{ getInvoiceTypeText(row.invoice_type) }}</span>
          <span>申请人：{{ row.applicant_name || '-' }}</span>
          <span>{{ formatDateTime(row.created_time) }}</span>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 申请单号（含发票类型） -->
      <template #cell-application_number="{ row }">
        <div class="data-table-stacked-cell">
          <span class="link-text block min-w-0 max-w-full truncate" @click.stop="handleViewDetail(row)">
            {{ row.application_number }}
          </span>
          <span
            v-if="row.invoice_type"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ getInvoiceTypeText(row.invoice_type) }}
          </span>
        </div>
      </template>

      <!-- 客户名称（含开票抬头） -->
      <template #cell-customer_name="{ row }">
        <div class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full truncate text-body text-foreground">{{ row.customer_name || '-' }}</span>
          <span
            v-if="row.invoice_title_text"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ row.invoice_title_text }}
          </span>
        </div>
      </template>

      <!-- 合同名称 -->
      <template #cell-contract_name="{ row }">
        <span class="block min-w-0 max-w-full truncate">{{ row.contract_name || '-' }}</span>
      </template>

      <!-- 开票金额 -->
      <template #cell-invoice_amount="{ row }">
        <AmountText :value="row.invoice_amount" tone="warning" />
      </template>

      <!-- 状态（含发票有效状态） -->
      <template #cell-status="{ row }">
        <div class="data-table-stacked-cell">
          <StatusBadge :status="row.status" type="invoiceApplication" />
          <StatusBadge
            v-if="row.invoice_effective_status"
            type="invoiceEffectiveStatus"
            :status="row.invoice_effective_status"
            size="small"
          />
        </div>
      </template>

      <!-- 申请人（含创建时间） -->
      <template #cell-applicant_name="{ row }">
        <div class="data-table-stacked-cell">
          <PersonAvatar
            :name="row.applicant_name"
            :seed="row.applicant_id ?? row.applicant_name"
          />
          <span
            v-if="row.created_time"
            class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground"
          >
            {{ formatDateTime(row.created_time) }}
          </span>
        </div>
      </template>
    </DataTable>

    <InvoiceMarkIssuedDialog
      v-if="issuingInvoiceApplication"
      :open="markIssuedDialogOpen"
      :application-id="issuingInvoiceApplication.id"
      @update:open="handleMarkIssuedDialogOpenChange"
      @issued="handleInvoiceIssued"
    />

    <InvoiceApplicationFormDialog
      :open="invoiceApplicationDialogOpen"
      :mode="invoiceApplicationDialogMode"
      :application="editingInvoiceApplication"
      :can-create-invoice-title="canCreateInvoiceTitle"
      @update:open="handleInvoiceApplicationDialogClose"
      @success="handleInvoiceApplicationSuccess"
    />

    <InvoiceDetailSheet
      :invoice-id="selectedInvoiceId"
      :visible="invoiceDetailSheetVisible"
      @update:visible="handleInvoiceDetailSheetVisibleChange"
      @refresh="handleInvoiceDetailRefresh"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.invoices-page {
  padding: var(--page-padding) var(--page-padding) var(--page-padding);
  display: flex;
  flex-direction: column;
  gap: $space-6;
  min-height: 0;
  flex: 1;
}

@media (max-width: $bp-sm - 1) {
  .invoices-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
    gap: $space-3;
  }
}

// 申请单号是行主标识，对齐客户名称
.link-text {
  color: hsl(var(--foreground));
  font-weight: 600;
  cursor: pointer;
}

// 申请单号单元格（含下载入口）
.application-number-cell {
  display: flex;
  align-items: center;
  gap: $space-2;
}


</style>
