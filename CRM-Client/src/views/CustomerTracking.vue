<script setup lang="ts">
import { computed, nextTick, onMounted, ref, unref, watch, watchEffect } from 'vue'
import { storeToRefs } from 'pinia'
import {
  AlertTriangle,
  ArrowRightCircle,
  Ban,
  Building2,
  Calendar,
  Check,
  CheckCircle2,
  CircleDot,
  Clock,
  Clock3,
  ExternalLink,
  Lock,
  Package,
  PauseCircle,
  Pencil,
  Plus,
  RefreshCw,
  ShieldAlert,
  User,
  XCircle,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { useRoute, useRouter } from 'vue-router'
import { DataTable, HoverInfo, MobileStatusDot, PersonAvatar, StatusBadge, TableRowActions, TableToolbarButton, TopBarTabs } from '@/components/crmwolf'
import type { ActionConfig, MobileStatusTone, MobileSummaryMetricConfig, TableRowActionSet } from '@/components/crmwolf'
import MobileAttributeCard, { type MobileAttributeItem } from '@/components/crmwolf/MobileAttributeCard.vue'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DateField, TextareaField } from '@/components/crmwolf'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailSheetBar,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetSkeleton,
  DetailSheetSurface,
  MobileDetailBar,
  type DetailInfoItem,
  type DetailInfoTone,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { ScrollArea } from '@/components/ui/scroll-area'
import FollowUpFormDialog from '@/components/dialogs/FollowUpFormDialog.vue'
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import { isCollaborationTodo } from '@/components/todo/todoUtils'
import LeadDetailSheet from '@/components/panels/LeadDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import ContractDetailSheet from '@/components/panels/ContractDetailSheet.vue'
import PaymentPlanDetailSheet from '@/components/panels/PaymentPlanDetailSheet.vue'
import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import ActivityMarkdownContent from '@/components/ActivityMarkdownContent.vue'
import {
  isDuplicateTrackingDescription,
  stripActivityMarkdownToPlainText,
  stripInternalActionIds,
} from '@/utils/activityMarkdown'
import {
  followUpTaskApi,
  type FollowUpTaskExportTab,
  type FollowUpTaskItem,
  type FollowUpTaskKindFilter,
  type FollowUpTaskListExportPayload,
  type FollowUpTaskPendingConfirmation,
  type FollowUpTaskStatusFilter,
  type FollowUpTaskTransitionResponse,
} from '@/api/followUpTask'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  isPendingCommandResponse,
  operationIdFromError,
  pollCommandStatus,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog } from '@/utils/confirmDialog'
import { useHeaderStore, type TabItem } from '@/stores/header'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { formatLocalDate } from '@/utils/format'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { isCustomerPublicId } from '@/utils/customerRoutes'

usePageTitle()

type TrackingDueTone = 'overdue' | 'today' | 'soon' | 'future' | 'closed' | 'empty'

const confirmationReply = {
  complete: '已完成',
  keepOpen: '先放着',
  cancel: '不管了',
} as const
type TrackingRow = FollowUpTaskItem & {
  task_kind_label: string
  linked_entity_label: string
  customer_name: string
  product_name: string
  owner_name: string
  creator_name: string
  assignee_subline: string
  tracking_content: string
  tracking_subline: string
  tracking_time: string
  tracking_time_tone: TrackingDueTone
  tracking_time_tooltip_rows: { label: string; value: string }[]
  status_label: string
}

type LinkedEntitySheetState =
  | { type: 'customer'; customerId: string }
  | { type: 'lead'; leadId: string }
  | { type: 'opportunity'; opportunityId: string }
  | { type: 'contract'; contractId: number }
  | { type: 'payment_plan'; planId: number }
  | { type: 'invoice'; invoiceId: number }
  | { type: 'deal_journey'; customerId: string; journeyId: string; journeyName: string }

const headerStore = useHeaderStore()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const confirmationStore = useFollowUpConfirmationStore()
const { resolvingCaseId, postResolveRefreshError, urgentSummary, urgentCount } = storeToRefs(confirmationStore)
const { resolveCase, fetchUrgentSummary } = confirmationStore
const loading = ref(false)
const isMobile = useMobileViewport()
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const tasks = ref<FollowUpTaskItem[]>([])
const selectedTaskId = ref<string | null>(null)
const selectedTask = ref<FollowUpTaskItem | null>(null)
const detailLoading = ref(false)
const detailError = ref<FeedbackError | null>(null)
const followUpDialogOpen = ref(false)
const todoDialogOpen = ref(false)
const todoDialogMode = ref<'create' | 'edit'>('create')
const editingTodoTask = ref<FollowUpTaskItem | null>(null)
const activeLinkedSheet = ref<LinkedEntitySheetState | null>(null)
const postponeDialogOpen = ref(false)
const postponeSubmitting = ref(false)
const postponeDate = ref<Date | null>(null)
const postponeReason = ref('')
const postponeConfirmationCaseId = ref<string | null>(null)
const postponeTaskPublicId = ref<string | null>(null)
const transitioningTaskIds = ref<Set<string>>(new Set())
const activeCommandOptions = ref<Map<string, CommandRequestOptions>>(new Map())
const detailTriggerIndex = ref(-1)
const focusedDetailTrigger = ref<HTMLElement | null>(null)

const activeTab = ref<string>('open')
const taskKindFilter = ref<FollowUpTaskKindFilter>('all')

const search = ref('')

watch(activeTab, () => {
  search.value = ''
}, { flush: 'sync' })
const activeFilters = ref<ListFilterCondition[]>([])
const activeSorts = ref<ListSortCondition[]>([])
const activeColumns = ref<ViewPreferenceConfig['columns']>([])
const activeSummaries = ref<Record<string, SummaryMetric>>({})
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const route = useRoute()
const router = useRouter()
const firstQueryValue = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}
// Deep links from the assistant scope the list to one customer and may focus one task.
const routeCustomerId = computed<string | null>(() => {
  const customerId = firstQueryValue(route.query['customerId'])
  return isCustomerPublicId(customerId) ? customerId : null
})
const routeTaskId = computed<string | null>(() => firstQueryValue(route.query['taskId']).trim() || null)
const routeOpenTarget = computed<boolean>(() => firstQueryValue(route.query['openTarget']).trim() === '1')
const routeCustomerName = computed(() => {
  const customer = tasks.value.find((task) => task.customer?.public_id === routeCustomerId.value)?.customer
  return customer?.account_name ?? customer?.name ?? ''
})

function clearRouteCustomer(): void {
  const query = { ...route.query }
  delete query['customerId']
  delete query['taskId']
  delete query['openTarget']
  void router.replace({ path: route.path, query })
}
let latestTaskListRequest = 0

const tabs = computed<TabItem[]>(() => [
  {
    key: 'open',
    label: '待处理',
    ...(urgentSummary.value.open_total > 0 ? { badge: urgentSummary.value.open_total } : {}),
  },
  {
    key: 'needs_confirm',
    label: '需确认',
    ...(urgentSummary.value.pending_confirmation_count > 0
      ? { badge: urgentSummary.value.pending_confirmation_count }
      : {}),
  },
  {
    key: 'assigned_by_me',
    label: '我派出的',
    ...(urgentSummary.value.assigned_by_me_open_count > 0
      ? { badge: urgentSummary.value.assigned_by_me_open_count }
      : {}),
  },
  { key: 'completed', label: '已完成' },
  { key: 'cancelled', label: '已关闭' },
])

const desktopTrackOptions = computed(() => [
  { value: 'all', label: '全部' },
  { value: 'follow_up', label: '客户跟进' },
  { value: 'collaboration', label: '协作待办' },
])

const mobileTrackOptions = computed(() => [
  { value: 'all', label: `全部 ${urgentSummary.value.open_total}` },
  { value: 'follow_up', label: `跟进 ${urgentSummary.value.open_follow_up_count}` },
  { value: 'collaboration', label: `协作 ${urgentSummary.value.open_collaboration_count}` },
])

const fields: ListFieldDefinition[] = [
  {
    key: 'public_id',
    label: '业务 ID',
    type: 'text',
    export: true,
    summary: false,
  },
  {
    key: 'task_kind',
    label: '类型 / 来源',
    type: 'enum',
    options: [
      { value: 'FOLLOW_UP', label: '客户跟进' },
      { value: 'COLLABORATION', label: '协作待办' },
    ],
    column: { width: '112px' },
    filter: true,
    sort: true,
    export: { key: 'task_kind_label', label: '任务类型' },
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'source_label',
    label: '来源',
    type: 'text',
    export: true,
    summary: false,
  },
  {
    key: 'tracking_content',
    label: '任务内容',
    type: 'text',
    column: { width: '268px', multiline: true },
    filter: true,
    sort: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'linked_entity_type',
    label: '关联单据',
    type: 'enum',
    options: [
      { value: 'LEAD', label: '线索' },
      { value: 'CUSTOMER', label: '客户' },
      { value: 'OPPORTUNITY', label: '商机' },
      { value: 'CONTRACT', label: '合同' },
      { value: 'PAYMENT_PLAN', label: '回款' },
      { value: 'INVOICE', label: '发票' },
      { value: 'DEAL_JOURNEY', label: '旅程' },
    ],
    column: { width: '216px' },
    filter: true,
    sort: true,
    export: { key: 'linked_entity_label', label: '关联单据' },
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'owner_id',
    label: '执行人',
    type: 'enum',
    column: { width: '128px' },
    filter: false,
    filterDisabledReason: '通过顶部页签（待处理 / 我派出的）切换归属视角',
    sort: true,
    export: { key: 'owner_name', label: '执行人' },
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'creator_name',
    label: '派发人',
    type: 'text',
    export: true,
    summary: false,
  },
  {
    key: 'customer_name',
    label: '客户',
    type: 'text',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'product_name',
    label: '产品',
    type: 'text',
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'status_label',
    label: '状态',
    type: 'enum',
    options: [
      { value: '待处理', label: '待处理' },
      { value: '需确认', label: '需确认' },
      { value: '已完成', label: '已完成' },
      { value: '已关闭', label: '已关闭' },
    ],
    column: { width: '108px', align: 'center' },
    filter: true,
    sort: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'tracking_time',
    label: '截止时效',
    type: 'date',
    column: { width: '118px' },
    filter: true,
    sort: true,
    summary: { apiKey: 'tracking_time', kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true },
  },
]

const projectedFields = projectListFieldCatalog(fields)
const filterFieldsRef = computed(() => projectedFields.filterFields)
const sortFieldsRef = computed(() => projectedFields.sortFields)

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: '__total__', label: '命中任务数', metric: 'sum', unit: '条' },
  { apiKey: 'tracking_time', label: '未填截止时效', metric: 'empty_count', unit: '条', warnWhenPositive: true },
]

function taskStatusForTab(tab: string): FollowUpTaskStatusFilter {
  if (isCustomFilterViewTab(tab)) return 'all'
  if (
    tab === 'all'
    || tab === 'open'
    || tab === 'needs_confirm'
    || tab === 'assigned_by_me'
    || tab === 'completed'
    || tab === 'cancelled'
  ) {
    return tab
  }
  return 'open'
}

const effectiveFilters = computed(() => {
  const status = taskStatusForTab(activeTab.value)
  return status === 'all'
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status_label'])
})

const listSummary = useListSummary({
  resource: 'follow_up_tasks',
  getRequest: () => ({
    tab: taskStatusForTab(activeTab.value),
    task_kind: taskKindFilter.value,
    search: search.value.trim() || null,
    customer_id: routeCustomerId.value ?? undefined,
    filters: effectiveFilters.value,
  }),
})

const canExportFollowUpTasks = computed(() => permissionStore.hasPermission('follow_up_task:export'))

interface FollowUpTaskListExportContext {
  tab: FollowUpTaskExportTab
  task_kind: FollowUpTaskKindFilter
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentFollowUpTaskListContext = (): FollowUpTaskListExportContext => ({
  tab: taskStatusForTab(activeTab.value),
  task_kind: taskKindFilter.value,
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportFollowUpTaskFields } = useDataTableExport({
  request: (fields) => {
    const { tab, task_kind, search, filters, sorts } = currentFollowUpTaskListContext()
    const payload: FollowUpTaskListExportPayload = { fields, tab, task_kind, filters, sorts }
    if (search !== undefined) {
      payload.search = search
    }
    return followUpTaskApi.exportFollowUpTasks(payload)
  },
  fileName: () => buildDataTableExportFileName(
    '待办中心列表',
    tabs.value.find((tab) => tab.key === activeTab.value)?.label ?? '待处理',
    new Date(),
  ),
})
const customFilterViews = useCustomFilterViews({
  viewKey: 'customer-tracking.list',
  activeTab,
  activeFilters,
  activeSorts,
  activeColumns,
  activeSummaries,
  defaultBuiltInTabKey: 'open',
  filterFields: filterFieldsRef,
  sortFields: sortFieldsRef,
  sanitizeTeamViewFilters: (filters) =>
    sanitizeTeamViewFiltersByPermission(filters, {
      fields,
      hasViewAll: false,
      currentUserId: userStore.userInfo?.id,
    }),
  refresh: () => {
    void listSummary.refresh()
    return fetchTasks()
  },
  onViewApplySuccess: (tabKey) => headerStore.setActiveTab(tabKey),
})
const allTabs = computed(() => customFilterViews.mergeTabs(tabs.value))
const activeColumnPreferenceConfig = computed<ViewPreferenceConfig>(() => ({ version: 1, columns: activeColumns.value }))
const columnPreferenceMode = computed<'default' | 'custom'>(() => isCustomFilterViewTab(activeTab.value) ? 'custom' : 'default')

const formatTaskOwnerName = (task: { owner_info?: { name?: string | null } | null }): string => {
  const name = task.owner_info?.name?.trim() ?? ''
  return name.length > 0 ? name : '-'
}

const formatTaskCreatorName = (task: { creator_info?: { name?: string | null } | null }): string => {
  const name = task.creator_info?.name?.trim() ?? ''
  return name.length > 0 ? name : '-'
}

const buildAssigneeSubline = (task: FollowUpTaskItem): string => {
  if (isCollaborationTodo(task)) {
    if (task.creator_id === task.owner_id) return '本人自建'
    const creator = task.creator_info?.name?.trim() ?? ''
    return creator !== '' ? `${creator} 派发` : '同事派发'
  }
  return '本人负责'
}

const buildLinkedEntityLabel = (task: FollowUpTaskItem): string => {
  const linked = task.linked_entity
  if (!linked) return task.customer?.name ?? '-'
  if (linked.can_view) {
    if (linked.entity_type === 'CUSTOMER') {
      const display = linked.display_label.trim()
      const customerName = linked.customer_name?.trim() ?? ''
      return display !== '' ? display : (customerName !== '' ? customerName : '-')
    }
    return `${linked.entity_type_label} ${linked.display_label}`.trim()
  }
  const maskedCustomer = linked.customer_name?.trim() ?? ''
  return maskedCustomer !== '' ? `${linked.entity_type_label} · ${maskedCustomer}` : linked.entity_type_label
}

const rows = computed<TrackingRow[]>(() => tasks.value.map((task) => {
  const fallbackDescription = stripActivityMarkdownToPlainText(task.description)
  const cleanTitle = task.title.trim()
  const subline = cleanTitle.length > 0 && fallbackDescription.length > 0 && fallbackDescription !== cleanTitle
    ? fallbackDescription
    : (task.source_activity?.title?.trim() ?? '')
  return {
    ...task,
    task_kind_label: isCollaborationTodo(task) ? '协作待办' : '客户跟进',
    linked_entity_label: buildLinkedEntityLabel(task),
    customer_name: task.customer?.name ?? '-',
    product_name: task.customer?.product_name ?? '-',
    owner_name: formatTaskOwnerName(task),
    creator_name: formatTaskCreatorName(task),
    assignee_subline: buildAssigneeSubline(task),
    tracking_content: cleanTitle.length > 0
      ? cleanTitle
      : fallbackDescription.length > 0
        ? fallbackDescription
        : '-',
    tracking_subline: subline,
    tracking_time: formatTrackingDueLabel(task),
    tracking_time_tone: getTrackingDueTone(task),
    tracking_time_tooltip_rows: getTrackingDueTooltipRows(task),
    status_label: hasPendingConfirmation(task) ? '需确认' : statusLabel(task.status),
  }
}))

const selectedCustomerId = computed(() => {
  const task = selectedTask.value
  if (!task) return null
  if (isCollaborationTodo(task) && task.linked_entity && !task.linked_entity.can_view) return null
  return task.customer?.id ?? task.customer?.public_id ?? null
})
const selectedIsCollaboration = computed(() => isCollaborationTodo(selectedTask.value))
const selectedLinkedEntity = computed(() => selectedTask.value?.linked_entity ?? null)
const selectedIsMaskedTodo = computed(
  () => selectedIsCollaboration.value && selectedLinkedEntity.value !== null && !selectedLinkedEntity.value.can_view,
)
const selectedPendingConfirmation = computed(() => firstPendingConfirmation(selectedTask.value))
const selectedSourceBody = computed(() => {
  const activity = selectedTask.value?.source_activity
  if (!activity) return ''
  const summary = activity.summary?.trim() ?? ''
  if (summary.length > 0) return activity.summary ?? ''
  const title = activity.title?.trim() ?? ''
  return title.length > 0 ? (activity.title ?? '') : ''
})
const showSelectedTaskDescription = computed(() => {
  const description = selectedTask.value?.description
  if (description === undefined || description === null) return false
  if (stripInternalActionIds(description).trim().length === 0) return false
  return !isDuplicateTrackingDescription(description, selectedSourceBody.value)
})
const selectedTaskInitial = computed<string>(() => {
  const customerName = selectedTask.value?.customer?.name?.trim() ?? ''
  const title = selectedTask.value?.title?.trim() ?? ''
  const label = customerName !== '' ? customerName : title !== '' ? title : '待'
  return label.charAt(0) !== '' ? label.charAt(0) : '待'
})
const trackingHeroTitle = computed<string>(() => {
  const title = selectedTask.value?.title?.trim()
  return title !== undefined && title !== '' ? title : '待办详情'
})
// 顶栏事实行：客户 · 产品 · 来源活动；加载中 / 空态沿用原文案
const trackingHeroFacts = computed<(string | null)[]>(() => {
  const task = selectedTask.value
  if (!task) return [detailLoading.value ? '正在加载待办详情' : '查看待办详情与关联信息']
  const customer = task.customer?.name?.trim()
  const product = task.customer?.product_name?.trim()
  const sourceTitle = task.source_activity?.title?.trim()
  return [
    customer !== undefined && customer !== '' ? customer : null,
    product !== undefined && product !== '' && product !== '-' ? product : null,
    sourceTitle !== undefined && sourceTitle !== '' ? sourceTitle : null,
  ]
})
const trackingDueSubTone = (task: FollowUpTaskItem): DetailInfoTone | undefined => {
  const tone = getTrackingDueTone(task)
  if (tone === 'overdue') return 'danger'
  if (tone === 'today') return 'warning'
  if (tone === 'soon') return 'brand'
  return undefined
}
// 桌面信息条：追踪时间 / 状态 / 负责人 / 下次跟进
const trackingInfoItems = computed<DetailInfoItem[]>(() => {
  const task = selectedTask.value
  if (!task) return []
  const dueTime = formatDateTime(task.due_at)
  const dueLabel = task.status === 'OPEN' ? formatTrackingDueLabel(task) : ''
  return [
    {
      key: 'due',
      label: '追踪时间',
      value: dueTime,
      sub: dueLabel !== '' && dueLabel !== dueTime ? dueLabel : undefined,
      subTone: trackingDueSubTone(task),
      tooltip: getTrackingDueTooltipRows(task).map((row) => `${row.label} ${row.value}`).join(' · '),
    },
    { key: 'status', label: '状态', value: selectedPendingConfirmation.value ? '需确认' : statusLabel(task.status) },
    { key: 'owner', label: '负责人', value: formatTaskOwnerName(task) },
    { key: 'next', label: '下次跟进', value: formatDateTime(task.source_activity?.next_follow_time) },
  ]
})
// 档案：顶栏与信息条之外的属性
const trackingArchiveItems = computed<SpecTableItem[]>(() => {
  const task = selectedTask.value
  if (!task) return []
  return [
    { key: 'customer', label: '客户', value: task.customer?.name },
    { key: 'product', label: '产品', value: task.customer?.product_name },
    { key: 'owner', label: '负责人' },
    { key: 'completed_at', label: '完成时间', value: formatDateTime(task.completed_at) },
    { key: 'cancelled_at', label: '关闭时间', value: formatDateTime(task.cancelled_at) },
  ]
})
const selectedSourceSpecItems = computed<SpecTableItem[]>(() => {
  const activity = selectedTask.value?.source_activity
  const nextAction = activity?.next_action
  return [
    { key: 'next_action', label: '下一步', value: nextAction === undefined || nextAction === null || nextAction === '' ? '-' : nextAction },
    { key: 'occurred_at', label: '发生时间', value: formatDateTime(activity?.occurred_at) },
  ]
})

// 来源跟进正文只渲染一份：移动端挂到属性卡的 after 槽，桌面落在分组默认槽
const sourceBodySlot = computed<string>(() => (isMobile.value ? 'after' : 'default'))

const selectedTaskMobileItems = computed<MobileAttributeItem[]>(() => {
  const task = selectedTask.value
  if (!task) return []
  return [
    { key: 'customer', label: '客户', value: task.customer?.name ?? '-', icon: Building2 },
    { key: 'product', label: '产品', value: task.customer?.product_name ?? '-', icon: Package },
    { key: 'owner', label: '负责人', value: formatTaskOwnerName(task), icon: User },
    {
      key: 'status',
      label: '状态',
      value: selectedPendingConfirmation.value ? '需确认' : statusLabel(task.status),
      icon: CircleDot,
      empty: false,
    },
    { key: 'due_at', label: '追踪时间', value: formatDateTime(task.due_at), icon: Calendar, mono: true },
    { key: 'completed_at', label: '完成时间', value: formatDateTime(task.completed_at), icon: CheckCircle2, mono: true },
    { key: 'cancelled_at', label: '关闭时间', value: formatDateTime(task.cancelled_at), icon: XCircle, mono: true },
  ]
})
const selectedSourceMobileItems = computed<MobileAttributeItem[]>(() => {
  const activity = selectedTask.value?.source_activity
  const nextAction = activity?.next_action
  return [
    {
      key: 'next_action',
      label: '下一步',
      value: nextAction === undefined || nextAction === null || nextAction === '' ? '-' : nextAction,
      icon: ArrowRightCircle,
      wide: true,
    },
    {
      key: 'occurred_at',
      label: '发生时间',
      value: formatDateTime(activity?.occurred_at),
      icon: Clock3,
      mono: true,
    },
  ]
})

async function fetchTasks(options?: { append?: boolean }): Promise<boolean> {
  const append = options?.append === true
  const requestId = ++latestTaskListRequest
  const status = taskStatusForTab(activeTab.value)
  const effectiveFilters = status === 'all'
    ? activeFilters.value
    : withoutFilterFields(activeFilters.value, ['status_label'])

  loadError.value = null
  if (append) {
    loadingMore.value = true
  } else {
    loading.value = true
    loadingMore.value = false
  }
  try {
    const response = await followUpTaskApi.list({
      tab: status,
      status,
      task_kind: taskKindFilter.value,
      owner_scope: 'mine',
      skip: (page.value - 1) * pageSize.value,
      limit: pageSize.value,
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...(routeCustomerId.value !== null ? { customer_id: routeCustomerId.value } : {}),
      ...serializeListQuery({ filters: effectiveFilters, sorts: activeSorts.value }),
    })
    if (requestId !== latestTaskListRequest) return false
    if (append) {
      const seen = new Set(tasks.value.map(item => item.public_id))
      tasks.value = [...tasks.value, ...response.items.filter(item => !seen.has(item.public_id))]
    } else {
      tasks.value = response.items
    }
    total.value = response.total
    return true
  } catch (error) {
    if (requestId !== latestTaskListRequest) return false
    loadError.value = toFeedbackError(error, '待办中心')
    return false
  } finally {
    if (requestId === latestTaskListRequest) {
      loading.value = false
      loadingMore.value = false
    }
  }
}

function handleLoadMore(): void {
  if (!isMobile.value || loading.value || loadingMore.value || tasks.value.length >= total.value) return
  page.value += 1
  void fetchTasks({ append: true })
}

async function refreshActiveView(): Promise<void> {
  void fetchUrgentSummary().catch(() => undefined)
  await fetchTasks()
}

function openCreateTodoDialog(): void {
  todoDialogMode.value = 'create'
  editingTodoTask.value = null
  todoDialogOpen.value = true
}

function openEditTodoDialog(task: FollowUpTaskItem): void {
  todoDialogMode.value = 'edit'
  editingTodoTask.value = task
  todoDialogOpen.value = true
}

async function handleTodoDialogSaved(saved: FollowUpTaskItem): Promise<void> {
  if (selectedTaskId.value === saved.public_id) {
    selectedTask.value = saved
  }
  await refreshActiveView()
}

function openLinkedEntitySheet(task: FollowUpTaskItem): boolean {
  const linked = task.linked_entity
  if (!linked || !linked.can_view || linked.entity_deleted) return false

  if (linked.entity_type === 'LEAD') {
    const lid = (linked.public_id ?? linked.entity_id ?? '').trim()
    if (lid === '') return false
    activeLinkedSheet.value = { type: 'lead', leadId: lid }
    return true
  }
  if (linked.entity_type === 'CUSTOMER') {
    const cid = (linked.public_id ?? linked.entity_id ?? task.customer?.public_id ?? '').trim()
    if (cid === '') return false
    activeLinkedSheet.value = { type: 'customer', customerId: cid }
    return true
  }
  if (linked.entity_type === 'OPPORTUNITY') {
    const oid = (linked.public_id ?? linked.entity_id ?? '').trim()
    if (oid === '') return false
    activeLinkedSheet.value = { type: 'opportunity', opportunityId: oid }
    return true
  }
  if (linked.entity_type === 'CONTRACT') {
    const id = Number(linked.entity_id)
    if (!Number.isFinite(id) || id <= 0) return false
    activeLinkedSheet.value = { type: 'contract', contractId: id }
    return true
  }
  if (linked.entity_type === 'PAYMENT_PLAN') {
    const id = Number(linked.entity_id)
    if (!Number.isFinite(id) || id <= 0) return false
    activeLinkedSheet.value = { type: 'payment_plan', planId: id }
    return true
  }
  if (linked.entity_type === 'INVOICE') {
    const id = Number(linked.entity_id)
    if (!Number.isFinite(id) || id <= 0) return false
    activeLinkedSheet.value = { type: 'invoice', invoiceId: id }
    return true
  }
  if (linked.entity_type === 'DEAL_JOURNEY') {
    const jid = (linked.public_id ?? linked.entity_id ?? '').trim()
    const cid = (linked.customer_public_id ?? task.customer?.public_id ?? '').trim()
    if (jid === '' || cid === '') return false
    activeLinkedSheet.value = {
      type: 'deal_journey',
      customerId: cid,
      journeyId: jid,
      journeyName: linked.title ?? linked.display_label,
    }
    return true
  }
  return false
}

function handleLinkedEntityChipClick(row: TrackingRow): void {
  if (!openLinkedEntitySheet(row)) {
    void openDetail(row)
  }
}

function closeLinkedEntitySheet(): void {
  activeLinkedSheet.value = null
  void refreshActiveView()
}

async function loadTaskDetail(taskId: string): Promise<FollowUpTaskItem | null> {
  detailLoading.value = true
  detailError.value = null
  try {
    const detail = await followUpTaskApi.getDetail(taskId)
    selectedTask.value = detail
    return detail
  } catch (error) {
    detailError.value = toFeedbackError(error, '获取待办详情')
    handleApiError(error, '获取待办详情')
    return null
  } finally {
    detailLoading.value = false
  }
}

function retryLoadTaskDetail(): void {
  if (selectedTaskId.value !== null && selectedTaskId.value !== '') {
    void loadTaskDetail(selectedTaskId.value)
  }
}

async function openDetail(row: TrackingRow, index?: number): Promise<void> {
  const rowIndex = index ?? rows.value.findIndex((item) => item.public_id === row.public_id)
  detailTriggerIndex.value = rowIndex
  focusedDetailTrigger.value = getDetailTrigger(rowIndex)
  selectedTaskId.value = row.public_id
  selectedTask.value = row
  await loadTaskDetail(row.public_id)
}

async function openDetailById(taskId: string, openTarget = false): Promise<void> {
  if (openTarget) {
    try {
      const detail = await followUpTaskApi.getDetail(taskId)
      if (openLinkedEntitySheet(detail)) {
        selectedTaskId.value = null
        selectedTask.value = null
        return
      }
      selectedTaskId.value = taskId
      selectedTask.value = detail
      return
    } catch {
      // Fallback to standard detail sheet error handling
    }
  }
  selectedTaskId.value = taskId
  selectedTask.value = null
  await loadTaskDetail(taskId)
}
function clearSelectedTask(): void {
  selectedTaskId.value = null
  selectedTask.value = null
  detailError.value = null
}

// 抽屉关掉后焦点回到「行」本身（tr 带 tabindex=-1，焦点环画在整行），不回到行里那个隐藏的
// 「查看…详情」按钮——否则它按 focus-visible 露出来，单号格里会多出一枚文字按钮。
function getVisibleDetailTriggers(): HTMLElement[] {
  const desktopTriggers = Array.from(document.querySelectorAll<HTMLElement>(
    'table.data-table tbody tr.data-table-row'
  ))
  const desktopTable = document.querySelector<HTMLTableElement>('table.data-table')
  const desktopVisible = desktopTable === null
    || typeof window === 'undefined'
    || window.getComputedStyle(desktopTable).display !== 'none'
  if (desktopVisible && desktopTriggers.length > 0) return desktopTriggers
  return Array.from(document.querySelectorAll<HTMLElement>(
    '.data-table-mobile-list .data-table-mobile-detail-trigger'
  ))
}

function getDetailTrigger(index: number): HTMLElement | null {
  const triggers = getVisibleDetailTriggers()
  return triggers[index] ?? triggers[Math.min(Math.max(index, 0), triggers.length - 1)] ?? null
}

function handleTrackingSheetOpenChange(open: boolean): void {
  if (!open) clearSelectedTask()
}

async function handleTrackingSheetClosed(): Promise<void> {
  await nextTick()
  const target = focusedDetailTrigger.value?.isConnected === true
    ? focusedDetailTrigger.value
    : getDetailTrigger(detailTriggerIndex.value)
  target?.focus({ preventScroll: true })
  focusedDetailTrigger.value = null
  detailTriggerIndex.value = -1
}

function isPostponingTask(taskPublicId: string): boolean {
  return postponeSubmitting.value && postponeTaskPublicId.value === taskPublicId
}

function setActiveCommand(taskPublicId: string, options: CommandRequestOptions | null): void {
  const next = new Map(activeCommandOptions.value)
  if (options === null) next.delete(taskPublicId)
  else next.set(taskPublicId, options)
  activeCommandOptions.value = next
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isFollowUpTask(value: unknown): value is FollowUpTaskItem {
  return isRecord(value) && typeof value['public_id'] === 'string' && typeof value['status'] === 'string'
}

function transitionResponseFromCommand(result: CommandExecutionResponse): FollowUpTaskTransitionResponse | null {
  if (!isRecord(result.data)) return null
  const taskValue = result.data['task']
  if (!isFollowUpTask(taskValue)) return null
  const resultValue = result.data['result']
  const transitionResult = isRecord(resultValue) ? resultValue : {}
  return {
    executed: result.data['executed'] === true,
    result: transitionResult,
    task: taskValue,
    operation_id: result.operation_id,
    status: result.status,
  }
}

function showCommandResultFailure(result: CommandExecutionResponse, context: string): void {
  const message = result.error?.message ?? '操作结果暂未确认，请刷新后确认当前状态。'
  if (result.status === 'PENDING' || result.status === 'UNKNOWN') {
    toast.warning('操作结果暂未确认', { description: `${context}：${message}` })
    return
  }
  toast.error(`${context}失败`, { description: message })
}

async function recoverTransition(
  options: CommandRequestOptions,
  context: string,
): Promise<FollowUpTaskTransitionResponse | null> {
  toast.info('正在确认操作结果', { description: '网络响应中断，系统不会重复提交，请稍候。' })
  try {
    const result = await pollCommandStatus(options.operationId ?? '', { attempts: 8, intervalMs: 500 })
    if (result.status !== 'SUCCEEDED') {
      showCommandResultFailure(result, context)
      return null
    }
    const response = transitionResponseFromCommand(result)
    if (response === null) {
      toast.warning('操作结果格式异常', { description: '请刷新列表确认待办当前状态。' })
      return null
    }
    return response
  } catch {
    // Keep the task context and the stable operation id available in the
    // warning. The user can safely refresh; they must not repeat the write.
    toast.warning('操作结果暂未确认', {
      description: `${context}可能已经提交，暂时无法确认最终状态。请刷新后确认，操作编号：${options.operationId}`,
    })
    return null
  }
}

async function executeTaskTransition(
  task: FollowUpTaskItem,
  payload: Parameters<typeof followUpTaskApi.transition>[1],
  context: string,
): Promise<FollowUpTaskTransitionResponse | null> {
  const options = activeCommandOptions.value.get(task.public_id) ?? createCommandRequestOptions()
  setActiveCommand(task.public_id, options)
  try {
    const response = await followUpTaskApi.transition(task.public_id, payload, options)
    if (isPendingCommandResponse(response)) {
      return await recoverTransition(options, context)
    }
    return response
  } catch (error) {
    const operationId = operationIdFromError(error)
    if (isNetworkOrTimeoutError(error) || operationId !== null) {
      const recoveryOptions = operationId === null ? options : { ...options, operationId }
      return await recoverTransition(recoveryOptions, context)
    }
    handleApiError(error, context)
    return null
  } finally {
    setActiveCommand(task.public_id, null)
  }
}

async function transitionTask(task: FollowUpTaskItem, action: 'complete' | 'cancel'): Promise<void> {
  if (transitioningTaskIds.value.has(task.public_id)) return

  const isCollab = isCollaborationTodo(task)
  const actionText = action === 'complete' ? '完成' : '关闭'
  // 协作待办「✓ 完成」一键直达不弹阻断确认；关闭待办和客户跟进保留确认弹窗
  if (!(isCollab && action === 'complete')) {
    const itemLabel = isCollab ? '协作待办' : '客户跟进'
    const confirmed = await confirmDialog(`确认${actionText}这条${itemLabel}吗？`, `确认${actionText}`)
    if (!confirmed) return
  }

  transitioningTaskIds.value = new Set(transitioningTaskIds.value).add(task.public_id)
  try {
    const response = await executeTaskTransition(
      task,
      { action, reason: `manual_${action}` },
      `${actionText}${isCollab ? '协作待办' : '客户跟进'}`,
    )
    if (response === null) return
    if (selectedTaskId.value === task.public_id) {
      clearSelectedTask()
    }
    void fetchUrgentSummary().catch(() => undefined)
    const refreshed = await fetchTasks()
    const finalState = statusLabel(response.task.status)
    toast.success(`已${actionText}`, {
      description: refreshed
        ? `当前状态：${finalState}`
        : `当前状态已写入为“${finalState}”，但列表刷新失败，请稍后重试。`,
    })
  } finally {
    const nextIds = new Set(transitioningTaskIds.value)
    nextIds.delete(task.public_id)
    transitioningTaskIds.value = nextIds
  }
}

function openDelayDialog(task: FollowUpTaskItem, confirmationCaseId: string | null = null): void {
  if (postponeSubmitting.value) return

  selectedTask.value = task
  postponeTaskPublicId.value = task.public_id
  postponeConfirmationCaseId.value = confirmationCaseId
  postponeDate.value = task.due_at !== null && task.due_at !== undefined && task.due_at.trim().length > 0
    ? new Date(task.due_at)
    : new Date()
  postponeReason.value = ''
  postponeDialogOpen.value = true
}

async function submitDelay(): Promise<void> {
  if (!selectedTask.value || !postponeDate.value) {
    toast.error('请选择延期时间')
    return
  }
  postponeSubmitting.value = true
  try {
    if (postponeConfirmationCaseId.value !== null) {
      const reason = postponeReason.value.trim()
      const replyText = reason.length > 0
        ? `延期到 ${formatLocalDate(postponeDate.value)}，原因：${reason}`
        : `延期到 ${formatLocalDate(postponeDate.value)}`
      const resolved = await resolvePendingConfirmation(
        selectedTask.value,
        postponeConfirmationCaseId.value,
        replyText,
      )
      if (resolved) {
        postponeDialogOpen.value = false
        postponeConfirmationCaseId.value = null
      }
      return
    }

    const task = selectedTask.value
    const response = await executeTaskTransition(
      task,
      {
        action: 'postpone',
        proposed_due_at: formatLocalDate(postponeDate.value),
        reason: postponeReason.value || 'manual_postpone',
      },
      '延期待办',
    )
    if (response === null) return
    selectedTask.value = response.task
    postponeDialogOpen.value = false
    void listSummary.refresh({ force: true })
    void fetchUrgentSummary().catch(() => undefined)
    const refreshed = await fetchTasks()
    toast.success('已延期', {
      description: refreshed
        ? `当前状态：${statusLabel(response.task.status)}`
        : '延期已写入，但列表刷新失败，请稍后重试。',
    })
  } finally {
    postponeSubmitting.value = false
    postponeTaskPublicId.value = null
  }
}

function firstPendingConfirmation(task: FollowUpTaskItem | null | undefined): FollowUpTaskPendingConfirmation | null {
  return task?.pending_confirmations?.[0] ?? null
}

function hasPendingConfirmation(task: FollowUpTaskItem | null | undefined): boolean {
  return firstPendingConfirmation(task) !== null
}

async function refreshTaskReadModels(taskPublicId: string): Promise<{ listRefreshed: boolean; detailRefreshed: boolean }> {
  void listSummary.refresh({ force: true })
  const listRefreshed = await fetchTasks()
  if (selectedTaskId.value !== taskPublicId) {
    return { listRefreshed, detailRefreshed: true }
  }
  try {
    selectedTask.value = await followUpTaskApi.getDetail(taskPublicId)
    return { listRefreshed, detailRefreshed: true }
  } catch (error) {
    handleApiError(error, '刷新追踪详情')
    return { listRefreshed, detailRefreshed: false }
  }
}

async function resolvePendingConfirmation(
  task: FollowUpTaskItem,
  casePublicId: string,
  replyText: string,
): Promise<boolean> {
  try {
    const result = await resolveCase(casePublicId, replyText)
    if (!result.decision.resolved) {
      toast.warning('还需要明确处理方式', {
        description: result.assistant_follow_up_prompt ?? '请提供更明确的处理结果。',
      })
      return false
    }
    const terminalAction = result.decision.action === 'COMPLETE' || result.decision.action === 'CANCEL'
    if (terminalAction && selectedTaskId.value === task.public_id) {
      clearSelectedTask()
    }
    const refreshed = await refreshTaskReadModels(task.public_id)
    const refreshWarnings: string[] = []
    if (!refreshed.listRefreshed) refreshWarnings.push('待办中心列表刷新失败，请稍后重试')
    if (!refreshed.detailRefreshed) refreshWarnings.push('待办详情刷新失败，请稍后重试')
    if (postResolveRefreshError.value !== null) refreshWarnings.push(postResolveRefreshError.value)
    toast.success('追踪状态已更新', refreshWarnings.length > 0
      ? { description: refreshWarnings.join('；') }
      : undefined)
    return true
  } catch (error) {
    handleApiError(error, '处理待确认追踪')
    return false
  }
}

const primaryActions = (row: TrackingRow): ActionConfig[] => {
  const confirmation = firstPendingConfirmation(row)
  if (confirmation !== null) {
    return [
      {
        id: 'complete-confirmation',
        label: '确认',
        desktopPrimary: true,
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: CheckCircle2,
        disabled: resolvingCaseId.value === confirmation.public_id,
        disabledReason: resolvingCaseId.value === confirmation.public_id ? '处理中' : undefined,
        handler: () => void resolvePendingConfirmation(row, confirmation.public_id, confirmationReply.complete),
      },
    ]
  }
  if (isCollaborationTodo(row)) {
    return [
      {
        id: 'complete',
        label: '完成',
        desktopPrimary: true,
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: Check,
        visible: row.status === 'OPEN' && row.can_operate !== false,
        disabled: transitioningTaskIds.value.has(row.public_id),
        disabledReason: transitioningTaskIds.value.has(row.public_id) ? '处理中' : undefined,
        handler: () => void transitionTask(row, 'complete'),
      },
    ]
  }
  return [
    {
      id: 'add-follow-up',
      label: '记跟进',
      desktopPrimary: true,
      resultType: 'entity-created',
      icon: Plus,
      visible: row.status === 'OPEN' && Boolean(row.customer?.id),
      handler: () => openFollowUpDialog(row),
    },
  ]
}

const secondaryActions = (row: TrackingRow): ActionConfig[] => {
  const confirmation = firstPendingConfirmation(row)
  const addFollowUpAction: ActionConfig = {
    id: 'add-follow-up',
    label: '添加跟进记录',
    resultType: 'entity-created',
    icon: Plus,
    visible: !isCollaborationTodo(row) && Boolean(row.customer?.id),
    handler: (): void => openFollowUpDialog(row),
  }
  if (confirmation !== null) {
    const resolving = resolvingCaseId.value === confirmation.public_id
    return [
      {
        id: 'defer',
        label: '延期',
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: Clock3,
        disabled: resolving || isPostponingTask(row.public_id),
        disabledReason: resolving || isPostponingTask(row.public_id) ? '处理中' : undefined,
        handler: () => openDelayDialog(row, confirmation.public_id),
      },
      {
        id: 'keep-open',
        label: '保持待处理',
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: PauseCircle,
        disabled: resolving,
        disabledReason: resolving ? '处理中' : undefined,
        handler: () => void resolvePendingConfirmation(row, confirmation.public_id, confirmationReply.keepOpen),
      },
      {
        id: 'close-tracking',
        label: '关闭待办',
        risk: 'destructive',
        resultType: 'status-changed',
        icon: XCircle,
        destructive: true,
        disabled: resolving,
        disabledReason: resolving ? '处理中' : undefined,
        handler: () => void resolvePendingConfirmation(row, confirmation.public_id, confirmationReply.cancel),
      },
      addFollowUpAction,
    ]
  }
  if (isCollaborationTodo(row)) {
    const operable = row.status === 'OPEN' && row.can_operate !== false
    return [
      {
        id: 'edit',
        label: '编辑 / 改派执行人',
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: Pencil,
        visible: operable,
        handler: () => openEditTodoDialog(row),
      },
      {
        id: 'cancel',
        label: '关闭待办',
        risk: 'destructive',
        resultType: 'status-changed',
        icon: XCircle,
        visible: operable,
        destructive: true,
        disabled: transitioningTaskIds.value.has(row.public_id),
        disabledReason: transitioningTaskIds.value.has(row.public_id) ? '处理中' : undefined,
        handler: () => void transitionTask(row, 'cancel'),
      },
    ]
  }
  return [
    {
      id: 'complete',
      label: '标记完成',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: CheckCircle2,
      visible: row.status === 'OPEN',
      disabled: transitioningTaskIds.value.has(row.public_id),
      disabledReason: transitioningTaskIds.value.has(row.public_id) ? '处理中' : undefined,
      handler: () => void transitionTask(row, 'complete'),
    },
    {
      id: 'defer',
      label: '延期',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: Clock3,
      visible: row.status === 'OPEN',
      disabled: isPostponingTask(row.public_id),
      disabledReason: isPostponingTask(row.public_id) ? '处理中' : undefined,
      handler: () => openDelayDialog(row),
    },
    {
      id: 'cancel',
      label: '关闭',
      risk: 'destructive',
      resultType: 'status-changed',
      icon: XCircle,
      visible: row.status === 'OPEN',
      destructive: true,
      disabled: transitioningTaskIds.value.has(row.public_id),
      disabledReason: transitioningTaskIds.value.has(row.public_id) ? '处理中' : undefined,
      handler: () => void transitionTask(row, 'cancel'),
    },
  ]
}

function actionRow(row: TrackingRow): Record<string, unknown> {
  return row as unknown as Record<string, unknown>
}

const getRowActions = (row: TrackingRow): TableRowActionSet => ({
  primaryActions: primaryActions(row),
  secondaryActions: secondaryActions(row)
})

function openFollowUpDialog(task: FollowUpTaskItem): void {
  selectedTask.value = task
  followUpDialogOpen.value = true
}

async function handleFollowUpSuccess(completedTaskPublicId: string | null): Promise<void> {
  void listSummary.refresh({ force: true })
  const listRefreshed = await fetchTasks()
  if (completedTaskPublicId === null || selectedTaskId.value !== completedTaskPublicId) {
    if (!listRefreshed) toast.warning('跟进记录已保存，但待办中心列表刷新失败，请稍后重试。')
    return
  }
  let detailRefreshed = true
  try {
    selectedTask.value = await followUpTaskApi.getDetail(completedTaskPublicId)
  } catch (error) {
    detailRefreshed = false
    handleApiError(error, '刷新追踪详情')
  }
  if (!listRefreshed || !detailRefreshed) {
    toast.warning('跟进记录已保存，但最新追踪状态未完全同步，请稍后重试。')
  }
}

function statusLabel(status: string): string {
  if (status === 'COMPLETED') return '已完成'
  if (status === 'CANCELLED') return '已关闭'
  return '待处理'
}

function trackingStatusKey(status: string, requiresConfirmation = false): 'warning' | 'success' | 'inactive' | 'pending' {
  if (requiresConfirmation) return 'warning'
  if (status === 'COMPLETED') return 'success'
  if (status === 'CANCELLED') return 'inactive'
  return 'pending'
}

function statusDotTone(status: string, requiresConfirmation = false): MobileStatusTone {
  if (requiresConfirmation) return 'warning'
  if (status === 'COMPLETED') return 'success'
  if (status === 'CANCELLED') return 'neutral'
  return 'info'
}

function formatDateTime(value: string | null | undefined): string {
  if (value === null || value === undefined || value.trim().length === 0) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')} ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

function parseDate(value: string | null | undefined): Date | null {
  if (value === null || value === undefined || value.trim().length === 0) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

function startOfLocalDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate())
}

function diffLocalDays(date: Date, baseDate = new Date()): number {
  const dayMs = 24 * 60 * 60 * 1000
  return Math.round((startOfLocalDay(date).getTime() - startOfLocalDay(baseDate).getTime()) / dayMs)
}

function formatShortTime(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

function formatMonthDay(date: Date): string {
  return `${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function formatOptionalText(value: string | null | undefined): string {
  const trimmed = value?.trim()
  return trimmed !== undefined && trimmed.length > 0 ? trimmed : '-'
}

function isSameDayDatetimeOverdue(task: FollowUpTaskItem, date: Date): boolean {
  return task.status === 'OPEN'
    && task.due_at_granularity === 'DATETIME'
    && date.getTime() < Date.now()
}

function formatTrackingDueLabel(task: FollowUpTaskItem): string {
  const date = parseDate(task.due_at)
  if (date === null) return '-'
  if (task.status !== 'OPEN') return formatDateTime(task.due_at)

  const overdueDays = task.overdue_days ?? 0
  if (overdueDays > 0) return `已逾期 ${overdueDays} 天`
  if (isSameDayDatetimeOverdue(task, date)) return `已逾期 ${formatShortTime(date)}`

  const days = diffLocalDays(date)
  if (days === 0) return `今天 ${formatShortTime(date)}`
  if (days === 1) return `明天 ${formatShortTime(date)}`
  if (days > 1 && days <= 7) return `${days} 天后`
  if (days < 0) return '今天'
  return `${formatMonthDay(date)} ${formatShortTime(date)}`
}

function getTrackingDueTone(task: FollowUpTaskItem): TrackingDueTone {
  const date = parseDate(task.due_at)
  if (date === null) return 'empty'
  if (task.status !== 'OPEN') return 'closed'
  if ((task.overdue_days ?? 0) > 0 || isSameDayDatetimeOverdue(task, date)) return 'overdue'
  const days = diffLocalDays(date)
  if (days <= 0) return 'today'
  if (days <= 3) return 'soon'
  return 'future'
}

function getTrackingDueTooltipRows(task: FollowUpTaskItem): { label: string; value: string }[] {
  const rows = [
    { label: '追踪时间', value: formatDateTime(task.due_at) },
    { label: '原始表达', value: formatOptionalText(task.due_at_text) },
    { label: '时区', value: formatOptionalText(task.due_at_timezone) },
  ]
  if (task.status === 'OPEN' && (task.overdue_days ?? 0) > 0) {
    rows.splice(1, 0, { label: '逾期', value: `${task.overdue_days} 天` })
  }
  return rows
}

function handleFilterApply(filters: ListFilterCondition[]): void {
  activeFilters.value = filters
  page.value = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void listSummary.refresh()
  void fetchTasks()
}

function handleSortApply(sorts: ListSortCondition[]): void {
  activeSorts.value = sorts
  page.value = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void fetchTasks()
}

function handleFilterReset(): void {
  activeFilters.value = []
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
}

const handleSearchApply = (value: string): void => {
  search.value = value.trim()
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
}

const handleSearchClear = (): void => {
  search.value = ''
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
}

function handleSortReset(): void {
  activeSorts.value = []
  page.value = 1
  void customFilterViews.updateActiveCustomViewConfig()
  void fetchTasks()
}

function handleColumnConfigSave(config: ViewPreferenceConfig): void {
  activeColumns.value = config.columns
  void customFilterViews.saveActiveCustomViewColumns(config.columns)
}

function handleColumnConfigReset(): void {
  activeColumns.value = []
  void customFilterViews.saveActiveCustomViewColumns([])
}

function handleColumnConfigCurrentChange(config: ViewPreferenceConfig): void {
  if (!isCustomFilterViewTab(activeTab.value)) {
    activeColumns.value = config.columns
    activeSummaries.value = { ...(config.summaries ?? {}) }
  }
}

function handleSummaryChange(summaries: Record<string, SummaryMetric>): void {
  if (isCustomFilterViewTab(activeTab.value)) {
    void customFilterViews.saveActiveCustomViewSummaries(summaries)
  } else {
    activeSummaries.value = { ...summaries }
  }
}

watch(taskKindFilter, () => {
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
})

onMounted(() => {
  void customFilterViews.loadCustomViews()
  void fetchUrgentSummary().catch(() => undefined)
  void listSummary.refresh()
  void fetchTasks()
})

watch(routeCustomerId, () => {
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
})

watch([routeTaskId, routeOpenTarget], ([taskId, openTarget]) => {
  if (taskId !== null && taskId !== selectedTaskId.value) {
    void openDetailById(taskId, openTarget)
  }
}, { immediate: true })

useTopBarRegistration({
  tabs: allTabs,
  activeTab,
  actions: () => [
    {
      id: 'create-todo',
      label: '新建待办',
      icon: Plus,
      type: 'primary',
      handler: openCreateTodoDialog,
      ariaLabel: '新建协作待办',
    },
    {
      id: 'refresh-tracking',
      label: '刷新',
      icon: RefreshCw,
      type: 'default',
      handler: (): void => {
        void refreshActiveView()
      },
      ariaLabel: '刷新待办中心',
    },
  ],
})

watch(tasks, async () => {
  if (detailTriggerIndex.value >= 0) {
    detailTriggerIndex.value = Math.min(
      detailTriggerIndex.value,
      Math.max(rows.value.length - 1, 0),
    )
  }
  await nextTick()
  if (selectedTaskId.value === null && focusedDetailTrigger.value?.isConnected !== true) {
    focusedDetailTrigger.value = getDetailTrigger(detailTriggerIndex.value)
  }
}, { flush: 'post' })

watchEffect(() => {
  if (headerStore.activeTab !== null && headerStore.activeTab !== undefined && headerStore.activeTab !== '' && headerStore.activeTab !== activeTab.value) {
    page.value = 1
    if (customFilterViews.consumeFailedViewApply(headerStore.activeTab)) {
      headerStore.activeTab = activeTab.value
      return
    }
    if (customFilterViews.applyCustomViewTab(headerStore.activeTab)) return
    const restoredBuiltInState = customFilterViews.applyBuiltInTab(headerStore.activeTab)
    if (!restoredBuiltInState) {
      activeSorts.value = []
    }
    void listSummary.refresh()
    void fetchTasks()
  }
})
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col gap-space-3 p-[var(--page-padding)] max-sm:gap-space-2 max-sm:pt-space-2">
    <div v-if="routeCustomerId" class="flex items-center gap-space-3 text-body text-muted-foreground" role="status" data-testid="tracking-customer-scope">
      <span>仅显示客户「{{ routeCustomerName || '所选客户' }}」的待办</span>
      <Button variant="ghost" size="sm" @click="clearRouteCustomer">查看全部</Button>
    </div>

    <!-- 桌面端急项去重摘要条（对齐设计稿图 1） -->
    <div
      v-if="!isMobile"
      class="flex flex-wrap items-center justify-between gap-space-3 rounded-lg border border-border/60 bg-card px-space-4 py-space-2 text-xs"
      data-testid="todo-hub-summary-bar"
    >
      <div class="flex flex-wrap items-center gap-space-3">
        <span class="font-medium text-foreground tabular-nums">
          待处理 <strong class="font-semibold">{{ urgentSummary.open_total }}</strong> 条
          <span class="font-normal text-muted-foreground">
            （客户跟进 {{ urgentSummary.open_follow_up_count }} · 协作待办 {{ urgentSummary.open_collaboration_count }}）
          </span>
        </span>
        <span
          v-if="urgentSummary.overdue_count > 0"
          class="inline-flex items-center gap-1.5 rounded-full bg-tone-danger/10 px-2.5 py-0.5 font-medium text-tone-danger tabular-nums"
          data-testid="todo-summary-overdue"
        >
          <span class="size-1.5 rounded-full bg-tone-danger" aria-hidden="true" />
          已逾期 {{ urgentSummary.overdue_count }} 条
        </span>
        <span
          v-if="urgentSummary.due_today_count > 0"
          class="inline-flex items-center gap-1.5 rounded-full bg-tone-warning/10 px-2.5 py-0.5 font-medium text-tone-warning tabular-nums"
          data-testid="todo-summary-due-today"
        >
          <span class="size-1.5 rounded-full bg-tone-warning" aria-hidden="true" />
          今日到期 {{ urgentSummary.due_today_count }} 条
        </span>
        <button
          v-if="urgentSummary.pending_confirmation_count > 0"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-full bg-tone-warning/10 px-2.5 py-0.5 font-medium text-tone-warning tabular-nums transition-colors hover:bg-tone-warning/20"
          data-testid="todo-summary-needs-confirm"
          @click="headerStore.setActiveTab('needs_confirm')"
        >
          <span class="size-1.5 rounded-full bg-tone-warning" aria-hidden="true" />
          需确认 {{ urgentSummary.pending_confirmation_count }} 条
        </button>
      </div>
      <span class="text-caption text-muted-foreground tabular-nums" data-testid="todo-summary-badge-note">
        侧栏红点 ({{ urgentCount }}) 按急项去重统计，远期普通待办不制造噪音
      </span>
    </div>

    <!-- 移动端双轨分段切换 + 急项胶囊（对齐设计稿图 3） -->
    <div
      v-else
      class="flex flex-col gap-space-2"
      data-testid="todo-hub-mobile-summary"
    >
      <Tabs
        :model-value="taskKindFilter"
        class="w-full"
        @update:model-value="taskKindFilter = String($event) as FollowUpTaskKindFilter"
      >
        <TabsList
          aria-label="待办类型切换"
          class="grid h-auto w-full grid-cols-3 gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-1"
        >
          <TabsTrigger
            v-for="opt in mobileTrackOptions"
            :key="opt.value"
            :value="opt.value"
            class="h-8 rounded-pill border border-transparent bg-transparent px-2 py-0 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
          >
            {{ opt.label }}
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <div
        v-if="urgentSummary.overdue_count > 0 || urgentSummary.due_today_count > 0 || urgentSummary.pending_confirmation_count > 0"
        class="flex flex-wrap items-center gap-2 text-xs"
      >
        <span
          v-if="urgentSummary.overdue_count > 0"
          class="inline-flex items-center gap-1 rounded-full bg-tone-danger/10 px-2.5 py-0.5 font-medium text-tone-danger tabular-nums"
        >
          <span class="size-1.5 rounded-full bg-tone-danger" aria-hidden="true" />
          逾期 {{ urgentSummary.overdue_count }}
        </span>
        <span
          v-if="urgentSummary.due_today_count > 0"
          class="inline-flex items-center gap-1 rounded-full bg-tone-warning/10 px-2.5 py-0.5 font-medium text-tone-warning tabular-nums"
        >
          <span class="size-1.5 rounded-full bg-tone-warning" aria-hidden="true" />
          今日 {{ urgentSummary.due_today_count }}
        </span>
        <button
          v-if="urgentSummary.pending_confirmation_count > 0"
          type="button"
          class="inline-flex items-center gap-1 rounded-full bg-tone-warning/10 px-2.5 py-0.5 font-medium text-tone-warning tabular-nums"
          @click="headerStore.setActiveTab('needs_confirm')"
        >
          <span class="size-1.5 rounded-full bg-tone-warning" aria-hidden="true" />
          需确认 {{ urgentSummary.pending_confirmation_count }}
        </button>
      </div>
    </div>

    <DataTable
      :export-enabled="canExportFollowUpTasks"
      export-title="待办中心列表"
      :export-handler="exportFollowUpTaskFields"
      :fields="fields"
      :data="rows"
      :loading="loading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="total"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      row-key="public_id"
      row-interactive
      detail-column-key="tracking_content"
      :get-row-label="(row) => `${row.task_kind_label} ${row.tracking_content || row.public_id}`"
      :get-row-actions="getRowActions"
      empty-title="暂无待办事项"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 || taskKindFilter !== 'all' || routeCustomerId !== null ? 'filtered' : 'no-data'"
      mobile-title-key="tracking_content"
      mobile-subtitle-key="linked_entity_label"
      mobile-status-key="status_label"
      :mobile-meta-keys="['tracking_time']"
      :mobile-infinite-scroll="isMobile"
      :mobile-loading-more="loadingMore"
      @load-more="handleLoadMore"
      v-model:filters="activeFilters"
      v-model:sorts="activeSorts"
      view-key="customer-tracking.list"
      :effective-filters="effectiveFilters"
      :view-applying="customFilterViews.applying.value"
      :view-apply-error="customFilterViews.applyError.value"
      @retry-view-apply="customFilterViews.retryViewApply"
      column-config-enabled
      :column-preference-config="activeColumnPreferenceConfig"
      :column-preference-mode="columnPreferenceMode"
      filter-view-save-enabled
      :filter-view-save-loading="customFilterViews.saving.value"
      @update:page="page = $event; fetchTasks()"
      @update:page-size="pageSize = $event; page = 1; fetchTasks()"
      v-model:search="search"
      search-enabled
      search-placeholder="搜索客户、单据或待办内容"
      :search-loading="loading"
      @search-apply="handleSearchApply"
      @search-clear="handleSearchClear"
      @filter-apply="handleFilterApply"
      @filter-reset="handleFilterReset"
      @save-current-view="customFilterViews.saveCurrentAsCustomView"
      @sort-apply="handleSortApply"
      @sort-reset="handleSortReset"
      @column-config-current-change="handleColumnConfigCurrentChange"
      @column-config-save="handleColumnConfigSave"
      @column-config-reset="handleColumnConfigReset"
      @row-click="openDetail"
      @retry="fetchTasks"
      :active-view-scope="unref(customFilterViews.activeViewScope)"
      :active-view-name="unref(customFilterViews.activeViewName)"
      :can-manage-team-view="unref(customFilterViews.canManageTeamView)"
      :team-view-dirty="unref(customFilterViews.isTeamViewDirty)"
      :team-view-dirty-summary="unref(customFilterViews.teamViewDirtySummary)"
      :update-team-view-loading="unref(customFilterViews.updatingTeamView)"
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
          @change="headerStore.setActiveTab($event)"
        />
      </template>

      <template #tableTools>
        <Tabs
          v-if="!isMobile"
          :model-value="taskKindFilter"
          class="w-auto shrink-0"
          data-testid="todo-track-switcher"
          @update:model-value="taskKindFilter = String($event) as FollowUpTaskKindFilter"
        >
          <TabsList
            aria-label="待办类型切换"
            class="h-8 gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-0.5"
          >
            <TabsTrigger
              v-for="opt in desktopTrackOptions"
              :key="opt.value"
              :value="opt.value"
              class="h-7 whitespace-nowrap rounded-pill border border-transparent bg-transparent px-2.5 py-0 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
            >
              {{ opt.label }}
            </TabsTrigger>
          </TabsList>
        </Tabs>
        <TableToolbarButton
          icon-only
          tooltip="刷新"
          aria-label="刷新"
          :disabled="loading"
          @click="refreshActiveView"
        >
          <RefreshCw
            class="size-4"
            :class="{ 'animate-spin motion-reduce:animate-none': loading }"
            aria-hidden="true"
          />
        </TableToolbarButton>
        <Button
          v-if="!isMobile"
          type="button"
          size="sm"
          class="h-8 gap-1.5 rounded-full px-3.5 text-xs"
          data-testid="todo-hub-create-btn"
          @click="openCreateTodoDialog"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建待办
        </Button>
      </template>

      <template #cell-task_kind="{ row }">
        <div class="flex flex-col items-start gap-0.5">
          <span
            class="inline-flex items-center rounded-md px-2 py-0.5 text-caption font-medium"
            :class="isCollaborationTodo(row)
              ? 'bg-brand/10 text-brand'
              : 'bg-muted text-muted-foreground'"
          >
            {{ row.task_kind_label }}
          </span>
          <span class="truncate text-caption text-muted-foreground">
            {{ row.source_label || (isCollaborationTodo(row) ? '协作派发' : '跟进提炼') }}
          </span>
        </div>
      </template>

      <template #cell-tracking_content="{ row }">
        <div class="flex min-w-0 flex-col gap-space-1">
          <button
            type="button"
            class="group block min-w-0 max-w-full cursor-pointer text-left focus-visible:rounded-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/50"
            :aria-label="`查看待办详情：${row.tracking_content}`"
            @click.stop="openDetail(row)"
          >
            <Tooltip>
              <TooltipTrigger as-child>
                <span class="block max-w-full line-clamp-2 whitespace-normal font-medium text-foreground underline-offset-2 group-hover:text-brand group-hover:underline group-focus-visible:text-brand group-focus-visible:underline">
                  {{ row.tracking_content }}
                </span>
              </TooltipTrigger>
              <TooltipContent class="max-w-sm whitespace-pre-wrap">{{ row.tracking_content }}</TooltipContent>
            </Tooltip>
          </button>
          <span
            v-if="row.tracking_subline && !firstPendingConfirmation(row)"
            class="block max-w-full truncate text-caption text-muted-foreground"
          >
            {{ row.tracking_subline }}
          </span>
          <div
            v-if="firstPendingConfirmation(row)"
            class="flex min-w-0 items-start gap-space-1 text-caption leading-normal text-muted-foreground"
            role="status"
          >
            <span class="shrink-0 font-semibold text-tone-warning">需确认</span>
            <span class="min-w-0 whitespace-normal [overflow-wrap:anywhere]">
              {{ firstPendingConfirmation(row)?.question_text }}
            </span>
            <span v-if="(row.pending_confirmations?.length ?? 0) > 1" class="shrink-0">
              另有 {{ (row.pending_confirmations?.length ?? 1) - 1 }} 条
            </span>
          </div>
        </div>
      </template>

      <template #cell-linked_entity_type="{ row }">
        <div class="flex min-w-0 flex-col items-start gap-1">
          <button
            type="button"
            class="inline-flex max-w-full items-center gap-1.5 rounded-lg border px-2 py-1 text-left text-xs transition-colors"
            :class="row.linked_entity?.can_view && !row.linked_entity.entity_deleted
              ? 'border-border bg-card text-foreground hover:border-brand/40 hover:bg-brand/5'
              : 'border-border/60 bg-muted/50 text-muted-foreground hover:bg-muted'"
            :data-testid="`todo-entity-chip-${row.public_id}`"
            @click.stop="handleLinkedEntityChipClick(row)"
          >
            <span class="shrink-0 rounded bg-muted px-1.5 py-0.5 text-caption font-medium text-muted-foreground">
              {{ row.linked_entity?.entity_type_label || '客户' }}
            </span>
            <span class="min-w-0 truncate font-medium">
              {{ row.linked_entity?.display_label || row.customer_name }}
            </span>
            <Lock
              v-if="row.linked_entity && !row.linked_entity.can_view"
              class="size-3 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
          </button>
          <span
            v-if="row.linked_entity?.entity_status_warning"
            class="inline-flex items-center gap-1 text-caption text-tone-warning"
          >
            <AlertTriangle class="size-3 shrink-0" aria-hidden="true" />
            {{ row.linked_entity.entity_status_warning }}
          </span>
        </div>
      </template>

      <template #cell-owner_id="{ row }">
        <div class="flex min-w-0 items-center gap-2">
          <PersonAvatar
            :name="row.owner_name"
            :avatar-url="row.owner_info?.avatar_url"
            :seed="row.owner_info?.id ?? row.owner_id"
            :show-name="false"
          />
          <div class="min-w-0">
            <div class="truncate text-sm font-medium text-foreground">{{ row.owner_name }}</div>
            <div class="truncate text-caption text-muted-foreground">{{ row.assignee_subline }}</div>
          </div>
        </div>
      </template>

      <template #cell-status_label="{ row }">
        <StatusBadge type="generic" :status="trackingStatusKey(row.status, hasPendingConfirmation(row))" :label="row.status_label" />
      </template>

      <template #cell-tracking_time="{ row }">
        <HoverInfo side="top" align="start" content-class="tracking-time-hover-card">
          <template #trigger>
            <button type="button" class="tracking-time-badge" :class="`tracking-time-badge--${row.tracking_time_tone}`" @click.stop>
              {{ row.tracking_time }}
            </button>
          </template>
          <div class="grid gap-space-1">
            <div
              v-for="item in row.tracking_time_tooltip_rows"
              :key="item.label"
              class="tracking-time-hover-row grid gap-space-2 text-caption leading-normal text-muted-foreground"
            >
              <span>{{ item.label }}</span>
              <strong class="font-medium [overflow-wrap:anywhere]">{{ item.value }}</strong>
            </div>
          </div>
        </HoverInfo>
      </template>

      <template #mobile-card="{ row }">
        <div class="crm-mobile-card">
          <div class="flex items-start gap-2.5">
            <button
              v-if="isCollaborationTodo(row)"
              type="button"
              class="-ml-1.5 -mt-1 flex h-touch-target min-w-touch-target shrink-0 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :disabled="row.status !== 'OPEN' || row.can_operate === false || transitioningTaskIds.has(row.public_id)"
              :aria-label="row.status === 'OPEN' ? `勾选完成：${row.tracking_content}` : row.tracking_content"
              @click.stop="transitionTask(row, 'complete')"
            >
              <span
                class="flex size-5 items-center justify-center rounded-full border transition-colors"
                :class="row.status === 'COMPLETED'
                  ? 'border-tone-success bg-tone-success text-primary-foreground'
                  : 'border-border bg-background'"
              >
                <Check v-if="row.status === 'COMPLETED'" class="size-3.5" aria-hidden="true" />
              </span>
            </button>

            <div class="min-w-0 flex-1">
              <div class="flex items-start justify-between gap-2">
                <div class="text-sm font-medium leading-snug text-foreground">
                  {{ row.tracking_content }}
                </div>
                <MobileStatusDot
                  v-if="!isCollaborationTodo(row) || row.status !== 'OPEN'"
                  :label="row.status_label"
                  :tone="statusDotTone(row.status, hasPendingConfirmation(row))"
                />
              </div>

              <div class="mt-1.5 flex flex-wrap items-center gap-1.5 text-caption">
                <span
                  class="rounded px-1.5 py-0.5 font-medium"
                  :class="isCollaborationTodo(row) ? 'bg-brand/10 text-brand' : 'bg-muted text-muted-foreground'"
                >
                  {{ row.task_kind_label }}
                </span>
                <span class="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">
                  {{ row.linked_entity?.entity_type_label || '客户' }}
                </span>
                <span class="min-w-0 truncate text-muted-foreground">
                  {{ row.linked_entity?.display_label || row.customer_name }}
                </span>
              </div>

              <div
                v-if="firstPendingConfirmation(row)"
                class="tracking-mobile-card__confirm mt-2"
                role="status"
              >
                <span class="tracking-mobile-card__confirm-tag">需确认</span>
                <span class="tracking-mobile-card__confirm-text">{{ firstPendingConfirmation(row)?.question_text }}</span>
              </div>

              <div class="mt-2 flex items-center justify-between gap-2">
                <span class="truncate text-xs text-muted-foreground">
                  {{ row.owner_name }}
                </span>
                <span class="tracking-time-badge tabular-nums" :class="`tracking-time-badge--${row.tracking_time_tone}`">
                  {{ row.tracking_time }}
                </span>
              </div>
            </div>
          </div>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <TableRowActions
          :row="actionRow(row)"
          size="lg"
          v-bind="getRowActions(row)"
        />
      </template>
    </DataTable>

    <DetailSheetSurface
      :open="selectedTaskId !== null"
      title="待办详情"
      @update:open="handleTrackingSheetOpenChange"
      @closed="handleTrackingSheetClosed"
    >
      <MobileDetailBar
        title="待办详情"
        @back="selectedTaskId = null"
      >
        <template v-if="selectedCustomerId && !selectedIsCollaboration" #right>
          <Button
            size="sm"
            variant="secondary"
            class="h-8 rounded-full px-3 text-xs"
            @click="followUpDialogOpen = true"
          >
            <Plus class="size-icon-sm" aria-hidden="true" />
            记跟进
          </Button>
        </template>
      </MobileDetailBar>

      <!-- 桌面关闭行：行首「×」+ 发丝线，所有一级抽屉同一格 -->
      <DetailSheetBar close-label="关闭待办详情" @close="handleTrackingSheetOpenChange(false)" />

      <!-- 桌面纸面顶栏：< 768px 整块隐藏，由移动顶栏与属性卡承担 -->
      <DetailSheetHead>
        <DetailHero
          :title="trackingHeroTitle"
          :initial="selectedTaskInitial"
          :facts="trackingHeroFacts"
        >
          <template v-if="selectedTask" #badge>
            <StatusBadge
              type="generic"
              :status="trackingStatusKey(selectedTask.status, selectedPendingConfirmation !== null)"
              :label="selectedPendingConfirmation ? '需确认' : statusLabel(selectedTask.status)"
            />
            <span
              class="tracking-time-badge tabular-nums"
              :class="`tracking-time-badge--${getTrackingDueTone(selectedTask)}`"
            >
              {{ formatTrackingDueLabel(selectedTask) }}
            </span>
          </template>
        </DetailHero>
      </DetailSheetHead>

      <ScrollArea class="min-w-0 flex-1 [&_[data-reka-scroll-area-viewport]>div]:!block">
        <div class="mobile-detail-sheet-body relative flex h-full flex-col gap-space-4 p-space-6">
          <DetailSheetSkeleton v-if="detailLoading" :cards="2" />
          <div v-else-if="detailError && !selectedTask" class="flex items-center justify-center overflow-hidden rounded-lg border border-hairline bg-card py-space-8 shadow-1">
            <ErrorState
              :variant="detailError.variant ?? 'error'"
              :title="detailError.title"
              :description="detailError.description"
            >
              <template #action>
                <Button variant="outline" type="button" @click="retryLoadTaskDetail">
                  <RefreshCw class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
                  重新加载
                </Button>
              </template>
            </ErrorState>
          </div>
          <template v-else-if="selectedTask">
            <!-- 纸面骨架：桌面信息条 + 单栏分组（待确认事项 → 追踪内容 → 来源跟进 → 档案）。
                 < 768px 不渲染信息条与档案，分组退化为移动卡片序列（卡片皮肤不变）。 -->
            <DetailInfoStrip v-if="!isMobile" :items="trackingInfoItems">
              <template #value-status>
                <StatusBadge
                  type="generic"
                  :status="trackingStatusKey(selectedTask.status, selectedPendingConfirmation !== null)"
                  :label="selectedPendingConfirmation ? '需确认' : statusLabel(selectedTask.status)"
                />
              </template>
              <template #value-owner>
                <PersonAvatar
                  :name="selectedTask.owner_info?.name"
                  :avatar-url="selectedTask.owner_info?.avatar_url"
                  :seed="selectedTask.owner_info?.id ?? selectedTask.owner_id"
                />
              </template>
            </DetailInfoStrip>
            <div :class="isMobile ? 'mobile-detail-sections flex min-w-0 flex-col gap-space-6' : 'flex min-w-0 flex-col'">
              <!-- 移动端靠这个容器给卡片序列间距；桌面它就是单栏：分组做兄弟节点，靠发丝线分隔 -->
              <!-- 待确认事项 -->
              <component
                :is="isMobile ? 'section' : DetailGroup"
                v-if="selectedPendingConfirmation"
                v-bind="isMobile ? { class: 'mobile-detail-card overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: '待确认事项' }"
              >
                <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                  <h3 class="m-0 text-body font-semibold text-foreground">待确认事项</h3>
                </header>
                <div :class="isMobile ? 'flex flex-col gap-space-4 p-space-4' : 'contents'">
                  <div class="flex items-baseline gap-space-2" role="status">
                    <span class="shrink-0 font-semibold text-tone-warning">需确认</span>
                    <p class="text-body font-medium text-foreground">{{ selectedPendingConfirmation.question_text }}</p>
                  </div>
                </div>
              </component>

              <!-- 关联单据防死链卡（协作待办） -->
              <component
                :is="isMobile ? 'section' : DetailGroup"
                v-if="selectedLinkedEntity"
                v-bind="isMobile ? { class: 'mobile-detail-card overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: '关联单据' }"
                data-testid="todo-detail-linked-entity"
              >
                <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                  <h3 class="m-0 text-body font-semibold text-foreground">关联单据</h3>
                </header>
                <div :class="isMobile ? 'flex flex-col gap-space-3 p-space-4' : 'flex flex-col gap-space-3'">
                  <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/80 bg-muted/40 px-3 py-2.5">
                    <div class="flex min-w-0 items-center gap-2">
                      <span class="shrink-0 rounded bg-card px-2 py-0.5 text-caption font-medium text-muted-foreground">
                        {{ selectedLinkedEntity.entity_type_label }}
                      </span>
                      <span class="truncate text-sm font-medium text-foreground">
                        {{ selectedLinkedEntity.display_label }}
                      </span>
                    </div>
                    <Button
                      v-if="selectedLinkedEntity.can_view && !selectedLinkedEntity.entity_deleted"
                      type="button"
                      variant="outline"
                      size="sm"
                      class="h-8 gap-1 text-xs"
                      @click="selectedTask && openLinkedEntitySheet(selectedTask)"
                    >
                      <ExternalLink class="size-3.5" aria-hidden="true" />
                      查看原单据
                    </Button>
                  </div>

                  <div
                    v-if="selectedIsMaskedTodo"
                    class="flex items-start gap-2 rounded-lg border border-tone-warning/30 bg-tone-warning/10 px-3 py-2.5 text-xs text-foreground"
                    data-testid="todo-detail-masked-notice"
                  >
                    <ShieldAlert class="mt-0.5 size-4 shrink-0 text-tone-warning" aria-hidden="true" />
                    <span>
                      您当前无权查看此{{ selectedLinkedEntity.entity_type_label }}明细（已隐藏单据编号与金额），可直接在此完成勾选或联系派发人。
                    </span>
                  </div>

                  <div
                    v-if="selectedLinkedEntity.entity_status_warning"
                    class="flex items-start gap-2 rounded-lg border border-tone-warning/30 bg-tone-warning/10 px-3 py-2 text-xs text-tone-warning"
                    data-testid="todo-detail-entity-warning"
                  >
                    <AlertTriangle class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <span>{{ selectedLinkedEntity.entity_status_warning }}，系统已自动停止后续飞书逾期提醒，请知情后手动收口。</span>
                  </div>
                </div>
              </component>

              <!-- 待办内容 -->
              <component
                :is="isMobile ? 'section' : DetailGroup"
                v-bind="isMobile ? { class: 'mobile-detail-card min-w-0 overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: selectedIsCollaboration ? '待办内容' : '追踪内容', actionLabel: !selectedIsCollaboration && selectedCustomerId ? '添加跟进记录' : undefined }"
                @action="followUpDialogOpen = true"
              >
                <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                  <h3 class="m-0 text-body font-semibold text-foreground">{{ selectedIsCollaboration ? '待办内容' : '追踪内容' }}</h3>
                </header>
                <div :class="isMobile ? 'flex flex-col gap-space-4 p-space-4' : 'contents'">
                  <p class="whitespace-pre-wrap text-body font-medium text-foreground [overflow-wrap:anywhere]">{{ selectedTask.title || '-' }}</p>
                  <ActivityMarkdownContent
                    v-if="showSelectedTaskDescription && selectedTask.description"
                    :content="selectedTask.description"
                    :collapsible="false"
                    class="mt-space-2"
                    data-testid="tracking-detail-description"
                  />
                </div>
              </component>

              <MobileAttributeCard
                v-if="isMobile"
                title="基本信息"
                :items="selectedTaskMobileItems"
              >
                <template #item-status="{ item }">
                  <StatusBadge
                    type="generic"
                    :status="trackingStatusKey(selectedTask.status, selectedPendingConfirmation !== null)"
                    :label="item.value != null ? String(item.value) : undefined"
                  />
                </template>
              </MobileAttributeCard>

              <!-- 来源跟进：客户跟进才展示 -->
              <component
                :is="isMobile ? MobileAttributeCard : DetailGroup"
                v-if="!selectedIsCollaboration || selectedSourceBody"
                title="来源跟进"
                v-bind="isMobile ? { items: selectedSourceMobileItems, hideProgress: true, disableCollapse: true } : {}"
              >
                <template #[sourceBodySlot]>
                  <div v-if="selectedSourceBody" class="tracking-mobile-source-summary" data-testid="tracking-detail-source-body">
                    <ActivityMarkdownContent :content="selectedSourceBody" :collapsible="false" />
                  </div>
                  <p v-else-if="!isMobile" class="text-body font-medium text-muted-foreground">-</p>
                  <DetailFieldTable v-if="!isMobile" :items="selectedSourceSpecItems" />
                </template>
              </component>

              <!-- 档案：仅桌面 -->
              <DetailGroup v-if="!isMobile" title="档案">
                <DetailFieldTable :items="trackingArchiveItems">
                  <template #value-owner>
                    <PersonAvatar
                      :name="selectedTask.owner_info?.name"
                      :avatar-url="selectedTask.owner_info?.avatar_url"
                      :seed="selectedTask.owner_info?.id ?? selectedTask.owner_id"
                    />
                  </template>
                </DetailFieldTable>
              </DetailGroup>
            </div>
          </template>
        </div>
      </ScrollArea>

      <DetailSheetFooter
        v-if="selectedTask && (selectedPendingConfirmation || (selectedTask.status === 'OPEN' && selectedTask.can_operate !== false))"
        class="mobile-detail-sheet-footer flex flex-row flex-wrap items-center justify-between gap-space-2 border-t border-border px-space-6 py-space-4 sm:gap-x-space-2"
      >
        <div class="flex flex-wrap items-center gap-space-2">
          <template v-if="selectedTask && selectedPendingConfirmation">
            <Button
              variant="outline"
              :disabled="resolvingCaseId === selectedPendingConfirmation.public_id"
              @click="resolvePendingConfirmation(selectedTask, selectedPendingConfirmation.public_id, confirmationReply.cancel)"
            >
              <Ban class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              关闭待办
            </Button>
            <Button
              variant="ghost"
              :disabled="resolvingCaseId === selectedPendingConfirmation.public_id"
              @click="resolvePendingConfirmation(selectedTask, selectedPendingConfirmation.public_id, confirmationReply.keepOpen)"
            >
              <Clock class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              保持待处理
            </Button>
          </template>
          <template v-else-if="selectedTask?.status === 'OPEN'">
            <Button
              variant="outline"
              :disabled="transitioningTaskIds.has(selectedTask.public_id) || isPostponingTask(selectedTask.public_id)"
              @click="transitionTask(selectedTask, 'cancel')"
            >
              <Ban class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              关闭待办
            </Button>
          </template>
        </div>
        <div class="ml-auto flex flex-wrap items-center gap-space-2">
          <template v-if="selectedTask && selectedPendingConfirmation">
            <Button
              variant="outline"
              :disabled="resolvingCaseId === selectedPendingConfirmation.public_id"
              @click="openDelayDialog(selectedTask, selectedPendingConfirmation.public_id)"
            >
              <Calendar class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              延期
            </Button>
            <Button
              :disabled="resolvingCaseId === selectedPendingConfirmation.public_id"
              @click="resolvePendingConfirmation(selectedTask, selectedPendingConfirmation.public_id, confirmationReply.complete)"
            >
              <Check class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              确认完成
            </Button>
          </template>
          <template v-else-if="selectedTask?.status === 'OPEN'">
            <Button
              v-if="selectedIsCollaboration"
              variant="outline"
              @click="openEditTodoDialog(selectedTask)"
            >
              <Pencil class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              编辑 / 改派
            </Button>
            <Button
              v-else
              variant="outline"
              :disabled="isPostponingTask(selectedTask.public_id)"
              @click="openDelayDialog(selectedTask)"
            >
              <Calendar class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              延期
            </Button>
            <Button
              :disabled="transitioningTaskIds.has(selectedTask.public_id) || isPostponingTask(selectedTask.public_id)"
              data-testid="todo-detail-complete-btn"
              @click="transitionTask(selectedTask, 'complete')"
            >
              <Check class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
              完成
            </Button>
          </template>
        </div>
      </DetailSheetFooter>
    </DetailSheetSurface>

    <!-- 6 类单据原地右侧抽屉（点击有权关联单据芯片 / 飞书卡片深链直接打开，不丢待办列表筛选与页码） -->
    <LeadDetailSheet
      v-if="activeLinkedSheet?.type === 'lead'"
      :visible="true"
      :lead-id="activeLinkedSheet.leadId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @refresh="void refreshActiveView()"
    />
    <CustomerDetailSheet
      v-else-if="activeLinkedSheet?.type === 'customer'"
      :visible="true"
      :customer-id="activeLinkedSheet.customerId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @view-customer="activeLinkedSheet = { type: 'customer', customerId: $event }"
    />
    <OpportunityDetailSheet
      v-else-if="activeLinkedSheet?.type === 'opportunity'"
      :visible="true"
      :opportunity-id="activeLinkedSheet.opportunityId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @refresh="void refreshActiveView()"
    />
    <ContractDetailSheet
      v-else-if="activeLinkedSheet?.type === 'contract'"
      :visible="true"
      :contract-id="activeLinkedSheet.contractId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @refresh="void refreshActiveView()"
    />
    <PaymentPlanDetailSheet
      v-else-if="activeLinkedSheet?.type === 'payment_plan'"
      :visible="true"
      :plan-id="activeLinkedSheet.planId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @refresh="void refreshActiveView()"
    />
    <InvoiceDetailSheet
      v-else-if="activeLinkedSheet?.type === 'invoice'"
      :visible="true"
      :invoice-id="activeLinkedSheet.invoiceId"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @refresh="void refreshActiveView()"
    />
    <DealJourneyDetailSheet
      v-else-if="activeLinkedSheet?.type === 'deal_journey'"
      :visible="true"
      :customer-id="activeLinkedSheet.customerId"
      :journey-id="activeLinkedSheet.journeyId"
      :journey-name="activeLinkedSheet.journeyName"
      @update:visible="!$event && closeLinkedEntitySheet()"
      @view-customer="activeLinkedSheet = { type: 'customer', customerId: $event }"
    />

    <!-- 新建 / 编辑协作待办弹窗 -->
    <CollaborationTodoCreateDialog
      v-model:open="todoDialogOpen"
      :mode="todoDialogMode"
      :task="editingTodoTask"
      :elevated="selectedTaskId !== null"
      @saved="handleTodoDialogSaved"
    />

    <FollowUpFormDialog
      v-if="selectedCustomerId"
      :customer-id="selectedCustomerId"
      :source-task-public-id="selectedTask?.status === 'OPEN' ? selectedTask.public_id : null"
      :open="followUpDialogOpen"
      @update:open="followUpDialogOpen = $event"
      @success="handleFollowUpSuccess"
    />

    <Dialog v-model:open="postponeDialogOpen">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{{ postponeConfirmationCaseId ? '确认延期' : '延期跟进任务' }}</DialogTitle>
          <DialogDescription class="sr-only">选择新的截止时间</DialogDescription>
        </DialogHeader>
        <div class="flex flex-col gap-space-3">
          <DateField
            id="tracking-postpone-date"
            v-model="postponeDate"
            label="新的截止时间"
          />
          <TextareaField
            id="tracking-postpone-reason"
            v-model="postponeReason"
            label="延期原因"
            :rows="3"
            placeholder="可选"
            control-class="resize-none"
          />
        </div>
        <DialogFooter>
          <Button variant="outline" @click="postponeDialogOpen = false">取消</Button>
          <Button :loading="postponeSubmitting" @click="submitDelay">确认延期</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.tracking-time-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  min-height: 24px;
  padding: 0 $space-2;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
}

.tracking-time-badge--overdue {
  border-color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
  background: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.tracking-time-badge--today {
  border-color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
  background: color-mix(in srgb, hsl(var(--status-warning)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
}

.tracking-time-badge--soon {
  border-color: var(--wash-hover);
  background: var(--wash-hover);
  color: hsl(var(--brand));
}

:global(.tracking-time-hover-card) {
  width: 280px;
  max-width: min(280px, calc(100vw - 32px));
  padding: $space-2 $space-3;
}

.tracking-time-hover-row {
  grid-template-columns: 64px minmax(0, 1fr);
}

</style>
