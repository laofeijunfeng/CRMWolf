<script setup lang="ts">
/**
 * Leads.vue - 线索管理页面
 *
 * 基于 MASTER.md §6.6 布局架构：
 * - AppLayout 提供 TopBar（56px）
 * - 页面 padding: 24px
 * - gap: 24px（组件间距）
 *
 * 改动清单：
 * - ✅ TopBar 集成（useHeaderStore）
 * - ✅ ContextTabs 组件（全部线索、公海线索）
 * - ✅ ListFilterPopover 筛选
 * - ✅ DataTable 组件
 * - ✅ V2 Design Tokens
 * - ✅ Flexbox 高度管理
 * - ✅ 使用 shadcn-vue 基础组件
 * - ✅ 保留业务逻辑（领取、分配、退回公海、标记无效、转化客户等）
 */
import { ref, reactive, computed, onMounted, watch, watchEffect } from 'vue'
import { handleApiError } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, ArrowRightLeft, CircleCheck, XCircle, Trash2, Pencil, UserPlus, Phone } from 'lucide-vue-next'
import { DataTable, MobileMonogram, MobileStatusDot, PersonAvatar, SelectField, TableRowActions, TextareaField, TopBarTabs } from '@/components/crmwolf'
import type { MobileSummaryMetricConfig, TableRowActionSet } from '@/components/crmwolf'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog'
import { confirmDelete, confirmDialog } from '@/utils/confirmDialog'
import { formatProductIntentName } from '@/utils/productIntent'
import LeadFormDialog from '@/components/LeadFormDialog.vue'
import LeadConvertDialog from '@/components/LeadConvertDialog.vue'
import LeadDetailSheet from '@/components/panels/LeadDetailSheet.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { leadApi, type Lead, type LeadDetail, type LeadListParams, type LeadOwnerFilterOption, type LeadExportTab } from '@/api/lead'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import { teamApi, type TeamMemberResponse } from '@/api/team'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { normalizePaginatedResponse } from '@/types/pagination'
import { serializeListQuery } from '@/utils/listQuery'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { useAcquisitionSourceOptions } from '@/composables/useAcquisitionSourceOptions'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const userStore = useUserStore()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const headerStore = useHeaderStore()

// ==================== State ====================
const loading = ref(false)
const isMobile = useMobileViewport()
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<Lead[]>([])
const userOptions = ref<TeamMemberResponse[]>([])
const ownerSelectOptions = computed(() => userOptions.value.map((user) => ({ value: String(user.id), label: user.name })))
const ownerFilterOptions = ref<LeadOwnerFilterOption[]>([])
const {
  filterSelectOptions: sourceFilterSelectOptions,
  loadFilterOptions: loadSourceFilterOptions,
} = useAcquisitionSourceOptions()

// LeadDetailSheet 状态
const sheetVisible = ref(false)
const selectedLeadId = ref<string | undefined>(undefined)
const showLeadCreateDialog = ref(false)
const showLeadEditDialog = ref(false)
const editingLead = ref<LeadDetail | null>(null)

// 转化为客户弹窗状态
const showConvertDialog = ref(false)
const convertLeadId = ref<string | null>(null)

const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// 分配线索弹窗
const assignModalVisible = ref(false)
const selectedLead = ref<Lead | null>(null)
const assignForm = reactive({ owner_id: '' as string | number })

// 标记无效弹窗
const invalidModalVisible = ref(false)
const selectedLeadForInvalid = ref<Lead | null>(null)
const invalidForm = reactive({ reason: '' })

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '全部线索' },
  { key: 'public', label: '公海线索' }
]

const activeTab = ref('all')

const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })

// ==================== 列表字段注册表 ====================
const leadStatusOptions = [
  { value: 0, label: '新建' },
  { value: 1, label: '跟进中' },
  { value: 3, label: '无效' }
]
const companyScaleOptions = [
  { value: '1-50人', label: '1-50人' },
  { value: '51-200人', label: '51-200人' },
  { value: '201-500人', label: '201-500人' },
  { value: '501-1000人', label: '501-1000人' },
  { value: '1000人以上', label: '1000人以上' }
]

const fields = computed<ListFieldDefinition[]>(() => {
  const catalog: ListFieldDefinition[] = [
    { key: 'public_id', label: '业务 ID', type: 'text', export: true, summary: false },
    { key: 'lead_name', label: '线索名称', type: 'text', column: { width: '220px' }, filter: true, sort: true, summary: { kind: 'text', defaultMetric: 'none' } },
    { key: 'contact_name', label: '联系人', type: 'text', column: { width: '148px' }, filter: true, sort: true, summary: { kind: 'text', defaultMetric: 'none' } },
    {
      key: 'contact_phone',
      label: '联系电话',
      type: 'text',
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'text', defaultMetric: 'empty_count', warnWhenEmpty: true },
    },
    {
      key: 'source',
      label: '来源',
      type: 'enum',
      options: sourceFilterSelectOptions.value,
      column: { width: '108px' },
      filter: true,
      sort: true,
      summary: { kind: 'enum', defaultMetric: 'none' },
    },
    { key: 'product_name', label: '产品', type: 'text', column: { width: '120px' }, filter: true, sort: true, summary: { kind: 'text', defaultMetric: 'none' } },
    { key: 'city', label: '城市', type: 'text', column: false, filter: true, sort: true, export: true, summary: { kind: 'text', defaultMetric: 'none' } },
    {
      key: 'company_scale',
      label: '规模',
      type: 'enum',
      options: companyScaleOptions,
      column: false,
      filter: true,
      sort: true,
      export: true,
      summary: { kind: 'enum', defaultMetric: 'none' },
    },
    {
      key: 'status',
      label: '状态',
      type: 'enum',
      options: leadStatusOptions,
      column: { align: 'center', width: '108px' },
      filter: true,
      sort: true,
      summary: { kind: 'enum', defaultMetric: 'none' },
    },
    {
      key: 'owner',
      label: '负责人',
      type: 'enum',
      options: ownerFilterOptions.value.map((owner) => ({
        value: owner.id,
        label: owner.name
      })),
      column: { width: '144px' },
      filter: { apiKey: 'owner_id' },
      sort: { apiKey: 'owner_id' },
      summary: { apiKey: 'owner_id', kind: 'enum', defaultMetric: 'none' },
    },
    { key: 'created_time', label: '创建时间', type: 'date', column: false, filter: true, sort: true, export: true, summary: { kind: 'date', defaultMetric: 'none' } },
    { key: 'last_modified_time', label: '最后更新', type: 'date', sort: true, summary: { kind: 'date', defaultMetric: 'none' } },
  ]
  return catalog
})

const projectedFields = computed(() => projectListFieldCatalog(fields.value))
const filterFieldsRef = computed(() => projectedFields.value.filterFields)
const sortFieldsRef = computed(() => projectedFields.value.sortFields)

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: '__total__', label: '命中线索数', metric: 'sum', unit: '条' },
  { apiKey: 'contact_phone', label: '未填手机号', metric: 'empty_count', unit: '条', warnWhenPositive: true },
  { apiKey: 'source', label: '未填来源', metric: 'empty_count', unit: '条', warnWhenPositive: true },
]
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})

// ==================== 权限 ====================
const canCreateLead = computed(() => permissionStore.hasPermission('lead:create'))
const canExportLeads = computed(() => permissionStore.hasPermission('lead:export'))

interface LeadListExportContext {
  tab: LeadExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const resolveSummaryTab = (): LeadExportTab => (activeTab.value === 'public' ? 'public' : 'all')

const listSummary = useListSummary({
  resource: 'leads',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: activeFilters.value,
  }),
})

const currentLeadListContext = (): LeadListExportContext => ({
  tab: activeTab.value === 'public' ? 'public' : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportLeadFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentLeadListContext()
    const payload: ListExportPayload<LeadExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return leadApi.exportLeads(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '线索列表',
    activeTab.value === 'public' ? '公海线索' : '全部线索',
    new Date(),
  ),
})
const canEditAllLead = computed(() => permissionStore.hasPermission('lead:edit:all'))
const canEditOwnLead = computed(() => permissionStore.hasPermission('lead:edit:own'))
const canDeleteAllLead = computed(() => permissionStore.hasPermission('lead:delete:all'))
const canDeleteOwnLead = computed(() => permissionStore.hasPermission('lead:delete:own'))
const canClaimLead = computed(() => permissionStore.hasPermission('lead:claim'))
const canAssignLead = computed(() => permissionStore.hasPermission('lead:assign'))
const canReturnLead = computed(() => permissionStore.hasPermission('lead:return'))
const canConvertLead = computed(() => permissionStore.hasPermission('lead:convert'))
const canAccessPublic = computed(() => permissionStore.hasAnyPermission(['lead:view:own', 'lead:view:all']))

// 行级权限检查函数
const canEditRow = (row: Lead): boolean => {
  if (canEditAllLead.value) return true
  if (canEditOwnLead.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canDeleteRow = (row: Lead): boolean => {
  if (canDeleteAllLead.value) return true
  if (canDeleteOwnLead.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canReturnRow = (row: Lead): boolean => {
  if (!canReturnLead.value) return false
  if (row.status !== 1) return false
  if (row.owner_id === null || row.owner_id === undefined || row.owner_id === '') return false
  if (canEditAllLead.value) return true
  if (canEditOwnLead.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

const canConvertRow = (row: Lead): boolean => {
  if (!canConvertLead.value) return false
  if (row.status !== 1) return false
  if (canEditAllLead.value) return true
  if (canEditOwnLead.value && row.owner_id === String(userStore.userInfo?.id)) return true
  return false
}

// ==================== Methods ====================
const fetchLeadList = async (options?: { append?: boolean }): Promise<boolean> => {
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
    const params: LeadListParams = {
      skip: (pagination.current - 1) * pagination.pageSize,
      limit: pagination.pageSize,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: activeFilters.value, sorts: activeSorts.value })
    }

    const response = activeTab.value === 'public'
      ? await leadApi.getPublicLeads(params)
      : await leadApi.getLeadList(params)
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
    loadError.value = toFeedbackError(error, '线索列表')
    return false
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
      loadingMore.value = false
    }
  }
}
const refreshLeadListAfterMutation = async (operationLabel: string): Promise<boolean> => {
  void listSummary.refresh({ force: true })
  const refreshed = await fetchLeadList()
  if (!refreshed) {
    toast.warning(`${operationLabel}已成功，但线索列表刷新失败，请稍后重试。`)
  }
  return refreshed
}

const handleLeadMutationSuccess = async (operationLabel = '线索保存'): Promise<void> => {
  await refreshLeadListAfterMutation(operationLabel)
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'leads.list',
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
      fields: fields.value,
      hasViewAll: permissionStore.hasPermission('lead:view:all'),
      currentUserId: userStore.userInfo?.id,
    }),
  refresh: () => {
    void listSummary.refresh()
    return fetchLeadList()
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
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  void listSummary.refresh()
  fetchLeadList()
}

const handleReset = (): void => {
  activeFilters.value = []
  pagination.current = 1
  void listSummary.refresh()
  fetchLeadList()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  pagination.current = 1
  void listSummary.refresh()
  void fetchLeadList()
}

const handleSearchClear = (): void => {
  search.value = ''
  pagination.current = 1
  void listSummary.refresh()
  void fetchLeadList()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  fetchLeadList()
}

const handleSortReset = (): void => {
  activeSorts.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  fetchLeadList()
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
  fetchLeadList()
}

const handlePageSizeChange = (pageSize: number): void => {
  pagination.pageSize = pageSize
  pagination.current = 1
  fetchLeadList()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value || tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchLeadList({ append: true })
}

const handleLeadDetailRefresh = async (): Promise<void> => {
  await handleLeadMutationSuccess('线索更新')
}

const handleViewDetail = (record: Lead): void => {
  selectedLeadId.value = record.id
  sheetVisible.value = true
}

const handleEdit = async (record: Lead): Promise<void> => {
  try {
    // Load before opening so the dialog's first paint already has stable form content.
    const lead = await leadApi.getLeadDetail(record.id)
    selectedLeadId.value = lead.id
    editingLead.value = lead
    showLeadEditDialog.value = true
  } catch (error) {
    handleApiError(error, '获取线索详情')
  }
}

const handleLeadEditDialogOpenChange = (open: boolean): void => {
  showLeadEditDialog.value = open
  if (!open) editingLead.value = null
}

const handleClaim = async (record: Lead): Promise<void> => {
  const confirmed = await confirmDialog(`确认要领取线索 "${record.lead_name}" 吗？`, '确认领取')
  if (!confirmed) return

  try {
    await leadApi.claimLead(record.id)
    toast.success('线索领取成功')
    await refreshLeadListAfterMutation('线索领取')
  } catch (error) {
    handleApiError(error, '领取线索')
  }
}

const handleAssignModal = async (record: Lead): Promise<void> => {
  selectedLead.value = record
  assignForm.owner_id = ''
  if (!userOptions.value.length) {
    await fetchUserOptions()
  }
  assignModalVisible.value = true
}

const handleAssignModalOk = async (): Promise<void> => {
  if (!selectedLead.value) return
  if (assignForm.owner_id === '') {
    toast.error('请选择负责人')
    return
  }

  try {
    await leadApi.assignLead(selectedLead.value.id, { owner_id: String(assignForm.owner_id) })
    toast.success('线索分配成功')
    assignModalVisible.value = false
    await refreshLeadListAfterMutation('线索分配')
  } catch (error) {
    handleApiError(error, '分配线索')
  }
}

const handleReturn = async (record: Lead): Promise<void> => {
  const confirmed = await confirmDialog(`确认要将线索 "${record.lead_name}" 退回公海吗？`, '确认退回')
  if (!confirmed) return

  try {
    await leadApi.returnLead(record.id)
    toast.success('线索已退回公海')
    await refreshLeadListAfterMutation('线索退回公海')
  } catch (error) {
    handleApiError(error, '退回线索到公海')
  }
}

const handleMarkInvalid = (record: Lead): void => {
  selectedLeadForInvalid.value = record
  invalidForm.reason = ''
  invalidModalVisible.value = true
}

const handleInvalidModalOk = async (): Promise<void> => {
  if (!selectedLeadForInvalid.value) return
  if (invalidForm.reason.trim() === '') {
    toast.error('请输入无效原因')
    return
  }

  try {
    await leadApi.markInvalid(selectedLeadForInvalid.value.id, { reason: invalidForm.reason })
    toast.success('线索已标记为无效')
    invalidModalVisible.value = false
    await refreshLeadListAfterMutation('线索无效标记')
  } catch (error) {
    handleApiError(error, '标记线索为无效')
  }
}

const handleConvert = (record: Lead): void => {
  convertLeadId.value = record.id
  showConvertDialog.value = true
}

const handleDelete = async (record: Lead): Promise<void> => {
  const confirmed = await confirmDelete(`线索 "${record.lead_name}"`)
  if (!confirmed) return

  try {
    await leadApi.deleteLead(record.id)
    toast.success('线索删除成功')
    await refreshLeadListAfterMutation('线索删除')
  } catch (error) {
    handleApiError(error, '删除线索')
  }
}

const fetchUserOptions = async (): Promise<void> => {
  try {
    if (teamStore.currentTeam === null) {
      await teamStore.fetchUserTeams()
    }
    const teamId = teamStore.currentTeam?.id
    userOptions.value = teamId === undefined ? [] : await teamApi.getTeamMembers(teamId)
  } catch (error) {
    handleApiError(error, '获取团队成员')
  }
}

const fetchOwnerFilterOptions = async (): Promise<void> => {
  try {
    const response = await leadApi.getOwnerFilterOptions()
    ownerFilterOptions.value = Array.isArray(response.data) ? response.data : []
  } catch (error) {
    handleApiError(error, '获取负责人筛选项')
    ownerFilterOptions.value = []
  }
}

// ==================== 格式化函数 ====================
const getRowActions = (row: Lead): TableRowActionSet => {
  if (activeTab.value === 'public') {
    return {
      primaryActions: [
        {
          id: 'claim',
          label: '领取',
          risk: 'state-transition',
          resultType: 'status-changed',
          handler: (): void => { void handleClaim(row) },
          visible: canAccessPublic.value
        }
      ],
      secondaryActions: []
    }
  }
  return {
    primaryActions: [
      {
        id: 'edit',
        label: '编辑',
        desktopPrimary: true,
        resultType: 'entity-updated',
        handler: (): void => { void handleEdit(row) },
        visible: canEditRow(row),
        icon: Pencil
      },
      {
        id: 'convert-to-customer',
        label: '转化为客户',
        desktopPrimary: true,
        risk: 'state-transition',
        resultType: 'entity-created',
        handler: (): void => { void handleConvert(row) },
        visible: canConvertRow(row),
        icon: CircleCheck
      }
    ],
    secondaryActions: [
      {
        id: 'claim',
        label: '领取',
        risk: 'state-transition',
        resultType: 'status-changed',
        handler: (): void => { void handleClaim(row) },
        visible: canClaimLead.value && row.status === 0 && (row.owner_id === null || row.owner_id === undefined || row.owner_id === ''),
        icon: UserPlus
      },
      {
        id: 'assign',
        label: '分配',
        risk: 'state-transition',
        resultType: 'entity-updated',
        handler: (): void => { void handleAssignModal(row) },
        visible: canAssignLead.value,
        icon: UserPlus
      },
      {
        id: 'return-to-public-pool',
        label: '退回公海',
        risk: 'state-transition',
        resultType: 'status-changed',
        handler: (): void => { void handleReturn(row) },
        visible: canReturnRow(row),
        icon: ArrowRightLeft
      },
      {
        id: 'mark-invalid',
        label: '标记无效',
        risk: 'destructive',
        resultType: 'status-changed',
        handler: (): void => { void handleMarkInvalid(row) },
        visible: canEditRow(row) && row.status !== 2,
        icon: XCircle,
        destructive: true,
        separator: true
      },
      {
        id: 'delete',
        label: '删除',
        risk: 'destructive',
        resultType: 'entity-deleted',
        handler: (): void => { void handleDelete(row) },
        visible: canDeleteRow(row),
        icon: Trash2,
        destructive: true
      }
    ]
  }
}

const formatDateTime = (dateStr?: string): string => {
  if (dateStr === undefined || dateStr === '') return '-'
  const date = new Date(dateStr)
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit'
  })
}

const mapLeadStatus = (status: number): string => {
  const map: Record<number, 'new' | 'following' | 'converted' | 'invalid'> = {
    0: 'new',
    1: 'following',
    2: 'converted',
    3: 'invalid'
  }
  return map[status] ?? String(status)
}

// ==================== Lifecycle ====================
onMounted(() => {
  void customFilterViews.loadCustomViews()
  fetchOwnerFilterOptions()
  void loadSourceFilterOptions()
  void listSummary.refresh()
  fetchLeadList()
})

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateLead],
  actions: () => [
    {
      id: 'create-lead',
      label: '创建线索',
      icon: Plus,
      type: 'default',
      handler: (): void => { showLeadCreateDialog.value = true },
      visible: canCreateLead.value,
      ariaLabel: '创建线索'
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
    void listSummary.refresh()
    fetchLeadList()
  }
})

// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div class="leads-page">
    <!-- DataTable -->
    <DataTable
      :export-enabled="canExportLeads"
      export-title="线索列表"
      :export-handler="exportLeadFields"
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
      empty-title="暂无线索"
      :empty-reason="search.trim() !== '' || activeFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="lead_name"
      :get-row-label="(row) => `线索 ${row.lead_name || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="lead_name"
      mobile-subtitle-key="contact_name"
      mobile-status-key="status"
      :mobile-meta-keys="['contact_phone', 'source', 'product_name', 'owner']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @load-more="handleLoadMore"
      v-model:filters="activeFilters"
      :sorts="activeSorts"
      view-key="leads.list"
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
      search-placeholder="搜索线索名称、联系人、手机号或产品"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @update:sorts="activeSorts = $event"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @retry="fetchLeadList"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @row-click="handleViewDetail"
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
      summary-unit="条"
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
          @change="handleTabChange"
        />
      </template>
      <template v-if="canCreateLead && !isMobile" #tableTools>
        <Button
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          @click="showLeadCreateDialog = true"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新增线索
        </Button>
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card">
          <div class="crm-mobile-card__header">
            <MobileMonogram :name="row.lead_name" />
            <div class="crm-mobile-card__heading">
              <div class="crm-mobile-card__title">
                {{ row.lead_name }}
              </div>
              <div v-if="row.contact_name || formatProductIntentName(row) !== '-'" class="crm-mobile-card__subline">
                <span v-if="row.contact_name">{{ row.contact_name }}</span>
                <span v-if="row.contact_name && formatProductIntentName(row) !== '-'" aria-hidden="true">·</span>
                <span v-if="formatProductIntentName(row) !== '-'">{{ formatProductIntentName(row) }}</span>
              </div>
            </div>
            <MobileStatusDot
              :label="getStatusPresentation('lead', mapLeadStatus(row.status)).label"
              :tone="getStatusPresentation('lead', mapLeadStatus(row.status)).tone"
            />
          </div>

          <div class="crm-mobile-card__kpi crm-mobile-card__kpi--muted">
            <span>{{ getAcquisitionSourceDisplayName(row, '-') }}</span>
            <span>负责人：{{ row.owner_info?.name || '未分配' }}</span>
          </div>

          <div class="crm-mobile-card__footer">
            <div class="crm-mobile-card__meta">
              <span v-if="row.city">{{ row.city }}</span>
              <span v-if="row.created_time" class="tabular-nums">{{ formatDateTime(row.created_time) }}</span>
            </div>
            <a
              v-if="row.contact_phone"
              :href="`tel:${row.contact_phone}`"
              class="crm-mobile-card__action"
              :aria-label="`拨打 ${row.contact_name || row.lead_name} 电话`"
              @click.stop
            >
              <Phone class="h-4 w-4" aria-hidden="true" />
              <span class="tabular-nums">{{ row.contact_phone }}</span>
            </a>
          </div>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions :row="row" v-bind="getRowActions(row)" size="lg" />
      </template>

      <!-- 线索名称（含城市与规模） -->
      <template #cell-lead_name="{ row }">
        <div class="data-table-stacked-cell">
          <span class="link-text block min-w-0 max-w-full truncate" @click.stop="handleViewDetail(row)">
            {{ row.lead_name }}
          </span>
          <span
            v-if="row.city || row.company_scale"
            class="block min-w-0 max-w-full truncate text-caption text-muted-foreground"
          >
            {{ [row.city, row.company_scale].filter(Boolean).join(' · ') }}
          </span>
        </div>
      </template>

      <!-- 联系人（含联系电话） -->
      <template #cell-contact_name="{ row }">
        <div v-if="row.contact_name || row.contact_phone" class="data-table-stacked-cell">
          <span class="block min-w-0 max-w-full truncate text-body text-foreground">{{ row.contact_name || '-' }}</span>
          <span v-if="row.contact_phone" class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground">
            {{ row.contact_phone }}
          </span>
        </div>
        <span v-else class="text-muted-foreground">-</span>
      </template>

      <!-- 来源 -->
      <template #cell-source="{ row }">
        <StatusBadge
          v-if="getAcquisitionSourceDisplayName(row, '')"
          :status="getAcquisitionSourceDisplayName(row, '')"
          type="source"
        />
        <span v-else class="text-muted-foreground">-</span>
      </template>

      <!-- 产品 -->
      <template #cell-product_name="{ row }">
        {{ formatProductIntentName(row) }}
      </template>

      <!-- 城市 -->
      <template #cell-city="{ row }">
        {{ row.city || '-' }}
      </template>

      <!-- 规模 -->
      <template #cell-company_scale="{ row }">
        <StatusBadge
          v-if="row.company_scale"
          :status="row.company_scale"
          type="companyScale"
        />
        <span v-else class="text-muted-foreground">-</span>
      </template>

      <!-- 状态 -->
      <template #cell-status="{ row }">
        <StatusBadge :status="mapLeadStatus(row.status)" type="lead" />
      </template>

      <!-- 负责人（含创建时间） -->
      <template #cell-owner="{ row }">
        <div class="data-table-stacked-cell">
          <PersonAvatar
            :name="row.owner_info?.name"
            :avatar-url="row.owner_info?.avatar_url"
            :seed="row.owner_info?.id ?? row.owner_id"
            empty-text="未分配"
          />
          <span v-if="row.created_time" class="block min-w-0 max-w-full truncate text-caption tabular-nums text-muted-foreground">
            {{ formatDateTime(row.created_time) }}
          </span>
        </div>
      </template>

    </DataTable>

    <!-- 分配线索弹窗 -->
    <Dialog v-model:open="assignModalVisible">
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>分配线索</DialogTitle>
        </DialogHeader>
        <div class="space-y-4 py-4">
          <SelectField
            id="lead-assign-owner"
            v-model="assignForm.owner_id"
            label="负责人"
            required
            placeholder="请选择负责人"
            :options="ownerSelectOptions"
          />
        </div>
        <DialogFooter>
          <Button variant="outline" @click="assignModalVisible = false">取消</Button>
          <Button @click="handleAssignModalOk">确定</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- 标记无效弹窗 -->
    <Dialog v-model:open="invalidModalVisible">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>标记无效</DialogTitle>
          <DialogDescription class="sm:sr-only">请输入线索无效的原因说明</DialogDescription>
        </DialogHeader>
        <div class="space-y-4 py-4">
          <TextareaField
            id="lead-invalid-reason"
            :model-value="invalidForm.reason"
            label="无效原因"
            required
            placeholder="请输入无效原因说明"
            :rows="4"
            :maxlength="500"
            @update:model-value="invalidForm.reason = String($event ?? '')"
          />
        </div>
        <DialogFooter>
          <Button variant="outline" @click="invalidModalVisible = false">取消</Button>
          <Button @click="handleInvalidModalOk">确定</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- 手动创建线索弹窗 -->
    <LeadFormDialog
      v-model:open="showLeadCreateDialog"
      mode="create"
      @success="handleLeadMutationSuccess('线索创建')"
    />

    <!-- 编辑线索弹窗 -->
    <LeadFormDialog
      v-if="editingLead !== null"
      :key="editingLead.id"
      :open="showLeadEditDialog"
      mode="edit"
      :lead-id="selectedLeadId ?? undefined"
      :lead="editingLead"
      @update:open="handleLeadEditDialogOpenChange"
      @success="handleLeadMutationSuccess('线索编辑')"
    />

    <!-- 线索详情抽屉 -->
    <LeadDetailSheet
      v-model:visible="sheetVisible"
      :lead-id="selectedLeadId ?? null"
      @refresh="handleLeadDetailRefresh"
    />

    <!-- 转化为客户弹窗 -->
    <LeadConvertDialog
      v-model:open="showConvertDialog"
      :lead-id="convertLeadId"
      @success="handleLeadMutationSuccess('线索转化')"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.leads-page {
  padding: var(--page-padding) var(--page-padding) var(--page-padding);
  display: flex;
  flex-direction: column;
  gap: $space-6;
  min-height: 0;
  flex: 1;
}

@media (max-width: $bp-sm - 1) {
  .leads-page {
    padding: $space-2 var(--page-padding) var(--page-padding);
    gap: $space-3;
  }
}

// 行主标识，对齐客户名称，不用链接色
.link-text {
  color: hsl(var(--foreground));
  font-weight: 600;
  cursor: pointer;
}

</style>
