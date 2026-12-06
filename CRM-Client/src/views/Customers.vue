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
import { useRoute } from 'vue-router'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import { toast } from 'vue-sonner'
import { Plus, Sparkles, ArrowRightLeft, TrendingUp, TrendingDown, XCircle, Trash2, Pencil, UserRoundCheck, Phone, FileText, Receipt } from 'lucide-vue-next'
import { DataTable, MobileMonogram, MobileStatusDot, TableRowActions, TableToolbarButton, TopBarTabs } from '@/components/crmwolf'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { defineListFields, type ListFieldDefinition, type ListFieldGroupMeta } from '@/components/crmwolf/listFieldCatalog'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import type { ListExportPayload } from '@/api/listExport'
import type { ListFilterCondition, ListFilterOperator } from '@/components/crmwolf/listFilterTypes'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import { normalizeListChartDisplayMode, type ViewPreferenceConfig } from '@/api/viewPreference'
import { formatCurrency } from '@/utils/format'
import { Button } from '@/components/ui/button'
import ListDisplayModeSwitcher from '@/components/crmwolf/ListDisplayModeSwitcher.vue'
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
import CustomerFormDialog from '@/components/dialogs/CustomerFormDialog.vue'
import CustomerTransferDialog from '@/components/dialogs/CustomerTransferDialog.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import CustomerDealJourneyHoverCard from '@/components/customer/CustomerDealJourneyHoverCard.vue'
import CustomerChartPage from '@/components/customer/CustomerChartPage.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import customerApi, {
  type CustomerResponse,
  type CustomerDetailResponse,
  type CustomerStatus,
  type CustomerReturnRequest,
  type ReturnReasonEnum,
  type CustomerLoseRequest,
  type OwnerFilterOption,
  type CustomerExportTab,
  type CustomerQueryParams,
} from '@/api/customer'
import type { CustomerChartBucket, CustomerChartBucketCustomers, CustomerChartCard, CustomerChartResponse } from '@/schemas/customer'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'
import { hasCustomerRight } from '@/utils/customerRights'
import { useHeaderStore } from '@/stores/header'
import { usePageTitle } from '@/composables/usePageTitle'
import { isCustomFilterViewTab, useCustomFilterViews, type BuiltInViewPreset } from '@/composables/useCustomFilterViews'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { companyScaleOptions } from '@/schemas/customer-form'
import { useAcquisitionSourceOptions } from '@/composables/useAcquisitionSourceOptions'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import { serializeListQuery } from '@/utils/listQuery'
import { isCustomerPublicId } from '@/utils/customerRoutes'
import { isDealJourneyPublicId } from '@/utils/dealJourney'
import { LICENSE_STATUS_LABELS, formatLicenseSummary, licenseDisplayStatus, type LicenseSummary } from '@/utils/licenseStatus'
import { getStatusPresentation, type StatusTone } from '@/utils/statusPresentation'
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
const {
  filterSelectOptions: sourceFilterSelectOptions,
  loadFilterOptions: loadSourceFilterOptions,
} = useAcquisitionSourceOptions()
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
const targetCustomerDetailPanel = ref<'followup' | 'journeys' | null>(null)

const firstQueryValue = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

const clearCustomerDetailTargets = (): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = null
  targetCustomerDetailPanel.value = null
}

const openCustomerDetail = (customerId: string): void => {
  clearCustomerDetailTargets()
  selectedCustomerId.value = customerId
}

const openCustomerJourney = (customerId: string, journeyPublicId: string): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = journeyPublicId
  targetCustomerDetailPanel.value = 'journeys'
  selectedCustomerId.value = customerId
}

const openCustomerJourneys = (customerId: string): void => {
  targetOpportunityId.value = null
  targetJourneyId.value = null
  targetCustomerDetailPanel.value = 'journeys'
  selectedCustomerId.value = customerId
}

const applyCustomerDetailFromRoute = (): void => {
  const customerId = firstQueryValue(route.query['customerId'])
  if (!isCustomerPublicId(customerId)) return

  const tab = firstQueryValue(route.query['tab'])
  const journeyId = firstQueryValue(route.query['journeyId'])
  const opportunityId = firstQueryValue(route.query['opportunityId'])

  selectedCustomerId.value = customerId
  targetCustomerDetailPanel.value = tab === 'journeys' || tab === 'opportunities' ? 'journeys'
    : tab === 'followup' ? 'followup'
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
  { key: 'vip_sleeping', label: '大客户沉睡预警' },
  { key: 'stalled_opportunities', label: '在途商机停滞' },
  { key: 'overdue_payments', label: '有逾期回款' },
]

const builtInPresets: Record<string, BuiltInViewPreset> = {
  vip_sleeping: {
    filters: [
      { field: 'total_contract_amount', op: 'gte', value: 500000 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 30 },
    ],
    sorts: [{ field: 'days_since_last_touchpoint', direction: 'desc' }],
    visibleColumns: ['total_contract_amount', 'days_since_last_touchpoint', 'last_touchpoint_at'],
  },
  stalled_opportunities: {
    filters: [
      { field: 'open_opportunity_count', op: 'gte', value: 1 },
      { field: 'days_since_last_touchpoint', op: 'gte', value: 14 },
    ],
    sorts: [{ field: 'open_opportunity_amount', direction: 'desc' }],
    visibleColumns: ['open_opportunity_count', 'open_opportunity_amount', 'days_since_last_touchpoint'],
  },
  overdue_payments: {
    filters: [
      { field: 'payment_health_status', op: 'in', value: ['OVERDUE'] },
    ],
    sorts: [{ field: 'overdue_payment_amount', direction: 'desc' }],
    visibleColumns: ['payment_health_status', 'overdue_payment_amount', 'pending_payment_amount'],
  },
}
const customerPageScope = 'owned_or_collaborated' as const

const activeTab = ref('all')
const displayMode = ref<'table' | 'chart'>('table')
const effectiveDisplayMode = computed<'table' | 'chart'>(() => (isMobile.value ? 'table' : displayMode.value))

watch(isMobile, (mobile) => {
  if (mobile && displayMode.value === 'chart' && tableData.value.length === 0) {
    void fetchCustomerList()
  }
})

const search = ref('')

watch(activeTab, (tab) => {
  if (tab === 'collaborated') {
    activeTab.value = 'all'
    return
  }
  if (tab === 'public') displayMode.value = 'table'
  search.value = ''
}, { flush: 'sync' })

const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])

const activeBuiltInPreset = computed<BuiltInViewPreset | undefined>(() =>
  isCustomFilterViewTab(activeTab.value) ? undefined : builtInPresets[activeTab.value]
)

const effectiveFilters = computed<ListFilterCondition[]>(() => {
  const presetFilters = activeBuiltInPreset.value?.filters ?? []
  if (presetFilters.length === 0) return activeFilters.value
  const explicitFields = new Set(activeFilters.value.map((f) => f.field))
  return [
    ...presetFilters.filter((f) => !explicitFields.has(f.field)),
    ...activeFilters.value,
  ]
})

const effectiveSorts = computed<ListSortCondition[]>(() => {
  if (activeSorts.value.length > 0) return activeSorts.value
  return activeBuiltInPreset.value?.sorts ?? []
})

const forcedVisibleColumns = computed<readonly string[] | undefined>(() =>
  activeBuiltInPreset.value?.visibleColumns
)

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

const fields = computed<ListFieldDefinition[]>(() => defineListFields([
  // 基础信息
  {
    key: 'public_id',
    label: '业务 ID',
    type: 'text',
    group: 'basic',
    export: true,
  },
  {
    key: 'account_name',
    label: '客户名称',
    type: 'text',
    group: 'basic',
    column: { width: '256px' },
    filter: true,
    sort: true
  },
  {
    key: 'status',
    label: '状态',
    type: 'enum',
    group: 'basic',
    options: customerStatusFilterOptions,
    column: { width: '164px' },
    filter: { operators: ['eq', 'neq', 'in', 'not_in'] },
    sort: true
  },
  {
    key: 'primary_contact',
    label: '主要联系人',
    role: 'decoration',
    group: 'basic',
    column: { width: '136px' },
    filter: false,
    sort: false,
    export: false
  },
  {
    key: 'primary_contact_name',
    label: '联系人',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'primary_contact_mobile',
    label: '联系电话',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'owner',
    label: '负责人',
    type: 'enum',
    group: 'basic',
    options: ownerFieldOptions.value,
    column: { width: '120px' },
    filter: { apiKey: 'owner_id' },
    sort: { apiKey: 'owner_id' }
  },
  {
    key: 'collaborators',
    label: '协作者',
    type: 'text',
    group: 'basic',
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'city',
    label: '城市',
    type: 'text',
    group: 'basic',
    column: { width: '80px' },
    filter: true,
    sort: true
  },
  {
    key: 'company_scale',
    label: '规模',
    type: 'enum',
    group: 'basic',
    options: [...companyScaleOptions],
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'default_procurement_method',
    label: '默认采购方式',
    type: 'text',
    group: 'basic',
    column: { width: '140px', visible: false },
  },
  {
    key: 'industry',
    label: '行业',
    type: 'enum',
    group: 'basic',
    options: industryFilterOptions.value,
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'source',
    label: '来源',
    type: 'enum',
    group: 'basic',
    options: sourceFilterSelectOptions.value,
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'product_name',
    label: '产品',
    type: 'text',
    group: 'basic',
    column: { width: '120px', visible: false },
    filter: true,
    sort: true,
  },
  {
    key: 'creator',
    label: '创建人',
    type: 'text',
    group: 'basic',
    column: { width: '100px', visible: false },
  },
  {
    key: 'created_time',
    label: '创建时间',
    type: 'date',
    group: 'basic',
    column: { width: '160px', align: 'right', visible: false },
    filter: true,
    sort: true,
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
    export: true
  },
  {
    key: 'license_authorized_users',
    label: '授权人数',
    type: 'number',
    group: 'license',
    column: false,
    filter: true,
    sort: true,
    export: true
  },
  {
    key: 'license_expiry_date',
    label: '授权',
    type: 'date',
    group: 'license',
    column: { width: '144px' },
    filter: true,
    sort: true,
    export: true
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
  },
  // 商机转化 (5)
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
  },
  {
    key: 'open_opportunity_amount',
    label: '在途商机总额',
    type: 'number',
    group: 'opportunity',
    column: { width: '148px', align: 'right', visible: false },
    filter: {
      operators: NUMBER_FILTER_OPS,
      presets: [
        { label: '≥10万', op: 'gte', value: 100000 },
        { label: '≥50万', op: 'gte', value: 500000 },
      ],
    },
    sort: true,
    export: true,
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
  },
  // 合同与回款 (7)
  {
    key: 'total_contract_amount',
    label: '累计签约额 (LTV)',
    type: 'number',
    group: 'contract_payment',
    column: { width: '156px', align: 'right', visible: false },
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
  },
  {
    key: 'total_paid_amount',
    label: '累计已回款',
    type: 'number',
    group: 'contract_payment',
    column: { width: '148px', align: 'right', visible: false },
    filter: { operators: NUMBER_FILTER_OPS },
    sort: true,
    export: true,
  },
  {
    key: 'pending_payment_amount',
    label: '待回款金额',
    type: 'number',
    group: 'contract_payment',
    column: { width: '148px', align: 'right', visible: false },
    filter: { operators: NUMBER_FILTER_OPS },
    sort: true,
    export: true,
  },
  {
    key: 'overdue_payment_amount',
    label: '逾期回款金额',
    type: 'number',
    group: 'contract_payment',
    column: { width: '148px', align: 'right', visible: false },
    filter: {
      operators: NUMBER_FILTER_OPS,
      presets: [
        { label: '有逾期 (>0)', op: 'gt', value: 0 },
      ],
    },
    sort: true,
    export: true,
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
  },
  // 关系覆盖 (2)
  {
    key: 'contact_count',
    label: '联系人数量',
    type: 'number',
    group: 'relationship',
    column: { width: '112px', align: 'right', visible: false },
    filter: { operators: NUMBER_FILTER_OPS },
    sort: true,
    export: true,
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
  },
], fieldGroups))

const collaboratorNames = (row: CustomerTableRow): string => {
  const names = row.collaborator_infos
    ?.map((user) => user.name?.trim())
    .filter((name): name is string => Boolean(name))

  return names !== undefined && names.length > 0 ? names.join('、') : ''
}


function getInitialChar(name: string | null | undefined, fallback = '客'): string {
  const trimmed = name?.trim() ?? ''
  if (trimmed === '') return fallback
  return Array.from(trimmed)[0] ?? fallback
}

const CUSTOMER_AVATAR_TONE_CLASSES = [
  'bg-brand/10 text-brand',
  'bg-success/10 text-success',
  'bg-warning/10 text-warning',
  'bg-info/10 text-info',
  'bg-danger/10 text-danger',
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
  filters: [...effectiveFilters.value],
  sorts: [...effectiveSorts.value],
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
const canCreateOpportunity = computed(() => permissionStore.hasPermission('opportunity:create'))
const canCreateContract = computed(() => permissionStore.hasPermission('contract:create'))
const canCreateInvoice = computed(() => permissionStore.hasPermission('invoice:create'))
const canCreateInvoiceTitle = computed(() => permissionStore.hasPermission('invoice:title:create'))
const canAccessPublic = computed(() => permissionStore.hasAnyPermission(['customer:view:own', 'customer:view:all']))

// 行级权限检查函数
const isRowOwner = (row: CustomerResponse): boolean => row.owner_id === String(userStore.userInfo?.id)

// 列表无当前用户的成员级别, 成员授权在详情页生效。
const canEditRow = (row: CustomerResponse): boolean => hasCustomerRight('profile', {
  hasPermission: permissionStore.hasPermission,
  isOwner: isRowOwner(row)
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
  return [source, industryLabel(row), scale].filter((part) => part !== '').join(' · ')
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


const chart = ref<CustomerChartResponse | null>(null)
const chartLoading = ref(false)
const chartError = ref('')
const chartBucket = ref<CustomerChartBucketCustomers | null>(null)
const chartBucketLoading = ref(false)
const chartBucketError = ref('')
const chartBucketRequest = ref<{ card: CustomerChartCard, bucket: CustomerChartBucket } | null>(null)
let chartRequestId = 0
let chartBucketRequestId = 0
const chartBucketResetToken = ref(0)
const CHART_PAGE_SIZE = 10

const chartQuery = (): CustomerQueryParams => {
  const params: CustomerQueryParams = {
    ...serializeListQuery({ filters: effectiveFilters.value, sorts: effectiveSorts.value }),
  }
  const keyword = search.value.trim()
  if (keyword !== '') params.search = keyword
  params.scope = activeTab.value === 'public' ? 'public' : customerPageScope
  return params
}

const fetchCustomerChart = async (): Promise<boolean> => {
  const requestId = ++chartRequestId
  chartError.value = ''
  chartLoading.value = true
  try {
    const response = await customerApi.getCustomerChart(chartQuery())
    if (requestId !== chartRequestId) return false
    chart.value = response
    return true
  } catch (error) {
    if (requestId !== chartRequestId) return false
    chartError.value = toFeedbackError(error, '客户图表').description || '客户图表加载失败，请重试'
    return false
  } finally {
    if (requestId === chartRequestId) chartLoading.value = false
  }
}

const refreshVisibleCustomers = (): Promise<boolean> => {
  if (effectiveDisplayMode.value === 'chart') {
    closeChartBucket()
    return fetchCustomerChart()
  }
  return fetchCustomerList()
}

const setCustomerDisplayMode = (value: string): void => {
  if (value !== 'table' && value !== 'chart') return
  if (activeTab.value === 'public' && value !== 'table') {
    closeChartBucket()
    displayMode.value = 'table'
    return
  }
  if (displayMode.value === value) return
  displayMode.value = value
  if (value !== 'chart') closeChartBucket()
  void refreshVisibleCustomers()
}

const loadChartBucketPage = async (card: CustomerChartCard, bucket: CustomerChartBucket, append: boolean): Promise<void> => {
  const requestId = ++chartBucketRequestId
  chartBucketRequest.value = { card, bucket }
  chartBucketError.value = ''
  chartBucketLoading.value = true
  const skip = append ? (chartBucket.value?.customers.length ?? 0) : 0
  if (!append) chartBucket.value = null
  try {
    const response = await customerApi.getCustomerChartBucket({
      ...chartQuery(),
      chart: card.key,
      bucket: bucket.key,
      skip,
      limit: CHART_PAGE_SIZE,
    })
    if (requestId !== chartBucketRequestId) return
    chartBucket.value = append && chartBucket.value !== null
      ? { ...response, customers: [...chartBucket.value.customers, ...response.customers] }
      : response
  } catch (error) {
    if (requestId !== chartBucketRequestId) return
    chartBucketError.value = toFeedbackError(error, '客户图表').description || '这一段客户加载失败，请重试'
  } finally {
    if (requestId === chartBucketRequestId) chartBucketLoading.value = false
  }
}

const openChartBucket = (card: CustomerChartCard, bucket: CustomerChartBucket): Promise<void> => (
  loadChartBucketPage(card, bucket, false)
)

const loadMoreChartBucket = (): Promise<void> => {
  const request = chartBucketRequest.value
  if (request === null) return Promise.resolve()
  return loadChartBucketPage(request.card, request.bucket, true)
}

const closeChartBucket = (): void => {
  chartBucketRequestId += 1
  chartBucketResetToken.value += 1
  chartBucketRequest.value = null
  chartBucket.value = null
  chartBucketError.value = ''
  chartBucketLoading.value = false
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
      ...serializeListQuery({ filters: effectiveFilters.value, sorts: effectiveSorts.value })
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

watch([activeTab, activeFilters, activeSorts, search], () => {
  if (effectiveDisplayMode.value === 'chart' || chartBucketRequest.value !== null) closeChartBucket()
}, { flush: 'sync' })

watch([activeTab, activeFilters, activeSorts, search], () => {
  if (effectiveDisplayMode.value === 'chart') void fetchCustomerChart()
})

const refreshCustomerListAfterMutation = async (operationLabel: string): Promise<boolean> => {
  const refreshed = await refreshVisibleCustomers()
  if (!refreshed) {
    const viewLabel = effectiveDisplayMode.value === 'chart' ? '客户图表' : '客户列表'
    toast.warning(`${operationLabel}已成功，但${viewLabel}刷新失败，请稍后重试。`)
  }
  return refreshed
}

const customFilterViews = useCustomFilterViews({
  viewKey: 'customers.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeDisplayMode: displayMode,
  normalizeDisplayMode: normalizeListChartDisplayMode,
  getBuiltInPreset: (tabKey) => builtInPresets[tabKey],
  refresh: refreshVisibleCustomers,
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
  void refreshVisibleCustomers()
}

const handleReset = (): void => {
  activeFilters.value = []
  pagination.current = 1
  void refreshVisibleCustomers()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  pagination.current = 1
  void refreshVisibleCustomers()
}

const handleSearchClear = (): void => {
  search.value = ''
  pagination.current = 1
  void refreshVisibleCustomers()
}

const handleSortApply = (sorts: ListSortCondition[]): void => {
  activeSorts.value = sorts
  pagination.current = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void refreshVisibleCustomers()
}

const handleSortReset = (): void => {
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
  }
}

const handlePageChange = (page: number): void => {
  pagination.current = page
  fetchCustomerList()
}

const handlePageSizeChange = (pageSize: number): void => {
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
  void refreshVisibleCustomers()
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

  const refreshed = await refreshVisibleCustomers()
  const detailMatches = payload?.entityType === 'customer'
    && selectedCustomerId.value !== null
    && String(payload.entityId) === String(selectedCustomerId.value)
  const detailRefreshed = detailMatches
    ? await (customerDetailSheetRef.value?.refresh() ?? Promise.resolve(false))
    : true

  if (!refreshed || !detailRefreshed) {
    const failedScopes: string[] = []
    if (!refreshed) {
      failedScopes.push(
        effectiveDisplayMode.value === 'chart' ? '客户图表' : '客户列表',
      )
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

const getLicenseSummary = (row: CustomerResponse): LicenseSummary => {
  return formatLicenseSummary(row)
}

const getLicenseBarTone = (row: CustomerResponse): StatusTone =>
  getStatusPresentation('licenseStatus', licenseDisplayStatus(row)).tone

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
  fetchCustomerList()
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
  displayMode,
  customFilterViews,
})
// ✅ 不调用 headerStore.clear()
// 让新页面直接覆盖旧状态，避免页面切换时 TopBar 短暂显示标题
</script>

<template>
  <div
    class="flex min-h-0 flex-1 flex-col gap-space-6 bg-background p-[var(--page-padding)] max-sm:gap-space-3 max-sm:pt-space-2"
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
      :forced-visible-columns="forcedVisibleColumns"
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
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 ? 'filtered' : activeTab === 'all' ? 'not-created' : 'no-data'"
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
      :effective-filters="effectiveFilters"
      v-model:sorts="activeSorts"
      view-key="customers.list"
      :view-display-mode="effectiveDisplayMode"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      :column-preference-config="activeColumnPreferenceConfig"
      filter-view-save-enabled
      :filter-view-save-loading="customFilterViewSaving"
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
      @row-click="handleViewDetail"
      @retry="refreshVisibleCustomers"
      @column-config-current-change="handleColumnConfigCurrentChange"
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
      <template v-if="!isMobile && (canCreateCustomer || activeTab !== 'public')" #tableTools>
        <TableToolbarButton
          v-if="canCreateCustomer"
          icon-only
          tooltip="新增客户"
          aria-label="新增客户"
          @click="handleOpenCreateCustomer"
        >
          <Plus class="size-4" aria-hidden="true" />
        </TableToolbarButton>
        <span
          v-if="canCreateCustomer && activeTab !== 'public'"
          class="h-4 w-px mx-1 bg-border shrink-0"
          aria-hidden="true"
        />
        <ListDisplayModeSwitcher
          v-if="activeTab !== 'public'"
          :model-value="displayMode"
          aria-label="客户展示"
          @update:model-value="setCustomerDisplayMode"
        />
      </template>
      <template v-if="effectiveDisplayMode === 'chart'" #replacement>
        <CustomerChartPage
          :chart="chart"
          :loading="chartLoading"
          :error="chartError"
          :bucket-customers="chartBucket"
          :bucket-loading="chartBucketLoading"
          :bucket-error="chartBucketError"
          :bucket-reset-token="chartBucketResetToken"
          @retry="fetchCustomerChart"
          @open-customer="openCustomerDetail"
          @view-bucket="openChartBucket"
          @load-more="loadMoreChartBucket"
          @close-bucket="closeChartBucket"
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
            <span class="crm-mobile-card__metric" :data-tone="getLicenseBarTone(row)">
              {{ getLicenseSummary(row).primary }}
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


      <!-- 产品 -->
      <template #cell-product_name="{ row }">
        {{ formatProductIntentName(row) }}
      </template>

      <!-- 城市 -->
      <template #cell-city="{ row }">
        {{ row.city || '-' }}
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

      <template #cell-license_expiry_date="{ row }">
        <span class="inline-flex min-w-0 items-center gap-space-2">
          <span class="license-summary__bar" :data-tone="getLicenseBarTone(row)"></span>
          <span class="grid min-w-0">
            <span class="license-summary__primary" :class="`is-${getLicenseSummary(row).tone}`">{{ getLicenseSummary(row).primary }}</span>
            <span class="text-caption text-muted-foreground">{{ getLicenseSummary(row).secondary }}</span>
          </span>
        </span>
      </template>

      <!-- 默认采购方式 -->
      <template #cell-default_procurement_method="{ row }">
        {{ row.default_procurement_method_info?.name || '-' }}
      </template>

      <template #cell-owner="{ row }">
        <div class="customer-owner-cell data-table-stacked-cell">
          <span class="inline-flex min-w-0 items-center gap-1.5">
            <span
              v-if="row.owner_info?.name"
              class="customer-owner-avatar inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-border bg-muted text-caption font-medium leading-none text-foreground"
              aria-hidden="true"
            >
              {{ getInitialChar(row.owner_info.name, '负') }}
            </span>
            <span class="customer-owner-name min-w-0 truncate text-body text-muted-foreground">{{ row.owner_info?.name || '-' }}</span>
          </span>
          <span v-if="collaboratorNames(row)" class="customer-owner-meta min-w-0 truncate text-caption text-muted-foreground">{{ collaboratorNames(row) }}</span>
        </div>
      </template>

      <!-- 创建人 -->
      <template #cell-creator="{ row }">
        {{ row.creator_info?.name || '-' }}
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
        <span class="block max-w-full truncate text-muted-foreground" :title="row.last_touchpoint_summary ?? ''">{{ row.last_touchpoint_summary || '-' }}</span>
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
        <span v-else-if="row.days_until_license_expiry <= 30" class="font-medium text-warning">剩 {{ row.days_until_license_expiry }} 天</span>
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
      :elevated="chartBucket !== null"
      :target-opportunity-id="targetOpportunityId"
      :target-journey-id="targetJourneyId"
      :target-panel="targetCustomerDetailPanel"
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

.license-summary__bar {
  width: 3px;
  height: var(--control-h-sm);
  border-radius: 999px;
  background: currentColor;
}

.license-summary__primary {
  color: hsl(var(--foreground));
  font-weight: 500;
  line-height: 18px;
}

.license-summary__primary.is-soon,
.license-summary__primary.is-urgent {
  padding-inline: 4px;
  border-radius: 4px;
}

.license-summary__primary.is-soon {
  color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  background-color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
}

.license-summary__primary.is-urgent {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  background-color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
}

</style>
