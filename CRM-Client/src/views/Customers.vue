<script setup lang="ts">
/**
 * Customers.vue - 客户管理页面
 *
 * 基于 MASTER.md §6.6 布局架构：
 * - AppLayout 提供 TopBar（56px）
 * - 页面 padding: 24px
 * - gap: 24px（组件间距）
 *
 * 改动清单：
 * - ✅ TopBar 集成（useHeaderStore）
 * - ✅ ContextTabs 组件（所有客户、公海客户）
 * - ✅ ListFilterPopover 筛选
 * - ✅ DataTable 组件
 * - ✅ V2 Design Tokens
 * - ✅ Flexbox 高度管理
 * - ✅ 移除活跃筛选汇总区
 * - ✅ 保留业务逻辑（退回公海、输单、赢单等）
 */
import { ref, reactive, computed, onMounted, watch, watchEffect, type Component } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { useRoute } from 'vue-router'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, Sparkles, ArrowRightLeft, TrendingUp, TrendingDown, XCircle, Trash2, Pencil, UserRoundCheck, Phone, FileText, Receipt } from 'lucide-vue-next'
import { BatchActionBar, DataTable, InlineEditCell, MobileMonogram, MobileStatusDot, PersonAvatar, TableRowActions, TopBarTabs } from '@/components/crmwolf'
import type { ActionConfig, BatchActionBarItem, InlineEditOption, MobileSummaryMetricConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields, projectListFieldCatalog, type ListFieldDefinition, type ListFieldGroupMeta } from '@/components/crmwolf/listFieldCatalog'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import type { ListFilterCondition, ListFilterOperator } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { formatCurrency } from '@/utils/format'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { SelectField, TextareaField } from '@/components/crmwolf'
import { confirmDialog, confirmDiscardChanges } from '@/utils/confirmDialog'
import { formatProductIntentName } from '@/utils/productIntent'
import CustomerLicenseCell from '@/components/customer/CustomerLicenseCell.vue'
import CustomerLicenseHoverCard from '@/components/customer/CustomerLicenseHoverCard.vue'
import CustomerFormDialog from '@/components/dialogs/CustomerFormDialog.vue'
import CustomerTransferDialog from '@/components/dialogs/CustomerTransferDialog.vue'
import CustomerBatchTransferDialog from '@/components/dialogs/CustomerBatchTransferDialog.vue'
import CustomerBatchReturnDialog from '@/components/dialogs/CustomerBatchReturnDialog.vue'
import BatchConfirmReceiptDialog from '@/components/dialogs/BatchConfirmReceiptDialog.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import CustomerDealJourneyHoverCard from '@/components/customer/CustomerDealJourneyHoverCard.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import customerApi, {
  type CustomerResponse,
  type CustomerDetailResponse,
  type CustomerMemberAccessLevel,
  type CustomerStatus,
  type CustomerUpdate,
  type CustomerReturnRequest,
  type ReturnReasonEnum,
  type CustomerLoseRequest,
  type OwnerFilterOption,
  type CustomerExportTab,
} from '@/api/customer'
import type { CustomerIndustryHierarchy } from '@/schemas/customer'
import { BATCH_ACTION_MAX_ITEMS } from '@/schemas/batchAction'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'
import { hasCustomerRight } from '@/utils/customerRights'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews, type CustomViewTemplate } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { companyScaleOptions } from '@/schemas/customer-form'
import { useAcquisitionSourceOptions } from '@/composables/useAcquisitionSourceOptions'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import { serializeListQuery } from '@/utils/listQuery'
import { isCustomerPublicId } from '@/utils/customerRoutes'
import { isDealJourneyPublicId } from '@/utils/dealJourney'
import {
  LICENSE_STATUS_LABELS,
  formatProductNames,
  licenseAttention,
  licenseCountdownText,
  licenseProductCount,
  licenseProductName,
  type CustomerLicenseItem
} from '@/utils/licenseStatus'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import type { FormSuccessPayload } from '@/types/actionOutcome'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  operationIdFromError,
  pollCommandStatus,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'

// 自动从 route.meta.title 设置页面标题
usePageTitle()

const userStore = useUserStore()
const permissionStore = usePermissionStore()
const headerStore = useHeaderStore()
const route = useRoute()

type CustomerTableRow = CustomerResponse

// ==================== State ====================
const loading = ref(false)
const isMobile = useMobileViewport()
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const listRequestId = ref<number>(0)
const tableData = ref<CustomerTableRow[]>([])
const ownerFilterOptions = ref<OwnerFilterOption[]>([])
const industryFilterOptions = ref<{ value: string; label: string }[]>([])
const industryHierarchy = ref<CustomerIndustryHierarchy | null>(null)
const {
  formOptions: sourceFormOptions,
  filterSelectOptions: sourceFilterSelectOptions,
  loadFormOptions: loadSourceFormOptions,
  loadFilterOptions: loadSourceFilterOptions,
  ensureOption: ensureSourceOption,
} = useAcquisitionSourceOptions()
const selectedCustomerIds = ref<(string | number)[]>([])
const batchTransferDialogOpen = ref(false)
const batchReturnDialogOpen = ref(false)
const batchClaimDialogOpen = ref(false)
const addToCampaignDialogOpen = ref(false)
const selectedCustomer = ref<CustomerResponse | null>(null)

interface CustomerDetailSheetExpose {
  refresh: () => Promise<boolean>
}

const customerDetailSheetRef = ref<CustomerDetailSheetExpose | null>(null)
const transferCustomer = ref<CustomerResponse | null>(null)
const transferDialogOpen = ref(false)
const showCustomerForm = ref(false)
const editingCustomerId = ref<string | null>(null)
const editingCustomer = ref<CustomerDetailResponse | null>(null)
const deletingCustomerIds = ref<Set<string>>(new Set())

const selectedCustomerId = ref<string | null>(null)
const targetOpportunityId = ref<string | null>(null)
const targetJourneyId = ref<string | null>(null)
const targetDiscussionId = ref<string | null>(null)
const targetCustomerDetailPanel = ref<'followup' | 'journeys' | 'collaboration' | null>(null)
const targetCustomerDetailSection = ref<'licenses' | null>(null)

const firstQueryValue = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

const clearCustomerDetailTargets = (): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = null
  targetDiscussionId.value = null
  targetCustomerDetailPanel.value = null
  targetCustomerDetailSection.value = null
}

const openCustomerDetail = (customerId: string): void => {
  clearCustomerDetailTargets()
  selectedCustomerId.value = customerId
}

/** 授权悬停卡「查看全部」：打开客户详情并停在授权卡。 */
const openCustomerLicenses = (customerId: string): void => {
  clearCustomerDetailTargets()
  targetCustomerDetailSection.value = 'licenses'
  selectedCustomerId.value = customerId
}

const openCustomerJourney = (customerId: string, journeyPublicId: string): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = journeyPublicId
  targetDiscussionId.value = null
  targetCustomerDetailPanel.value = 'journeys'
  selectedCustomerId.value = customerId
}

const openCustomerJourneys = (customerId: string): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = null
  targetDiscussionId.value = null
  targetCustomerDetailPanel.value = 'journeys'
  selectedCustomerId.value = customerId
}

const applyCustomerDetailFromRoute = (): void => {
  const customerId = firstQueryValue(route.query['customerId'])
  if (!isCustomerPublicId(customerId)) return

  const tab = firstQueryValue(route.query['tab'])
  const journeyId = firstQueryValue(route.query['journeyId'])
  const opportunityId = firstQueryValue(route.query['opportunityId'])
  const discussionId = firstQueryValue(route.query['discussionId'])

  selectedCustomerId.value = customerId
  targetDiscussionId.value = discussionId.length > 0 ? discussionId : null
  targetCustomerDetailPanel.value = tab === 'journeys' || tab === 'opportunities' ? 'journeys'
    : tab === 'followup' ? 'followup'
      : tab === 'collaboration' ? 'collaboration'
        : discussionId.length > 0 && tab.length === 0 ? 'collaboration'
          : null
  if (isDealJourneyPublicId(journeyId)) {
    targetJourneyId.value = journeyId
    targetOpportunityId.value = null
    return
  }

  targetJourneyId.value = null
  targetOpportunityId.value = opportunityId.length > 0 ? opportunityId : null
}

watch(
  () => [
    route.query['customerId'],
    route.query['tab'],
    route.query['journeyId'],
    route.query['opportunityId'],
    route.query['discussionId'],
  ],
  () => {
    applyCustomerDetailFromRoute()
  },
  { immediate: true }
)

const sheetVisible = computed({
  get: () => selectedCustomerId.value !== null,
  set: (visible: boolean) => {
    if (!visible) {
      selectedCustomerId.value = null
      clearCustomerDetailTargets()
    }
  }
})

// 商机弹窗状态
const opportunityDialogOpen = ref(false)
const opportunityCustomerId = ref<string | null>(null)
const opportunityCustomerName = ref('')

// 合同弹窗状态
const contractDialogOpen = ref(false)
const contractCustomerId = ref<string | null>(null)
const contractCustomerName = ref('')

// 发票申请弹窗状态
const invoiceDialogOpen = ref(false)
const invoiceCustomerId = ref<string | null>(null)
const invoiceCustomerName = ref('')
const pagination = reactive({
  current: 1,
  pageSize: 20,
  total: 0
})

// 退回公海弹窗
const returnModalVisible = ref(false)
const returnForm = reactive<CustomerReturnRequest>({
  return_reason: '' as ReturnReasonEnum,
  detailed_reason: ''
})

// 标记输单弹窗
const loseModalVisible = ref(false)
const returnSubmitting = ref(false)
const loseSubmitting = ref(false)
const returnErrors = reactive({ return_reason: '', detailed_reason: '' })
const loseErrors = reactive({ loss_reason: '' })
const loseForm = reactive<CustomerLoseRequest>({
  loss_reason: ''
})

// ==================== ContextTabs 配置 ====================
const tabs = [
  { key: 'all', label: '所有客户' },
  { key: 'public', label: '公海客户' },
]

const customerViewTemplates: CustomViewTemplate[] = [
  {
    key: 'vip_sleeping',
    name: '大客户沉睡预警',
    description: '累计合同金额 ≥ 50万 · 30天未触达',
    filters: [
      { field: 'total_contract_amount', op: 'gte', value: 500000 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 30 },
    ],
    sorts: [{ field: 'days_since_last_touchpoint', direction: 'desc' }],
    columns: [
      { key: 'total_contract_amount', visible: true },
      { key: 'days_since_last_touchpoint', visible: true },
      { key: 'last_touchpoint_at', visible: true },
    ],
  },
  {
    key: 'stalled_opportunities',
    name: '在途商机停滞',
    description: '在途商机 ≥ 1 · 14天未触达',
    filters: [
      { field: 'open_opportunity_count', op: 'gte', value: 1 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 14 },
    ],
    sorts: [{ field: 'open_opportunity_amount', direction: 'desc' }],
    columns: [
      { key: 'open_opportunity_count', visible: true },
      { key: 'open_opportunity_amount', visible: true },
      { key: 'days_since_last_touchpoint', visible: true },
    ],
  },
  {
    key: 'overdue_payments',
    name: '有逾期回款',
    description: '回款健康度 = 有逾期回款',
    filters: [
      { field: 'payment_health_status', op: 'in', value: ['OVERDUE'] },
    ],
    sorts: [{ field: 'overdue_payment_amount', direction: 'desc' }],
    columns: [
      { key: 'payment_health_status', visible: true },
      { key: 'overdue_payment_amount', visible: true },
      { key: 'pending_payment_amount', visible: true },
    ],
  },
]
const customerPageScope = 'owned_or_collaborated' as const

const activeTab = ref('all')

const search = ref('')

watch(activeTab, (tab) => {
  if (tab === 'collaborated') {
    activeTab.value = 'all'
    return
  }
  search.value = ''
}, { flush: 'sync' })

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})

// ==================== DataTable 配置 ====================
const customerStatusFilterOptions = [
  { value: 'not_started', label: '未启动' },
  { value: 'following', label: '跟进中' },
  { value: 'repurchasing', label: '复购中' },
  { value: 'won', label: '已成交' },
  { value: 'lost', label: '已流失' },
  { value: 'public_pool', label: '公海' }
]

const ownerFieldOptions = computed(() =>
  ownerFilterOptions.value.map((owner) => ({
    value: owner.id,
    label: owner.name
  }))
)

const fieldGroups: readonly ListFieldGroupMeta[] = [
  { key: 'basic', label: '基础信息', accent: 'neutral', defaultExpanded: true },
  { key: 'touchpoint', label: '触达热度', accent: 'blue', defaultExpanded: true },
  { key: 'license', label: '授权与续费', accent: 'green', defaultExpanded: false },
  { key: 'opportunity', label: '商机转化', accent: 'purple', defaultExpanded: false },
  { key: 'contract_payment', label: '合同与回款', accent: 'orange', defaultExpanded: false },
  { key: 'relationship', label: '关系覆盖', accent: 'teal', defaultExpanded: false },
]

const NUMBER_FILTER_OPS: readonly ListFilterOperator[] = [
  'gte', 'lte', 'between', 'gt', 'lt', 'eq', 'neq', 'is_empty', 'is_not_empty',
]

const touchpointKindOptions = [
  { value: 'PHONE_FOLLOW_UP', label: '电话' },
  { value: 'WECHAT_FOLLOW_UP', label: '微信' },
  { value: 'VISIT_FOLLOW_UP', label: '拜访' },
  { value: 'EMAIL_FOLLOW_UP', label: '邮件' },
  { value: 'ONLINE_MEETING', label: '线上会议' },
  { value: 'OFFLINE_MEETING', label: '线下会议' },
  { value: 'OTHER_FOLLOW_UP', label: '其他' },
]

const touchpointKindLabelMap: Record<string, string> = Object.fromEntries(
  touchpointKindOptions.map((item) => [item.value, item.label])
)

const yesNoOptions = [
  { value: 'YES', label: '是' },
  { value: 'NO', label: '否' },
]

const paymentHealthOptions = [
  { value: 'OVERDUE', label: '有逾期回款' },
  { value: 'PENDING', label: '有待回款' },
  { value: 'COMPLETED', label: '已全部结清' },
  { value: 'NONE', label: '无有效合同' },
]

// 表格不收缩：七列合计 1256px，1512 以下的窗口放不下，右侧固定的操作列会盖住「授权」的尾部
// （名字右边一大块空白、到期日看不见）。窄桌面默认只留任务必需的五列，城市 / 主要联系人
// 仍可在列设置里打开；用户自己设过的列偏好优先于这里的默认值。
const showsEveryColumn = useMediaQuery('(min-width: 1512px)')

const canViewOpportunityMetrics = computed(() =>
  permissionStore.hasAnyPermission(['opportunity:view:own', 'opportunity:view:all']),
)
const canViewContractMetrics = computed(() =>
  permissionStore.hasAnyPermission(['contract:view:own', 'contract:view:all']),
)
const canViewPaymentMetrics = computed(() =>
  permissionStore.hasAnyPermission(['payment:view:own', 'payment:view:all']),
)

const fields = computed<ListFieldDefinition[]>(() => {
  const catalog: ListFieldDefinition[] = [
  // 基础信息
  {
    key: 'public_id',
    label: '业务 ID',
    type: 'text',
    group: 'basic',
    export: true,
    summary: false,
  },
  {
    key: 'account_name',
    label: '客户名称',
    type: 'text',
    group: 'basic',
    // 五列最小合计 996px：1280 的窗口也放得下（更宽时各列按比例拉伸）
    column: { width: '224px' },
    filter: true,
    sort: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    group: 'basic',
    options: customerStatusFilterOptions,
    column: { width: '152px' },
    filter: { operators: ['eq', 'neq', 'in', 'not_in'] },
    sort: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'primary_contact',
    label: '主要联系人',
    role: 'decoration',
    group: 'basic',
    column: { width: '136px', visible: showsEveryColumn.value },
    filter: false,
    sort: false,
    export: false,
    summary: false,
  },
  {
    key: 'primary_contact_name',
    label: '联系人',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'primary_contact_mobile',
    label: '联系电话',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'owner',
    label: '负责人',
    type: 'enum',
    group: 'basic',
    options: ownerFieldOptions.value,
    column: { width: '148px' },
    filter: { apiKey: 'owner_id' },
    sort: { apiKey: 'owner_id' },
    summary: { apiKey: 'owner_id', kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'collaborators',
    label: '协作者',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'city',
    label: '城市',
    type: 'text',
    group: 'basic',
    column: { width: '96px', visible: true, inlineEditable: true },
    filter: true,
    sort: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'company_scale',
    label: '规模',
    type: 'enum',
    group: 'basic',
    options: [...companyScaleOptions],
    column: { width: '112px', inlineEditable: true },
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'default_procurement_method',
    label: '默认采购方式',
    type: 'text',
    group: 'basic',
    column: { width: '140px', visible: false },
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'industry',
    label: '行业',
    type: 'enum',
    group: 'basic',
    options: industryFilterOptions.value,
    column: { width: '132px', inlineEditable: true },
    filter: true,
    sort: true,
    export: true,
    summary: false,
  },
  {
    key: 'source',
    label: '来源',
    type: 'enum',
    group: 'basic',
    options: sourceFilterSelectOptions.value,
    column: { width: '112px', inlineEditable: true },
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'product_name',
    label: '产品',
    type: 'text',
    group: 'basic',
    column: { width: '120px', visible: false },
    filter: true,
    sort: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'creator',
    label: '创建人',
    type: 'text',
    group: 'basic',
    column: { width: '100px', visible: false },
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'created_time',
    label: '创建时间',
    type: 'date',
    group: 'basic',
    column: { width: '160px', align: 'right', visible: false },
    filter: true,
    sort: true,
    summary: { kind: 'date', defaultMetric: 'none' },
  },
  // 触达热度 (7)
  {
    key: 'last_touchpoint_at',
    label: '最近触达时间',
    type: 'date',
    group: 'touchpoint',
    column: { width: '160px', align: 'right', visible: false },
    filter: { hint: '从未触达的客户该值为空，可用「为空」单独筛出' },
    sort: { hint: '从未触达排在最后' },
    export: true,
    summary: { kind: 'date', defaultMetric: 'none' },
  },
  {
    key: 'days_since_last_touchpoint',
    label: '未触达天数',
    type: 'number',
    group: 'touchpoint',
    column: { width: '116px', align: 'right', visible: false },
    filter: {
      operators: NUMBER_FILTER_OPS,
      hint: '从未触达的客户该值为空，可用「为空」单独筛出',
      presets: [
        { label: '≥7天', op: 'gte', value: 7 },
        { label: '≥14天', op: 'gte', value: 14 },
        { label: '≥30天', op: 'gte', value: 30 },
        { label: '从未触达', op: 'is_empty' },
      ],
    },
    sort: { hint: '从未触达排在最后' },
    export: true,
    summary: { kind: 'number', defaultMetric: 'avg' },
  },
  {
    key: 'last_touchpoint_kind',
    label: '最近触达方式',
    type: 'enum',
    group: 'touchpoint',
    options: touchpointKindOptions,
    column: { width: '120px', visible: false },
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'touchpoint_count_30d',
    label: '近30天触达次数',
    type: 'number',
    group: 'touchpoint',
    column: { width: '128px', align: 'right', visible: false },
    filter: {
      operators: NUMBER_FILTER_OPS,
      presets: [
        { label: '0次', op: 'eq', value: 0 },
        { label: '≥3次', op: 'gte', value: 3 },
        { label: '≥6次', op: 'gte', value: 6 },
      ],
    },
    sort: true,
    export: true,
    summary: { kind: 'number', defaultMetric: 'sum' },
  },
  {
    key: 'last_touchpoint_summary',
    label: '最近触达摘要',
    type: 'text',
    group: 'touchpoint',
    column: { width: '220px', visible: false },
    filter: false,
    filterDisabledReason: '长文本摘要仅支持展示与导出，不支持筛选',
    sort: false,
    sortDisabledReason: '长文本摘要不支持排序',
    export: true,
    summary: false,
  },
  {
    key: 'avg_activity_score_30d',
    label: '近30天活动均分',
    type: 'number',
    group: 'touchpoint',
    column: { width: '128px', align: 'right', visible: false },
    filter: { operators: NUMBER_FILTER_OPS },
    sort: true,
    export: true,
    summary: { kind: 'number', defaultMetric: 'avg' },
  },
  {
    key: 'has_overdue_followup',
    label: '有逾期跟进',
    type: 'enum',
    group: 'touchpoint',
    options: yesNoOptions,
    column: { width: '112px', visible: false },
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  // 授权与续费 (5)
  {
    key: 'license_status',
    label: '授权状态',
    type: 'enum',
    group: 'license',
    options: Object.entries(LICENSE_STATUS_LABELS).map(([value, label]) => ({ value, label })),
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'license_authorized_users',
    label: '授权人数',
    type: 'number',
    group: 'license',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'number', defaultMetric: 'sum' },
  },
  {
    key: 'license_expiry_date',
    label: '授权',
    type: 'date',
    group: 'license',
    column: { width: '224px' },
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true },
  },
  {
    key: 'days_until_license_expiry',
    label: '授权剩余天数',
    type: 'number',
    group: 'license',
    column: { width: '120px', align: 'right', visible: false },
    filter: {
      operators: NUMBER_FILTER_OPS,
      presets: [
        { label: '已过期', op: 'lt', value: 0 },
        { label: '30天内', op: 'between', value: [0, 30] },
        { label: '90天内', op: 'between', value: [0, 90] },
      ],
    },
    sort: true,
    export: true,
    summary: { kind: 'number', defaultMetric: 'avg' },
  },
  {
    key: 'deployment_count',
    label: '部署数',
    type: 'number',
    group: 'license',
    column: { width: '96px', align: 'right', visible: false },
    filter: { operators: NUMBER_FILTER_OPS },
    sort: true,
    export: true,
    summary: { kind: 'number', defaultMetric: 'sum' },
  },
  ]
  // 商机转化 (5) — Q3=A: 需 opportunity:view:own 或 opportunity:view:all
  if (canViewOpportunityMetrics.value) {
    catalog.push(
      {
        key: 'open_opportunity_count',
        label: '在途商机数',
        type: 'number',
        group: 'opportunity',
        column: { width: '112px', align: 'right', visible: false },
        filter: {
          operators: NUMBER_FILTER_OPS,
          presets: [
            { label: '有在途', op: 'gte', value: 1 },
            { label: '无在途', op: 'eq', value: 0 },
          ],
        },
        sort: true,
        export: true,
        summary: { kind: 'number', defaultMetric: 'sum' },
      },
      {
        key: 'open_opportunity_amount',
        label: '在途商机总额',
        type: 'number',
        group: 'opportunity',
        column: { width: '168px', align: 'right', visible: false },
        filter: {
          operators: NUMBER_FILTER_OPS,
          presets: [
            { label: '≥10万', op: 'gte', value: 100000 },
            { label: '≥50万', op: 'gte', value: 500000 },
          ],
        },
        sort: true,
        export: true,
        summary: { kind: 'currency', defaultMetric: 'sum' },
      },
      {
        key: 'highest_opportunity_stage',
        label: '最高在途阶段',
        type: 'text',
        group: 'opportunity',
        column: { width: '132px', visible: false },
        filter: true,
        sort: false,
        sortDisabledReason: '团队自定义阶段名称无统一大小序，不支持排序',
        export: true,
        summary: { kind: 'text', defaultMetric: 'none' },
      },
      {
        key: 'won_opportunity_count',
        label: '历史赢单数',
        type: 'number',
        group: 'opportunity',
        column: { width: '112px', align: 'right', visible: false },
        filter: { operators: NUMBER_FILTER_OPS },
        sort: true,
        export: true,
        summary: { kind: 'number', defaultMetric: 'sum' },
      },
      {
        key: 'lost_opportunity_count',
        label: '历史输单数',
        type: 'number',
        group: 'opportunity',
        column: { width: '112px', align: 'right', visible: false },
        filter: { operators: NUMBER_FILTER_OPS },
        sort: true,
        export: true,
        summary: { kind: 'number', defaultMetric: 'sum' },
      },
    )
  }
  // 合同与回款 (3 合同 + 4 回款) — Q3=A: 按合同/回款查看权限分别裁剪
  if (canViewContractMetrics.value) {
    catalog.push(
      {
        key: 'total_contract_amount',
        label: '累计签约额 (LTV)',
        type: 'number',
        group: 'contract_payment',
        column: { width: '168px', align: 'right', visible: false },
        filter: {
          operators: NUMBER_FILTER_OPS,
          presets: [
            { label: '≥10万', op: 'gte', value: 100000 },
            { label: '≥50万', op: 'gte', value: 500000 },
            { label: '≥100万', op: 'gte', value: 1000000 },
          ],
        },
        sort: true,
        export: true,
        summary: { kind: 'currency', defaultMetric: 'sum' },
      },
      {
        key: 'contract_count',
        label: '累计有效合同数',
        type: 'number',
        group: 'contract_payment',
        column: { width: '128px', align: 'right', visible: false },
        filter: { operators: NUMBER_FILTER_OPS },
        sort: true,
        export: true,
        summary: { kind: 'number', defaultMetric: 'sum' },
      },
      {
        key: 'last_contract_signed_date',
        label: '最近签约日期',
        type: 'date',
        group: 'contract_payment',
        column: { width: '132px', align: 'right', visible: false },
        filter: true,
        sort: true,
        export: true,
        summary: { kind: 'date', defaultMetric: 'none' },
      },
    )
  }
  if (canViewPaymentMetrics.value) {
    catalog.push(
      {
        key: 'total_paid_amount',
        label: '累计已回款',
        type: 'number',
        group: 'contract_payment',
        column: { width: '168px', align: 'right', visible: false },
        filter: { operators: NUMBER_FILTER_OPS },
        sort: true,
        export: true,
        summary: { kind: 'currency', defaultMetric: 'sum' },
      },
      {
        key: 'pending_payment_amount',
        label: '待回款金额',
        type: 'number',
        group: 'contract_payment',
        column: { width: '168px', align: 'right', visible: false },
        filter: { operators: NUMBER_FILTER_OPS },
        sort: true,
        export: true,
        summary: { kind: 'currency', defaultMetric: 'sum' },
      },
      {
        key: 'overdue_payment_amount',
        label: '逾期回款金额',
        type: 'number',
        group: 'contract_payment',
        column: { width: '168px', align: 'right', visible: false },
        filter: {
          operators: NUMBER_FILTER_OPS,
          presets: [
            { label: '有逾期 (>0)', op: 'gt', value: 0 },
          ],
        },
        sort: true,
        export: true,
        summary: { kind: 'currency', defaultMetric: 'sum' },
      },
      {
        key: 'payment_health_status',
        label: '回款健康状态',
        type: 'enum',
        group: 'contract_payment',
        options: paymentHealthOptions,
        column: { width: '128px', visible: false },
        filter: true,
        sort: false,
        sortDisabledReason: '回款健康状态为派生分类，请按逾期或待回款金额排序',
        export: true,
        summary: { kind: 'enum', defaultMetric: 'none' },
      },
    )
  }
  // 关系覆盖 (2)
  catalog.push(
    {
      key: 'contact_count',
      label: '联系人数量',
      type: 'number',
      group: 'relationship',
      column: { width: '112px', align: 'right', visible: false },
      filter: { operators: NUMBER_FILTER_OPS },
      sort: true,
      export: true,
      summary: { kind: 'number', defaultMetric: 'sum' },
    },
    {
      key: 'has_decision_maker',
      label: '是否已录入决策人',
      type: 'enum',
      group: 'relationship',
      options: yesNoOptions,
      column: { width: '132px', visible: false },
      filter: true,
      sort: false,
      sortDisabledReason: '布尔状态无需排序，可直接筛选',
      export: true,
      summary: { kind: 'enum', defaultMetric: 'none' },
    },
  )
  return defineListFields(catalog, fieldGroups)
})

const projectedFields = computed(() => projectListFieldCatalog(fields.value))
const filterFields = computed(() => projectedFields.value.filterFields)
const sortFields = computed(() => projectedFields.value.sortFields)

const visibleCustomerViewTemplates = computed<CustomViewTemplate[]>(() => {
  const allowedKeys = new Set(fields.value.map((field) => field.key))
  return customerViewTemplates.filter((template) => {
    const filterOk = template.filters.every((item) => allowedKeys.has(item.field))
    const sortOk = template.sorts.every((item) => allowedKeys.has(item.field))
    const columnOk = (template.columns ?? []).every((item) => allowedKeys.has(item.key))
    return filterOk && sortOk && columnOk
  })
})



function getInitialChar(name: string | null | undefined, fallback = '客'): string {
  const trimmed = name?.trim() ?? ''
  if (trimmed === '') return fallback
  return Array.from(trimmed)[0] ?? fallback
}

const CUSTOMER_AVATAR_TONE_CLASSES = [
  'bg-brand/10 text-brand',
  'bg-success/10 text-tone-success',
  'bg-warning/10 text-tone-warning',
  'bg-info/10 text-tone-info',
  'bg-danger/10 text-tone-danger',
  'bg-muted text-muted-foreground',
] as const

function getAvatarToneClass(seed: string | number | null | undefined): string {
  const text = String(seed ?? '').trim()
  let hash = 0
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0
  }
  return CUSTOMER_AVATAR_TONE_CLASSES[hash % CUSTOMER_AVATAR_TONE_CLASSES.length] ?? CUSTOMER_AVATAR_TONE_CLASSES[0]
}

const canCreateCustomer = computed(() => permissionStore.hasPermission('customer:create'))
const canExportCustomers = computed(() => permissionStore.hasPermission('customer:export'))

interface CustomerListExportContext {
  tab: CustomerExportTab
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentCustomerListContext = (): CustomerListExportContext => ({
  tab: activeTab.value === 'public' ? 'public' : 'all',
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportCustomerFields } = useDataTableExport({
  request: (fields) => {
    const { tab, search, filters, sorts } = currentCustomerListContext()
    const payload: ListExportPayload<CustomerExportTab> = { fields, tab, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return customerApi.exportCustomers(payload)
  },
  fileName: () => {
    const tabLabel = activeTab.value === 'public'
      ? '公海客户'
      : (tabs.find((t) => t.key === activeTab.value && t.key !== 'all')?.label ?? '全部客户')
    return buildDataTableExportFileName('客户列表', tabLabel, new Date())
  },
})

const canViewAllCustomer = computed(() => permissionStore.hasPermission('customer:view:all'))
const canDeleteAllCustomer = computed(() => permissionStore.hasPermission('customer:delete:all'))
const canDeleteOwnCustomer = computed(() => permissionStore.hasPermission('customer:delete:own'))
const canReturnCustomer = computed(() => permissionStore.hasPermission('customer:return'))
const canAssignCustomer = computed(() => permissionStore.hasPermission('customer:assign'))
const canClaimCustomer = computed(() => permissionStore.hasPermission('customer:claim'))
const canCreateOpportunity = computed(() => permissionStore.hasPermission('opportunity:create'))
const canCreateContract = computed(() => permissionStore.hasPermission('contract:create'))
const canCreateInvoice = computed(() => permissionStore.hasPermission('invoice:create'))
const canCreateInvoiceTitle = computed(() => permissionStore.hasPermission('invoice:title:create'))
const canAccessPublic = computed(() => permissionStore.hasAnyPermission(['customer:view:own', 'customer:view:all']))

// 行级权限检查函数
const isRowOwner = (row: CustomerResponse): boolean => row.owner_id === String(userStore.userInfo?.id)

const parseCustomerMemberAccessLevel = (value: string | null | undefined): CustomerMemberAccessLevel | undefined => (
  value === 'VIEW' || value === 'FOLLOW_UP' || value === 'EDIT' ? value : undefined
)

const canEditRow = (row: CustomerResponse): boolean => hasCustomerRight('profile', {
  hasPermission: permissionStore.hasPermission,
  isOwner: isRowOwner(row),
  memberLevel: parseCustomerMemberAccessLevel(row.current_user_access_level),
})

const canDeleteRow = (row: CustomerResponse): boolean => {
  if (canDeleteAllCustomer.value) return true
  if (canDeleteOwnCustomer.value && row['owner_id'] === String(userStore.userInfo?.id)) return true
  return false
}

const canReturnRow = (row: CustomerResponse): boolean => {
  if (!canReturnCustomer.value) return false
  if (row.owner_id === null || row.owner_id.trim() === '') return false
  return canViewAllCustomer.value || isRowOwner(row)
}

const selectedCustomers = computed<CustomerResponse[]>(() => {
  const selectedSet = new Set(selectedCustomerIds.value.map(String))
  return tableData.value.filter((item) => selectedSet.has(String(item.id)))
})

const clearSelectedCustomers = (): void => {
  selectedCustomerIds.value = []
}

const getCustomerSelectDisabledReason = (row: CustomerResponse): string | undefined => {
  if (activeTab.value === 'public') {
    if (!canClaimCustomer.value) return '当前无公海客户领取权限'
    if (row.owner_id !== null && row.owner_id.trim() !== '') return '该客户已有负责人，无法领取'
    return undefined
  }
  return undefined
}

const customerBatchBarActions = computed<BatchActionBarItem[]>(() => {
  if (activeTab.value === 'public') {
    return canClaimCustomer.value
      ? [{ key: 'claim', label: '批量领取', variant: 'primary' }]
      : []
  }
  const items: BatchActionBarItem[] = [
    { key: 'campaign', label: '+ 加入专题清单', variant: 'primary' },
  ]
  if (canAssignCustomer.value) {
    items.push({ key: 'transfer', label: '批量移交客户', variant: 'secondary' })
  }
  if (canReturnCustomer.value) {
    items.push({ key: 'return', label: '批量退回公海', variant: 'secondary' })
  }
  return items
})

const handleCustomerBatchAction = (key: string): void => {
  if (selectedCustomers.value.length === 0) return
  if (key === 'campaign') {
    addToCampaignDialogOpen.value = true
  } else if (key === 'transfer') {
    batchTransferDialogOpen.value = true
  } else if (key === 'return') {
    batchReturnDialogOpen.value = true
  } else if (key === 'claim') {
    batchClaimDialogOpen.value = true
  }
}

const handleCustomerBatchCompleted = async (): Promise<void> => {
  clearSelectedCustomers()
  await refreshCustomerListAfterMutation('批量操作')
}

const handleCustomerSelectionLimitExceeded = (): void => {
  toast.warning('单次批量操作上限 50 条，请分批处理')
}

const getCustomerInlineGuard = (row: CustomerResponse): { editable: boolean; locked: boolean; reason: string } => {
  if (activeTab.value === 'public') {
    return { editable: false, locked: false, reason: '公海客户请先领取后再编辑' }
  }
  if (!canEditRow(row)) {
    return { editable: false, locked: false, reason: '仅负责人、有编辑权限的协作者或管理员可编辑' }
  }
  return { editable: true, locked: false, reason: '' }
}

const ensureIndustryHierarchy = async (): Promise<void> => {
  if (industryHierarchy.value !== null) return
  industryHierarchy.value = await customerApi.getIndustryHierarchy()
}

const prepareCustomerSourceOptions = async (row: CustomerResponse): Promise<void> => {
  if (sourceFormOptions.value.length === 0) {
    await loadSourceFormOptions()
  }
  ensureSourceOption(row.source_info)
}

const getCustomerSourceOptions = (row: CustomerResponse): InlineEditOption[] => {
  const items: InlineEditOption[] = sourceFormOptions.value.map((option) => ({
    value: option.public_id,
    label: option.name,
    inactive: !option.is_active,
  }))
  const currentSource = row.source_info
  if (
    currentSource !== undefined
    && currentSource !== null
    && currentSource.public_id !== ''
    && !items.some((item) => String(item.value) === currentSource.public_id)
  ) {
    items.push({
      value: currentSource.public_id,
      label: currentSource.name,
      inactive: !currentSource.is_active,
    })
  }
  return items
}

const handleInlineUpdateCustomer = async (
  row: CustomerResponse,
  patch: CustomerUpdate,
): Promise<void> => {
  const updated = await customerApi.updateCustomer(row.id, {
    ...patch,
    expected_version: row.version,
  })
  const index = tableData.value.findIndex((item) => item.id === row.id)
  if (index >= 0) {
    const current = tableData.value[index]
    if (current !== undefined) {
      tableData.value[index] = {
        ...current,
        source: updated.source,
        source_info: updated.source_info !== undefined ? updated.source_info : (current.source_info ?? null),
        industry: updated.industry,
        industry_info: updated.industry_info !== undefined
          ? updated.industry_info
          : (updated.industry === current.industry ? (current.industry_info ?? null) : null),
        company_scale: updated.company_scale,
        city: updated.city,
        version: updated.version,
        last_modified_time: updated.last_modified_time,
      }
    }
  }
  if (selectedCustomerId.value === row.id) {
    void customerDetailSheetRef.value?.refresh()
  }
  void listSummary.refresh({ force: true })
}

interface CustomerListEnvelope {
  data?: {
    items?: CustomerTableRow[]
    total?: number
  }
  items?: CustomerTableRow[]
  total?: number
  length?: number
}

const isCustomerListEnvelope = (response: CustomerTableRow[] | CustomerListEnvelope): response is CustomerListEnvelope => !Array.isArray(response)

const normalizeCustomerList = (response: CustomerTableRow[] | CustomerListEnvelope): { items: CustomerTableRow[]; total: number } => {
  if (Array.isArray(response)) {
    return { items: response, total: response.length }
  }

  const nestedItems = response.data?.items
  if (nestedItems !== undefined) {
    return { items: nestedItems, total: response.data?.total ?? nestedItems.length }
  }

  const items = response.items ?? []
  return { items, total: response.total ?? response.length ?? items.length }
}

const normalizeCustomerListResponse = (response: CustomerTableRow[] | CustomerListEnvelope): { items: CustomerTableRow[]; total: number } => {
  if (isCustomerListEnvelope(response)) {
    return normalizeCustomerList(response)
  }
  return normalizeCustomerList(response)
}

const industryLabel = (row: CustomerResponse): string => {
  const industryName = row.industry_info?.name?.trim() ?? ''
  if (industryName === '') return ''
  const segments = industryName.split('/').map((segment) => segment.trim()).filter((segment) => segment !== '')
  return segments.length > 1 ? segments[1] ?? industryName : industryName
}

const customerProfileMeta = (row: CustomerResponse): string => {
  const source = getAcquisitionSourceDisplayName(row, '').trim()
  const scale = row.company_scale?.trim() ?? ''
  return [source, industryLabel(row), scale, customerProductMeta(row)].filter((part) => part !== '').join(' · ')
}

const customerMobileSubtitle = (row: CustomerResponse): string => {
  const parts = [row.primary_contact_name, industryLabel(row), row.city]
    .map((part) => part?.trim() ?? '')
    .filter((part) => part !== '')
  if (parts.length > 0) return parts.join(' · ')
  return row.owner_info?.name?.trim() ?? ''
}

const customerMobileStatusLabel = (row: CustomerResponse): string => {
  const baseLabel = getStatusPresentation('customerDerived', customerDerivedStatusKey(row)).label
  const stageHint = row.derived_stage_hint?.trim() ?? ''
  if (stageHint && stageHint !== baseLabel) return `${baseLabel} · ${stageHint}`
  return baseLabel
}

const isCustomerResponse = (row: unknown): row is CustomerResponse => {
  if (typeof row !== 'object' || row === null) return false
  const record = row as Record<string, unknown>
  return typeof record['id'] === 'string' &&
    typeof record['account_name'] === 'string' &&
    typeof record['city'] === 'string' &&
    typeof record['status'] === 'number'
}

const asCustomerActionHandler = (handler: (record: CustomerResponse) => void | Promise<void>): ActionConfig['handler'] => {
  return (row: Record<string, unknown>): void => {
    if (!isCustomerResponse(row)) return
    void handler(row)
  }
}

const getRowActions = (row: CustomerResponse): TableRowActionSet => {
  if (activeTab.value === 'public') {
    return {
      primaryActions: [
        {
          id: 'claim',
          label: '领取',
          desktopPrimary: true,
          risk: 'state-transition',
          resultType: 'status-changed',
          handler: asCustomerActionHandler(handleClaim),
          visible: canAccessPublic.value
        }
      ],
      secondaryActions: []
    }
  }
  return {
    primaryActions: [
      {
        id: 'create-opportunity',
        label: '新建商机',
        desktopPrimary: true,
        resultType: 'entity-created',
        handler: asCustomerActionHandler(handleCreateOpportunity),
        visible: canCreateOpportunity.value,
        icon: Sparkles as Component
      },
      {
        id: 'create-contract',
        label: '新建合同',
        resultType: 'entity-created',
        handler: asCustomerActionHandler(handleCreateContract),
        visible: canCreateContract.value,
        icon: FileText as Component
      },
      {
        id: 'create-invoice',
        label: '申请发票',
        resultType: 'entity-created',
        handler: asCustomerActionHandler(handleCreateInvoice),
        visible: canCreateInvoice.value,
        icon: Receipt as Component
      },
      {
        id: 'edit',
        label: '编辑',
        desktopPrimary: true,
        resultType: 'entity-updated',
        handler: asCustomerActionHandler(handleEdit),
        visible: canEditRow(row),
        icon: Pencil as Component
      }
    ],
    secondaryActions: [
      {
        id: 'transfer',
        label: '移交客户',
        risk: 'state-transition',
        resultType: 'entity-updated',
        handler: asCustomerActionHandler(handleTransfer),
        visible: canAssignCustomer.value,
        icon: UserRoundCheck as Component
      },
      {
        id: 'return-to-public-pool',
        label: '退回公海',
        risk: 'state-transition',
        resultType: 'status-changed',
        handler: asCustomerActionHandler(handleReturn),
        visible: canReturnRow(row),
        icon: ArrowRightLeft as Component
      },
      {
        id: 'win',
        label: '赢单',
        risk: 'state-transition',
        resultType: 'status-changed',
        handler: asCustomerActionHandler(handleWin),
        visible: canEditRow(row),
        icon: TrendingUp as Component
      },
      {
        id: 'lose',
        label: '输单',
        risk: 'destructive',
        resultType: 'status-changed',
        handler: asCustomerActionHandler(handleLose),
        visible: canEditRow(row),
        icon: TrendingDown as Component,
        destructive: true,
        separator: true
      },
      {
        id: 'invalidate',
        label: '失效',
        risk: 'destructive',
        resultType: 'status-changed',
        handler: asCustomerActionHandler(handleInvalid),
        visible: canEditRow(row),
        icon: XCircle as Component,
        destructive: true
      },
      {
        id: 'delete',
        label: '删除',
        handler: asCustomerActionHandler(handleDelete),
        disabled: isCustomerDeleting(row.id),
        disabledReason: isCustomerDeleting(row.id) ? '删除处理中' : undefined,
        risk: 'destructive',
        resultType: 'entity-deleted',
        visible: canDeleteRow(row),
        icon: Trash2 as Component,
        destructive: true
      }
    ]
  }
}

const customerFormDialogProps = computed(() => {
  if (editingCustomerId.value === null) {
    return {
      open: showCustomerForm.value,
      mode: 'create' as const
    }
  }

  return {
    open: showCustomerForm.value,
    mode: 'edit' as const,
    customerId: editingCustomerId.value,
    customer: editingCustomer.value
  }
})

// ==================== Methods ====================
const fetchOwnerFilterOptions = async (): Promise<void> => {
  try {
    const response = await customerApi.getOwnerFilterOptions()
    ownerFilterOptions.value = response.data
  } catch (error) {
    handleApiError(error, '获取负责人筛选项')
  }
}

const fetchIndustryFilterOptions = async (): Promise<void> => {
  try {
    industryFilterOptions.value = await customerApi.getIndustryOptions()
  } catch (error) {
    handleApiError(error, '获取行业筛选项')
  }
}


const resolveSummaryTab = (): 'all' | 'collaborated' | 'public' => {
  if (activeTab.value === 'public') return 'public'
  if (activeTab.value === 'collaborated') return 'collaborated'
  return 'all'
}

const listSummary = useListSummary({
  resource: 'customers',
  getRequest: () => ({
    tab: resolveSummaryTab(),
    search: search.value.trim() || null,
    filters: activeFilters.value,
  }),
})

const mobileSummaryMetrics = computed<MobileSummaryMetricConfig[]>(() => {
  const items: MobileSummaryMetricConfig[] = []
  if (canViewContractMetrics.value) {
    items.push({ apiKey: 'total_contract_amount', label: '累计签约额', metric: 'sum', compact: true })
  }
  if (canViewPaymentMetrics.value) {
    items.push({ apiKey: 'pending_payment_amount', label: '待回款金额', metric: 'sum', compact: true })
  }
  items.push({ apiKey: 'license_authorized_users', label: '授权人数合计', metric: 'sum', unit: '人' })
  items.push({ apiKey: 'license_expiry_date', label: '未填到期日', metric: 'empty_count', unit: '家', warnWhenPositive: true })
  return items.slice(0, 3)
})

const refreshVisibleCustomers = (options?: { forceSummary?: boolean }): Promise<boolean> => {
  void listSummary.refresh(options?.forceSummary === true ? { force: true } : undefined)
  return fetchCustomerList()
}
const fetchCustomerList = async (options?: { append?: boolean }): Promise<boolean> => {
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
    const params = {
      skip: (pagination.current - 1) * pagination.pageSize,
      limit: pagination.pageSize,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...serializeListQuery({ filters: activeFilters.value, sorts: activeSorts.value })
    }

    const response = activeTab.value === 'public'
      ? await customerApi.getPublicCustomers(params)
      : await customerApi.getCustomers({
        ...params,
        scope: customerPageScope,
      })
    const normalized = normalizeCustomerListResponse(response)
    if (requestId !== listRequestId.value) return false
    if (append) {
      const seen = new Set(tableData.value.map(item => item.id))
      tableData.value = [...tableData.value, ...normalized.items.filter(item => !seen.has(item.id))]
    } else {
      tableData.value = normalized.items
      if (selectedCustomerIds.value.length > 0) {
        const visibleIds = new Set(normalized.items.map((item) => String(item.id)))
        selectedCustomerIds.value = selectedCustomerIds.value.filter((id) => visibleIds.has(String(id)))
      }
    }
    pagination.total = normalized.total
    return true
  } catch (error) {
    if (requestId !== listRequestId.value) return false
    loadError.value = toFeedbackError(error, '客户列表')
    return false
  } finally {
    if (requestId === listRequestId.value) {
      loading.value = false
      loadingMore.value = false
    }
  }
}


const refreshCustomerListAfterMutation = async (operationLabel: string): Promise<boolean> => {
  const refreshed = await refreshVisibleCustomers({ forceSummary: true })
  if (!refreshed) {
    toast.warning(`${operationLabel}已成功，但客户列表刷新失败，请稍后重试。`)
  }
  return refreshed
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'customers.list',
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
    hasViewAll: canViewAllCustomer.value,
    currentUserId: userStore.userInfo?.id,
    ownerFieldKey: 'owner_id',
  }),
  refresh: refreshVisibleCustomers,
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

const handleFilterApply = async (filters: ListFilterCondition[]): Promise<void> => {
  clearSelectedCustomers()
  activeFilters.value = filters
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  void refreshVisibleCustomers()
}

const handleReset = async (): Promise<void> => {
  clearSelectedCustomers()
  activeFilters.value = []
  pagination.current = 1
  await customFilterViews.updateActiveCustomViewConfig()
  void refreshVisibleCustomers()
}

const handleSearchApply = (value: string): void => {
  clearSelectedCustomers()
  search.value = value.trim()
  pagination.current = 1
  void refreshVisibleCustomers()
}

const handleSearchClear = (): void => {
  clearSelectedCustomers()
  search.value = ''
  pagination.current = 1
  void refreshVisibleCustomers()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  clearSelectedCustomers()
  activeSorts.value = sorts
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshVisibleCustomers()
}

const handleSortReset = (): void => {
  clearSelectedCustomers()
  activeSorts.value = []
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshVisibleCustomers()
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
  clearSelectedCustomers()
  pagination.current = page
  fetchCustomerList()
}

const handlePageSizeChange = (pageSize: number): void => {
  clearSelectedCustomers()
  pagination.pageSize = pageSize
  pagination.current = 1
  fetchCustomerList()
}

const handleLoadMore = (): void => {
  if (!isMobile.value || loading.value || loadingMore.value || tableData.value.length >= pagination.total) return
  pagination.current += 1
  void fetchCustomerList({ append: true })
}

const handleViewDetail = (record: CustomerResponse): void => {
  openCustomerDetail(record.id)
}

const handleSheetRefresh = (): void => {
  void refreshVisibleCustomers({ forceSummary: true })
}

const handleEdit = async (record: CustomerResponse): Promise<void> => {
  try {
    // Match the opportunity edit flow: resolve the detail before opening the
    // modal, so the dialog does not animate from a short loading state to the
    // full form and visibly jump.
    const customer = await customerApi.getCustomerDetail(record.id)
    editingCustomer.value = customer
    editingCustomerId.value = customer.id
    showCustomerForm.value = true
  } catch (error) {
    handleApiError(error, '获取客户详情')
  }
}

const handleCustomerFormOpenChange = (open: boolean): void => {
  showCustomerForm.value = open
  if (!open) {
    editingCustomerId.value = null
    editingCustomer.value = null
  }
}

const handleCustomerFormSuccess = async (payload?: FormSuccessPayload): Promise<void> => {
  handleCustomerFormOpenChange(false)
  if (payload?.entityType === 'customer' && payload.operation === 'update') {
    const customerId = String(payload.entityId)
    if (tableData.value.some(row => row.id === customerId)) {
      // Keep the visible row fresh immediately, then re-query to preserve
      // server-side sorting and filtering semantics.
      try {
        const detail = await customerApi.getCustomerDetail(customerId)
        const currentIndex = tableData.value.findIndex(row => row.id === customerId)
        const currentRow = tableData.value[currentIndex]
        if (currentIndex >= 0 && currentRow !== undefined) {
          tableData.value[currentIndex] = { ...currentRow, ...detail }
        }
        if (selectedCustomer.value?.id === detail.id && selectedCustomer.value !== null) {
          selectedCustomer.value = { ...selectedCustomer.value, ...detail }
        }
      } catch {
        // The save already succeeded; the list reload below is the recovery
        // path rather than turning a detail read failure into a save failure.
      }
    }
  }

  const refreshed = await refreshVisibleCustomers({ forceSummary: true })
  const detailMatches = payload?.entityType === 'customer'
    && selectedCustomerId.value !== null
    && String(payload.entityId) === String(selectedCustomerId.value)
  const detailRefreshed = detailMatches
    ? await (customerDetailSheetRef.value?.refresh() ?? Promise.resolve(false))
    : true

  if (!refreshed || !detailRefreshed) {
    const failedScopes: string[] = []
    if (!refreshed) {
      failedScopes.push('客户列表')
    }
    if (!detailRefreshed) failedScopes.push('客户详情')
    toast.warning(`客户已保存，但${failedScopes.join('和')}刷新失败，请稍后重试。`)
  }
}

const clearOpportunityCustomer = (): void => {
  opportunityCustomerId.value = null
  opportunityCustomerName.value = ''
}

const handleCreateOpportunity = (record: CustomerResponse, authorized = false): void => {
  if (!authorized && !canCreateOpportunity.value) {
    toast.error('你没有在该客户下新建商机的权限')
    return
  }
  opportunityCustomerId.value = record.id
  opportunityCustomerName.value = record.account_name
  opportunityDialogOpen.value = true
}

const handleOpportunityDialogOpenChange = (open: boolean): void => {
  opportunityDialogOpen.value = open
  if (!open) {
    clearOpportunityCustomer()
  }
}

const handleOpportunitySuccess = async (): Promise<void> => {
  handleOpportunityDialogOpenChange(false)
  await refreshCustomerListAfterMutation('商机创建')
}

const clearContractCustomer = (): void => {
  contractCustomerId.value = null
  contractCustomerName.value = ''
}

const handleCreateContract = (record: CustomerResponse, authorized = false): void => {
  if (!authorized && !canCreateContract.value) {
    toast.error('你没有在该客户下新建合同的权限')
    return
  }
  contractCustomerId.value = record.id
  contractCustomerName.value = record.account_name
  contractDialogOpen.value = true
}

const handleContractDialogOpenChange = (open: boolean): void => {
  contractDialogOpen.value = open
  if (!open) {
    clearContractCustomer()
  }
}

const handleContractSuccess = async (): Promise<void> => {
  handleContractDialogOpenChange(false)
  await refreshCustomerListAfterMutation('合同创建')
}

const clearInvoiceCustomer = (): void => {
  invoiceCustomerId.value = null
  invoiceCustomerName.value = ''
}

const handleCreateInvoice = (record: CustomerResponse, authorized = false): void => {
  if (!authorized && !canCreateInvoice.value) {
    toast.error('你没有在该客户下申请发票的权限')
    return
  }
  invoiceCustomerId.value = record.id
  invoiceCustomerName.value = record.account_name
  invoiceDialogOpen.value = true
}

const handleInvoiceDialogOpenChange = (open: boolean): void => {
  invoiceDialogOpen.value = open
  if (!open) {
    clearInvoiceCustomer()
  }
}

const handleInvoiceSuccess = async (): Promise<void> => {
  handleInvoiceDialogOpenChange(false)
  await refreshCustomerListAfterMutation('发票申请')
}

async function recoverCustomerCommand(
  options: CommandRequestOptions,
  actionLabel: string,
): Promise<CommandExecutionResponse | null> {
  try {
    const result = await pollCommandStatus(options.operationId ?? '', { attempts: 8, intervalMs: 500 })
    if (result.status === 'SUCCEEDED') return result
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      handleOutcomeUnknown(actionLabel)
      return null
    }
    toast.error(`${actionLabel}未完成`, { description: result.error?.message ?? '客户状态已变化，请刷新后重试' })
    return null
  } catch {
    handleOutcomeUnknown(actionLabel)
    return null
  }
}

async function runCustomerCommand(
  actionLabel: string,
  options: CommandRequestOptions,
  request: () => Promise<CommandExecutionResponse>,
): Promise<CommandExecutionResponse | null> {
  try {
    const result = await request()
    if (result.status === 'SUCCEEDED') return result
    if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
      return recoverCustomerCommand(options, actionLabel)
    }
    toast.error(`${actionLabel}未完成`, { description: result.error?.message ?? '请刷新后重试' })
    return null
  } catch (error: unknown) {
    const operationId = operationIdFromError(error)
    if (isNetworkOrTimeoutError(error) || operationId !== null || isOutcomeUnknown(error)) {
      return recoverCustomerCommand(operationId === null ? options : { ...options, operationId }, actionLabel)
    }
    throw error
  }
}

const handleClaim = async (record: CustomerResponse): Promise<void> => {
  const confirmed = await confirmDialog(`确认要领取客户 "${record.account_name}" 吗？`, '确认领取')
  if (!confirmed) return

  try {
    const options = createCommandRequestOptions({ expectedVersion: record.version })
    const result = await runCustomerCommand(
      '领取客户',
      options,
      () => customerApi.claimCustomer(record.id, {
        owner_id: String(userStore.userInfo?.id ?? ''),
        expected_version: record.version,
      }, options),
    )
    if (result === null) return
    toast.success('客户领取成功')
    await refreshCustomerListAfterMutation('客户领取')
  } catch (error) {
    handleApiError(error, '领取客户')
  }
}

const handleReturn = (record: CustomerResponse): void => {
  selectedCustomer.value = record
  returnForm.return_reason = '' as ReturnReasonEnum
  returnForm.detailed_reason = ''
  returnErrors.return_reason = ''
  returnErrors.detailed_reason = ''
  returnModalVisible.value = true
}

const hasReturnDraft = computed(() =>
  Boolean(returnForm.return_reason) || returnForm.detailed_reason.trim() !== ''
)

const hasLoseDraft = computed(() => loseForm.loss_reason.trim() !== '')

const closeReturnDialog = (): void => {
  returnModalVisible.value = false
  selectedCustomer.value = null
}

const closeLoseDialog = (): void => {
  loseModalVisible.value = false
  selectedCustomer.value = null
}

const handleReturnDialogOpenChange = async (open: boolean): Promise<void> => {
  if (open) {
    returnModalVisible.value = true
    return
  }
  if (returnSubmitting.value) return
  if (!hasReturnDraft.value) {
    closeReturnDialog()
    return
  }
  const confirmed = await confirmDiscardChanges('close')
  if (confirmed) closeReturnDialog()
}

const handleLoseDialogOpenChange = async (open: boolean): Promise<void> => {
  if (open) {
    loseModalVisible.value = true
    return
  }
  if (loseSubmitting.value) return
  if (!hasLoseDraft.value) {
    closeLoseDialog()
    return
  }
  const confirmed = await confirmDiscardChanges('close')
  if (confirmed) closeLoseDialog()
}

const handleTransfer = (record: CustomerResponse): void => {
  transferCustomer.value = record
  transferDialogOpen.value = true
}

const handleTransferDialogOpenChange = (open: boolean): void => {
  transferDialogOpen.value = open
  if (!open) {
    transferCustomer.value = null
  }
}

const handleTransferSuccess = async (): Promise<void> => {
  handleTransferDialogOpenChange(false)
  await refreshCustomerListAfterMutation('客户移交')
}

const handleReturnModalOk = async (): Promise<void> => {
  if (!selectedCustomer.value || returnSubmitting.value) return
  returnErrors.return_reason = returnForm.return_reason ? '' : '请选择退回原因'
  returnErrors.detailed_reason = returnForm.detailed_reason.trim() ? '' : '请填写详细说明'
  if (returnErrors.return_reason || returnErrors.detailed_reason) return

  returnSubmitting.value = true
  try {
    const record = selectedCustomer.value
    const options = createCommandRequestOptions({ expectedVersion: record.version })
    const result = await runCustomerCommand(
      '退回公海',
      options,
      () => customerApi.returnToPool(record.id, {
        ...returnForm,
        detailed_reason: returnForm.detailed_reason.trim(),
        expected_version: record.version,
      }, options),
    )
    if (result === null) return
    toast.success('客户已退回公海')
    closeReturnDialog()
    await refreshCustomerListAfterMutation('客户退回公海')
  } catch (error) {
    handleApiError(error, '退回公海')
  } finally {
    returnSubmitting.value = false
  }
}

const handleWin = async (record: CustomerResponse): Promise<void> => {
  const confirmed = await confirmDialog(`确认要将客户 "${record.account_name}" 标记为赢单吗？`, '确认赢单')
  if (!confirmed) return

  try {
    await customerApi.updateCustomerStatus(record.id, { status: 1 as CustomerStatus })
    toast.success('客户已标记为赢单')
    await refreshCustomerListAfterMutation('客户赢单标记')
  } catch (error) {
    handleApiError(error, '标记赢单')
  }
}

const handleLose = (record: CustomerResponse): void => {
  selectedCustomer.value = record
  loseForm.loss_reason = ''
  loseErrors.loss_reason = ''
  loseModalVisible.value = true
}

const handleLoseModalOk = async (): Promise<void> => {
  if (!selectedCustomer.value || loseSubmitting.value) return
  loseErrors.loss_reason = loseForm.loss_reason.trim() ? '' : '请输入输单原因'
  if (loseErrors.loss_reason) return

  loseSubmitting.value = true
  try {
    await customerApi.markAsLost(selectedCustomer.value.id, {
      loss_reason: loseForm.loss_reason.trim(),
    })
    toast.success('客户已标记为输单')
    closeLoseDialog()
    await refreshCustomerListAfterMutation('客户输单标记')
  } catch (error) {
    handleApiError(error, '标记输单')
  } finally {
    loseSubmitting.value = false
  }
}

const handleInvalid = async (record: CustomerResponse): Promise<void> => {
  const confirmed = await confirmDialog(`确认要将客户 "${record.account_name}" 标记为失效吗？`, '确认失效')
  if (!confirmed) return

  try {
    await customerApi.updateCustomerStatus(record.id, { status: 3 as CustomerStatus })
    toast.success('客户已标记为失效')
    await refreshCustomerListAfterMutation('客户失效标记')
  } catch (error) {
    handleApiError(error, '标记失效')
  }
}

const isCustomerDeleting = (customerId: string): boolean => deletingCustomerIds.value.has(customerId)

const handleDelete = async (record: CustomerResponse): Promise<void> => {
  if (isCustomerDeleting(record.id)) return

  const confirmed = await confirmDialog(
    `确定删除客户“${record.account_name}”吗？如果存在关联合同，系统会阻止删除；删除成功后客户将从列表中移除，来源线索可能恢复为“跟进中”。`,
    '删除客户',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deletingCustomerIds.value = new Set(deletingCustomerIds.value).add(record.id)
  try {
    await customerApi.deleteCustomer(record.id)
    toast.success(`客户“${record.account_name}”已删除`)
    await refreshCustomerListAfterMutation('客户删除')
  } catch (error) {
    handleApiError(error, '删除客户')
  } finally {
    const nextIds = new Set(deletingCustomerIds.value)
    nextIds.delete(record.id)
    deletingCustomerIds.value = nextIds
  }
}

// ==================== 格式化函数 ====================
const formatDateTime = (dateStr?: string): string => {
  if (dateStr === undefined || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  return date.toLocaleDateString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit'
  })
}

// 授权：最紧急的一条代表客户（后端已按紧急度排好 licenses；旧响应没有该字段时按未授权处理）
const rowLicenses = (row: CustomerResponse): CustomerLicenseItem[] => row.licenses ?? []

const customerProductMeta = (row: CustomerResponse): string => {
  const count = row.product_names?.length ?? licenseProductCount(rowLicenses(row))
  return count > 0 ? `${count} 个产品` : ''
}

const mobileLicense = (row: CustomerResponse): { text: string; tone: 'neutral' | 'danger' | 'warning' } => {
  const first = rowLicenses(row).find((license) => license.license_type != null)
  if (first === undefined) return { text: '未授权', tone: 'neutral' }
  const rest = Math.max(licenseProductCount(rowLicenses(row)) - 1, 0)
  const type = first.license_type === 'TRIAL' ? '试用' : '正式'
  const tone = licenseAttention(first)
  return {
    text: `${licenseProductName(first)} ${type} ${licenseCountdownText(first, 'compact')}${rest > 0 ? ` +${rest}` : ''}`,
    tone
  }
}

// 派生客户状态（后端 derived_status;旧数据/接口降级时按 legacy status 兜底）
const customerDerivedStatusKey = (row: CustomerResponse): string => {
  if (row.derived_status !== null && row.derived_status !== undefined && row.derived_status !== '') return row.derived_status
  const legacy = Number(row.status)
  if (legacy === 3) return 'public_pool'
  if (legacy === 2) return 'lost'
  if (legacy === 1) return 'won'
  return 'not_started'
}

// ==================== Lifecycle ====================
onMounted(() => {
  void fetchOwnerFilterOptions()
  void fetchIndustryFilterOptions()
  void loadSourceFilterOptions()
  void customFilterViews.loadCustomViews()
  void refreshVisibleCustomers()
})

const handleOpenCreateCustomer = (): void => {
  editingCustomerId.value = null
  editingCustomer.value = null
  showCustomerForm.value = true
}

const handleTabChange = (key: string): void => {
  headerStore.setActiveTab(key)
}

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actionDeps: [canCreateCustomer],
  actions: () => [
    {
      id: 'create-customer',
      label: '创建客户',
      icon: Plus,
      type: 'default',
      handler: handleOpenCreateCustomer,
      visible: canCreateCustomer.value,
      ariaLabel: '创建客户'
    }
  ]
})

// Watch activeTab changes from headerStore
watchEffect(() => {
  if (headerStore.activeTab === 'collaborated') {
    headerStore.activeTab = 'all'
    if (activeTab.value === 'collaborated') activeTab.value = 'all'
    return
  }
  if (headerStore.activeTab && headerStore.activeTab !== activeTab.value) {
    clearSelectedCustomers()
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
    void refreshVisibleCustomers()
  }
})

defineExpose({
  activeTab,
  activeFilters,
  activeSorts,
  customFilterViews,
})
// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div
    class="flex min-h-0 flex-1 flex-col gap-space-6 p-[var(--page-padding)] max-sm:gap-space-3 max-sm:pt-space-2"
  >
    <!-- DataTable -->
    <DataTable
      column-config-enabled
      :column-preference-mode="columnPreferenceMode"
      :export-enabled="canExportCustomers"
      export-title="客户列表"
      :export-handler="exportCustomerFields"
      :fields="fields"
      :field-groups="fieldGroups"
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
      empty-title="暂无客户"
      :empty-reason="search.trim() !== '' || activeFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
      row-interactive
      detail-column-key="account_name"
      :get-row-label="(row) => `客户 ${row.account_name || row.id}`"
      :get-row-actions="getRowActions"
      mobile-title-key="account_name"
      mobile-status-key="status"
      :mobile-meta-keys="['industry', 'source', 'owner', 'collaborators']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @load-more="handleLoadMore"
      v-model:filters="activeFilters"
      v-model:sorts="activeSorts"
      view-key="customers.list"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      :column-preference-config="activeColumnPreferenceConfig"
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
      summary-unit="家"
      :mobile-summary-metrics="mobileSummaryMetrics"
      @update:page="handlePageChange"
      @update:page-size="handlePageSizeChange"
      v-model:search="search"
      search-enabled
      search-placeholder="搜索客户名称、简称、别名或产品"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleReset"
      @save-current-view="handleSaveCurrentView"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @update-team-view="void customFilterViews.updateActiveTeamViewConfig()"
      @restore-team-view="void customFilterViews.restoreTeamViewOriginal()"
      @save-personal-view="void customFilterViews.saveTeamViewAsPersonal()"
      @summary-retry="void listSummary.retry()"
      @summary-change="handleSummaryChange"
      @row-click="handleViewDetail"
      @retry="refreshVisibleCustomers({ forceSummary: true })"
      @column-config-current-change="handleColumnConfigCurrentChange"
      selectable
      v-model:selected-row-keys="selectedCustomerIds"
      :get-row-selectable="(row) => !getCustomerSelectDisabledReason(row)"
      :get-row-select-disabled-reason="getCustomerSelectDisabledReason"
      :max-selected-count="BATCH_ACTION_MAX_ITEMS"
      selection-scope-hint="仅限当前页勾选，单次批量上限 50 条"
      toolbar-hint="点击可改格子直接编辑 · 回车保存 · Esc 取消"
      @selection-limit-exceeded="handleCustomerSelectionLimitExceeded"
    >
      <template #toolbarLeft>
        <TopBarTabs
          :tabs="allTabs"
          :active-tab="activeTab"
          can-add-view
          :view-templates="visibleCustomerViewTemplates"
          @add-view="customFilterViews.createBlankCustomView"
          @add-view-template="customFilterViews.createCustomViewFromTemplate"
          @change="handleTabChange"
        />
      </template>
      <template v-if="!isMobile && canCreateCustomer" #tableTools>
        <Button
          type="button"
          size="sm"
          class="h-8 gap-space-1 px-space-4 text-caption font-medium shadow-1"
          @click="handleOpenCreateCustomer"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新增客户
        </Button>
      </template>
      <template #batch-bar>
        <BatchActionBar
          :selected-count="selectedCustomers.length"
          entity-label="家客户"
          :actions="customerBatchBarActions"
          @action="handleCustomerBatchAction"
          @clear="clearSelectedCustomers"
        />
      </template>
      <template #mobile-card="{ row }">
        <div class="crm-mobile-card">
          <div class="crm-mobile-card__header">
            <MobileMonogram :name="row.account_name" />
            <div class="crm-mobile-card__heading">
              <div class="crm-mobile-card__title">
                {{ row.account_name }}
              </div>
              <div v-if="customerMobileSubtitle(row)" class="crm-mobile-card__subline">
                {{ customerMobileSubtitle(row) }}
              </div>
            </div>
            <Button
              v-if="activeTab === 'public' && canAccessPublic"
              type="button"
              variant="outline"
              size="sm"
              class="crm-mobile-card__claim-btn"
              @click.stop="handleClaim(row)"
            >
              领取
            </Button>
            <a
              v-else-if="row.primary_contact_mobile"
              :href="`tel:${row.primary_contact_mobile}`"
              class="crm-mobile-card__phone-btn"
              :aria-label="`拨打 ${row.primary_contact_name || row.account_name} 电话`"
              @click.stop
            >
              <Phone class="h-[var(--icon-lg)] w-[var(--icon-lg)]" aria-hidden="true" />
            </a>
          </div>

          <div class="crm-mobile-card__footer">
            <MobileStatusDot
              :label="customerMobileStatusLabel(row)"
              :tone="getStatusPresentation('customerDerived', customerDerivedStatusKey(row)).tone"
            />
            <span class="crm-mobile-card__metric" :data-tone="mobileLicense(row).tone" data-testid="customer-mobile-license">
              {{ mobileLicense(row).text }}
            </span>
          </div>
        </div>
      </template>
      <template #mobile-actions="{ row }">
        <TableRowActions
          v-if="activeTab !== 'public'"
          :row="row"
          v-bind="getRowActions(row)"
          size="lg"
        />
      </template>

      <!-- 客户名称（hover 旅程预览已移至状态列） -->
      <template #cell-account_name="{ row }">
        <div class="customer-account-cell flex min-w-0 items-center gap-3">
          <span
            class="customer-avatar inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-control-sm font-semibold leading-none"
            :class="getAvatarToneClass(row.account_name || row.id)"
            aria-hidden="true"
          >
            {{ getInitialChar(row.account_name, '客') }}
          </span>
          <div class="customer-name-cell data-table-stacked-cell">
            <span class="customer-account-name block min-w-0 max-w-full cursor-pointer truncate font-semibold text-foreground" data-testid="customer-account-name" @click.stop="openCustomerDetail(row.id)">
              {{ row.account_name }}
            </span>
            <span v-if="customerProfileMeta(row)" class="customer-name-meta block min-w-0 max-w-full truncate text-caption font-normal text-muted-foreground">
              {{ customerProfileMeta(row) }}
            </span>
          </div>
        </div>
      </template>
      <template #cell-primary_contact="{ row }">
        <div v-if="row.primary_contact_name || row.primary_contact_mobile" class="customer-contact-cell data-table-stacked-cell">
          <span v-if="row.primary_contact_name" class="customer-contact-name min-w-0 truncate text-body text-muted-foreground">{{ row.primary_contact_name }}</span>
          <span v-if="row.primary_contact_mobile" class="customer-contact-meta min-w-0 truncate text-caption text-muted-foreground">{{ row.primary_contact_mobile }}</span>
        </div>
        <span v-else class="text-muted-foreground">-</span>
      </template>


      <!-- 产品：全部产品名 -->
      <template #cell-product_name="{ row }">
        {{ formatProductNames(row.product_names, formatProductIntentName(row)) }}
      </template>

      <!-- 城市（行内即改） -->
      <template #cell-city="{ row }">
        <InlineEditCell
          type="text"
          field-label="所在城市"
          :model-value="row.city"
          :required="true"
          empty-error-message="所在城市不能为空"
          :editable="getCustomerInlineGuard(row).editable"
          :locked="getCustomerInlineGuard(row).locked"
          :disabled-reason="getCustomerInlineGuard(row).reason"
          :test-id="`customer-inline-city-${row.id}`"
          :on-save="(val) => handleInlineUpdateCustomer(row, { city: String(val) })"
        >
          <span>{{ row.city || '-' }}</span>
        </InlineEditCell>
      </template>

      <!-- 规模（行内即改） -->
      <template #cell-company_scale="{ row }">
        <InlineEditCell
          type="select"
          field-label="公司规模"
          :model-value="row.company_scale ?? ''"
          :options="companyScaleOptions"
          :editable="getCustomerInlineGuard(row).editable"
          :locked="getCustomerInlineGuard(row).locked"
          :disabled-reason="getCustomerInlineGuard(row).reason"
          :test-id="`customer-inline-company_scale-${row.id}`"
          :on-save="(val) => handleInlineUpdateCustomer(row, { company_scale: String(val) })"
        >
          <StatusBadge
            v-if="row.company_scale"
            :status="row.company_scale"
            type="companyScale"
          />
          <span v-else class="text-muted-foreground">-</span>
        </InlineEditCell>
      </template>

      <!-- 行业（行内即改：两级检索选择器） -->
      <template #cell-industry="{ row }">
        <InlineEditCell
          type="industry"
          field-label="行业"
          :model-value="row.industry ?? ''"
          :industry-hierarchy="industryHierarchy"
          :retained-industry-label="row.industry_info?.name || row.industry || ''"
          :on-prepare="ensureIndustryHierarchy"
          :editable="getCustomerInlineGuard(row).editable"
          :locked="getCustomerInlineGuard(row).locked"
          :disabled-reason="getCustomerInlineGuard(row).reason"
          :test-id="`customer-inline-industry-${row.id}`"
          :on-save="(val) => handleInlineUpdateCustomer(row, { industry: String(val) })"
        >
          <span>{{ industryLabel(row) || '-' }}</span>
        </InlineEditCell>
      </template>

      <!-- 来源（行内即改） -->
      <template #cell-source="{ row }">
        <InlineEditCell
          type="select"
          field-label="获客来源"
          :model-value="row.source_info?.public_id ?? ''"
          :options="getCustomerSourceOptions(row)"
          :on-prepare="() => prepareCustomerSourceOptions(row)"
          :editable="getCustomerInlineGuard(row).editable"
          :locked="getCustomerInlineGuard(row).locked"
          :disabled-reason="getCustomerInlineGuard(row).reason"
          :test-id="`customer-inline-source-${row.id}`"
          :on-save="(val) => handleInlineUpdateCustomer(row, { source_public_id: String(val) })"
        >
          <StatusBadge
            v-if="getAcquisitionSourceDisplayName(row, '')"
            :status="getAcquisitionSourceDisplayName(row, '')"
            type="source"
          />
          <span v-else class="text-muted-foreground">-</span>
        </InlineEditCell>
      </template>
      <!-- 状态（读时派生：大类徽章 + 进行中旅程阶段小字；hover 看旅程列表） -->
      <template #cell-status="{ row }">
        <CustomerDealJourneyHoverCard
          :customer-id="row.id"
          :customer-name="row.account_name"
          @select-journey="openCustomerJourney(row.id, $event)"
          @view-all="openCustomerJourneys(row.id)"
        >
          <template #trigger>
            <div class="inline-flex items-center gap-control whitespace-nowrap" data-testid="customer-deal-journey-trigger">
              <StatusBadge :status="customerDerivedStatusKey(row)" type="customerDerived" />
              <span v-if="row.derived_stage_hint" class="customer-status-stage-hint text-caption leading-[var(--line-height-body)] text-muted-foreground">{{ row.derived_stage_hint }}</span>
            </div>
          </template>
        </CustomerDealJourneyHoverCard>
      </template>

      <!-- 授权：第一行最紧急的产品，第二行人数 / 第二个产品 / 其余概述；悬停看最多 3 个产品 -->
      <template #cell-license_expiry_date="{ row }">
        <CustomerLicenseHoverCard
          :customer-name="row.account_name"
          :licenses="rowLicenses(row)"
          @view-all="openCustomerLicenses(row.id)"
        >
          <template #trigger>
            <CustomerLicenseCell :licenses="rowLicenses(row)" />
          </template>
        </CustomerLicenseHoverCard>
      </template>

      <!-- 默认采购方式 -->
      <template #cell-default_procurement_method="{ row }">
        {{ row.default_procurement_method_info?.name || '-' }}
      </template>

      <template #cell-owner="{ row }">
        <PersonAvatar
          class="customer-owner-name"
          :name="row.owner_info?.name"
          :seed="row.owner_info?.id ?? row.owner_id"
          :companions="row.collaborator_infos"
        />
      </template>

      <!-- 创建人 -->
      <template #cell-creator="{ row }">
        <PersonAvatar
          :name="row.creator_info?.name"
          :seed="row.creator_info?.id ?? row.creator_id"
        />
      </template>

      <!-- 创建时间 -->
      <template #cell-created_time="{ row }">
        {{ formatDateTime(row.created_time) }}
      </template>

      <!-- 触达热度 -->
      <template #cell-last_touchpoint_at="{ row }">
        {{ formatDateTime(row.last_touchpoint_at ?? undefined) }}
      </template>
      <template #cell-days_since_last_touchpoint="{ row }">
        <span v-if="row.days_since_last_touchpoint == null" class="text-muted-foreground">从未触达</span>
        <span v-else-if="row.days_since_last_touchpoint >= 30" class="font-medium text-danger">{{ row.days_since_last_touchpoint }} 天</span>
        <span v-else>{{ row.days_since_last_touchpoint }} 天</span>
      </template>
      <template #cell-last_touchpoint_kind="{ row }">
        {{ row.last_touchpoint_kind ? (touchpointKindLabelMap[row.last_touchpoint_kind] ?? row.last_touchpoint_kind) : '-' }}
      </template>
      <template #cell-touchpoint_count_30d="{ row }">
        {{ row.touchpoint_count_30d ?? 0 }}
      </template>
      <template #cell-last_touchpoint_summary="{ row }">
        <Tooltip v-if="row.last_touchpoint_summary">
          <TooltipTrigger as-child>
            <span class="block max-w-full truncate text-muted-foreground">{{ row.last_touchpoint_summary }}</span>
          </TooltipTrigger>
          <TooltipContent class="max-w-sm whitespace-pre-wrap">{{ row.last_touchpoint_summary }}</TooltipContent>
        </Tooltip>
        <span v-else class="text-muted-foreground">-</span>
      </template>
      <template #cell-avg_activity_score_30d="{ row }">
        {{ row.avg_activity_score_30d != null ? Number(row.avg_activity_score_30d).toFixed(1) : '-' }}
      </template>
      <template #cell-has_overdue_followup="{ row }">
        <StatusBadge v-if="row.has_overdue_followup === 'YES'" status="danger" type="generic" label="有逾期" />
        <span v-else class="text-muted-foreground">无</span>
      </template>

      <!-- 授权与续费 -->
      <template #cell-days_until_license_expiry="{ row }">
        <span v-if="row.license_is_permanent" class="text-muted-foreground">永久</span>
        <span v-else-if="row.days_until_license_expiry == null" class="text-muted-foreground">-</span>
        <span v-else-if="row.days_until_license_expiry < 0" class="font-medium text-danger">已过期 {{ Math.abs(row.days_until_license_expiry) }} 天</span>
        <span v-else-if="row.days_until_license_expiry <= 30" class="font-medium text-tone-warning">剩 {{ row.days_until_license_expiry }} 天</span>
        <span v-else>剩 {{ row.days_until_license_expiry }} 天</span>
      </template>
      <template #cell-deployment_count="{ row }">
        {{ row.deployment_count ?? 0 }}
      </template>

      <!-- 商机转化 -->
      <template #cell-open_opportunity_count="{ row }">
        {{ row.open_opportunity_count ?? 0 }}
      </template>
      <template #cell-open_opportunity_amount="{ row }">
        {{ formatCurrency(row.open_opportunity_amount ?? 0) }}
      </template>
      <template #cell-highest_opportunity_stage="{ row }">
        {{ row.highest_opportunity_stage || '-' }}
      </template>
      <template #cell-won_opportunity_count="{ row }">
        {{ row.won_opportunity_count ?? 0 }}
      </template>
      <template #cell-lost_opportunity_count="{ row }">
        {{ row.lost_opportunity_count ?? 0 }}
      </template>

      <!-- 合同与回款 -->
      <template #cell-total_contract_amount="{ row }">
        {{ formatCurrency(row.total_contract_amount ?? 0) }}
      </template>
      <template #cell-contract_count="{ row }">
        {{ row.contract_count ?? 0 }}
      </template>
      <template #cell-last_contract_signed_date="{ row }">
        {{ row.last_contract_signed_date || '-' }}
      </template>
      <template #cell-total_paid_amount="{ row }">
        {{ formatCurrency(row.total_paid_amount ?? 0) }}
      </template>
      <template #cell-pending_payment_amount="{ row }">
        {{ formatCurrency(row.pending_payment_amount ?? 0) }}
      </template>
      <template #cell-overdue_payment_amount="{ row }">
        <span :class="(row.overdue_payment_amount ?? 0) > 0 ? 'font-medium text-danger' : ''">{{ formatCurrency(row.overdue_payment_amount ?? 0) }}</span>
      </template>
      <template #cell-payment_health_status="{ row }">
        <StatusBadge v-if="row.payment_health_status === 'OVERDUE'" status="danger" type="generic" label="有逾期回款" />
        <StatusBadge v-else-if="row.payment_health_status === 'PENDING'" status="warning" type="generic" label="有待回款" />
        <StatusBadge v-else-if="row.payment_health_status === 'COMPLETED'" status="success" type="generic" label="已全部结清" />
        <span v-else class="text-muted-foreground">无有效合同</span>
      </template>

      <!-- 关系覆盖 -->
      <template #cell-contact_count="{ row }">
        {{ row.contact_count ?? 0 }}
      </template>
      <template #cell-has_decision_maker="{ row }">
        <StatusBadge v-if="row.has_decision_maker === 'YES'" status="success" type="generic" label="已录入" />
        <span v-else class="text-muted-foreground">未录入</span>
      </template>

    </DataTable>

    <!-- 退回公海：保留原有理由填写流程，统一使用设计系统 Dialog -->
    <Dialog :open="returnModalVisible" @update:open="handleReturnDialogOpenChange">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>退回公海</DialogTitle>
          <DialogDescription>
            请填写退回“{{ selectedCustomer?.account_name ?? '该客户' }}”的原因，提交后客户将从当前负责人名下移除。
          </DialogDescription>
        </DialogHeader>
        <div class="grid gap-3">
          <SelectField
            id="customer-return-reason"
            v-model="returnForm.return_reason"
            label="退回原因"
            required
            :options="[
              { value: '丢单', label: '丢单 - 客户已选择竞争对手' },
              { value: '无意向', label: '无意向 - 客户明确表示无合作意向' },
              { value: '信息错误', label: '信息错误 - 客户信息不准确或无效' },
              { value: '长期未跟进', label: '长期未跟进 - 超过规定时间未跟进' },
              { value: '预算不足', label: '预算不足 - 客户预算无法匹配产品价格' },
              { value: '其他', label: '其他' },
            ]"
            placeholder="请选择退回原因"
            :error="returnErrors.return_reason"
            :disabled="returnSubmitting"
          />
          <TextareaField
            id="customer-return-detail"
            v-model="returnForm.detailed_reason"
            label="详细原因"
            required
            placeholder="请输入详细原因说明"
            :maxlength="500"
            :rows="4"
            :error="returnErrors.detailed_reason"
            :disabled="returnSubmitting"
          />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" :disabled="returnSubmitting" @click="handleReturnDialogOpenChange(false)">取消</Button>
          <Button type="button" :loading="returnSubmitting" @click="handleReturnModalOk">提交</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- 标记输单：保留原有理由填写流程，统一使用设计系统 Dialog -->
    <Dialog :open="loseModalVisible" @update:open="handleLoseDialogOpenChange">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>标记输单</DialogTitle>
          <DialogDescription>
            请填写“{{ selectedCustomer?.account_name ?? '该客户' }}”的输单原因，提交后客户状态将变更为已输单。
          </DialogDescription>
        </DialogHeader>
        <TextareaField
          id="customer-lose-reason"
          v-model="loseForm.loss_reason"
          label="输单原因"
          required
          placeholder="请输入输单原因说明"
          :maxlength="500"
          :rows="4"
          :error="loseErrors.loss_reason"
          :disabled="loseSubmitting"
        />
        <DialogFooter>
          <Button type="button" variant="outline" :disabled="loseSubmitting" @click="handleLoseDialogOpenChange(false)">取消</Button>
          <Button type="button" :loading="loseSubmitting" @click="handleLoseModalOk">提交</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- 手动创建/编辑客户弹窗 -->
    <CustomerFormDialog
      v-bind="customerFormDialogProps"
      @update:open="handleCustomerFormOpenChange"
      @success="handleCustomerFormSuccess"
    />

    <!-- 客户详情抽屉 -->
    <CustomerDetailSheet
      ref="customerDetailSheetRef"
      v-model:visible="sheetVisible"
      :customer-id="selectedCustomerId ?? null"
      :elevated="false"
      :target-opportunity-id="targetOpportunityId"
      :target-journey-id="targetJourneyId"
      :target-panel="targetCustomerDetailPanel"
      :target-section="targetCustomerDetailSection"
      :target-discussion-id="targetDiscussionId"
      @refresh="handleSheetRefresh"
      @view-customer="openCustomerDetail"
    />

    <!-- 移交客户弹窗 -->
    <CustomerTransferDialog
      :open="transferDialogOpen"
      :customer="transferCustomer"
      @update:open="handleTransferDialogOpenChange"
      @success="handleTransferSuccess"
    />

    <!-- 新建商机弹窗 -->
    <OpportunityFormDialog
      v-if="opportunityCustomerId !== null"
      :customer-id="opportunityCustomerId"
      :customer-name="opportunityCustomerName"
      :customer-locked="true"
      :open="opportunityDialogOpen"
      @update:open="handleOpportunityDialogOpenChange"
      @success="handleOpportunitySuccess"
    />

    <!-- 新建合同弹窗 -->
    <ContractFormDialog
      v-if="contractCustomerId !== null"
      :customer-id="contractCustomerId"
      :customer-name="contractCustomerName"
      :customer-locked="true"
      :open="contractDialogOpen"
      @update:open="handleContractDialogOpenChange"
      @success="handleContractSuccess"
    />

    <!-- 申请发票弹窗 -->
    <InvoiceApplicationFormDialog
      v-if="invoiceCustomerId !== null"
      mode="create"
      :open="invoiceDialogOpen"
      :fixed-customer="{ id: invoiceCustomerId, account_name: invoiceCustomerName }"
      :can-create-invoice-title="canCreateInvoiceTitle"
      @update:open="handleInvoiceDialogOpenChange"
      @success="handleInvoiceSuccess"
    />

    <!-- 批量移交客户弹窗 -->
    <CustomerBatchTransferDialog
      v-model:open="batchTransferDialogOpen"
      :customers="selectedCustomers"
      @completed="handleCustomerBatchCompleted"
    />

    <!-- 批量退回公海弹窗 -->
    <CustomerBatchReturnDialog
      v-model:open="batchReturnDialogOpen"
      :customers="selectedCustomers"
      @completed="handleCustomerBatchCompleted"
    />

    <!-- 公海客户批量领取弹窗 -->
    <BatchConfirmReceiptDialog
      v-model:open="batchClaimDialogOpen"
      :title="`批量领取 ${selectedCustomers.length} 家公海客户`"
      description="领取后客户将归属至当前账号名下；已被他人抢领或无权限客户将被安全跳过。"
      confirm-label="确认批量领取"
      success-summary-text="客户已领取到名下"
      unit="家"
      :item-names="selectedCustomers.map((item) => item.account_name)"
      :execute-command="(options) => customerApi.batchClaimCustomers({
        items: selectedCustomers.map((item) => ({ id: item.id, expected_version: item.version })),
      }, options)"
      @completed="handleCustomerBatchCompleted"
    />

    <!-- 批量加入专题清单弹窗 -->
    <AddToCampaignDialog
      v-model:open="addToCampaignDialogOpen"
      entity-type="CUSTOMER"
      :entity-ids="selectedCustomers.map((item) => String(item.id))"
      @added="clearSelectedCustomers()"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.data-table-stacked-cell {
  display: flex;
  min-width: 0;
  max-width: 100%;
  flex-direction: column;
  gap: 2px;
}
</style>
