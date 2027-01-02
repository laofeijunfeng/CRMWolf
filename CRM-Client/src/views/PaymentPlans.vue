<script setup lang="ts">
/**
 * PaymentPlans.vue - 回款计划页面
 *
 * 当前 /payments/plans 路由页面：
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
import { useRoute } from 'vue-router'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  isPendingCommandResponse,
  operationIdFromError,
  pollCommandStatus,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import { toast } from 'vue-sonner'
import { Plus, Eye, Pencil, CheckCircle, Trash2 } from 'lucide-vue-next'
import { AmountText, DataTable, MobileMonogram, MobileStatusDot, TableRowActions, TopBarTabs, type TableRowActionSet } from '@/components/crmwolf'
import { Button } from '@/components/ui/button'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import type { MobileSummaryMetricConfig } from '@/components/crmwolf/MobileListSummaryBar.vue'
import { confirmDialog } from '@/utils/confirmDialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import PaymentPlanDetailSheet from '@/components/panels/PaymentPlanDetailSheet.vue'
import PaymentRecordDialog from '@/components/dialogs/PaymentRecordDialog.vue'
import PaymentPlanFormDialog from '@/components/dialogs/PaymentPlanFormDialog.vue'
import paymentApi, {
  type PaymentRecordCreate,
  type PaymentRecordResponse,
  type PaymentPlanWithDetails,
  type PaymentPlanListParams,
  type PaymentPlanExportTab,
} from '@/api/payment'
import { type ListExportPayload } from '@/api/listExport'
import { usePermissionStore } from '@/stores/permissions'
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
import type { FormSuccessPayload } from '@/types/actionOutcome'

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const permissionStore = usePermissionStore()
const headerStore = useHeaderStore()
const userStore = useUserStore()
const route = useRoute()
const isMobile = useMobileViewport()

// ==================== State ====================
const loading = ref(false)
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<PaymentPlanWithDetails[]>([])
const selectedPlanId = ref<number | null>(null)
const selectedPlanNumber = computed<string | undefined>(() => tableData.value.find((row) => row.id === selectedPlanId.value)?.plan_number)
const planSheetVisible = ref(false)
const selectedConfirmPlan = ref<PaymentPlanWithDetails | null>(null)
const paymentRecordIdempotencyKey = ref<string | null>(null)
const paymentRecordCommandOptions = ref<CommandRequestOptions | null>(null)
const registerDialogOpen = ref(false)
const registerSubmitting = ref(false)
const deletingPlanIds = ref<Set<number>>(new Set())
const planFormDialogOpen = ref(false)
const planFormMode = ref<'create' | 'edit'>('create')
const editingPlan = ref<PaymentPlanWithDetails | null>(null)
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
const search = ref('')

const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '全部计划' },
  { key: 'pending', label: '待登记' },
  { key: 'partial', label: '部分回款' },
  { key: 'completed', label: '已登记' }
]

const activeTab = ref('all')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })

// Badge counts from store（暂不使用，保留供未来扩展）
// const tabBadgeCounts = computed(() => ({
//   pending: paymentPlansStore.pendingCount,
//   partial: paymentPlansStore.partialCount,
//   completed: paymentPlansStore.completedCount,
//   all: paymentPlansStore.total
// }))

// ==================== 列表字段注册表 ====================
const paymentPlanStatusOptions = [
  { value: 'PENDING', label: '待登记' },
  { value: 'PARTIAL', label: '部分回款' },
  { value: 'COMPLETED', label: '已登记' },
  { value: 'OVERDUE', label: '已逾期' }
]

const fields: ListFieldDefinition[] = [
  { key: 'plan_number', label: '计划编号', type: 'text', column: { width: '150px' }, summary: true },
  { key: 'stage_name', label: '阶段名称', type: 'text', column: { width: '120px' }, summary: true },
  { key: 'customer_name', label: '客户名称', type: 'text', column: true, summary: true },
  { key: 'contract_name', label: '合同名称', type: 'text', column: true, summary: true },
  {
    key: 'plan_amount',
    label: '计划金额',
    type: 'number',
    column: { align: 'right', width: '168px' },
    filter: { apiKey: 'planned_amount' },
    sort: { apiKey: 'planned_amount' },
    summary: { apiKey: 'planned_amount', kind: 'currency', defaultMetric: 'sum' }
  },
  {
    key: 'due_date',
    label: '计划日期',
    type: 'date',
    column: true,
    filter: true,
    sort: true,
    summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true }
  },
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    options: paymentPlanStatusOptions,
    column: { align: 'center' },
    filter: true,
    sort: true,
    summary: true
  },
]

const projectedFields = projectListFieldCatalog(fields)
const filterFields = computed(() => projectedFields.filterFields)
const sortFields = computed(() => projectedFields.sortFields)
const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'planned_amount', label: '计划回款合计', metric: 'sum', compact: true },
  { apiKey: 'planned_amount', label: '单期均值', metric: 'avg', compact: true },
  { apiKey: 'due_date', label: '未填到期日', metric: 'empty_count', unit: '期', warnWhenPositive: true },
]

// ==================== 权限 ====================
const canCreatePlan = computed(() => permissionStore.hasPermission('payment:plan:create'))
const canEditPlan = computed(() => permissionStore.hasPermission('payment:plan:edit'))
const canDeletePlan = computed(() => permissionStore.hasPermission('payment:plan:delete'))
const canConfirmPayment = computed(() => permissionStore.hasPermission('payment:confirm'))
const canExportPlans = computed(() => permissionStore.hasPermission('payment:plan:export'))
const canViewAllPayments = computed(() => permissionStore.hasPermission('payment:view:all'))

interface PaymentPlanListExportContext {
  tab: PaymentPlanExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentPaymentPlanListContext = (): PaymentPlanListExportContext => ({
  tab: activeTab.value === 'pending' || activeTab.value === 'partial' || activeTab.value === 'completed'
    ? activeTab.value
    : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportPaymentPlanFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentPaymentPlanListContext()
    const payload: ListExportPayload<PaymentPlanExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return paymentApi.exportPaymentPlans(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '回款计划列表',
    tabs.find((tab) => tab.key === activeTab.value)?.label ?? '全部计划',
    new Date(),
  ),
})

const registerDefaultAmount = computed<number | null>(() => {
  const plan = selectedConfirmPlan.value
  if (plan === null) return null
  return plan.remaining_amount ?? plan.planned_amount ?? null
})
// 实际付款方默认取交易主体；未指定或看不到主体时回落客户名
const registerDefaultPayerName = computed<string>(() =>
  selectedConfirmPlan.value?.trade_party_name?.trim() ?? selectedConfirmPlan.value?.customer_name?.trim() ?? ''
)

// ==================== Methods ====================
const fetchPaymentPlans = async (options?: { append?: boolean }): Promise<boolean> => {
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
      ? 'PENDING'
      : activeTab.value === 'partial'
        ? 'PARTIAL'
        : activeTab.value === 'completed'
          ? 'COMPLETED'
          : null
    const effectiveFilters = tabStatus === null
      ? activeFilters.value
      : withoutFilterFields(activeFilters.value, ['status'])
    const params: PaymentPlanListParams = {
      page: pagination.current,
      page_size: pagination.pageSize,
      ...(tabStatus !== null ? { status: tabStatus } : {}),
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value })
    }

    const data = await paymentApi.listPaymentPlans(params)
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
      handleApiError(error, '加载更多回款计划')
    } else {
      loadError.value = toFeedbackError(error, '回款计划列表')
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

const resolveSummaryTab = (): PaymentPlanExportTab => (
  activeTab.value === 'pending' || activeTab.value === 'partial' || activeTab.value === 'completed'
    ? activeTab.value
    : 'all'
)

const effectiveFilters = computed(() => {
  const tabStatus = activeTab.value === 'pending'
    ? 'PENDING'
    : activeTab.value === 'partial'
      ? 'PARTIAL'
      : activeTab.value === 'completed'
        ? 'COMPLETED'
        : null
  return tabStatus === null
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status'])
})

const listSummary = useListSummary({
  resource: 'payment_plans',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: effectiveFilters.value,
  }),
})

const refreshActivePaymentPlanView = (options?: { forceSummary?: boolean }): Promise<boolean> => {
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return fetchPaymentPlans()
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'payment-plans.list',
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
  refresh: () => refreshActivePaymentPlanView(),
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
  void refreshActivePaymentPlanView()
}

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  activeFilters.value = filters
  if (!isCustomFilterViewTab(activeTab.value) && filters.some((filter) => filter.field === 'status')) {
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
  fetchPaymentPlans()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  fetchPaymentPlans()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value) return
  if (tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchPaymentPlans({ append: true })
}

const handleCreatePlan = (): void => {
  editingPlan.value = null
  planFormMode.value = 'create'
  planFormDialogOpen.value = true
}

const handleViewDetail = (row: PaymentPlanWithDetails): void => {
  selectedPlanId.value = row.id
  planSheetVisible.value = true
}

const openPlanDetailFromQuery = (value: unknown): void => {
  const rawValue: unknown = Array.isArray(value) ? value[0] : value
  if (typeof rawValue !== 'string' || rawValue.trim() === '') return

  const planId = Number(rawValue)
  if (!Number.isInteger(planId) || planId <= 0) return

  selectedPlanId.value = planId
  planSheetVisible.value = true
}

const handleEdit = (row: PaymentPlanWithDetails): void => {
  editingPlan.value = row
  planFormMode.value = 'edit'
  planFormDialogOpen.value = true
}

const handleConfirmPayment = (row: PaymentPlanWithDetails): void => {
  selectedConfirmPlan.value = row
  registerDialogOpen.value = true
  const commandOptions = createCommandRequestOptions()
  paymentRecordCommandOptions.value = commandOptions
  paymentRecordIdempotencyKey.value = commandOptions.idempotencyKey ?? null
}

const handlePlanSheetVisibleChange = (visible: boolean): void => {
  planSheetVisible.value = visible
  if (!visible) {
    selectedPlanId.value = null
  }
}

const handlePlanSheetRefresh = async (): Promise<void> => {
  const refreshed = await refreshActivePaymentPlanView({ forceSummary: true })
  if (!refreshed) {
    toast.warning('操作已完成，但回款计划列表刷新失败，请稍后重试。')
  }
}

const handlePlanFormSuccess = async (_payload?: FormSuccessPayload): Promise<void> => {
  const refreshed = await refreshActivePaymentPlanView({ forceSummary: true })
  if (!refreshed) {
    toast.warning('回款计划已保存，但回款计划列表刷新失败，请稍后重试。')
  }
}

const handlePlanFormOpenChange = (open: boolean): void => {
  planFormDialogOpen.value = open
  if (!open) {
    editingPlan.value = null
  }
}

const handleRegisterDialogOpenChange = (open: boolean): void => {
  registerDialogOpen.value = open
  if (!open && !registerSubmitting.value) {
    selectedConfirmPlan.value = null
    paymentRecordIdempotencyKey.value = null
    paymentRecordCommandOptions.value = null
  }
}

function paymentRecordFromCommand(result: CommandExecutionResponse): PaymentRecordResponse | null {
  if (result.status !== 'SUCCEEDED') return null
  const data = result.data
  if (typeof data !== 'object' || data === null) return null
  if (!('id' in data) || typeof data.id !== 'number') return null
  return data as PaymentRecordResponse
}

async function recoverPaymentRecord(options: CommandRequestOptions): Promise<PaymentRecordResponse | null> {
  try {
    const result = await pollCommandStatus(options.operationId ?? '', { attempts: 8, intervalMs: 500 })
    const response = paymentRecordFromCommand(result)
    if (response !== null) return response
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      handleOutcomeUnknown('回款登记')
      return null
    }
    toast.error('回款登记失败', { description: result.error?.message ?? '请稍后重试' })
    return null
  } catch {
    // Keep the existing idempotency-key resolver as a compatibility fallback
    // for records created before the durable command endpoint was introduced.
    const idempotencyKey = options.idempotencyKey
    if (idempotencyKey === undefined || idempotencyKey === null || idempotencyKey.length === 0) {
      handleOutcomeUnknown('回款登记')
      return null
    }
    try {
      return await paymentApi.resolvePaymentRecordWithRetry(idempotencyKey)
    } catch {
      handleOutcomeUnknown('回款登记')
      return null
    }
  }
}

const handleRegisterSubmit = async (payload: PaymentRecordCreate): Promise<void> => {
  const plan = selectedConfirmPlan.value
  if (plan === null) return

  registerSubmitting.value = true
  const commandOptions = paymentRecordCommandOptions.value ?? createCommandRequestOptions()
  paymentRecordCommandOptions.value = commandOptions
  paymentRecordIdempotencyKey.value = commandOptions.idempotencyKey ?? null
  try {
    let response: PaymentRecordResponse | null = null
    try {
      const result = await paymentApi.createPaymentRecord(plan.id, payload, commandOptions)
      if (isPendingCommandResponse(result)) {
        response = await recoverPaymentRecord(commandOptions)
      } else {
        response = result
      }
    } catch (error: unknown) {
      const operationId = operationIdFromError(error)
      if (isNetworkOrTimeoutError(error) || operationId !== null || isOutcomeUnknown(error)) {
        response = await recoverPaymentRecord(
          operationId === null ? commandOptions : { ...commandOptions, operationId },
        )
      } else {
        throw error
      }
    }
    if (response === null) return

    let resultMessage = `本次登记 ¥${payload.actual_amount.toFixed(2)}`
    try {
      const updatedPlan = await paymentApi.getPaymentPlanDetail(plan.id)
      const statusLabel = updatedPlan.status === 'COMPLETED'
        ? '已登记'
        : updatedPlan.status === 'PARTIAL'
          ? '部分回款'
          : updatedPlan.status === 'OVERDUE'
            ? '已逾期'
            : '待登记'
      resultMessage += `，剩余 ¥${(updatedPlan.remaining_amount ?? 0).toFixed(2)}，计划状态：${statusLabel}`
    } catch {
      // 写入已成功；列表刷新仍会展示最终状态，避免把刷新失败误报为登记失败。
    }
    registerDialogOpen.value = false
    selectedConfirmPlan.value = null
    paymentRecordIdempotencyKey.value = null
    paymentRecordCommandOptions.value = null
    const refreshed = await refreshActivePaymentPlanView({ forceSummary: true })
    toast.success(`回款登记成功，${resultMessage}`, {
      description: refreshed
        ? '回款计划列表已同步。'
        : '回款已登记，但回款计划列表刷新失败，请稍后重试。',
    })
  } catch (error) {
    handleApiError(error, '登记回款')
  } finally {
    registerSubmitting.value = false
  }
}

const isPlanDeleting = (planId: number): boolean => deletingPlanIds.value.has(planId)

const handleDelete = async (row: PaymentPlanWithDetails): Promise<void> => {
  if (isPlanDeleting(row.id)) return

  const confirmed = await confirmDialog(
    `确定删除回款计划“${row.stage_name}”吗？${row.payment_records.length > 0 ? '该计划已存在关联回款记录，当前不可删除。' : '删除后无法恢复，相关合同回款状态将重新计算。'}`,
    '删除回款计划',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingPlanIds.value = new Set(deletingPlanIds.value).add(row.id)
  try {
    await paymentApi.deletePaymentPlan(row.id)
    if (selectedPlanId.value === row.id) {
      planSheetVisible.value = false
      selectedPlanId.value = null
    }
    const refreshed = await refreshActivePaymentPlanView({ forceSummary: true })
    toast.success(`回款计划“${row.stage_name}”已删除`, refreshed ? undefined : {
      description: '回款计划已删除，但回款计划列表刷新失败，请稍后重试。',
    })
  } catch (error) {
    handleApiError(error, '删除回款计划')
  } finally {
    const nextIds = new Set(deletingPlanIds.value)
    nextIds.delete(row.id)
    deletingPlanIds.value = nextIds
  }
}

const getRowActions = (row: PaymentPlanWithDetails): TableRowActionSet => ({
  primaryActions: [
    {
      id: 'detail',
      label: '查看详情',
      kind: 'detail',
      handler: () => handleViewDetail(row),
      icon: Eye
    },
    {
      id: 'confirm-payment',
      label: '确认回款',
      desktopPrimary: true,
      risk: 'state-transition',
      resultType: 'status-changed',
      handler: () => handleConfirmPayment(row),
      visible: canConfirmPayment.value && row.status !== 'COMPLETED',
      icon: CheckCircle
    }
  ],
  secondaryActions: [
    {
      id: 'edit',
      label: '编辑',
      resultType: 'entity-updated',
      handler: () => handleEdit(row),
      visible: canEditPlan.value,
      icon: Pencil
    },
    {
      id: 'delete',
      label: '删除',
      handler: (): void => { void handleDelete(row) },
      disabled: isPlanDeleting(row.id),
      disabledReason: isPlanDeleting(row.id) ? '删除处理中' : undefined,
      risk: 'destructive',
      resultType: 'entity-deleted',
      visible: canDeletePlan.value,
      icon: Trash2,
      destructive: true,
      separator: true
    }
  ]
})

// ==================== 格式化函数 ====================
const mapPaymentPlanStatus = (status: string): string => {
  const map: Record<string, 'pending' | 'partial' | 'completed' | 'overdue'> = {
    'PENDING': 'pending',
    'PARTIAL': 'partial',
    'COMPLETED': 'completed',
    'OVERDUE': 'overdue'
  }
  return Object.prototype.hasOwnProperty.call(map, status) ? map[status] ?? status : status
}

// ==================== Lifecycle ====================
onMounted(() => {
  void customFilterViews.loadCustomViews()
  void refreshActivePaymentPlanView()
  // paymentPlansStore.fetchCounts() // 暂时注释，store 中可能没有此方法
})

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreatePlan],
  actions: () => [
    {
      id: 'create-plan',
      label: '新建回款计划',
      icon: Plus,
      type: 'primary',
      handler: handleCreatePlan,
      visible: canCreatePlan.value,
      ariaLabel: '新建回款计划'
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
    customFilterViews.applyBuiltInTab(headerStore.activeTab)
    void refreshActivePaymentPlanView()
  }
})

watch(
  () => route.query['planId'],
  (planId) => {
    openPlanDetailFromQuery(planId)
  },
  { immediate: true }
)

defineExpose({
  activeTab,
  activeFilters,
  activeSorts,
  selectedPlanId,
  planSheetVisible,
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="payment-plans-page">
    <!-- DataTable -->
    <DataTable
      v-model:filters="activeFilters"
      v-model:search="search"
      :export-enabled="canExportPlans"
      export-title="回款计划列表"
      :export-handler="exportPaymentPlanFields"
      :fields="fields"
      :data="tableData"
      :loading="loading"
      :load-error="loadError"
      :page="pagination.current"
      :page-size="pagination.pageSize"
      :total="pagination.total"
      :sorts="activeSorts"
      view-key="payment-plans.list"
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
      summary-unit="期"
      :mobile-summary-metrics="mobileSummaryMetrics"
      search-enabled
      search-placeholder="搜索计划编号、客户、合同、商机或阶段"
      :search-loading="loading"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      empty-title="暂无回款计划"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="plan_number"
      :get-row-label="(row) => `回款计划 ${row.plan_number || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="plan_number"
      mobile-subtitle-key="contract_name"
      mobile-status-key="status"
      :mobile-meta-keys="['stage_name', 'customer_name', 'due_date']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      @filter-apply="handleFilterApply"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @update:sorts="activeSorts = $event"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @retry="refreshActivePaymentPlanView"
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
      <template v-if="canCreatePlan && !isMobile" #tableTools>
        <Button
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          @click="handleCreatePlan"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建回款计划
        </Button>
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card__header">
          <MobileMonogram :name="row.customer_name || row.contract_name || row.plan_number" />
          <div class="crm-mobile-card__heading">
            <div class="crm-mobile-card__title">
              {{ row.contract_name || row.plan_number || `#${row.id}` }}
            </div>
            <div class="crm-mobile-card__subline">
              {{ row.customer_name || '-' }}
            </div>
          </div>
          <MobileStatusDot
            :label="getStatusPresentation('paymentPlan', mapPaymentPlanStatus(row.status)).label"
            :tone="getStatusPresentation('paymentPlan', mapPaymentPlanStatus(row.status)).tone"
          />
        </div>
        <div class="crm-mobile-card__kpi crm-mobile-card__kpi--between">
          <AmountText class="crm-mobile-card__amount" :value="row.planned_amount" size="lg" tone="warning" />
          <span class="crm-mobile-card__number">{{ row.plan_number || `#${row.id}` }}</span>
        </div>
        <div class="crm-mobile-card__footer crm-mobile-card__footer--wrap">
          <span>阶段：{{ row.stage_name || '-' }}</span>
          <span>计划日期：{{ row.due_date || '-' }}</span>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 计划编号 -->
      <template #cell-plan_number="{ row }">
        <span
          class="number-cell number-cell-link block min-w-0 max-w-full truncate"
          @click.stop="handleViewDetail(row as PaymentPlanWithDetails)"
        >
          {{ row.plan_number || `#${row.id}` }}
        </span>
      </template>

      <!-- 客户名称 -->
      <template #cell-customer_name="{ row }">
        <span class="customer-name-link block min-w-0 max-w-full truncate">{{ row.customer_name || '-' }}</span>
      </template>

      <!-- 计划金额 -->
      <template #cell-plan_amount="{ row }">
        <AmountText :value="row.planned_amount" tone="warning" />
      </template>

      <!-- 状态 -->
      <template #cell-status="{ row }">
        <StatusBadge :status="mapPaymentPlanStatus(row.status)" type="paymentPlan" />
      </template>

    </DataTable>

    <PaymentPlanDetailSheet
      :plan-id="selectedPlanId"
      :plan-number="selectedPlanNumber"
      :visible="planSheetVisible"
      @update:visible="handlePlanSheetVisibleChange"
      @refresh="handlePlanSheetRefresh"
    />

    <PaymentPlanFormDialog
      :open="planFormDialogOpen"
      :mode="planFormMode"
      :plan="editingPlan"
      @update:open="handlePlanFormOpenChange"
      @success="handlePlanFormSuccess"
    />

    <PaymentRecordDialog
      :open="registerDialogOpen"
      :payment-plan-id="selectedConfirmPlan?.id ?? null"
      :default-amount="registerDefaultAmount"
      :default-payer-name="registerDefaultPayerName"
      :submitting="registerSubmitting"
      @update:open="handleRegisterDialogOpenChange"
      @submit="handleRegisterSubmit"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.payment-plans-page {
  padding: var(--page-padding) var(--page-padding) var(--page-padding);
  display: flex;
  flex-direction: column;
  gap: $space-6;
  min-height: 0;
  flex: 1;
}

@media (max-width: $bp-sm - 1) {
  .payment-plans-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
    gap: $space-3;
  }
}

// 客户名称链接
.customer-name-link {
  color: hsl(var(--brand));
  font-weight: 500;
  cursor: pointer;

  &:hover {
    color: hsl(var(--brand));
  }
}

// 编号单元格
.number-cell {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.number-cell-link {
  min-height: var(--touch-target);
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--foreground));
  cursor: pointer;
  font-weight: 600;
  text-align: left;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
    border-radius: var(--radius-md);
  }
}

</style>
