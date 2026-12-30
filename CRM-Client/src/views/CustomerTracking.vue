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
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  Clock3,
  ExternalLink,
  ListPlus,
  Lock,
  MessageSquareReply,
  Package,
  Pencil,
  Plus,
  RefreshCw,
  ShieldAlert,
  User,
  XCircle,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { useRoute, useRouter } from 'vue-router'
import { DataTable, HoverInfo, MobileStatusDot, PersonAvatar, StatusBadge, TopBarTabs } from '@/components/crmwolf'
import type { ActionConfig, MobileStatusTone, MobileSummaryMetricConfig, TableRowActionSet } from '@/components/crmwolf'
import MobileAttributeCard, { type MobileAttributeItem } from '@/components/crmwolf/MobileAttributeCard.vue'
import type { ListFilterCondition } from '@/components/crmwolf/listFilterTypes'
import { projectListFieldCatalog, type ListFieldDefinition } from '@/components/crmwolf/listFieldCatalog'
import type { ListSortCondition } from '@/components/crmwolf/listSortTypes'
import type { SummaryMetric, ViewPreferenceConfig } from '@/api/viewPreference'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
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
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import TodoCompleteDialog from '@/components/todo/TodoCompleteDialog.vue'
import {
  getTodoBusinessTypeLabel,
  isTaskEditable,
  shouldDefaultToActivityCompletion,
  TODO_BUSINESS_TYPE_OPTIONS,
  type TodoCompleteTaskInput,
  type TodoEntityOption,
} from '@/components/todo/todoUtils'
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
  type FollowUpTaskBusinessType,
  type FollowUpTaskExportTab,
  type FollowUpTaskItem,
  type FollowUpTaskListExportPayload,
  type FollowUpTaskStatusFilter,
  type FollowUpTaskTransitionResponse,
} from '@/api/followUpTask'
import {
  internalDiscussionApi,
  type DiscussionInboxItem,
} from '@/api/internalDiscussion'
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
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { usePageTitle } from '@/composables/usePageTitle'
import { useTopBarRegistration } from '@/composables/useTopBarRegistration'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { isCustomFilterViewTab, useCustomFilterViews } from '@/composables/useCustomFilterViews'
import { useListSummary } from '@/composables/useListSummary'
import { useDataTableExport } from '@/composables/useDataTableExport'
import { serializeListQuery, withoutFilterFields } from '@/utils/listQuery'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'
import { buildDataTableExportFileName } from '@/utils/downloadBlob'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { isCustomerPublicId } from '@/utils/customerRoutes'
import { formatDiscussionTime } from '@/components/discussions/discussionFormat'

usePageTitle()

type TrackingDueTone = 'overdue' | 'today' | 'soon' | 'future' | 'closed' | 'empty'
type PendingFeedFilter = 'all' | 'tasks' | 'mentions'
type BusinessTypeFilterValue = 'all' | FollowUpTaskBusinessType

type TrackingTaskRow = FollowUpTaskItem & {
  row_kind: 'task'
  business_type_display: string
  source_display: string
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

interface TrackingMentionRow {
  row_kind: 'mention'
  public_id: string
  mention: DiscussionInboxItem
  business_type: string
  business_type_display: string
  source_display: string
  tracking_content: string
  tracking_subline: string
  linked_entity_type: string
  linked_entity_label: string
  customer_name: string
  product_name: string
  owner_id: string
  owner_name: string
  owner_avatar_url: string | null
  assignee_subline: string
  tracking_time: string
  tracking_time_tone: TrackingDueTone
  status: string
  status_label: string
}

type UnifiedTrackingRow = TrackingTaskRow | TrackingMentionRow

type LinkedEntitySheetState =
  | { type: 'customer'; customerId: string }
  | { type: 'lead'; leadId: string }
  | { type: 'opportunity'; opportunityId: string }
  | { type: 'contract'; contractId: number }
  | { type: 'payment_plan'; planId: number }
  | { type: 'invoice'; invoiceId: number }
  | { type: 'deal_journey'; customerId: string; journeyId: string; journeyName: string }

interface ConvertTodoSeed {
  lockedEntity: TodoEntityOption | null
  sourceQuote: { kindLabel: string; snippet: string } | null
  sourceActivityId: number | null
  sourceDiscussionPublicId: string | null
  defaultTitle: string | null
}

const headerStore = useHeaderStore()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const confirmationStore = useFollowUpConfirmationStore()
const discussionInboxStore = useInternalDiscussionInboxStore()
const globalSearchStore = useGlobalSearchStore()
const { urgentSummary, unhandledMentionCount } = storeToRefs(confirmationStore)
const { fetchUrgentSummary } = confirmationStore
const { redactedDialogOpen } = storeToRefs(discussionInboxStore)

const loading = ref(false)
const mentionsLoading = ref(false)
const isMobile = useMobileViewport()
const loadingMore = ref(false)
const loadError = ref<FeedbackError | null>(null)
const tasks = ref<FollowUpTaskItem[]>([])
const mentionItems = ref<DiscussionInboxItem[]>([])
const handlingMentionIds = ref<Set<string>>(new Set())

const selectedTaskId = ref<string | null>(null)
const selectedTask = ref<FollowUpTaskItem | null>(null)
const detailLoading = ref(false)
const detailError = ref<FeedbackError | null>(null)

const completeDialogOpen = ref(false)
const completingTask = ref<TodoCompleteTaskInput | null>(null)
const completeDialogInitialMode = ref<'activity' | 'internal_note' | null>(null)

const todoDialogOpen = ref(false)
const todoDialogMode = ref<'create' | 'edit'>('create')
const editingTodoTask = ref<FollowUpTaskItem | null>(null)
const convertTodoSeed = ref<ConvertTodoSeed>({
  lockedEntity: null,
  sourceQuote: null,
  sourceActivityId: null,
  sourceDiscussionPublicId: null,
  defaultTitle: null,
})

const activeLinkedSheet = ref<LinkedEntitySheetState | null>(null)
const transitioningTaskIds = ref<Set<string>>(new Set())
const activeCommandOptions = ref<Map<string, CommandRequestOptions>>(new Map())
const detailTriggerIndex = ref(-1)
const focusedDetailTrigger = ref<HTMLElement | null>(null)

const activeTab = ref<string>('open')
const pendingFeedFilter = ref<PendingFeedFilter>('all')
const businessTypeFilter = ref<BusinessTypeFilterValue>('all')
const search = ref('')

watch(activeTab, () => {
  search.value = ''
  if (activeTab.value !== 'open') {
    pendingFeedFilter.value = 'all'
  }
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
let latestMentionRequest = 0

const effectiveUnhandledMentionCount = computed<number>(() =>
  Math.max(unhandledMentionCount.value, mentionItems.value.length),
)

const openCombinedCount = computed<number>(() =>
  urgentSummary.value.open_total + effectiveUnhandledMentionCount.value,
)

const tabs = computed<TabItem[]>(() => [
  {
    key: 'open',
    label: '待处理',
    ...(openCombinedCount.value > 0 ? { badge: openCombinedCount.value } : {}),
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

const activeBusinessTypeLabel = computed<string>(() => {
  if (businessTypeFilter.value === 'all') return '业务类型'
  return getTodoBusinessTypeLabel(businessTypeFilter.value)
})

const fields: ListFieldDefinition[] = [
  {
    key: 'public_id',
    label: '业务 ID',
    type: 'text',
    export: true,
    summary: false,
  },
  {
    key: 'business_type',
    label: '业务类型 / 来源',
    type: 'enum',
    options: TODO_BUSINESS_TYPE_OPTIONS.map((item) => ({ value: item.value, label: item.label })),
    column: { width: '148px' },
    filter: true,
    sort: true,
    export: { key: 'business_type_label', label: '业务类型' },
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
    label: '事项内容',
    type: 'text',
    column: { width: '312px' },
    filter: true,
    sort: true,
    summary: { kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'linked_entity_type',
    label: '关联对象',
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
    export: { key: 'linked_entity_label', label: '关联对象' },
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'owner_id',
    label: '负责人',
    type: 'enum',
    column: { width: '148px' },
    filter: false,
    filterDisabledReason: '通过顶部页签（待处理 / 我派出的）切换归属视角',
    sort: true,
    export: { key: 'owner_name', label: '负责人' },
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
      { value: '已完成', label: '已完成' },
      { value: '已关闭', label: '已关闭' },
    ],
    column: false,
    filter: true,
    sort: true,
    export: true,
    summary: { kind: 'enum', defaultMetric: 'none' },
  },
  {
    key: 'tracking_time',
    label: '截止时效',
    type: 'date',
    column: { width: '120px' },
    filter: true,
    sort: true,
    summary: { apiKey: 'tracking_time', kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true },
  },
]

const projectedFields = projectListFieldCatalog(fields)
const filterFieldsRef = computed(() => projectedFields.filterFields)
const sortFieldsRef = computed(() => projectedFields.sortFields)

const mobileSummaryMetrics: readonly MobileSummaryMetricConfig[] = [
  { apiKey: 'tracking_time', label: '未填截止时效', metric: 'empty_count', unit: '条', warnWhenPositive: true },
]

function taskStatusForTab(tab: string): FollowUpTaskStatusFilter {
  if (isCustomFilterViewTab(tab)) return 'all'
  if (
    tab === 'all'
    || tab === 'open'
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
    search: search.value.trim() || null,
    customer_id: routeCustomerId.value ?? undefined,
    filters: businessTypeFilter.value !== 'all'
      ? [...effectiveFilters.value, { field: 'business_type', op: 'eq', value: businessTypeFilter.value }]
      : effectiveFilters.value,
  }),
})

const canExportFollowUpTasks = computed(() => permissionStore.hasPermission('follow_up_task:export'))

interface FollowUpTaskListExportContext {
  tab: FollowUpTaskExportTab
  business_type: FollowUpTaskBusinessType | undefined
  search: string | undefined
  filters: ListFilterCondition[]
  sorts: ListSortCondition[]
}

const currentFollowUpTaskListContext = (): FollowUpTaskListExportContext => ({
  tab: taskStatusForTab(activeTab.value),
  business_type: businessTypeFilter.value !== 'all' ? businessTypeFilter.value : undefined,
  search: search.value.trim() || undefined,
  filters: [...activeFilters.value],
  sorts: [...activeSorts.value],
})

const { exportFields: exportFollowUpTaskFields } = useDataTableExport({
  request: (exportColumns) => {
    const { tab, business_type, search: searchQuery, filters, sorts } = currentFollowUpTaskListContext()
    const payload: FollowUpTaskListExportPayload = { fields: exportColumns, tab, filters, sorts }
    if (business_type !== undefined) {
      payload.business_type = business_type
    }
    if (searchQuery !== undefined) {
      payload.search = searchQuery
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
  if (task.source_type === 'AUTO_RULE' || task.source_label === '自动化提醒') {
    return '系统触发'
  }
  if (task.creator_id !== '' && task.creator_id !== task.owner_id) {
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
  return maskedCustomer !== '' ? `脱敏摘要 · ${maskedCustomer}` : `脱敏摘要 · ${linked.entity_type_label}`
}

function getMentionSourcePillLabel(item: DiscussionInboxItem): string {
  if (item.source_kind === 'ACTIVITY_COMMENT' || item.source_kind === 'ACTIVITY_MENTION' || item.entity_type === 'CUSTOMER_ACTIVITY') {
    return '跟进评论'
  }
  if (item.entity_type === 'CONTRACT') return '合同讨论'
  if (item.entity_type === 'OPPORTUNITY') return '商机讨论'
  if (item.entity_type === 'DEAL_JOURNEY') return '旅程讨论'
  return '客户讨论'
}

function getMentionSourceSubline(item: DiscussionInboxItem): string {
  if (item.access_mode === 'redacted') return '脱敏直达 · 防泄密'
  if (item.source_kind === 'ACTIVITY_COMMENT' || item.entity_type === 'CUSTOMER_ACTIVITY') return '客户动态盖楼'
  if (item.source_kind === 'ACTIVITY_MENTION') return '跟进正文 @你'
  return `${item.entity_type_label}讨论`
}

const taskRows = computed<TrackingTaskRow[]>(() => tasks.value.map((task) => {
  const fallbackDescription = stripActivityMarkdownToPlainText(task.description)
  const cleanTitle = task.title.trim()
  const subline = cleanTitle.length > 0 && fallbackDescription.length > 0 && fallbackDescription !== cleanTitle
    ? fallbackDescription
    : (task.source_activity?.title?.trim() ?? '')
  const businessTypeDisplay = (task.business_type_label ?? '').trim() !== ''
    ? (task.business_type_label ?? '').trim()
    : getTodoBusinessTypeLabel(task.business_type)
  const sourceDisplay = (task.source_label ?? '').trim() !== ''
    ? (task.source_label ?? '').trim()
    : '手动派发'
  return {
    ...task,
    row_kind: 'task',
    business_type_display: businessTypeDisplay,
    source_display: sourceDisplay,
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
    status_label: statusLabel(task.status),
  }
}))

const mentionRows = computed<TrackingMentionRow[]>(() => {
  if (activeTab.value !== 'open') return []
  const q = search.value.trim().toLowerCase()
  const scopedCustomer = routeCustomerId.value
  return mentionItems.value
    .filter((item) => {
      if (scopedCustomer !== null) {
        const targetCustomer = item.open_target?.customer_public_id ?? null
        if (targetCustomer !== scopedCustomer) return false
      }
      if (!q) return true
      return (
        item.content_preview.toLowerCase().includes(q)
        || item.customer_name.toLowerCase().includes(q)
        || item.actor.name.toLowerCase().includes(q)
        || item.source_badge.toLowerCase().includes(q)
      )
    })
    .map((item) => {
      const sourcePill = getMentionSourcePillLabel(item)
      const isRedacted = item.access_mode === 'redacted'
      const actorDisplay = item.actor.role_label
        ? `${item.actor.name}（${item.actor.role_label}）`
        : item.actor.name
      const subline = isRedacted
        ? `你无原${item.entity_type_label}查看权，点击「脱敏回复」仅展示讨论正文与客户名`
        : `${item.source_badge ? `源于「${item.source_badge}」· ` : ''}原地回复后自动消项`
      return {
        row_kind: 'mention',
        public_id: `mention:${item.notification_public_id}`,
        mention: item,
        business_type: 'MENTION',
        business_type_display: `@我 · ${sourcePill}`,
        source_display: getMentionSourceSubline(item),
        tracking_content: `${item.actor.name} @你：${item.content_preview}`,
        tracking_subline: subline,
        linked_entity_type: item.entity_type,
        linked_entity_label: isRedacted ? `脱敏摘要 · ${item.customer_name}` : `客户 ${item.customer_name}`,
        customer_name: item.customer_name,
        product_name: '-',
        owner_id: String(item.actor.id),
        owner_name: actorDisplay,
        owner_avatar_url: item.actor.avatar_url ?? null,
        assignee_subline: `${formatDiscussionTime(item.created_time)} @你`,
        tracking_time: '待回复',
        tracking_time_tone: 'soon',
        status: 'OPEN',
        status_label: '待回复',
      }
    })
})

const unifiedRows = computed<UnifiedTrackingRow[]>(() => {
  if (activeTab.value !== 'open') return taskRows.value
  if (pendingFeedFilter.value === 'mentions') return mentionRows.value
  if (pendingFeedFilter.value === 'tasks') return taskRows.value
  if (businessTypeFilter.value !== 'all') return taskRows.value
  if (page.value > 1) return taskRows.value
  return [...mentionRows.value, ...taskRows.value]
})

const effectiveTotal = computed<number>(() => {
  if (activeTab.value !== 'open') return total.value
  if (pendingFeedFilter.value === 'mentions') return mentionRows.value.length
  if (pendingFeedFilter.value === 'tasks' || businessTypeFilter.value !== 'all') return total.value
  return total.value + mentionRows.value.length
})

const effectiveLoading = computed<boolean>(() => {
  if (activeTab.value === 'open' && pendingFeedFilter.value === 'mentions') {
    return mentionsLoading.value
  }
  return loading.value
})

const selectedLinkedEntity = computed(() => selectedTask.value?.linked_entity ?? null)
const selectedIsMaskedTodo = computed(
  () => selectedLinkedEntity.value !== null && !selectedLinkedEntity.value.can_view,
)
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
const trackingHeroFacts = computed<(string | null)[]>(() => {
  const task = selectedTask.value
  if (!task) return [detailLoading.value ? '正在加载待办详情' : '查看待办详情与关联信息']
  const customer = task.customer?.name?.trim()
  const businessType = (task.business_type_label ?? '').trim() !== ''
    ? (task.business_type_label ?? '').trim()
    : getTodoBusinessTypeLabel(task.business_type)
  const sourceLabel = task.source_label?.trim()
  return [
    customer !== undefined && customer !== '' ? customer : null,
    businessType,
    sourceLabel !== undefined && sourceLabel !== '' ? sourceLabel : null,
  ]
})

const trackingDueSubTone = (task: FollowUpTaskItem): DetailInfoTone | undefined => {
  const tone = getTrackingDueTone(task)
  if (tone === 'overdue') return 'danger'
  if (tone === 'today') return 'warning'
  if (tone === 'soon') return 'brand'
  return undefined
}

const trackingInfoItems = computed<DetailInfoItem[]>(() => {
  const task = selectedTask.value
  if (!task) return []
  const dueTime = formatDateTime(task.due_at)
  const dueLabel = task.status === 'OPEN' ? formatTrackingDueLabel(task) : ''
  return [
    {
      key: 'due',
      label: '截止时效',
      value: dueTime,
      sub: dueLabel !== '' && dueLabel !== dueTime ? dueLabel : undefined,
      subTone: trackingDueSubTone(task),
      tooltip: getTrackingDueTooltipRows(task).map((row) => `${row.label} ${row.value}`).join(' · '),
    },
    { key: 'status', label: '状态', value: statusLabel(task.status) },
    { key: 'owner', label: '负责人', value: formatTaskOwnerName(task) },
    { key: 'business_type', label: '业务类型', value: (task.business_type_label ?? '') !== '' ? (task.business_type_label ?? '') : getTodoBusinessTypeLabel(task.business_type) },
  ]
})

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
      value: statusLabel(task.status),
      icon: CircleDot,
      empty: false,
    },
    { key: 'due_at', label: '截止时效', value: formatDateTime(task.due_at), icon: Calendar, mono: true },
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

async function fetchMentions(): Promise<void> {
  const requestId = ++latestMentionRequest
  mentionsLoading.value = true
  try {
    const response = await internalDiscussionApi.listInbox('unread', 50, 0)
    if (requestId !== latestMentionRequest) return
    mentionItems.value = response.items
  } catch {
    if (requestId !== latestMentionRequest) return
    mentionItems.value = []
  } finally {
    if (requestId === latestMentionRequest) {
      mentionsLoading.value = false
    }
  }
}

async function fetchTasks(options?: { append?: boolean }): Promise<boolean> {
  const append = options?.append === true
  const requestId = ++latestTaskListRequest
  const status = taskStatusForTab(activeTab.value)
  const effectiveFilterList = status === 'all'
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
      owner_scope: 'mine',
      skip: (page.value - 1) * pageSize.value,
      limit: pageSize.value,
      ...(businessTypeFilter.value !== 'all' ? { business_type: businessTypeFilter.value } : {}),
      ...(search.value.trim() !== '' ? { search: search.value.trim() } : {}),
      ...(routeCustomerId.value !== null ? { customer_id: routeCustomerId.value } : {}),
      ...serializeListQuery({ filters: effectiveFilterList, sorts: activeSorts.value }),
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
  if (activeTab.value === 'open' && pendingFeedFilter.value === 'mentions') return
  page.value += 1
  void fetchTasks({ append: true })
}

async function refreshActiveView(): Promise<void> {
  void fetchUrgentSummary().catch(() => undefined)
  const jobs: Promise<unknown>[] = [fetchTasks()]
  if (activeTab.value === 'open') {
    jobs.push(fetchMentions())
  }
  await Promise.allSettled(jobs)
}

function resetConvertSeed(): void {
  convertTodoSeed.value = {
    lockedEntity: null,
    sourceQuote: null,
    sourceActivityId: null,
    sourceDiscussionPublicId: null,
    defaultTitle: null,
  }
}

function openCreateTodoDialog(): void {
  resetConvertSeed()
  todoDialogMode.value = 'create'
  editingTodoTask.value = null
  todoDialogOpen.value = true
}

function openEditTodoDialog(task: FollowUpTaskItem): void {
  resetConvertSeed()
  todoDialogMode.value = 'edit'
  editingTodoTask.value = task
  todoDialogOpen.value = true
}

function openConvertMentionToTodo(item: DiscussionInboxItem): void {
  const targetCustomerId = item.open_target?.customer_public_id ?? null
  const lockedEntity: TodoEntityOption | null = item.access_mode === 'full' && targetCustomerId !== null && targetCustomerId !== ''
    ? {
        entityType: 'CUSTOMER',
        entityId: targetCustomerId,
        label: item.customer_name,
        typeLabel: '客户',
      }
    : null
  convertTodoSeed.value = {
    lockedEntity,
    sourceQuote: {
      kindLabel: getMentionSourcePillLabel(item),
      snippet: item.content_preview,
    },
    sourceActivityId: item.source_activity_id ?? null,
    sourceDiscussionPublicId: item.discussion_public_id.startsWith('act_') ? null : item.discussion_public_id,
    defaultTitle: item.content_preview.slice(0, 60),
  }
  todoDialogMode.value = 'create'
  editingTodoTask.value = null
  todoDialogOpen.value = true
}

function openCompleteDialog(task: FollowUpTaskItem, initialMode: 'activity' | 'internal_note' | null = null): void {
  completingTask.value = task
  completeDialogInitialMode.value = initialMode
  completeDialogOpen.value = true
}

async function handleTodoCompleted(): Promise<void> {
  if (completingTask.value !== null && selectedTaskId.value === completingTask.value.public_id) {
    clearSelectedTask()
  }
  void listSummary.refresh({ force: true })
  await refreshActiveView()
}

async function handleTodoDialogSaved(saved: FollowUpTaskItem): Promise<void> {
  if (selectedTaskId.value === saved.public_id) {
    selectedTask.value = saved
  }
  await refreshActiveView()
}

async function handleOpenMentionReply(item: DiscussionInboxItem): Promise<void> {
  await discussionInboxStore.openInboxItem(item)
}

async function handleMarkMentionHandled(item: DiscussionInboxItem): Promise<void> {
  if (handlingMentionIds.value.has(item.notification_public_id)) return
  handlingMentionIds.value = new Set(handlingMentionIds.value).add(item.notification_public_id)
  try {
    await discussionInboxStore.markItemRead(item.notification_public_id)
    mentionItems.value = mentionItems.value.filter(
      (entry) => entry.notification_public_id !== item.notification_public_id,
    )
    void fetchUrgentSummary().catch(() => undefined)
    toast.success('已标为已处理')
  } finally {
    const next = new Set(handlingMentionIds.value)
    next.delete(item.notification_public_id)
    handlingMentionIds.value = next
  }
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

function handleLinkedEntityChipClick(row: UnifiedTrackingRow): void {
  if (row.row_kind === 'mention') {
    void handleOpenMentionReply(row.mention)
    return
  }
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

async function openDetail(row: UnifiedTrackingRow, index?: number): Promise<void> {
  if (row.row_kind === 'mention') {
    await handleOpenMentionReply(row.mention)
    return
  }
  const rowIndex = index ?? unifiedRows.value.findIndex((item) => item.public_id === row.public_id)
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

function getVisibleDetailTriggers(): HTMLElement[] {
  const desktopTriggers = Array.from(document.querySelectorAll<HTMLElement>(
    'table.data-table tbody tr.data-table-row',
  ))
  const desktopTable = document.querySelector<HTMLTableElement>('table.data-table')
  const desktopVisible = desktopTable === null
    || typeof window === 'undefined'
    || window.getComputedStyle(desktopTable).display !== 'none'
  if (desktopVisible && desktopTriggers.length > 0) return desktopTriggers
  return Array.from(document.querySelectorAll<HTMLElement>(
    '.data-table-mobile-list .data-table-mobile-detail-trigger',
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

async function cancelTask(task: FollowUpTaskItem): Promise<void> {
  if (transitioningTaskIds.value.has(task.public_id)) return
  const confirmed = await confirmDialog('确认关闭这条待办吗？', '确认关闭')
  if (!confirmed) return

  transitioningTaskIds.value = new Set(transitioningTaskIds.value).add(task.public_id)
  try {
    const response = await executeTaskTransition(
      task,
      { action: 'cancel', reason: 'manual_cancel' },
      '关闭待办',
    )
    if (response === null) return
    if (selectedTaskId.value === task.public_id) {
      clearSelectedTask()
    }
    void fetchUrgentSummary().catch(() => undefined)
    const refreshed = await fetchTasks()
    const finalState = statusLabel(response.task.status)
    toast.success('已关闭', {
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

const primaryActions = (row: UnifiedTrackingRow): ActionConfig[] => {
  if (row.row_kind === 'mention') {
    const isRedacted = row.mention.access_mode === 'redacted'
    return [
      {
        id: isRedacted ? 'redacted-reply' : 'reply-mention',
        label: isRedacted ? '脱敏回复' : '去回复',
        desktopPrimary: true,
        resultType: 'entity-created',
        icon: MessageSquareReply,
        handler: () => void handleOpenMentionReply(row.mention),
      },
    ]
  }
  const operable = row.status === 'OPEN' && row.can_operate !== false
  if (!operable) return []
  if (shouldDefaultToActivityCompletion(row)) {
    return [
      {
        id: 'complete-with-activity',
        label: '完成并记跟进',
        desktopPrimary: true,
        risk: 'state-transition',
        resultType: 'status-changed',
        handler: () => openCompleteDialog(row, 'activity'),
      },
    ]
  }
  return [
    {
      id: 'complete-internal',
      label: '完成',
      desktopPrimary: true,
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: Check,
      handler: () => openCompleteDialog(row, 'internal_note'),
    },
  ]
}

const secondaryActions = (row: UnifiedTrackingRow): ActionConfig[] => {
  if (row.row_kind === 'mention') {
    const handling = handlingMentionIds.value.has(row.mention.notification_public_id)
    return [
      {
        id: 'convert-to-todo',
        label: '转待办',
        resultType: 'entity-created',
        icon: ListPlus,
        handler: () => openConvertMentionToTodo(row.mention),
      },
      {
        id: 'mark-handled',
        label: '已处理',
        risk: 'state-transition',
        resultType: 'status-changed',
        icon: CheckCheck,
        disabled: handling,
        disabledReason: handling ? '处理中' : undefined,
        handler: () => void handleMarkMentionHandled(row.mention),
      },
    ]
  }

  const operable = isTaskEditable(row)
  if (!operable) return []
  const defaultsToActivity = shouldDefaultToActivityCompletion(row)
  const actions: ActionConfig[] = []

  if (row.can_create_activity_on_customer === true && !defaultsToActivity) {
    actions.push({
      id: 'complete-with-activity',
      label: '完成并记跟进',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: Plus,
      handler: () => openCompleteDialog(row, 'activity'),
    })
  }
  if (defaultsToActivity) {
    actions.push({
      id: 'complete-only',
      label: '仅标记完成',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: CheckCircle2,
      handler: () => openCompleteDialog(row, 'internal_note'),
    })
  }
  actions.push(
    {
      id: 'edit',
      label: '编辑 / 改派 / 改期',
      risk: 'state-transition',
      resultType: 'status-changed',
      icon: Pencil,
      handler: () => openEditTodoDialog(row),
    },
    {
      id: 'cancel',
      label: '关闭待办',
      risk: 'destructive',
      resultType: 'status-changed',
      icon: XCircle,
      destructive: true,
      disabled: transitioningTaskIds.value.has(row.public_id),
      disabledReason: transitioningTaskIds.value.has(row.public_id) ? '处理中' : undefined,
      handler: () => void cancelTask(row),
    },
  )
  return actions
}

const getRowActions = (row: UnifiedTrackingRow): TableRowActionSet => ({
  primaryActions: primaryActions(row),
  secondaryActions: secondaryActions(row),
})

function statusLabel(status: string): string {
  if (status === 'COMPLETED') return '已完成'
  if (status === 'CANCELLED') return '已关闭'
  return '待处理'
}

function trackingStatusKey(status: string): 'success' | 'inactive' | 'pending' {
  if (status === 'COMPLETED') return 'success'
  if (status === 'CANCELLED') return 'inactive'
  return 'pending'
}

function statusDotTone(status: string): MobileStatusTone {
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
  if (overdueDays > 0) return `逾期 ${overdueDays} 天`
  if (isSameDayDatetimeOverdue(task, date)) return `逾期 ${formatShortTime(date)}`

  const days = diffLocalDays(date)
  if (days === 0) return `今日 ${formatShortTime(date)}`
  if (days === 1) return `明天 ${formatShortTime(date)}`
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
    { label: '截止时效', value: formatDateTime(task.due_at) },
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

function selectBusinessTypeFilter(value: BusinessTypeFilterValue): void {
  businessTypeFilter.value = value
  if (value !== 'all' && pendingFeedFilter.value === 'mentions') {
    pendingFeedFilter.value = 'tasks'
  }
}

watch(businessTypeFilter, () => {
  page.value = 1
  void listSummary.refresh()
  void fetchTasks()
})

watch(pendingFeedFilter, (mode) => {
  if (mode === 'mentions') {
    businessTypeFilter.value = 'all'
    void fetchMentions()
  }
})

// 当独立脱敏回复浮层或全局客户详情抽屉关闭后，同步刷新 @我 列表与合并角标
watch(redactedDialogOpen, (isOpen, wasOpen) => {
  if (wasOpen && !isOpen && activeTab.value === 'open') {
    void refreshActiveView()
  }
})

watch(() => globalSearchStore.activeSheet, (sheet, prevSheet) => {
  if (prevSheet !== null && sheet === null && activeTab.value === 'open') {
    void refreshActiveView()
  }
})

onMounted(() => {
  void customFilterViews.loadCustomViews()
  void fetchUrgentSummary().catch(() => undefined)
  void listSummary.refresh()
  void fetchTasks()
  void fetchMentions()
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
      ariaLabel: '新建待办',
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

watch(unifiedRows, async () => {
  if (detailTriggerIndex.value >= 0) {
    detailTriggerIndex.value = Math.min(
      detailTriggerIndex.value,
      Math.max(unifiedRows.value.length - 1, 0),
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
    if (activeTab.value === 'open') {
      void fetchMentions()
    }
  }
})
</script>

<template>
  <div class="todo-hub-page flex min-h-0 flex-1 flex-col gap-space-3 p-[var(--page-padding)] max-sm:gap-space-2 max-sm:pt-space-2">
    <div v-if="routeCustomerId" class="flex items-center gap-space-3 text-body text-muted-foreground" role="status" data-testid="tracking-customer-scope">
      <span>仅显示客户「{{ routeCustomerName || '所选客户' }}」的待办</span>
      <Button variant="ghost" size="sm" @click="clearRouteCustomer">查看全部</Button>
    </div>

    <!-- 移动端分段切换（全部 / 待办 / @我）+ 急项摘要胶囊（对齐设计稿图 4） -->
    <div
      v-if="isMobile && activeTab === 'open'"
      class="flex flex-col gap-space-2"
      data-testid="todo-hub-mobile-summary"
    >
      <Tabs
        :model-value="pendingFeedFilter"
        class="w-full"
        @update:model-value="pendingFeedFilter = String($event) as PendingFeedFilter"
      >
        <TabsList
          aria-label="待处理类型切换"
          class="grid h-auto w-full grid-cols-3 gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-1"
        >
          <TabsTrigger
            value="all"
            class="min-h-[44px] rounded-pill border border-transparent bg-transparent px-2 py-0 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
          >
            全部 {{ openCombinedCount }}
          </TabsTrigger>
          <TabsTrigger
            value="tasks"
            class="min-h-[44px] rounded-pill border border-transparent bg-transparent px-2 py-0 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
          >
            待办 {{ urgentSummary.open_total }}
          </TabsTrigger>
          <TabsTrigger
            value="mentions"
            class="flex min-h-[44px] items-center justify-center gap-1 rounded-pill border border-transparent bg-transparent px-2 py-0 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
          >
            <span
              v-if="effectiveUnhandledMentionCount > 0"
              class="size-1.5 rounded-full bg-brand"
              aria-hidden="true"
            />
            @我 {{ effectiveUnhandledMentionCount }}
          </TabsTrigger>
        </TabsList>
      </Tabs>

      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex flex-wrap items-center gap-1.5">
          <span
            v-if="urgentSummary.overdue_count > 0"
            class="inline-flex items-center gap-1 rounded-full bg-danger/10 px-2.5 py-1 font-medium text-tone-danger tabular-nums"
          >
            <span class="size-1.5 rounded-full bg-danger-indicator" aria-hidden="true" />
            逾期 {{ urgentSummary.overdue_count }}
          </span>
          <span
            v-if="urgentSummary.due_today_count > 0"
            class="inline-flex items-center gap-1 rounded-full bg-warning/10 px-2.5 py-1 font-medium text-tone-warning tabular-nums"
          >
            <span class="size-1.5 rounded-full bg-warning-indicator" aria-hidden="true" />
            今日 {{ urgentSummary.due_today_count }}
          </span>
          <button
            v-if="effectiveUnhandledMentionCount > 0"
            type="button"
            class="inline-flex items-center gap-1 rounded-full bg-brand/10 px-2.5 py-1 font-medium text-brand tabular-nums"
            @click="pendingFeedFilter = pendingFeedFilter === 'mentions' ? 'all' : 'mentions'"
          >
            <span class="size-1.5 rounded-full bg-brand" aria-hidden="true" />
            @我 {{ effectiveUnhandledMentionCount }}
          </button>
        </div>

        <DropdownMenu v-if="pendingFeedFilter !== 'mentions'">
          <DropdownMenuTrigger as-child>
            <Button
              type="button"
              variant="outline"
              size="sm"
              class="h-control-sm gap-1 rounded-pill px-2.5 text-caption"
            >
              <span>{{ activeBusinessTypeLabel }}</span>
              <ChevronDown class="size-3.5 opacity-60" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem @select="selectBusinessTypeFilter('all')">
              全部业务类型
            </DropdownMenuItem>
            <DropdownMenuItem
              v-for="opt in TODO_BUSINESS_TYPE_OPTIONS"
              :key="opt.value"
              @select="selectBusinessTypeFilter(opt.value)"
            >
              {{ opt.label }}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>

    <DataTable
      :export-enabled="canExportFollowUpTasks"
      export-title="待办中心列表"
      :export-handler="exportFollowUpTaskFields"
      :fields="fields"
      :data="unifiedRows"
      :loading="effectiveLoading"
      :load-error="loadError"
      :page="page"
      :page-size="pageSize"
      :total="effectiveTotal"
      height="calc(100vh - 65px)"
      height-strategy="fill"
      scroll-mode="contained"
      compact-pagination
      row-key="public_id"
      row-interactive
      detail-column-key="tracking_content"
      :get-row-label="(row) => `${row.business_type_display} ${row.tracking_content || row.public_id}`"
      :get-row-actions="getRowActions"
      :empty-title="pendingFeedFilter === 'mentions' ? '暂无待回复 @我' : '暂无待办事项'"
      :empty-reason="search.trim() !== '' || effectiveFilters.length > 0 || businessTypeFilter !== 'all' || pendingFeedFilter !== 'all' || routeCustomerId !== null ? 'filtered' : 'no-data'"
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
      search-placeholder="搜索客户、单据、待办或 @我内容"
      :search-loading="effectiveLoading"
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
      @retry="refreshActiveView"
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

      <template #tableToolsBefore>
        <div v-if="!isMobile" class="flex items-center gap-2">
          <!-- 待处理页签：全部 / 待办事项 / @我 分段筛选 -->
          <Tabs
            v-if="activeTab === 'open'"
            :model-value="pendingFeedFilter"
            class="w-auto shrink-0"
            data-testid="todo-feed-switcher"
            @update:model-value="pendingFeedFilter = String($event) as PendingFeedFilter"
          >
            <TabsList
              aria-label="待处理筛选"
              class="h-control gap-0.5 rounded-pill bg-[var(--surface-segmented)] p-0.5"
            >
              <TabsTrigger
                value="all"
                class="h-control-sm whitespace-nowrap rounded-pill border border-transparent bg-transparent px-space-3 py-0 text-caption font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
              >
                全部
              </TabsTrigger>
              <TabsTrigger
                value="tasks"
                class="h-control-sm whitespace-nowrap rounded-pill border border-transparent bg-transparent px-space-3 py-0 text-caption font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
              >
                待办事项
              </TabsTrigger>
              <TabsTrigger
                value="mentions"
                class="flex h-control-sm items-center gap-1 whitespace-nowrap rounded-pill border border-transparent bg-transparent px-space-3 py-0 text-caption font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:border-hairline data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-1"
                data-testid="todo-feed-mentions-tab"
              >
                <span
                  v-if="effectiveUnhandledMentionCount > 0"
                  class="size-1.5 rounded-full bg-brand"
                  aria-hidden="true"
                />
                @我
                <span v-if="effectiveUnhandledMentionCount > 0" class="tabular-nums">
                  {{ effectiveUnhandledMentionCount }}
                </span>
              </TabsTrigger>
            </TabsList>
          </Tabs>

          <!-- 业务类型中性筛选下拉 -->
          <DropdownMenu v-if="pendingFeedFilter !== 'mentions'">
            <DropdownMenuTrigger as-child>
              <Button
                type="button"
                variant="outline"
                size="sm"
                class="h-control gap-1 rounded-pill px-3 text-caption font-medium"
                :class="businessTypeFilter !== 'all' ? 'border-foreground/30 bg-muted text-foreground' : 'text-foreground'"
                data-testid="todo-business-type-filter"
              >
                <span>{{ activeBusinessTypeLabel }}</span>
                <ChevronDown class="size-3.5 opacity-60" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" class="min-w-menu">
              <DropdownMenuItem
                :class="businessTypeFilter === 'all' ? 'font-semibold text-foreground' : ''"
                @select="selectBusinessTypeFilter('all')"
              >
                全部业务类型
              </DropdownMenuItem>
              <DropdownMenuItem
                v-for="opt in TODO_BUSINESS_TYPE_OPTIONS"
                :key="opt.value"
                :class="businessTypeFilter === opt.value ? 'font-semibold text-foreground' : ''"
                @select="selectBusinessTypeFilter(opt.value)"
              >
                {{ opt.label }}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </template>

      <template #tableTools>
        <Button
          v-if="!isMobile"
          type="button"
          class="h-control gap-space-1 px-space-4 text-control-sm font-medium shadow-1"
          data-testid="todo-hub-create-btn"
          @click="openCreateTodoDialog"
        >
          <Plus class="size-3.5" aria-hidden="true" />
          新建待办
        </Button>
      </template>

      <!-- 桌面端单行急项汇总条（对齐设计稿图 2） -->
      <template v-if="!isMobile && activeTab === 'open'" #subToolbar>
        <div
          class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-hairline bg-card px-3.5 py-2 text-caption"
          data-testid="todo-hub-summary-strip"
        >
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-semibold text-foreground tabular-nums">
              待处理 {{ openCombinedCount }} 项
            </span>
            <span class="text-muted-foreground tabular-nums">
              （待办 {{ urgentSummary.open_total }} · @我 {{ effectiveUnhandledMentionCount }}）
            </span>

            <span
              class="inline-flex items-center gap-1 rounded-pill bg-danger/10 px-2.5 py-0.5 font-medium text-tone-danger tabular-nums"
            >
              <span class="size-1.5 rounded-full bg-danger-indicator" aria-hidden="true" />
              已逾期 {{ urgentSummary.overdue_count }}
            </span>

            <span
              class="inline-flex items-center gap-1 rounded-pill bg-warning/10 px-2.5 py-0.5 font-medium text-tone-warning tabular-nums"
            >
              <span class="size-1.5 rounded-full bg-warning-indicator" aria-hidden="true" />
              今日到期 {{ urgentSummary.due_today_count }}
            </span>

            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-pill bg-brand/10 px-2.5 py-0.5 font-medium text-brand tabular-nums transition-colors hover:bg-brand/15"
              @click="pendingFeedFilter = pendingFeedFilter === 'mentions' ? 'all' : 'mentions'"
            >
              <span class="size-1.5 rounded-full bg-brand" aria-hidden="true" />
              待回复 @我 {{ effectiveUnhandledMentionCount }}
            </button>
          </div>
        </div>
      </template>

      <!-- 列 1：业务类型 / 来源（严禁彩虹色，待办为中性灰胶囊，@我为柔蓝胶囊） -->
      <template #cell-business_type="{ row }">
        <div class="flex min-w-0 max-w-full flex-col items-start gap-0.5">
          <span
            v-if="row.row_kind === 'mention'"
            class="inline-flex items-center gap-1 rounded-pill bg-brand/10 px-2 py-0.5 text-caption font-medium text-brand"
          >
            <span class="size-1.5 shrink-0 rounded-full bg-brand" aria-hidden="true" />
            {{ row.business_type_display }}
          </span>
          <span
            v-else
            class="inline-flex items-center rounded-pill bg-muted px-2 py-0.5 text-caption font-medium text-foreground"
          >
            {{ row.business_type_display }}
          </span>
          <span class="max-w-full truncate text-caption text-muted-foreground">
            {{ row.source_display }}
          </span>
        </div>
      </template>

      <!-- 列 2：事项内容（统一单轨待办 + @我） -->
      <template #cell-tracking_content="{ row }">
        <div class="flex min-w-0 flex-col gap-0.5">
          <Tooltip>
            <TooltipTrigger as-child>
              <button
                type="button"
                class="group flex min-w-0 max-w-full cursor-pointer flex-col gap-0.5 text-left focus-visible:rounded-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring/50"
                :aria-label="row.row_kind === 'mention' ? `打开讨论：${row.tracking_content}` : `查看待办详情：${row.tracking_content}`"
                @click.stop="openDetail(row)"
              >
                <span class="max-w-full truncate font-medium text-foreground underline-offset-2 group-hover:text-brand group-hover:underline group-focus-visible:text-brand group-focus-visible:underline">
                  {{ row.tracking_content }}
                </span>
                <span
                  v-if="row.tracking_subline"
                  class="max-w-full truncate text-caption text-muted-foreground"
                >
                  {{ row.tracking_subline }}
                </span>
              </button>
            </TooltipTrigger>
            <TooltipContent side="top" class="max-w-sm whitespace-pre-wrap">
              <div class="font-medium">{{ row.tracking_content }}</div>
              <div v-if="row.tracking_subline" class="mt-1 text-caption opacity-90">
                {{ row.tracking_subline }}
              </div>
            </TooltipContent>
          </Tooltip>
        </div>
      </template>

      <!-- 列 3：关联对象 -->
      <template #cell-linked_entity_type="{ row }">
        <div v-if="row.row_kind === 'mention'" class="flex min-w-0 flex-col items-start gap-1">
          <button
            type="button"
            class="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-pill border px-2.5 py-0.5 text-left text-caption font-medium transition-colors"
            :class="
              row.mention.access_mode === 'redacted'
                ? 'border-warning/30 bg-warning/10 text-tone-warning hover:bg-warning/15'
                : 'border-border bg-card text-foreground hover:border-brand/40 hover:text-brand'
            "
            :data-testid="`mention-entity-chip-${row.mention.notification_public_id}`"
            @click.stop="handleLinkedEntityChipClick(row)"
          >
            <Lock
              v-if="row.mention.access_mode === 'redacted'"
              class="size-3 shrink-0"
              aria-hidden="true"
            />
            <span
              v-else
              class="shrink-0 text-muted-foreground"
            >
              客户
            </span>
            <span class="min-w-0 truncate">
              {{ row.mention.access_mode === 'redacted' ? `脱敏摘要 · ${row.mention.customer_name}` : row.mention.customer_name }}
            </span>
          </button>
        </div>

        <div v-else class="flex min-w-0 flex-col items-start gap-1">
          <button
            type="button"
            class="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-pill border px-2.5 py-0.5 text-left text-caption transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring/50"
            :class="
              row.linked_entity && !row.linked_entity.can_view
                ? 'border-warning/30 bg-warning/10 text-tone-warning hover:bg-warning/15'
                : row.linked_entity?.can_view && !row.linked_entity.entity_deleted
                  ? 'border-border bg-card text-foreground hover:border-brand/40 hover:text-brand'
                  : 'border-border bg-muted/60 text-muted-foreground'
            "
            :data-testid="`todo-entity-chip-${row.public_id}`"
            @click.stop="handleLinkedEntityChipClick(row)"
          >
            <Lock
              v-if="row.linked_entity && !row.linked_entity.can_view"
              class="size-3 shrink-0"
              aria-hidden="true"
            />
            <span
              v-else
              class="shrink-0 text-muted-foreground"
            >
              {{ row.linked_entity?.entity_type_label || '客户' }}
            </span>
            <span class="min-w-0 truncate font-medium">
              {{
                row.linked_entity && !row.linked_entity.can_view
                  ? `脱敏摘要 · ${row.linked_entity.customer_name || row.linked_entity.display_label}`
                  : (row.linked_entity?.display_label || row.customer_name)
              }}
            </span>
          </button>
          <span
            v-if="row.linked_entity?.entity_status_warning"
            class="inline-flex min-w-0 max-w-full items-center gap-1 truncate text-caption text-tone-warning"
          >
            <AlertTriangle class="size-3 shrink-0" aria-hidden="true" />
            <span class="min-w-0 truncate">{{ row.linked_entity.entity_status_warning }}</span>
          </span>
        </div>
      </template>

      <!-- 列 4：负责人 / 发起人 -->
      <template #cell-owner_id="{ row }">
        <div class="flex min-w-0 items-center gap-2">
          <PersonAvatar
            :name="row.row_kind === 'mention' ? row.mention.actor.name : row.owner_name"
            :avatar-url="row.row_kind === 'mention' ? row.owner_avatar_url : row.owner_info?.avatar_url"
            :seed="row.row_kind === 'mention' ? row.owner_id : (row.owner_info?.id ?? row.owner_id)"
            :show-name="false"
          />
          <div class="min-w-0">
            <div class="truncate text-sm font-medium text-foreground">{{ row.owner_name }}</div>
            <div class="truncate text-caption text-muted-foreground">{{ row.assignee_subline }}</div>
          </div>
        </div>
      </template>

      <!-- 列 5：截止时效 -->
      <template #cell-tracking_time="{ row }">
        <span
          v-if="row.row_kind === 'mention'"
          class="inline-flex items-center text-caption font-medium text-brand"
        >
          待回复
        </span>
        <HoverInfo v-else side="top" align="start" content-class="tracking-time-hover-card">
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

      <!-- 移动端 20px 无描边卡片（对齐设计稿图 4） -->
      <template #mobile-card="{ row }">
        <div v-if="row.row_kind === 'mention'" class="flex flex-col gap-2">
          <div class="flex items-center justify-between gap-2">
            <span class="inline-flex items-center gap-1 rounded-pill bg-brand/10 px-2.5 py-0.5 text-caption font-medium text-brand">
              <span class="size-1.5 rounded-full bg-brand" aria-hidden="true" />
              {{ row.business_type_display }}
            </span>
            <span class="shrink-0 text-caption text-muted-foreground tabular-nums">
              {{ formatDiscussionTime(row.mention.created_time) }}
            </span>
          </div>

          <div class="text-sm font-semibold leading-snug text-foreground">
            {{ row.tracking_content }}
          </div>

          <div class="flex items-center gap-1.5 text-caption text-muted-foreground">
            <Lock
              v-if="row.mention.access_mode === 'redacted'"
              class="size-3 shrink-0 text-tone-warning"
              aria-hidden="true"
            />
            <span class="truncate">
              {{
                row.mention.access_mode === 'redacted'
                  ? `脱敏摘要 · ${row.mention.customer_name}（不露金额）`
                  : `${row.mention.customer_name} · 回复后自动消项`
              }}
            </span>
          </div>
        </div>

        <div v-else class="flex flex-col gap-2">
          <div class="flex items-center justify-between gap-2">
            <span class="inline-flex items-center rounded-pill bg-muted px-2.5 py-0.5 text-caption font-medium text-foreground">
              {{ row.business_type_display }}
            </span>
            <span
              v-if="row.status === 'OPEN'"
              class="tracking-time-badge tabular-nums"
              :class="`tracking-time-badge--${row.tracking_time_tone}`"
            >
              {{ row.tracking_time }}
            </span>
            <MobileStatusDot
              v-else
              class="shrink-0"
              :label="row.status_label"
              :tone="statusDotTone(row.status)"
            />
          </div>

          <div class="text-sm font-semibold leading-snug text-foreground">
            {{ row.tracking_content }}
          </div>

          <div class="flex items-center gap-1.5 text-caption text-muted-foreground">
            <Lock
              v-if="row.linked_entity && !row.linked_entity.can_view"
              class="size-3 shrink-0 text-tone-warning"
              aria-hidden="true"
            />
            <span class="truncate">
              {{
                row.linked_entity && !row.linked_entity.can_view
                  ? `脱敏摘要 · ${row.linked_entity.customer_name || row.linked_entity.display_label}（不露金额）`
                  : `${row.linked_entity_label} · ${row.assignee_subline}`
              }}
            </span>
          </div>
        </div>
      </template>

      <template #mobile-actions="{ row }">
        <div
          v-if="row.row_kind === 'mention'"
          class="flex w-full items-center gap-2"
          @click.stop
        >
          <Button
            type="button"
            variant="secondary"
            class="min-h-[44px] flex-1 rounded-xl bg-brand/10 font-medium text-brand hover:bg-brand/15"
            @click="handleOpenMentionReply(row.mention)"
          >
            {{ row.mention.access_mode === 'redacted' ? '脱敏回复' : '去回复' }}
          </Button>
          <Button
            type="button"
            variant="outline"
            class="min-h-[44px] rounded-xl px-3 text-xs"
            @click="openConvertMentionToTodo(row.mention)"
          >
            转待办
          </Button>
          <Button
            type="button"
            variant="outline"
            class="min-h-[44px] rounded-xl px-3 text-xs"
            :disabled="handlingMentionIds.has(row.mention.notification_public_id)"
            @click="handleMarkMentionHandled(row.mention)"
          >
            已处理
          </Button>
        </div>

        <div
          v-else-if="row.status === 'OPEN' && row.can_operate !== false"
          class="flex w-full items-center gap-2"
          @click.stop
        >
          <template v-if="shouldDefaultToActivityCompletion(row)">
            <Button
              type="button"
              class="min-h-[44px] flex-1 rounded-xl font-medium"
              @click="openCompleteDialog(row, 'activity')"
            >
              完成并记跟进
            </Button>
            <Button
              type="button"
              variant="outline"
              class="min-h-[44px] rounded-xl px-3.5 text-xs"
              @click="openCompleteDialog(row, 'internal_note')"
            >
              仅完成
            </Button>
          </template>
          <template v-else>
            <Button
              type="button"
              class="min-h-[44px] flex-1 rounded-xl font-medium"
              @click="openCompleteDialog(row, 'internal_note')"
            >
              <Check class="size-4" aria-hidden="true" />
              完成
            </Button>
            <Button
              type="button"
              variant="outline"
              class="min-h-[44px] rounded-xl px-3.5 text-xs"
              @click="openEditTodoDialog(row)"
            >
              编辑
            </Button>
          </template>
        </div>
      </template>
    </DataTable>

    <!-- 待办详情抽屉 -->
    <DetailSheetSurface
      :open="selectedTaskId !== null"
      title="待办详情"
      @update:open="handleTrackingSheetOpenChange"
      @closed="handleTrackingSheetClosed"
    >
      <MobileDetailBar
        title="待办详情"
        @back="selectedTaskId = null"
      />

      <DetailSheetBar close-label="关闭待办详情" @close="handleTrackingSheetOpenChange(false)" />

      <DetailSheetHead>
        <DetailHero
          :title="trackingHeroTitle"
          :initial="selectedTaskInitial"
          :facts="trackingHeroFacts"
        >
          <template v-if="selectedTask" #badge>
            <StatusBadge
              type="generic"
              :status="trackingStatusKey(selectedTask.status)"
              :label="statusLabel(selectedTask.status)"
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
            <DetailInfoStrip v-if="!isMobile" :items="trackingInfoItems">
              <template #value-status>
                <StatusBadge
                  type="generic"
                  :status="trackingStatusKey(selectedTask.status)"
                  :label="statusLabel(selectedTask.status)"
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
              <!-- 关联对象卡 -->
              <component
                :is="isMobile ? 'section' : DetailGroup"
                v-if="selectedLinkedEntity"
                v-bind="isMobile ? { class: 'mobile-detail-card overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: '关联对象' }"
                data-testid="todo-detail-linked-entity"
              >
                <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                  <h3 class="m-0 text-body font-semibold text-foreground">关联对象</h3>
                </header>
                <div :class="isMobile ? 'flex flex-col gap-space-3 p-space-4' : 'flex flex-col gap-space-3'">
                  <div
                    class="flex flex-wrap items-center justify-between gap-2"
                    :class="isMobile ? 'rounded-md bg-surface-inset px-space-3 py-space-2' : 'py-space-1'"
                  >
                    <div class="flex min-w-0 items-center gap-2">
                      <span class="shrink-0 rounded-pill bg-muted px-2 py-0.5 text-caption font-medium text-muted-foreground">
                        {{ selectedLinkedEntity.entity_type_label }}
                      </span>
                      <span class="truncate text-body font-medium text-foreground">
                        {{ selectedLinkedEntity.display_label }}
                      </span>
                    </div>
                    <Button
                      v-if="selectedLinkedEntity.can_view && !selectedLinkedEntity.entity_deleted"
                      type="button"
                      variant="outline"
                      size="sm"
                      class="h-control-sm gap-1 text-caption"
                      @click="selectedTask && openLinkedEntitySheet(selectedTask)"
                    >
                      <ExternalLink class="size-3.5" aria-hidden="true" />
                      查看原单据
                    </Button>
                  </div>

                  <div
                    v-if="selectedIsMaskedTodo"
                    class="tone-surface flex items-start gap-2 rounded-md px-space-3 py-space-2 text-caption"
                    data-tone="warning"
                    data-testid="todo-detail-masked-notice"
                  >
                    <ShieldAlert class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <span>
                      您当前无权查看此{{ selectedLinkedEntity.entity_type_label }}明细（已隐藏单据编号与金额），可直接在此完成待办或联系派发人。
                    </span>
                  </div>

                  <div
                    v-if="selectedLinkedEntity.entity_status_warning"
                    class="tone-surface flex items-start gap-2 rounded-md px-space-3 py-space-2 text-caption"
                    data-tone="warning"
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
                v-bind="isMobile ? { class: 'mobile-detail-card min-w-0 overflow-hidden rounded-lg border border-hairline bg-card shadow-1' } : { title: '待办内容' }"
              >
                <header v-if="isMobile" class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                  <h3 class="m-0 text-body font-semibold text-foreground">待办内容</h3>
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
                  <div
                    v-if="selectedTask.completion_note"
                    class="mt-space-2 rounded-lg bg-[var(--surface-inset)] px-3 py-2 text-caption text-muted-foreground"
                  >
                    <span class="font-medium text-foreground">完成备注：</span>
                    {{ selectedTask.completion_note }}
                  </div>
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
                    :status="trackingStatusKey(selectedTask.status)"
                    :label="item.value != null ? String(item.value) : undefined"
                  />
                </template>
              </MobileAttributeCard>

              <!-- 来源跟进 -->
              <component
                :is="isMobile ? MobileAttributeCard : DetailGroup"
                v-if="selectedSourceBody"
                title="来源跟进"
                v-bind="isMobile ? { items: selectedSourceMobileItems, hideProgress: true, disableCollapse: true } : {}"
              >
                <template #[sourceBodySlot]>
                  <div class="tracking-mobile-source-summary" data-testid="tracking-detail-source-body">
                    <ActivityMarkdownContent :content="selectedSourceBody" :collapsible="false" />
                  </div>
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
        v-if="selectedTask && isTaskEditable(selectedTask)"
        class="mobile-detail-sheet-footer flex flex-row flex-wrap items-center justify-between gap-space-2 border-t border-border px-space-6 py-space-4 sm:gap-x-space-2"
      >
        <div class="flex flex-wrap items-center gap-space-2">
          <Button
            variant="outline"
            :disabled="transitioningTaskIds.has(selectedTask.public_id)"
            @click="cancelTask(selectedTask)"
          >
            <Ban class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
            关闭待办
          </Button>
        </div>
        <div class="ml-auto flex flex-wrap items-center gap-space-2">
          <Button
            variant="outline"
            @click="openEditTodoDialog(selectedTask)"
          >
            <Pencil class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
            编辑 / 改派
          </Button>
          <Button
            data-testid="todo-detail-complete-btn"
            @click="openCompleteDialog(selectedTask, shouldDefaultToActivityCompletion(selectedTask) ? 'activity' : 'internal_note')"
          >
            <Check class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
            {{ shouldDefaultToActivityCompletion(selectedTask) ? '完成并记跟进' : '完成待办' }}
          </Button>
        </div>
      </DetailSheetFooter>
    </DetailSheetSurface>

    <!-- 7 类单据原地右侧抽屉 -->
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

    <!-- 新建 / 编辑 / 转待办弹窗 -->
    <CollaborationTodoCreateDialog
      v-model:open="todoDialogOpen"
      :mode="todoDialogMode"
      :task="editingTodoTask"
      :locked-entity="convertTodoSeed.lockedEntity"
      :source-quote="convertTodoSeed.sourceQuote"
      :source-activity-id="convertTodoSeed.sourceActivityId"
      :source-discussion-public-id="convertTodoSeed.sourceDiscussionPublicId"
      :default-title="convertTodoSeed.defaultTitle"
      :elevated="selectedTaskId !== null"
      @saved="handleTodoDialogSaved"
    />

    <!-- 完成待办双路径闭环弹窗（桌面 Dialog md 560px / 移动 26px 底抽） -->
    <TodoCompleteDialog
      v-model:open="completeDialogOpen"
      :task="completingTask"
      :initial-mode="completeDialogInitialMode"
      :elevated="selectedTaskId !== null"
      @completed="handleTodoCompleted"
    />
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
  border-radius: var(--radius-pill);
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
