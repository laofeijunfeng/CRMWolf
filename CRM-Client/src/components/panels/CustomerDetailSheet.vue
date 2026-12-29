<script setup lang="ts">
/**
 * CustomerDetailSheet.vue - 客户详情抽屉组件
 *
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 宽度：75%（w-3/4 Tailwind 内置 class）
 *
 * 导航：使用 ContextTabs（Segmented Control 模式）放在 Header
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  DetailFieldTable,
  DetailHero,
  DetailInfoStrip,
  DetailSheetAddMenu,
  DetailRecordMeta,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetSkeleton,
  MobileDetailBar,
  DetailSplitSheet,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import { useDetailSplitFocus, leafSplitShape, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import DetailSheetSurface from '@/components/ui/detail-sheet/DetailSheetSurface.vue'
import AskAssistantButton from '@/components/agent/AskAssistantButton.vue'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { ContextTabs, PersonAvatar, RefreshProgressBar } from '@/components/crmwolf'
import ApprovalSourceFooter from '@/components/ApprovalSourceFooter.vue'
import ApprovalSourceHeader from '@/components/ApprovalSourceHeader.vue'

// Panels
import CustomerTimelinePanel from '@/components/panels/CustomerTimelinePanel.vue'
import ContactsPanel from '@/components/panels/ContactsPanel.vue'
import CustomerRelationsPanel from '@/components/panels/CustomerRelationsPanel.vue'
import CustomerTradePartiesPanel from '@/components/panels/CustomerTradePartiesPanel.vue'
import DealJourneysPanel from '@/components/panels/DealJourneysPanel.vue'
import TradePartyDealJourneysPanel from '@/components/panels/TradePartyDealJourneysPanel.vue'
import InvoicesPanel from '@/components/panels/InvoicesPanel.vue'
import LicensePanel from '@/components/panels/LicensePanel.vue'
import CustomerLicensesPanel from '@/components/panels/CustomerLicensesPanel.vue'
import CustomerMembersPanel from '@/components/panels/CustomerMembersPanel.vue'
import CustomerInvoiceTitlesPane from '@/components/panels/CustomerInvoiceTitlesPane.vue'
import CustomerTradePartiesPane from '@/components/panels/CustomerTradePartiesPane.vue'
import CustomerDeploymentsPane from '@/components/panels/CustomerDeploymentsPane.vue'
import CustomerRelationsPane from '@/components/panels/CustomerRelationsPane.vue'
import CustomerLicensesPane from '@/components/panels/CustomerLicensesPane.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import DiscussionCreateDialog from '@/components/discussions/DiscussionCreateDialog.vue'
import CollaborationTodoCreateDialog from '@/components/todo/CollaborationTodoCreateDialog.vue'
import type { TodoEntityOption } from '@/components/todo/todoUtils'
import CollaborationNoteCard from '@/components/notes/CollaborationNoteCard.vue'
import CollaborationNoteSplitPane from '@/components/notes/CollaborationNoteSplitPane.vue'
import CollaborationNoteHeaderBar from '@/components/notes/CollaborationNoteHeaderBar.vue'
import type { CollaborationNotePaneHeaderRef } from '@/components/notes/noteFormat'
import CollaborationNoteModal from '@/components/notes/CollaborationNoteModal.vue'

// Dialogs
import FollowUpFormDialog from '@/components/dialogs/FollowUpFormDialog.vue'
import CustomerFormDialog from '@/components/dialogs/CustomerFormDialog.vue'
import ContactFormDialog from '@/components/dialogs/ContactFormDialog.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import InvoiceTitleFormDialog from '@/components/dialogs/InvoiceTitleFormDialog.vue'
import DeploymentInfoFormDialog from '@/components/dialogs/DeploymentInfoFormDialog.vue'
import CustomerRelationDialog from '@/components/dialogs/CustomerRelationDialog.vue'
import CustomerTradePartyDialog from '@/components/dialogs/CustomerTradePartyDialog.vue'
import type { TradePartyResponse } from '@/api/customer'

import {
  AlertCircle,
  AlertTriangle,
  Box,
  Briefcase,
  ListFilter,
  MoreHorizontal,
  Building2,
  ChevronRight,
  FolderOpen,
  Compass,
  Contact,
  Link2,
  ListChecks,
  MapPin,
  MessageSquare,
  MessagesSquare,
  Plus,
  ReceiptText,
  RefreshCw,
  Server,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  User,
  UserPlus,
  UserRound,
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { formatProductIntentName } from '@/utils/productIntent'
import customerApi, { type CustomerDetailResponse, type ContactResponse, type CustomerMemberAccessLevel, type CustomerMemberResponse, type CustomerRelationResponse } from '@/api/customer'
import { getAcquisitionSourceDisplayName } from '@/schemas/acquisition-source'
import { formatCompactCurrency } from '@/utils/format'
import {
  formatProductNames,
  isPermanentLicense,
  licenseDisplayStatus,
  licenseProductName,
  type CustomerDetailLicenseItem
} from '@/utils/licenseStatus'
import { confirmDialog, confirmDiscardChanges } from '@/utils/confirmDialog'
import { formatRelatedCustomerLicenseText, getEntityChangeNewEntityRelations } from '@/utils/customerRelation'
import customerActivityApi from '@/api/customerActivity'
import { dealJourneyApi, type BusinessJourneyListItem, type DealJourney } from '@/api/dealJourney'
import { opportunityApi, PurchaseType, type Opportunity } from '@/api/opportunity'
import invoiceApi, { type InvoiceTitleListResponse, type InvoiceTitleResponse } from '@/api/invoice'
import deploymentApi, { type DeploymentInfoResponse } from '@/api/deployment'
import { followUpTaskApi } from '@/api/followUpTask'
import {
  collaborationNoteApi,
  type CollaborationNoteResponse,
} from '@/api/collaborationNote'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'
import { reportRecentViewSilently } from '@/stores/globalSearch'
import { hasCustomerRight, type CustomerRight } from '@/utils/customerRights'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import type { CustomerTimelineActivityItem } from '@/api/customerTimeline'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import { askAssistantRoute, stashContextRecord } from '@/components/agent/askAssistantRoute'
import type { DetailContextNode } from '@/types/detailContext'
import { useCustomerTimeline, type CustomerTimelineFetchResult } from '@/composables/useCustomerTimeline'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeTile,
  type MobileAttributeItem,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import CustomerInfoEntryList from '@/components/panels/CustomerInfoEntryList.vue'
import type { CustomerInfoEntry, CustomerInfoEntryKey } from '@/components/panels/customerInfoEntry'
import CustomerContactsPane from '@/components/panels/CustomerContactsPane.vue'
import FieldHelpTip from '@/components/crmwolf/FieldHelpTip.vue'
import CustomerTimelineReader from '@/components/panels/CustomerTimelineReader.vue'

// ==================== Props & Emits ====================
type CustomerDetailPanel = 'customer-info' | 'followup' | 'journeys'
type CustomerDetailPanelTarget = CustomerDetailPanel | 'opportunities' | 'collaboration'

interface Props {
  customerId: string | null
  targetOpportunityId?: string | null
  targetJourneyId?: string | null
  targetPanel?: CustomerDetailPanelTarget | null
  /** 从列表悬停卡「查看全部」进入时停在授权卡 */
  targetSection?: 'licenses' | null
  /** 从全站跟进内容检索打开时定位并高亮目标活动 */
  targetActivityId?: number | null
  /** 从内部讨论直达（@提醒或 URL discussionId）打开时切到「客户动态」并高亮定位 */
  targetDiscussionId?: string | null
  visible: boolean
  elevated?: boolean
  embedded?: boolean
  /** 从审批详情下钻时传入：只读查看客户信息，并显示来源审批与返回入口 */
  sourceApproval?: ApprovalSourceContext | null
}

const props = withDefaults(defineProps<Props>(), {
  targetOpportunityId: null,
  targetJourneyId: null,
  targetPanel: null,
  targetSection: null,
  targetActivityId: null,
  targetDiscussionId: null,
  embedded: false,
  sourceApproval: null,
})
const emit = defineEmits<{
  'update:visible': [value: boolean]
  'refresh': []
  'view-customer': [customerId: string]
  'back': []
}>()

/** 审批来源模式：仅展示客户信息，隐藏所有变更与跳转入口 */
const isSourceMode = computed(() => props.sourceApproval !== null)

const userStore = useUserStore()
const permissionStore = usePermissionStore()
const router = useRouter()

// ==================== State ====================
const loading = ref(false)  // TODO: Task 3 - 加载客户详情数据时使用
const detailError = ref<FeedbackError | null>(null)
const activePanel = ref('customer-info')  // Sidebar 导航切换

const searchHighlightedActivityId = ref<string | null>(null)
const openTodoCount = ref(0)
// ==================== Dialog States ====================
const customerEditDialogOpen = ref(false)
const followUpDialogOpen = ref(false)
const discussionCreateDialogOpen = ref(false)
const todoCreateDialogOpen = ref(false)
/** 客户动态 inline composer holds an unsaved draft; it unmounts on tab switch, journey drill-down and close. */
const quickInputDirty = ref(false)
const contactDialogOpen = ref(false)
const opportunityDialogOpen = ref(false)
const copySourceOpportunity = ref<Opportunity | null>(null)
/** 从授权卡「发起续费」打开新建商机：预填产品和续购类型 */
const renewalPrefill = ref<{ productPublicId: string } | null>(null)
const invoiceTitleDialogOpen = ref(false)
const deploymentDialogOpen = ref(false)
const relationDialogOpen = ref(false)
const tradePartyDialogOpen = ref(false)

// ==================== Edit States ====================
const editingContact = ref<ContactResponse | null>(null)
const editingInvoiceTitle = ref<InvoiceTitleResponse | null>(null)
const editingRelation = ref<CustomerRelationResponse | null>(null)

// ==================== Detail Sheet States (Task 6) ====================
const selectedJourneyId = ref<string | null>(null)
const highlightedJourneyId = ref<string | null>(null)
const restoreFocusJourneyId = ref<string | null>(null)

// ==================== Data Loading State ====================
const customer = ref<CustomerDetailResponse | null>(null)
const licensesAnchor = ref<HTMLElement | null>(null)
const timeline = useCustomerTimeline()
const journeys = ref<DealJourney[]>([])
/** 替这家客户签约的旅程：属于别的客户，只读展示，不计入页签数字。 */
const tradePartyJourneys = ref<BusinessJourneyListItem[]>([])
const findJourney = (journeyId: string): DealJourney | BusinessJourneyListItem | undefined =>
  journeys.value.find(item => item.public_id === journeyId)
  ?? tradePartyJourneys.value.find(item => item.public_id === journeyId)
/**
 * 打开替签旅程时定格它：之后列表刷新（例如商机换了交易主体）不影响已打开详情的
 * 标题、客户上下文与账务权限。自有旅程为 null，按当前客户取。
 */
const selectedTradePartyJourney = ref<BusinessJourneyListItem | null>(null)
const selectedJourney = computed(() => (
  selectedJourneyId.value === null
    ? null
    : findJourney(selectedJourneyId.value) ?? selectedTradePartyJourney.value
))
const selectedJourneyCustomerId = computed(() => selectedTradePartyJourney.value?.customer_id ?? props.customerId ?? '')
const selectedJourneyCustomerName = computed(() => (
  selectedTradePartyJourney.value?.customer_name ?? customer.value?.account_name
))
watch(selectedJourneyId, (journeyId) => {
  if (journeyId === null) selectedTradePartyJourney.value = null
})
const invoiceTitles = ref<InvoiceTitleResponse[]>([])
const deployments = ref<DeploymentInfoResponse[]>([])
const customerMembers = ref<CustomerMemberResponse[]>([])
/** 最近一次成功加载成员列表的客户 (public id)；旅程宿主只对这一个客户下「是 / 不是成员」的结论 (CRM-302) */
const customerMembersLoadedFor = ref<string | null>(null)
const customerRelations = ref<CustomerRelationResponse[]>([])
const customerTradeParties = ref<TradePartyResponse[]>([])
const entityChangeNewEntities = computed(() => getEntityChangeNewEntityRelations(customerRelations.value))
type CustomerDetailPanelKey =
  | 'followUps'
  | 'journeys'
  | 'invoiceTitles'
  | 'deployments'
  | 'customerMembers'
  | 'customerRelations'
  | 'customerTradeParties'
  | 'tradePartyJourneys'
const panelErrors = ref<Partial<Record<CustomerDetailPanelKey, FeedbackError | undefined>>>({})
const panelLoading = ref<Record<CustomerDetailPanelKey, boolean>>({
  followUps: false,
  journeys: false,
  invoiceTitles: false,
  deployments: false,
  customerMembers: false,
  customerRelations: false,
  customerTradeParties: false,
  tradePartyJourneys: false,
})
const CUSTOMER_DETAIL_PANELS: CustomerDetailPanelKey[] = [
  'followUps',
  'journeys',
  'invoiceTitles',
  'deployments',
  'customerMembers',
  'customerRelations',
  'customerTradeParties',
  'tradePartyJourneys',
]
const panelRequestIds: Record<CustomerDetailPanelKey, number> = {
  followUps: 0,
  journeys: 0,
  invoiceTitles: 0,
  deployments: 0,
  customerMembers: 0,
  customerRelations: 0,
  customerTradeParties: 0,
  tradePartyJourneys: 0,
}
let latestLoadRequestId = 0
let followUpPollingTimer: number | null = null
const FOLLOW_UP_POLL_INTERVAL_MS = 3000
const FOLLOW_UP_POLL_MAX_ATTEMPTS = 20
const retryingActivityIds = ref<number[]>([])

const scheduleFollowUpPolling = (customerId: string, attempt = 0): void => {
  clearFollowUpPollingTimer()
  if (
    !props.visible ||
    props.customerId !== customerId ||
    attempt >= FOLLOW_UP_POLL_MAX_ATTEMPTS ||
    !timeline.hasPendingActivity.value
  ) {
    return
  }
  followUpPollingTimer = window.setTimeout(async () => {
    followUpPollingTimer = null
    if (!props.visible || props.customerId !== customerId) return
    try {
      const result = await timeline.fetchFirstPage(customerId)
      if (!props.visible || props.customerId !== customerId) return
      timeline.applyFirstPage(result, 'merge')
    } catch {
      // Ignore transient poll errors; next tick or manual refresh will recover
    }
    scheduleFollowUpPolling(customerId, attempt + 1)
  }, FOLLOW_UP_POLL_INTERVAL_MS)
}

let customerNoteRefreshTimer: number | null = null

const clearFollowUpPollingTimer = (): void => {
  if (followUpPollingTimer !== null) {
    window.clearTimeout(followUpPollingTimer)
    followUpPollingTimer = null
  }
  if (customerNoteRefreshTimer !== null) {
    window.clearTimeout(customerNoteRefreshTimer)
    customerNoteRefreshTimer = null
  }
}

// ==================== Navigation Tabs ====================
interface NavTabItem {
  key: string
  label: string
  count?: number
  badge?: number
}

const customerNote = ref<CollaborationNoteResponse | null>(null)
const customerNoteLoading = ref(false)
const customerNoteError = ref<string | null>(null)
let customerNoteRequestId = 0
let openTodoCountRequestId = 0

const loadCustomerNote = async (customerPublicId?: string): Promise<void> => {
  const targetId = customerPublicId ?? customer.value?.public_id
  if (targetId === undefined || targetId === '') return
  const reqId = ++customerNoteRequestId
  customerNoteLoading.value = true
  customerNoteError.value = null
  try {
    const resp = await collaborationNoteApi.get({
      entityType: 'CUSTOMER',
      entityId: targetId,
    })
    if (reqId !== customerNoteRequestId) return
    customerNote.value = resp
  } catch {
    if (reqId !== customerNoteRequestId) return
    customerNoteError.value = '加载客户长期笔记失败'
  } finally {
    if (reqId === customerNoteRequestId) {
      customerNoteLoading.value = false
    }
  }
}

const loadOpenTodoCount = async (customerPublicId?: string): Promise<void> => {
  const targetId = customerPublicId ?? customer.value?.public_id
  if (targetId === undefined || targetId === '' || isSourceMode.value) {
    openTodoCount.value = 0
    return
  }
  const reqId = ++openTodoCountRequestId
  try {
    const resp = await followUpTaskApi.list({
      owner_scope: 'customer',
      customer_id: targetId,
      status: 'open',
      task_kind: 'all',
      limit: 1,
    })
    if (reqId !== openTodoCountRequestId) return
    openTodoCount.value = resp.total
  } catch {
    // 静默预取待办角标失败不阻断客户详情展示
  }
}

const navTabs = computed<NavTabItem[]>(() => [
  { key: 'customer-info', label: '客户信息' },
  {
    key: 'followup',
    label: '客户动态',
    count: timeline.unfilteredTotal.value,
    ...(openTodoCount.value > 0 ? { badge: openTodoCount.value } : {}),
  },
  { key: 'journeys', label: '业务旅程', count: journeys.value.length },
])
const handleCreateOpportunity = (): void => {
  if (!canCreateOpportunityForCustomer.value) {
    toast.error('你没有在该客户下新建商机的权限')
    return
  }
  copySourceOpportunity.value = null
  renewalPrefill.value = null
  opportunityDialogOpen.value = true
}

/** 「发起续费」只预填并打开新建商机，提交后才创建。 */
const handleRenewLicense = (license: CustomerDetailLicenseItem): void => {
  if (!canCreateOpportunityForCustomer.value) {
    toast.error('你没有在该客户下新建商机的权限')
    return
  }
  const productPublicId = license.product_public_id ?? ''
  if (productPublicId === '') return
  copySourceOpportunity.value = null
  renewalPrefill.value = { productPublicId }
  opportunityDialogOpen.value = true
}

const handleCopyJourney = async (journey: DealJourney): Promise<void> => {
  if (!canCreateOpportunityForCustomer.value || journey.primary_opportunity === null) return
  try {
    copySourceOpportunity.value = await opportunityApi.getOpportunity(journey.primary_opportunity.public_id)
    renewalPrefill.value = null
    opportunityDialogOpen.value = true
  } catch (error) {
    handleApiError(error, '获取商机详情')
  }
}

const handleOpportunityDialogOpenChange = (open: boolean): void => {
  opportunityDialogOpen.value = open
  if (!open) renewalPrefill.value = null
  if (!open) {
    copySourceOpportunity.value = null
  }
}

const handleCreateContact = (): void => {
  if (!canCreateContact.value) {
    toast.error('你没有在该客户下新建联系人的权限')
    return
  }
  contactDialogOpen.value = true
}

const handleCreateInvoiceTitle = (): void => {
  if (!canCreateInvoiceTitle.value) {
    toast.error('你没有在该客户下新建发票抬头的权限')
    return
  }
  invoiceTitleDialogOpen.value = true
}

const handleCreateFollowUp = (): void => {
  if (!canCreateActivity.value) {
    toast.error('你没有在该客户下添加跟进的权限')
    return
  }
  followUpDialogOpen.value = true
}

const handleEdit = (): void => {
  if (!canEditCurrentCustomer.value) {
    toast.error('你没有编辑该客户的权限')
    return
  }
  customerEditDialogOpen.value = true
}

// ==================== v2 并排：右栏焦点 ====================
/** 右栏正在显示的东西；null = 单抽屉客户页 */
type CustomerFocus =
  | { kind: 'journey'; journeyId: string }
  | { kind: 'list'; panel: CustomerInfoEntryKey }
  | { kind: 'reader' }
  | {
      kind: 'note'
      entityType: 'CUSTOMER'
      entityId: string
      initialNote: CollaborationNoteResponse | null
      initialShowHistory?: boolean
    }
const isMobile = useMobileViewport()
const splitHostRef = ref<(SplitFocusHost & { guardClose?: () => Promise<boolean> }) | null>(null)
const notePaneRef = ref<CollaborationNotePaneHeaderRef | null>(null)
const noteModalOpen = ref(false)
const noteModalTarget = ref<{
  entityType: 'CUSTOMER'
  entityId: string
  initialNote: CollaborationNoteResponse | null
  initialShowHistory?: boolean
} | null>(null)
const customerLabel = (): string => {
  const accountName = customer.value?.account_name?.trim()
  return accountName === undefined || accountName === '' ? '客户详情' : accountName
}
/**
 * 一级打开 › 二级并排 › 三级下钻：客户页是一级（留作左栏目录），入口行 / 旅程 / 阅读 / 协作笔记是二级（右栏），
 * 旅程里的记录是三级（右栏下钻）。路径：旅程 = 客户 › 旅程 › 记录名；清单 / 阅读 / 笔记抬头只有自己那一段。
 */
const split = useDetailSplitFocus<CustomerFocus>({
  disabled: () => isSourceMode.value,
  shape: (current) => {
    if (current.kind === 'journey') return stackSplitShape(customerLabel(), splitHostRef.value)
    if (current.kind === 'list') {
      const count = focusListCount(current.panel)
      const title = CUSTOMER_INFO_PANEL_TITLES[current.panel]
      return leafSplitShape(null, count === null ? title : `${title} · ${count}`)
    }
    if (current.kind === 'note') {
      return leafSplitShape(null, '客户长期笔记')
    }
    return leafSplitShape(null, '客户动态')
  },
  onClose: () => timelinePanelRef.value?.closeReading(),
})
const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack: handleSplitBack, handleNavigate: handleSplitNavigate } = split

const isCustomerNoteActiveInSplit = computed(
  () => splitMode.value !== 'single' && focus.value?.kind === 'note' && focus.value.entityType === 'CUSTOMER',
)
/** 不还原焦点地清掉右栏（换客户、重置本地导航） */
const resetFocus = (): void => {
  focus.value = null
}

const resetLocalNavigation = (): void => {
  activePanel.value = 'customer-info'
  selectedJourneyId.value = null
  highlightedJourneyId.value = null
  restoreFocusJourneyId.value = null
  noteModalOpen.value = false
  noteModalTarget.value = null
  resetFocus()
}

const setActivePanel = (panel: string): void => {
  activePanel.value = panel
  selectedJourneyId.value = null
  highlightedJourneyId.value = null
  restoreFocusJourneyId.value = null
  resetFocus()
}

const confirmDropQuickInputDraft = async (kind: 'close' | 'leave'): Promise<boolean> => {
  if (quickInputDirty.value && !(await confirmDiscardChanges(kind))) return false
  if (focus.value?.kind === 'note' && notePaneRef.value !== null) {
    if (!(await notePaneRef.value.guardDiscard(kind))) return false
  }
  if (focus.value?.kind === 'journey' && splitHostRef.value?.guardClose) {
    if (!(await splitHostRef.value.guardClose())) return false
  }
  return true
}

const handleGuardedSplitBack = async (): Promise<void> => {
  if (focus.value?.kind === 'note' && notePaneRef.value !== null) {
    if (!(await notePaneRef.value.guardDiscard('close'))) return
  }
  if (focus.value?.kind === 'journey' && splitHostRef.value?.guardClose) {
    if (!(await splitHostRef.value.guardClose())) return
  }
  await handleSplitBack()
}

const handleGuardedSplitNavigate = async (index: number): Promise<void> => {
  if (focus.value?.kind === 'note' && notePaneRef.value !== null) {
    if (!(await notePaneRef.value.guardDiscard('leave'))) return
  }
  if (focus.value?.kind === 'journey' && splitHostRef.value?.guardClose) {
    if (!(await splitHostRef.value.guardClose())) return
  }
  await handleSplitNavigate(index)
}

const handleGuardedSplitEscape = (event: KeyboardEvent): void => {
  if (splitMode.value === 'single') return
  event.preventDefault()
  void handleGuardedSplitBack()
}

const handleOpenCustomerNote = async (options?: { showHistory?: boolean }): Promise<void> => {
  const targetId = customer.value?.public_id
  if (targetId === undefined || targetId === '') return
  const showHistory = options?.showHistory === true
  if (focus.value?.kind === 'note' && focus.value.entityType === 'CUSTOMER') {
    if (showHistory) {
      notePaneRef.value?.openHistory()
    }
    return
  }
  if (!(await confirmDropQuickInputDraft('leave'))) return
  const snapshot = customerNote.value
  if (isMobile.value || isSourceMode.value) {
    noteModalTarget.value = {
      entityType: 'CUSTOMER',
      entityId: targetId,
      initialNote: snapshot,
      initialShowHistory: showHistory,
    }
    noteModalOpen.value = true
    return
  }
  openFocus({
    kind: 'note',
    entityType: 'CUSTOMER',
    entityId: targetId,
    initialNote: snapshot,
    initialShowHistory: showHistory,
  })
}

const handleCustomerNoteUpdated = (updated: CollaborationNoteResponse): void => {
  customerNote.value = updated
}

const handleCollaborationNoteSaved = (): void => {
  void loadCustomerNote()
}

const handleTabChange = async (panel: string): Promise<void> => {
  if (panel === activePanel.value || !(await confirmDropQuickInputDraft('leave'))) return
  setActivePanel(panel)
}

const handleSurfaceOpenChange = async (open: boolean): Promise<void> => {
  if (!open && !(await confirmDropQuickInputDraft('close'))) return
  emit('update:visible', open)
}

const handleTimelineViewJourney = async (journeyId: string): Promise<void> => {
  if (!(await confirmDropQuickInputDraft('leave'))) return
  handleViewJourney(journeyId)
}

// ==================== Helper Functions ====================
const formatDate = (dateStr: string | null | undefined): string => {
  if (dateStr === undefined || dateStr === null || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const currentCustomerMember = computed(() => {
  const currentUserId = String(userStore.userInfo?.id ?? '')
  if (currentUserId === '') return undefined
  return customerMembers.value.find(member => member.user_id === currentUserId)
})

const canUseCustomerRight = (right: CustomerRight): boolean => {
  if (isSourceMode.value || !customer.value) return false
  return hasCustomerRight(right, {
    hasPermission: permissionStore.hasPermission,
    isOwner: customer.value.owner_id === String(userStore.userInfo?.id),
    memberLevel: currentCustomerMember.value?.access_level
  })
}

const canManageCustomerMembers = computed(() => canUseCustomerRight('member'))
const canEditCurrentCustomer = computed(() => canUseCustomerRight('profile'))
const canManageContacts = computed(() => canUseCustomerRight('contact'))
const canEditCustomerBilling = computed(() => canUseCustomerRight('billing'))

/**
 * 旅程宿主拿当前用户在本客户的协作成员级别判合同只读 (CRM-302)。
 * 本客户的成员列表加载成功过就给值或 null (已确认不是成员), 同一客户重载期间沿用上一次的结论, 不让旅程闪回;
 * 没加载成功过、替其他客户签约的旅程都给 undefined, 交回旅程组件自己解析, 避免把「还不知道」当成「不是成员」。
 */
const journeyHostCustomerMemberLevel = computed<CustomerMemberAccessLevel | null | undefined>(() => {
  if (selectedTradePartyJourney.value !== null || props.customerId === null) return undefined
  if (customerMembersLoadedFor.value !== props.customerId) return undefined
  return currentCustomerMember.value?.access_level ?? null
})
const canCreateActivity = computed(() => canUseCustomerRight('followUp'))

const canCreateContact = computed(() => canManageContacts.value)
const canEditContact = computed(() => canManageContacts.value)
const canDeleteContact = computed(() => canManageContacts.value)
const canSetPrimaryContact = computed(() => canManageContacts.value)
const canViewInvoices = computed(() => permissionStore.hasAnyPermission(['invoice:view:all', 'invoice:view:own']))
const canCreateInvoiceTitle = computed(() =>
  canEditCustomerBilling.value && permissionStore.hasPermission('invoice:title:create')
)
const canEditInvoiceTitle = computed(() =>
  canEditCustomerBilling.value && permissionStore.hasPermission('invoice:title:edit')
)
const hasMobileFooterAction = computed(() => {
  if (activePanel.value === 'customer-info') {
    return canEditCurrentCustomer.value || canCreateActivity.value
  }
  if (activePanel.value === 'followup') {
    return canCreateActivity.value
  }
  if (activePanel.value === 'journeys') {
    return canCreateOpportunityForCustomer.value
  }
  return false
})
const hasDesktopFooterAction = computed(() => canEditCurrentCustomer.value)
const canDeleteInvoiceTitle = computed(() =>
  canEditCustomerBilling.value && permissionStore.hasPermission('invoice:title:delete')
)
const canSetDefaultInvoiceTitle = computed(() =>
  canEditCustomerBilling.value && permissionStore.hasPermission('invoice:title:set_default')
)
const canCreateDeployment = computed(() => canEditCustomerBilling.value)
const canDeleteDeployment = computed(() => canEditCustomerBilling.value)
const canCreateOpportunityForCustomer = computed(() => {
  if (isSourceMode.value || !customer.value) return false
  return permissionStore.hasPermission('opportunity:create')
})
const canAddCustomerMember = computed(() =>
  !isSourceMode.value && (canManageCustomerMembers.value || customerMembers.value.some(member => member.can_manage))
)

// 移动端顶栏唯一 `+`：高频 2 格 + 5 行权限门控
const customerMembersPanelRef = ref<{
  openCreate: () => Promise<void>
  openEdit: (member: CustomerMemberResponse) => Promise<void>
  removeMember: (member: CustomerMemberResponse) => Promise<void>
} | null>(null)
const mobileTodoEntityOptions = computed<TodoEntityOption[]>(() => {
  if (!customer.value) return []
  const base: TodoEntityOption = {
    entityType: 'CUSTOMER',
    entityId: customer.value.public_id,
    label: customer.value.account_name,
    typeLabel: '客户',
  }
  return [
    base,
    ...journeys.value.map((journey): TodoEntityOption => ({
      entityType: 'DEAL_JOURNEY',
      entityId: journey.public_id,
      label: journey.name,
      typeLabel: '旅程',
    })),
  ]
})

const mobileAddItems = computed<DetailSheetAddMenuItem[]>(() => [
  { id: 'follow-up', label: '对外跟进 · 可附带待办', icon: MessageSquare, featured: true, tone: 'info', visible: canCreateActivity.value },
  { id: 'internal-discussion', label: '内部讨论 · 仅内部', icon: MessagesSquare, featured: true, tone: 'neutral', visible: !isSourceMode.value && Boolean(customer.value) },
  { id: 'collaboration-todo', label: '待办事项 · 可派同事', icon: ListChecks, featured: true, tone: 'success', visible: !isSourceMode.value && Boolean(customer.value) },
  { id: 'opportunity', label: '商机', icon: Briefcase, tone: 'success', visible: canCreateOpportunityForCustomer.value },
  { id: 'contact', label: '联系人', icon: Contact, tone: 'info', visible: canCreateContact.value },
  { id: 'relation', label: '关联客户', icon: Link2, tone: 'neutral', visible: canEditCurrentCustomer.value },
  { id: 'trade-party', label: '交易主体', icon: Building2, tone: 'neutral', visible: canEditCurrentCustomer.value },
  { id: 'invoice-title', label: '开票信息', icon: ReceiptText, tone: 'warning', visible: canViewInvoices.value && canCreateInvoiceTitle.value },
  { id: 'deployment', label: '部署环境', icon: Server, tone: 'success', visible: canCreateDeployment.value },
  { id: 'member', label: '团队成员', icon: UserPlus, tone: 'neutral', visible: canAddCustomerMember.value },
])

const openMobileTimelineComposer = async (mode: 'activity' | 'discussion' | 'todo'): Promise<void> => {
  setActivePanel('followup')
  await nextTick()
  if (timelinePanelRef.value !== null) {
    await timelinePanelRef.value.openQuickComposer(mode)
    return
  }
  if (mode === 'activity') handleCreateFollowUp()
  else if (mode === 'discussion') discussionCreateDialogOpen.value = true
  else todoCreateDialogOpen.value = true
}

const handleMobileAddSelect = async (id: string): Promise<void> => {
  switch (id) {
    case 'follow-up': await openMobileTimelineComposer('activity'); break
    case 'internal-discussion': await openMobileTimelineComposer('discussion'); break
    case 'collaboration-todo': await openMobileTimelineComposer('todo'); break
    case 'opportunity': handleCreateOpportunity(); break
    case 'contact': handleCreateContact(); break
    case 'relation': handleCreateRelation(); break
    case 'trade-party': handleCreateTradeParty(); break
    case 'invoice-title': handleCreateInvoiceTitle(); break
    case 'deployment': handleCreateDeployment(); break
    case 'member':
      // 成员弹窗归属面板内部；面板仅在「客户信息」Tab 渲染
      activePanel.value = 'customer-info'
      await nextTick()
      await customerMembersPanelRef.value?.openCreate()
      break
  }
}

const handleCustomerTodoChanged = async (): Promise<void> => {
  if (timelinePanelRef.value !== null) {
    await timelinePanelRef.value.refreshTodos()
  } else if (customer.value) {
    await loadOpenTodoCount(customer.value.public_id)
  }
  emit('refresh')
}

const handleMobileDiscussionCreated = async (): Promise<void> => {
  if (props.customerId !== null) {
    const refreshed = await retryPanel('followUps', { switchActivePanel: false })
    warnIfCustomerDetailRefreshFailed(refreshed, '客户动态刷新')
  }
  emit('refresh')
}

/** 带着当前客户进助手：本次会话默认带着它问答（写入入口只认客户）。 */
const askAssistant = (): void => {
  const current = customer.value
  if (current === null) return
  stashContextRecord({ kind: 'customer', id: current.public_id, name: current.account_name })
  void router.push(askAssistantRoute({ kind: 'customer', id: current.public_id }))
}

// ==================== Data Loading ====================
const setPanelError = (panel: CustomerDetailPanelKey, error: FeedbackError | null): void => {
  const nextErrors = { ...panelErrors.value }
  if (error === null) {
    nextErrors[panel] = undefined
  } else {
    nextErrors[panel] = error
  }
  panelErrors.value = nextErrors
}

const setPanelLoading = (panel: CustomerDetailPanelKey, value: boolean): void => {
  panelLoading.value = { ...panelLoading.value, [panel]: value }
}

const isCustomerRefreshing = computed<boolean>(() => {
  if (loading.value && customer.value !== null) return true
  if (activePanel.value === 'customer-info') {
    return (
      (panelLoading.value.invoiceTitles && invoiceTitles.value.length > 0) ||
      (panelLoading.value.deployments && deployments.value.length > 0) ||
      (panelLoading.value.customerMembers && customerMembers.value.length > 0)
    )
  }
  if (activePanel.value === 'followup') return panelLoading.value.followUps && timeline.items.value.length > 0
  if (activePanel.value === 'journeys') {
    return (
      (panelLoading.value.journeys && journeys.value.length > 0) ||
      (panelLoading.value.tradePartyJourneys && tradePartyJourneys.value.length > 0)
    )
  }
  return false
})

const runPanelRequest = async <T>(
  panel: CustomerDetailPanelKey,
  context: string,
  request: () => Promise<T>,
  apply: (value: T) => void,
): Promise<boolean> => {
  const requestId = panelRequestIds[panel] + 1
  panelRequestIds[panel] = requestId
  setPanelLoading(panel, true)
  setPanelError(panel, null)

  try {
    const value = await request()
    if (requestId !== panelRequestIds[panel]) return false
    apply(value)
    return true
  } catch (error) {
    if (requestId !== panelRequestIds[panel]) return false
    setPanelError(panel, toFeedbackError(error, context))
    return false
  } finally {
    if (requestId === panelRequestIds[panel]) {
      setPanelLoading(panel, false)
    }
  }
}

const loadAllData = async (customerId: string): Promise<boolean> => {
  const loadRequestId = latestLoadRequestId + 1
  latestLoadRequestId = loadRequestId
  panelErrors.value = {}
  detailError.value = null
  loading.value = true
  const panelLoadSnapshot = { ...panelRequestIds }
  CUSTOMER_DETAIL_PANELS.forEach((panel) => {
    panelRequestIds[panel] += 1
    panelLoadSnapshot[panel] = panelRequestIds[panel]
    setPanelLoading(panel, true)
  })
  const isCurrentPanelLoad = (panel: CustomerDetailPanelKey): boolean =>
    panelRequestIds[panel] === panelLoadSnapshot[panel]

  try {
    const readPanel = <T>(
      result: PromiseSettledResult<T>,
      panel: CustomerDetailPanelKey,
      context: string,
      fallback: T,
    ): T => {
      if (!isCurrentPanelLoad(panel)) return fallback
      if (result.status === 'fulfilled') return result.value
      setPanelError(panel, toFeedbackError(result.reason, context))
      return fallback
    }

    const [
      customerDetailResult,
      followUpsResult,
      journeysResult,
      tradePartyJourneysResult,
      invoiceTitlesResult,
      deploymentsResult,
      customerMembersResult,
      customerRelationsResult,
      customerTradePartiesResult,
    ] = await Promise.allSettled([
      customerApi.getCustomerDetail(customerId),
      timeline.fetchFirstPage(customerId),
      dealJourneyApi.listByCustomer(customerId),
      dealJourneyApi.listTradePartyByCustomer(customerId),
      canViewInvoices.value
        ? invoiceApi.getInvoiceTitles(customerId)
        : Promise.resolve<InvoiceTitleListResponse>({ invoice_titles: [] }),
      deploymentApi.list(customerId),
      customerApi.getCustomerMembers(customerId),
      customerApi.getCustomerRelations(customerId),
      customerApi.getCustomerTradeParties(customerId),
    ])

    if (customerDetailResult.status === 'rejected') {
      detailError.value = toFeedbackError(customerDetailResult.reason, '客户详情')
      return false
    }

    if (loadRequestId !== latestLoadRequestId) return false

    customer.value = customerDetailResult.value
    if (!props.embedded && props.sourceApproval === null) {
      reportRecentViewSilently('customer', customerDetailResult.value.public_id)
    }
    customerNote.value = null
    void loadCustomerNote(customerDetailResult.value.public_id)
    void loadOpenTodoCount(customerDetailResult.value.public_id)
    if (props.targetSection === 'licenses') {
      await nextTick()
      licensesAnchor.value?.scrollIntoView({ block: 'start' })
    }
    const panelLoadSucceeded: Record<CustomerDetailPanelKey, boolean> = {
      followUps: followUpsResult.status === 'fulfilled' && isCurrentPanelLoad('followUps'),
      journeys: journeysResult.status === 'fulfilled' && isCurrentPanelLoad('journeys'),
      tradePartyJourneys: tradePartyJourneysResult.status === 'fulfilled' && isCurrentPanelLoad('tradePartyJourneys'),
      invoiceTitles: invoiceTitlesResult.status === 'fulfilled' && isCurrentPanelLoad('invoiceTitles'),
      deployments: deploymentsResult.status === 'fulfilled' && isCurrentPanelLoad('deployments'),
      customerMembers: customerMembersResult.status === 'fulfilled' && isCurrentPanelLoad('customerMembers'),
      customerRelations: customerRelationsResult.status === 'fulfilled' && isCurrentPanelLoad('customerRelations'),
      customerTradeParties: customerTradePartiesResult.status === 'fulfilled' && isCurrentPanelLoad('customerTradeParties'),
    }
    const followUpsData = readPanel<CustomerTimelineFetchResult | null>(followUpsResult, 'followUps', '客户动态', null)
    const journeysData = readPanel(journeysResult, 'journeys', '业务旅程', journeys.value)
    const tradePartyJourneysData = readPanel(tradePartyJourneysResult, 'tradePartyJourneys', '替其他客户签约的业务旅程', tradePartyJourneys.value)
    const invoiceTitlesData = readPanel(invoiceTitlesResult, 'invoiceTitles', '发票抬头', { invoice_titles: invoiceTitles.value })
    const deploymentsData = readPanel(deploymentsResult, 'deployments', '部署信息', deployments.value)
    const customerMembersData = readPanel(customerMembersResult, 'customerMembers', '客户团队', customerMembers.value)
    const customerRelationsData = readPanel(customerRelationsResult, 'customerRelations', '关联客户', customerRelations.value)
    const customerTradePartiesData = readPanel(customerTradePartiesResult, 'customerTradeParties', '交易主体', customerTradeParties.value)
    if (isCurrentPanelLoad('followUps') && followUpsData !== null) timeline.applyFirstPage(followUpsData, 'merge')
    if (
      isCurrentPanelLoad('followUps') &&
      props.targetActivityId !== null &&
      props.targetActivityId !== undefined &&
      !isSourceMode.value
    ) {
      const activityDomId = `activity:${props.targetActivityId}`
      searchHighlightedActivityId.value = activityDomId
      setActivePanel('followup')
      await nextTick()
      const targetEl = document.querySelector<HTMLElement>(`[data-activity-id="${activityDomId}"]`)
      targetEl?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }
    if (isCurrentPanelLoad('journeys')) {
      journeys.value = journeysData
      if (navigationTargetPending && journeysResult.status === 'fulfilled') applyNavigationTarget(true)
    }
    if (isCurrentPanelLoad('tradePartyJourneys')) tradePartyJourneys.value = tradePartyJourneysData
    if (isCurrentPanelLoad('invoiceTitles')) invoiceTitles.value = invoiceTitlesData.invoice_titles ?? []
    if (isCurrentPanelLoad('deployments')) deployments.value = deploymentsData
    if (isCurrentPanelLoad('customerMembers')) {
      customerMembers.value = customerMembersData
      if (customerMembersResult.status === 'fulfilled') customerMembersLoadedFor.value = customerId
    }
    if (isCurrentPanelLoad('customerRelations')) customerRelations.value = customerRelationsData
    if (isCurrentPanelLoad('customerTradeParties')) customerTradeParties.value = customerTradePartiesData
    CUSTOMER_DETAIL_PANELS.forEach((panel) => {
      if (isCurrentPanelLoad(panel)) setPanelLoading(panel, false)
    })

    if (isCurrentPanelLoad('followUps')) {
      scheduleFollowUpPolling(customerId, 0)
    }
    return Object.values(panelLoadSucceeded).every(Boolean)
  } catch (error) {
    if (loadRequestId !== latestLoadRequestId) return false
    detailError.value = toFeedbackError(error, '客户详情')
    return false
  } finally {
    if (loadRequestId === latestLoadRequestId) {
      loading.value = false
      CUSTOMER_DETAIL_PANELS.forEach((panel) => {
        if (isCurrentPanelLoad(panel) && panelLoading.value[panel]) setPanelLoading(panel, false)
      })
    }
  }
}

/**
 * Allow the owning list page to refresh this customer when a sibling dialog
 * saves the same entity. The sheet keeps ownership of its panel read models.
 */
defineExpose({
  refresh: async (): Promise<boolean> => {
    if (props.customerId === null) return false
    return loadAllData(props.customerId)
  }
})

const retryPanel = async (
  panel: CustomerDetailPanelKey,
  options?: { switchActivePanel?: boolean },
): Promise<boolean> => {
  if (props.customerId === null) return false
  if (options?.switchActivePanel !== false) {
    activePanel.value = panel === 'followUps' ? 'followup'
      : panel === 'journeys' || panel === 'tradePartyJourneys' ? 'journeys'
        : 'customer-info'
  }
  const customerId = props.customerId
  switch (panel) {
    case 'followUps':
      return runPanelRequest(panel, '客户动态', () => timeline.fetchFirstPage(customerId), (data) => { timeline.applyFirstPage(data, 'replace') })
    case 'journeys':
      return runPanelRequest(panel, '业务旅程', () => dealJourneyApi.listByCustomer(customerId), (data) => {
        journeys.value = data
      })
    case 'tradePartyJourneys':
      return runPanelRequest(panel, '替其他客户签约的业务旅程', () => dealJourneyApi.listTradePartyByCustomer(customerId), (data) => {
        tradePartyJourneys.value = data
      })
    case 'invoiceTitles':
      return runPanelRequest(panel, '发票抬头', () => invoiceApi.getInvoiceTitles(customerId), (data) => { invoiceTitles.value = data.invoice_titles ?? [] })
    case 'deployments':
      return runPanelRequest(panel, '部署信息', () => deploymentApi.list(customerId), (data) => { deployments.value = data })
    case 'customerMembers':
      return runPanelRequest(panel, '客户团队', () => customerApi.getCustomerMembers(customerId), (data) => {
        customerMembers.value = data
        customerMembersLoadedFor.value = customerId
      })
    case 'customerRelations':
      return runPanelRequest(panel, '关联客户', () => customerApi.getCustomerRelations(customerId), (data) => { customerRelations.value = data })
    case 'customerTradeParties':
      return runPanelRequest(panel, '交易主体', () => customerApi.getCustomerTradeParties(customerId), (data) => { customerTradeParties.value = data })
  }
}

const refreshCustomerMembers = async (): Promise<void> => {
  const refreshed = await retryPanel('customerMembers')
  warnIfCustomerDetailRefreshFailed(refreshed, '客户团队操作')
  emit('refresh')
}

const handleDiscussionCollaboratorsGranted = async (): Promise<void> => {
  const refreshed = await retryPanel('customerMembers', { switchActivePanel: false })
  warnIfCustomerDetailRefreshFailed(refreshed, '客户团队操作')
  emit('refresh')
}

const handleCreateRelation = (): void => {
  if (!canEditCurrentCustomer.value) {
    toast.error('你没有编辑该客户关联关系的权限')
    return
  }
  editingRelation.value = null
  relationDialogOpen.value = true
}

const handleEditRelation = (relation: CustomerRelationResponse): void => {
  if (!canEditCurrentCustomer.value) {
    toast.error('你没有编辑该客户关联关系的权限')
    return
  }
  editingRelation.value = relation
  relationDialogOpen.value = true
}

const handleRelationDialogClose = (open: boolean): void => {
  relationDialogOpen.value = open
  if (!open) {
    editingRelation.value = null
  }
}

const handleRelationSuccess = async (): Promise<void> => {
  relationDialogOpen.value = false
  editingRelation.value = null
  const refreshed = await retryPanel('customerRelations')
  warnIfCustomerDetailRefreshFailed(refreshed, '关联客户更新')
  emit('refresh')
}

const handleDeleteRelation = async (relation: CustomerRelationResponse): Promise<void> => {
  if (!canEditCurrentCustomer.value || props.customerId === null) {
    toast.error('你没有解除该客户关联关系的权限')
    return
  }
  const confirmed = await confirmDialog(
    `确定解除与「${relation.related_customer.account_name}」的关联关系？解除后双方客户详情中的关联记录将同步移除。`,
    '解除关联',
    { variant: 'destructive', confirmText: '确认解除' },
  )
  if (!confirmed) return
  try {
    await customerApi.deleteCustomerRelation(props.customerId, relation.id)
    toast.success('关联关系已解除')
    const refreshed = await retryPanel('customerRelations')
    warnIfCustomerDetailRefreshFailed(refreshed, '关联关系解除')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '解除关联关系')
  }
}

const handleViewRelatedCustomer = (targetCustomerId: string): void => {
  if (isSourceMode.value) return
  emit('view-customer', targetCustomerId)
}

// ==================== Trade Party handlers ====================
const handleCreateTradeParty = (): void => {
  if (!canEditCurrentCustomer.value) {
    toast.error('你没有编辑该客户交易主体的权限')
    return
  }
  tradePartyDialogOpen.value = true
}

const handleTradePartyDialogClose = (open: boolean): void => {
  tradePartyDialogOpen.value = open
}

const handleTradePartySuccess = async (): Promise<void> => {
  tradePartyDialogOpen.value = false
  const refreshed = await retryPanel('customerTradeParties')
  warnIfCustomerDetailRefreshFailed(refreshed, '交易主体更新')
  emit('refresh')
}

const handleSetDefaultTradeParty = async (tradePartyId: number): Promise<void> => {
  if (!canEditCurrentCustomer.value || props.customerId === null) {
    toast.error('你没有设置默认交易主体的权限')
    return
  }
  try {
    await customerApi.setDefaultTradeParty(props.customerId, tradePartyId)
    toast.success('已设为默认交易主体')
    const refreshed = await retryPanel('customerTradeParties')
    warnIfCustomerDetailRefreshFailed(refreshed, '默认交易主体设置')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '设置默认交易主体')
  }
}

const handleRemoveTradeParty = async (tradeParty: TradePartyResponse): Promise<void> => {
  if (!canEditCurrentCustomer.value || props.customerId === null) {
    toast.error('你没有移除该客户交易主体的权限')
    return
  }
  const confirmed = await confirmDialog(
    `确定移除交易主体「${tradeParty.trade_party.account_name}」？已使用该主体的商机和合同不受影响。`,
    '移除交易主体',
    { variant: 'destructive', confirmText: '移除' },
  )
  if (!confirmed) return
  try {
    await customerApi.removeCustomerTradeParty(props.customerId, tradeParty.id)
    toast.success('已移除交易主体')
    const refreshed = await retryPanel('customerTradeParties')
    warnIfCustomerDetailRefreshFailed(refreshed, '交易主体移除')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '移除交易主体')
  }
}

const handleViewTradePartyCustomer = (targetCustomerId: string): void => {
  if (isSourceMode.value) return
  emit('view-customer', targetCustomerId)
}

// ==================== Dialog Handlers ====================
const warnIfCustomerDetailRefreshFailed = (refreshed: boolean, action: string): void => {
  if (!refreshed) {
    toast.warning(`${action}已完成，但客户详情刷新失败，请稍后重试。`)
  }
}

const handleCustomerEditSuccess = async (): Promise<void> => {
  customerEditDialogOpen.value = false
  if (props.customerId !== null) {
    const refreshed = await loadAllData(props.customerId)
    warnIfCustomerDetailRefreshFailed(refreshed, '客户信息更新')
  }
  emit('refresh')
}

// FollowUp handlers
const handleFollowUpSuccess = async (): Promise<void> => {
  followUpDialogOpen.value = false
  clearFollowUpPollingTimer()
  if (props.customerId !== null) {
    const targetCustomerId = props.customerId
    const refreshed = await loadAllData(targetCustomerId)
    warnIfCustomerDetailRefreshFailed(refreshed, '客户动态更新')
    scheduleFollowUpPolling(targetCustomerId, 0)
    if (typeof window !== 'undefined') {
      customerNoteRefreshTimer = window.setTimeout(() => {
        customerNoteRefreshTimer = null
        if (props.visible && props.customerId === targetCustomerId) {
          void loadCustomerNote(customer.value?.public_id ?? targetCustomerId)
        }
      }, 1200)
    }
  }
  emit('refresh')
}

const handleFollowUpDelete = async (followUp: { id: number }): Promise<void> => {
  try {
    await customerActivityApi.deleteActivity(followUp.id)
    timeline.removeActivity(followUp.id)
    toast.success('客户活动已删除')
    if (props.customerId !== null) {
      const refreshed = await loadAllData(props.customerId)
      warnIfCustomerDetailRefreshFailed(refreshed, '客户活动删除')
    }
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除客户活动')
  }
}

const handleFollowUpProcess = async (followUp: { id: number }): Promise<void> => {
  if (retryingActivityIds.value.includes(followUp.id)) return
  retryingActivityIds.value = [...retryingActivityIds.value, followUp.id]
  try {
    const updated = await customerActivityApi.retryActivityAI(followUp.id)
    timeline.patchActivity(updated)
    toast.success('已重新提交 AI 整理')
    if (props.customerId !== null) {
      scheduleFollowUpPolling(props.customerId, 0)
    }
  } catch (error) {
    handleApiError(error, '重新整理客户活动')
  } finally {
    retryingActivityIds.value = retryingActivityIds.value.filter((id) => id !== followUp.id)
  }
}

const handleTimelineFilterChange = async (): Promise<void> => {
  if (props.customerId === null) return
  const customerId = props.customerId
  clearFollowUpPollingTimer()
  if (await retryPanel('followUps')) scheduleFollowUpPolling(customerId, 0)
}

// Contact handlers
const handleEditContact = (contact: ContactResponse): void => {
  if (!canEditContact.value) {
    toast.error('你没有编辑该客户联系人的权限')
    return
  }
  editingContact.value = contact
  contactDialogOpen.value = true
}

const handleContactDialogClose = (open: boolean): void => {
  contactDialogOpen.value = open
  if (!open) {
    editingContact.value = null
  }
}

// 新建/编辑联系人撞上重复手机号时，打开已有的那条；列表可能已过时（并发创建），找不到就先刷新。
const handleOpenExistingContact = async (contactId: number): Promise<void> => {
  const findContact = (): ContactResponse | undefined =>
    customer.value?.contacts.find(contact => contact.id === contactId)
  let existing = findContact()
  if (existing === undefined && props.customerId !== null) {
    await loadAllData(props.customerId)
    existing = findContact()
  }
  if (existing === undefined) {
    toast.error('已有联系人暂时无法打开，请刷新后重试')
    return
  }
  // 等表单关闭生效后再打开，否则 open 在同一轮里 false→true，表单不会重新填充。
  await nextTick()
  handleEditContact(existing)
}

const handleContactSuccess = async (): Promise<void> => {
  contactDialogOpen.value = false
  editingContact.value = null
  if (props.customerId !== null) {
    const refreshed = await loadAllData(props.customerId)
    warnIfCustomerDetailRefreshFailed(refreshed, '联系人更新')
  }
  emit('refresh')
}

const handleDeleteContact = async (contactId: number): Promise<void> => {
  if (!canDeleteContact.value) {
    toast.error('你没有删除该客户联系人的权限')
    return
  }
  try {
    await customerApi.deleteContact(contactId)
    toast.success('联系人已删除')
    if (props.customerId !== null) {
      const refreshed = await loadAllData(props.customerId)
      warnIfCustomerDetailRefreshFailed(refreshed, '联系人删除')
    }
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除联系人')
  }
}

const handleSetPrimaryContact = async (contactId: number): Promise<void> => {
  if (!canSetPrimaryContact.value) {
    toast.error('你没有设置主要联系人的权限')
    return
  }
  try {
    await customerApi.setPrimaryContact(contactId)
    toast.success('已设为主要联系人')
    if (props.customerId !== null) {
      const refreshed = await loadAllData(props.customerId)
      warnIfCustomerDetailRefreshFailed(refreshed, '主要联系人设置')
    }
    emit('refresh')
  } catch (error) {
    handleApiError(error, '设置主要联系人')
  }
}

// Opportunity handlers
const handleOpportunitySuccess = async (): Promise<void> => {
  opportunityDialogOpen.value = false
  copySourceOpportunity.value = null
  if (props.customerId !== null) {
    const refreshed = await loadAllData(props.customerId)
    warnIfCustomerDetailRefreshFailed(refreshed, '商机更新')
  }
  emit('refresh')
}

/** 手机端旧下钻栈的面包屑前缀（桌面并排路径由 splitPath 画） */
const createCustomerContextNode = (customerId: string): DetailContextNode => {
  const customerName = customer.value?.account_name?.trim()
  return {
    type: 'customer',
    id: customerId,
    label: customerName !== undefined && customerName.length > 0 ? customerName : '客户详情',
    source: 'customer-detail',
  }
}

const handleViewJourney = (journeyId: string): void => {
  activePanel.value = 'journeys'
  selectedTradePartyJourney.value = tradePartyJourneys.value.find(item => item.public_id === journeyId) ?? null
  selectedJourneyId.value = journeyId
  highlightedJourneyId.value = null
  restoreFocusJourneyId.value = null
  // 手机：整块替换成下钻栈（旧行为）；桌面：客户页留在左栏，旅程在右栏打开（v2）
  if (!isMobile.value) openFocus({ kind: 'journey', journeyId })
}

const resolveTargetJourneyId = (): string | null => {
  if (props.targetJourneyId !== undefined && props.targetJourneyId !== null) {
    return props.targetJourneyId
  }
  if (props.targetOpportunityId === undefined || props.targetOpportunityId === null) {
    return null
  }
  const matched = journeys.value.find(item => item.primary_opportunity?.public_id === props.targetOpportunityId)
  return matched?.public_id ?? null
}

const resolveTargetPanel = (panel: CustomerDetailPanelTarget): CustomerDetailPanel => {
  if (panel === 'opportunities') return 'journeys'
  if (panel === 'collaboration') return 'followup'
  return panel
}

let navigationTargetPending = false

const markNavigationTargetPending = (): void => {
  navigationTargetPending = true
}

const isTimelineTargetNavigation = (): boolean => (
  props.targetPanel === 'followup'
  || props.targetPanel === 'collaboration'
  || (props.targetDiscussionId !== undefined && props.targetDiscussionId !== null && props.targetDiscussionId !== '')
  || (props.targetActivityId !== undefined && props.targetActivityId !== null)
)

const applyNavigationTarget = (fromJourneysLoad = false): void => {
  if (isSourceMode.value) {
    activePanel.value = 'customer-info'
    selectedJourneyId.value = null
    navigationTargetPending = false
    return
  }

  if (isTimelineTargetNavigation()) {
    setActivePanel('followup')
    navigationTargetPending = false
    return
  }

  const journeyId = resolveTargetJourneyId()
  if (journeyId !== null) {
    handleViewJourney(journeyId)
    navigationTargetPending = false
    return
  }

  if (props.targetOpportunityId !== undefined && props.targetOpportunityId !== null) {
    activePanel.value = 'journeys'
    if (fromJourneysLoad) navigationTargetPending = false
    return
  }

  if (props.targetPanel !== undefined && props.targetPanel !== null) {
    setActivePanel(resolveTargetPanel(props.targetPanel))
  }
  // 「查看全部授权」进入：桌面直接打开右栏的授权清单
  if (props.targetSection === 'licenses' && !isMobile.value) openFocus({ kind: 'list', panel: 'licenses' })
  navigationTargetPending = false
}

const handleContextClose = (): void => {
  // 只有手机端的旧下钻栈会走到这里；桌面右栏的旅程直接绑 closeFocus
  selectedJourneyId.value = null
  emit('update:visible', false)
}

function handleJourneyHostViewCustomer(customerId: string): void {
  if (customerId === props.customerId) {
    selectedJourneyId.value = null
    resetFocus()
    return
  }
  emit('view-customer', customerId)
}

const handleJourneyDetailRefresh = async (): Promise<void> => {
  if (props.customerId !== null) {
    const refreshed = await loadAllData(props.customerId)
    warnIfCustomerDetailRefreshFailed(refreshed, '业务旅程操作')
  }
  emit('refresh')
}

// Invoice Title handlers
const handleEditInvoiceTitle = (invoiceTitle: InvoiceTitleResponse): void => {
  if (!canEditInvoiceTitle.value) {
    toast.error('你没有编辑该客户发票抬头的权限')
    return
  }
  editingInvoiceTitle.value = invoiceTitle
  invoiceTitleDialogOpen.value = true
}

const handleInvoiceTitleDialogClose = (open: boolean): void => {
  invoiceTitleDialogOpen.value = open
  if (!open) {
    editingInvoiceTitle.value = null
  }
}

const handleOpenExistingInvoiceTitle = async (invoiceTitleId: number): Promise<void> => {
  const findInvoiceTitle = (): InvoiceTitleResponse | undefined =>
    invoiceTitles.value.find(invoiceTitle => invoiceTitle.id === invoiceTitleId)
  let existing = findInvoiceTitle()
  if (existing === undefined) {
    await retryPanel('invoiceTitles')
    existing = findInvoiceTitle()
  }
  if (existing === undefined) {
    toast.error('已有开票抬头暂时无法打开，请刷新后重试')
    return
  }
  await nextTick()
  handleEditInvoiceTitle(existing)
}

const handleInvoiceTitleSuccess = async (): Promise<void> => {
  invoiceTitleDialogOpen.value = false
  editingInvoiceTitle.value = null
  const refreshed = await retryPanel('invoiceTitles')
  warnIfCustomerDetailRefreshFailed(refreshed, '发票抬头更新')
  emit('refresh')
}

const handleDeleteInvoiceTitle = async (titleId: number): Promise<void> => {
  if (!canDeleteInvoiceTitle.value) {
    toast.error('你没有删除该客户发票抬头的权限')
    return
  }
  try {
    await invoiceApi.deleteInvoiceTitle(titleId)
    toast.success('发票抬头已删除')
    const refreshed = await retryPanel('invoiceTitles')
    warnIfCustomerDetailRefreshFailed(refreshed, '发票抬头删除')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除发票抬头')
  }
}

const handleSetDefaultInvoiceTitle = async (titleId: number): Promise<void> => {
  if (!canSetDefaultInvoiceTitle.value) {
    toast.error('你没有设置默认发票抬头的权限')
    return
  }
  try {
    await invoiceApi.setDefaultInvoiceTitle(titleId)
    toast.success('已设为默认发票抬头')
    const refreshed = await retryPanel('invoiceTitles')
    warnIfCustomerDetailRefreshFailed(refreshed, '默认发票抬头设置')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '设置默认发票抬头')
  }
}

// License handlers
const handleCreateDeployment = (): void => {
  if (!canCreateDeployment.value) {
    toast.error('你没有在该客户下新建部署信息的权限')
    return
  }
  deploymentDialogOpen.value = true
}

const handleDeploymentSuccess = async (): Promise<void> => {
  deploymentDialogOpen.value = false
  const refreshed = await retryPanel('deployments')
  warnIfCustomerDetailRefreshFailed(refreshed, '部署信息更新')
  emit('refresh')
}

const handleDeleteDeployment = async (deploymentId: number): Promise<void> => {
  if (!canDeleteDeployment.value) {
    toast.error('你没有删除该客户部署信息的权限')
    return
  }
  try {
    await deploymentApi.deleteDeployment(deploymentId)
    toast.success('部署信息已删除')
    const refreshed = await retryPanel('deployments')
    warnIfCustomerDetailRefreshFailed(refreshed, '部署信息删除')
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除部署信息')
  }
}

// ==================== Watch ====================
watch(() => props.visible, (visible): void => {
  if (visible && props.customerId !== null) {
    clearFollowUpPollingTimer()
    resetLocalNavigation()
    markNavigationTargetPending()
    applyNavigationTarget()
    loadAllData(props.customerId)
  } else if (!visible) {
    clearFollowUpPollingTimer()
    // 清理状态
    resetLocalNavigation()
    customer.value = null
    searchHighlightedActivityId.value = null
    openTodoCount.value = 0
    customerNote.value = null
    discussionCreateDialogOpen.value = false
    todoCreateDialogOpen.value = false
    timeline.reset()
    journeys.value = []
    tradePartyJourneys.value = []
    invoiceTitles.value = []
    deployments.value = []
    customerRelations.value = []
    customerTradeParties.value = []
    // Clear nested sheet states
    customerEditDialogOpen.value = false
    deploymentDialogOpen.value = false
    relationDialogOpen.value = false
    editingRelation.value = null
  }
}, { immediate: true })

watch(() => props.customerId, (customerId, previousCustomerId): void => {
  if (customerId !== previousCustomerId) {
    deploymentDialogOpen.value = false
    relationDialogOpen.value = false
    editingRelation.value = null
    noteModalOpen.value = false
    noteModalTarget.value = null
    clearFollowUpPollingTimer()
    openTodoCount.value = 0
    customerNote.value = null
    discussionCreateDialogOpen.value = false
    todoCreateDialogOpen.value = false
  }
  if (!props.visible || customerId === null || customerId === previousCustomerId) return
  timeline.reset()
  resetLocalNavigation()
  markNavigationTargetPending()
  applyNavigationTarget()
  loadAllData(customerId)
})

watch(() => [props.targetJourneyId, props.targetOpportunityId], (): void => {
  if (!props.visible) return
  markNavigationTargetPending()
  applyNavigationTarget()
})

watch(() => props.targetPanel, (panel): void => {
  if (!props.visible || isSourceMode.value || panel === undefined || panel === null) return
  const resolved = resolveTargetPanel(panel)
  if (resolved === 'followup') {
    setActivePanel('followup')
    return
  }
  const hasTargetJourney = resolveTargetJourneyId() !== null
  const hasTargetOpportunity = props.targetOpportunityId !== undefined && props.targetOpportunityId !== null
  if (hasTargetJourney || hasTargetOpportunity) return
  setActivePanel(resolved)
})

watch(() => props.targetActivityId, (activityId): void => {
  if (!props.visible || isSourceMode.value || activityId === null || activityId === undefined) return
  const activityDomId = `activity:${activityId}`
  searchHighlightedActivityId.value = activityDomId
  setActivePanel('followup')
  void nextTick(() => {
    const targetEl = document.querySelector<HTMLElement>(`[data-activity-id="${activityDomId}"]`)
    targetEl?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  })
})

watch(() => props.targetDiscussionId, (discussionId): void => {
  if (!props.visible || isSourceMode.value || discussionId === null || discussionId === undefined || discussionId === '') return
  setActivePanel('followup')
})

onBeforeUnmount(() => {
  clearFollowUpPollingTimer()
})
// 移动端 v5：「客户信息」中 0 条的子面板收口为一张「暂无」分组卡；桌面端不变
type MobileEmptyPanelId = 'relation' | 'trade-party' | 'contact' | 'invoice-title' | 'deployment' | 'member'
interface MobileEmptyPanelRow {
  id: MobileEmptyPanelId
  label: string
  creatable: boolean
}

const mobileEmptyPanelIds = computed<ReadonlySet<MobileEmptyPanelId>>(() => {
  const ids = new Set<MobileEmptyPanelId>()
  if (!isMobile.value) return ids
  const loads = panelLoading.value
  const errors = panelErrors.value
  if (!loads.customerRelations && !errors.customerRelations && customerRelations.value.length === 0) ids.add('relation')
  if (!loads.customerTradeParties && !errors.customerTradeParties && customerTradeParties.value.length === 0) ids.add('trade-party')
  if (customer.value !== null && (customer.value.contacts ?? []).length === 0) ids.add('contact')
  if (canViewInvoices.value && !loads.invoiceTitles && !errors.invoiceTitles && invoiceTitles.value.length === 0) ids.add('invoice-title')
  if (!loads.deployments && !errors.deployments && deployments.value.length === 0) ids.add('deployment')
  if (!loads.customerMembers && !errors.customerMembers && customerMembers.value.length === 0) ids.add('member')
  return ids
})

// 顺序与「+」菜单一致；可创建条件与 mobileAddItems 同源
const mobileEmptyPanelRows = computed<MobileEmptyPanelRow[]>(() => {
  const writable = !isSourceMode.value
  const rows: MobileEmptyPanelRow[] = [
    { id: 'contact', label: '联系人', creatable: writable && canCreateContact.value },
    { id: 'relation', label: '关联客户', creatable: writable && canEditCurrentCustomer.value },
    { id: 'trade-party', label: '交易主体', creatable: writable && canEditCurrentCustomer.value },
    { id: 'invoice-title', label: '开票信息', creatable: writable && canCreateInvoiceTitle.value },
    { id: 'deployment', label: '部署环境', creatable: writable && canCreateDeployment.value },
    { id: 'member', label: '团队成员', creatable: canAddCustomerMember.value },
  ]
  return rows.filter((row) => mobileEmptyPanelIds.value.has(row.id))
})

const isMobileEmptyPanel = (id: MobileEmptyPanelId): boolean => mobileEmptyPanelIds.value.has(id)

const customerMobileTiles = computed<MobileAttributeTile[]>(() => {
  if (!customer.value) return []
  return [
    { key: 'license_status', label: '授权状态', icon: ShieldCheck, emphasis: true, empty: false },
    { key: 'owner', label: '负责销售', value: customer.value.owner_info?.name, icon: User, emphasis: true },
    { key: 'source', label: '客户来源', value: getAcquisitionSourceDisplayName(customer.value), icon: Compass },
    { key: 'city', label: '所在城市', value: customer.value.city, icon: MapPin },
  ]
})

/** 全部产品名；旧响应没有 licenses 时退回单个意向产品名。 */
const customerProductNames = computed<string>(() => {
  const c = customer.value
  if (!c) return '-'
  return formatProductNames(c.product_names, formatProductIntentName(c))
})

// 手机端基本信息卡只留「授权状态」一块瓷砖，授权人数和到期在授权卡里按产品看。
const customerMobileItems = computed<MobileAttributeItem[]>(() => {
  if (!customer.value) return []
  return [
    { key: 'product', label: '产品', value: customerProductNames.value, icon: Box },
    { key: 'procurement', label: '采购方式', value: customer.value.default_procurement_method_info?.name, icon: ShoppingBag },
    { key: 'address', label: '公司地址', value: customer.value.address, icon: Building2, wide: true },
  ]
})

const customerMobileAudit = computed<MobileAttributeAudit | null>(() => {
  if (!customer.value) return null
  return {
    creator: customer.value.creator_info?.name,
    createdAt: customer.value.created_time ? formatDate(customer.value.created_time) : null,
    updatedAt: customer.value.last_modified_time ? formatDate(customer.value.last_modified_time) : null,
  }
})

interface AnalysisSummaryCell {
  key: string
  label: string
  primary: string
  primaryTone?: 'danger' | 'warning' | undefined
  primaryRiskTip?: string | undefined
  secondary: string
  secondaryTone?: 'danger' | 'warning' | undefined
  secondaryRiskTip?: string | undefined
}

interface CustomerAnalysisSummary {
  cells: AnalysisSummaryCell[]
}

const customerAnalysisSummary = computed<CustomerAnalysisSummary | null>(() => {
  const c = customer.value
  if (!c) return null

  const hasOverdueFollowup = c.has_overdue_followup === 'YES'
  const daysSince = c.days_since_last_touchpoint
  const isTouchpointSleeping = daysSince == null || daysSince >= 30
  const overduePayment = c.overdue_payment_amount ?? 0
  const hasOverduePayment = overduePayment > 0
  const permanent = isPermanentLicense(c)
  const daysUntilLicense = c.days_until_license_expiry
  const isLicenseExpiring = !permanent && daysUntilLicense != null && daysUntilLicense <= 30
  const contactCount = c.contact_count ?? c.contacts?.length ?? 0
  const hasDecisionMaker = c.has_decision_maker === 'YES'
  const isMissingDecisionMaker = contactCount > 0 && !hasDecisionMaker

  const touchpointPrimary = daysSince == null ? '从未触达' : `${daysSince} 天未触达`
  const overdueFollowupPart = hasOverdueFollowup ? ' · 有逾期跟进' : ''
  const touchpointSecondary = `近30天 ${c.touchpoint_count_30d ?? 0} 次${overdueFollowupPart}`

  const openOppCount = c.open_opportunity_count ?? 0
  const oppPrimary = openOppCount > 0
    ? `${openOppCount} 笔 · ${formatCompactCurrency(c.open_opportunity_amount ?? 0)}`
    : '无在途商机'
  const oppSecondary = `${c.highest_opportunity_stage != null && c.highest_opportunity_stage !== '' ? `${c.highest_opportunity_stage} · ` : ''}历史赢单 ${c.won_opportunity_count ?? 0}`

  const contractCount = c.contract_count ?? 0
  const contractPrimary = contractCount === 0
    ? `${formatCompactCurrency(0)}（新客）`
    : formatCompactCurrency(c.total_contract_amount ?? 0)
  const pendingPayment = c.pending_payment_amount ?? 0
  const contractSecondary = pendingPayment <= 0 && overduePayment <= 0
    ? '无待回款 / 无逾期'
    : `待回款 ${formatCompactCurrency(Math.max(pendingPayment, 0))} / 逾期 ${formatCompactCurrency(overduePayment)}`

  let licensePrimary = '未授权'
  if (permanent) {
    licensePrimary = '永久授权'
  } else if (daysUntilLicense != null) {
    const prefix = c.license_type === 'TRIAL' ? '试用 · ' : c.license_type === 'OFFICIAL' ? '正式 · ' : ''
    licensePrimary = daysUntilLicense < 0
      ? `${prefix}已过期 ${Math.abs(daysUntilLicense)} 天`
      : `${prefix}剩 ${daysUntilLicense} 天`
  }
  const relationSecondary = contactCount > 0
    ? `联系人 ${contactCount} · ${hasDecisionMaker ? '已标决策人' : '未标决策人'}`
    : '联系人 0'

  const touchpointPrimaryTip = isTouchpointSleeping
    ? (daysSince == null ? '从未触达' : `已 ${daysSince} 天未触达`)
    : undefined
  const touchpointSecondaryTip = hasOverdueFollowup ? '有逾期跟进' : undefined
  const contractSecondaryTip = hasOverduePayment
    ? `逾期回款 ${formatCompactCurrency(overduePayment)}`
    : undefined
  // 摘要格的提示写明是哪个产品：取和汇总同一条授权的产品名。
  const representative = c.licenses?.find((license) => license.license_type != null
    && license.is_permanent !== true
    && license.expiry_date === c.license_expiry_date)
  const licenseProduct = representative ? licenseProductName(representative) : ''
  const licenseProductPrefix = licenseProduct === '' ? '' : `${licenseProduct} `
  const licenseTypePrefix = licenseProduct === '' ? '' : c.license_type === 'TRIAL' ? '试用' : '正式'
  const licensePrimaryTip = isLicenseExpiring
    ? (daysUntilLicense < 0
      ? `${licenseProductPrefix}授权已过期 ${Math.abs(daysUntilLicense)} 天`
      : `${licenseProductPrefix}${licenseTypePrefix}授权剩 ${daysUntilLicense} 天到期`)
    : undefined
  const licenseSecondaryTip = isMissingDecisionMaker ? '有联系人但未标决策人' : undefined

  return {
    cells: [
      {
        key: 'touchpoint',
        label: '触达热度',
        primary: touchpointPrimary,
        primaryTone: isTouchpointSleeping ? 'danger' : undefined,
        primaryRiskTip: touchpointPrimaryTip,
        secondary: touchpointSecondary,
        secondaryTone: hasOverdueFollowup ? 'danger' : undefined,
        secondaryRiskTip: touchpointSecondaryTip,
      },
      {
        key: 'opportunity',
        label: '商机转化',
        primary: oppPrimary,
        secondary: oppSecondary,
      },
      {
        key: 'contract_payment',
        label: '合同与回款',
        primary: contractPrimary,
        secondary: contractSecondary,
        secondaryTone: hasOverduePayment ? 'danger' : undefined,
        secondaryRiskTip: contractSecondaryTip,
      },
      {
        key: 'license_relationship',
        label: '授权 & 关系',
        primary: licensePrimary,
        primaryTone: isLicenseExpiring ? (daysUntilLicense < 0 ? 'danger' : 'warning') : undefined,
        primaryRiskTip: licensePrimaryTip,
        secondary: relationSecondary,
        secondaryTone: isMissingDecisionMaker ? 'warning' : undefined,
        secondaryRiskTip: licenseSecondaryTip,
      },
    ],
  }
})

// ==================== 纸面抽屉（桌面）====================
/** 顶栏事实行：城市 · 行业 · 规模 · 来源 · 产品（空值由 DetailHero 过滤） */
const customerHeroFacts = computed<string[]>(() => {
  const c = customer.value
  if (!c) return []
  const products = customerProductNames.value
  return [
    c.city,
    c.industry_info?.name ?? '',
    c.company_scale ?? '',
    getAcquisitionSourceDisplayName(c, ''),
    products === '-' ? '' : products,
  ]
})

/**
 * Q12：「有联系人但未标决策人」的触发器挂在「联系人」分组标题右侧，
 * 信息条「授权 & 关系」格只保留 warning 语气；手机端没有分组标题，触发器仍在格里。
 */
const decisionMakerCellKey = 'license_relationship'

interface CustomerSummaryPart {
  /** DetailInfoStrip 插槽名：`value-<key>` 或 `sub-<key>` */
  slot: string
  cellKey: string
  kind: 'primary' | 'secondary'
  text: string
  tone: 'danger' | 'warning' | undefined
  riskTip: string | undefined
}

const customerSummaryParts = computed<CustomerSummaryPart[]>(() =>
  (customerAnalysisSummary.value?.cells ?? []).flatMap((cell): CustomerSummaryPart[] => [
    {
      slot: `value-${cell.key}`,
      cellKey: cell.key,
      kind: 'primary',
      text: cell.primary,
      tone: cell.primaryTone,
      riskTip: cell.primaryRiskTip,
    },
    {
      slot: `sub-${cell.key}`,
      cellKey: cell.key,
      kind: 'secondary',
      text: cell.secondary,
      tone: cell.secondaryTone,
      riskTip: cell.key === decisionMakerCellKey ? undefined : cell.secondaryRiskTip,
    },
  ]),
)

const customerInfoItems = computed<DetailInfoItem[]>(() =>
  (customerAnalysisSummary.value?.cells ?? []).map((cell) => ({
    key: cell.key,
    label: cell.label,
    tone: cell.primaryTone,
    subTone: cell.secondaryTone,
    cellTestId: `customer-analysis-cell-${cell.key}`,
    valueClass: 'customer-analysis-summary__primary',
    subClass: 'customer-analysis-summary__secondary',
  })),
)

const decisionMakerRiskTip = computed<string | undefined>(() =>
  customerAnalysisSummary.value?.cells.find((cell) => cell.key === decisionMakerCellKey)?.secondaryRiskTip,
)

/** 右栏「档案」= 客户属性；创建人 / 时间收成字段表底下的记录信息行；手机端这些字段由 MobileAttributeCard 承担 */
const customerArchiveItems = computed<SpecTableItem[]>(() => {
  const c = customer.value
  if (!c) return []
  return [
    { key: 'procurement', label: '采购方式', value: c.default_procurement_method_info?.name },
    { key: 'address', label: '公司地址', value: c.address },
    { key: 'source', label: '客户来源', value: getAcquisitionSourceDisplayName(c) },
    { key: 'city', label: '所在城市', value: c.city },
    { key: 'owner', label: '负责销售' },
    { key: 'product', label: '产品', value: customerProductNames.value },
  ]
})

// ==================== v2 右栏：阅读抽屉实例、清单抬头 ====================
interface TimelineReaderExpose {
  readingItem: CustomerTimelineActivityItem | null
  readingIndex: number
  readingTotal: number
  readingCanDelete: boolean
  readingCanProcess: boolean
  readingHasNext: boolean
  showPrevReading: () => void
  showNextReading: () => Promise<void>
  processReading: () => void
  deleteReading: () => void
  closeReading: () => void
  refreshTodos: () => Promise<void>
  openQuickComposer: (mode: 'activity' | 'discussion' | 'todo') => Promise<void>
}
const timelinePanelRef = ref<TimelineReaderExpose | null>(null)
/** 右栏「团队成员」清单里的那个面板实例：入口行的 ＋ 要调它的 openCreate */
const customerMembersFocusRef = ref<{ openCreate: () => Promise<void> } | null>(null)
const addToCampaignOpen = ref(false)
const campaignBacklinkRef = ref<{ refresh: () => Promise<void> } | null>(null)

/** 右栏清单抬头 = 标题 · 计数（v3 图 94：不写「客户 ›」，面板里不再重复分组标题） */

const CUSTOMER_INFO_PANEL_TITLES: Record<CustomerInfoEntryKey, string> = {
  licenses: '授权',
  contacts: '联系人',
  members: '团队成员',
  'invoice-titles': '开票信息',
  'trade-parties': '交易主体',
  deployments: '部署环境',
  relations: '关联客户',
  archive: '档案',
}

/** 右栏清单的计数（没有计数概念的档案返回 null） */
const focusListCount = (panel: CustomerInfoEntryKey): number | null => {
  switch (panel) {
    case 'licenses': return customer.value?.licenses?.length ?? 0
    case 'contacts': return customer.value?.contacts?.length ?? 0
    case 'members': return customerMembers.value.length
    case 'invoice-titles': return invoiceTitles.value.length
    case 'trade-parties': return customerTradeParties.value.length
    case 'deployments': return deployments.value.length
    case 'relations': return customerRelations.value.length
    default: return null
  }
}

/** 右栏抬头的说明问号（沿用各面板原来的说明文字；清单本身不再画标题） */
const FOCUS_LIST_HELP: Partial<Record<CustomerInfoEntryKey, { label: string; text: string }>> = {
  licenses: { label: '授权排序规则', text: '每个产品各有一条当前授权。已过期的排最前，其余按剩余天数从少到多，永久和未授权排最后。' },
  'trade-parties': { label: '交易主体说明', text: '商机赢单后，合同、回款、发票默认使用这里的默认主体，每单可在商机里单独改' },
  relations: { label: '关联客户说明', text: '可记录集团子公司、兄弟公司、客户推荐、主体变更或其他关联' },
}
const focusHelp = computed(() => (focus.value?.kind === 'list' ? FOCUS_LIST_HELP[focus.value.panel] : undefined))


const openTimelineReader = (_itemId: string, trigger?: HTMLElement): void => {
  openFocus({ kind: 'reader' }, trigger)
}

// 读着的那一条被删掉或被筛选掉时，右栏自己收起，不留一块空白
watch(
  () => (focus.value?.kind === 'reader' ? timelinePanelRef.value?.readingItem : undefined),
  (item) => {
    if ((item === null || item === undefined) && focus.value?.kind === 'reader') void closeFocus()
  },
)

// ==================== v2 客户信息入口清单 ====================
/** 图 66：姓名 · 主要联系人 · 电话 +N（全角空格分隔；没有电话就用职位） */
const contactsSummary = computed<string>(() => {
  const contacts = customer.value?.contacts ?? []
  const first = contacts[0]
  if (first === undefined) return ''
  const mobile = first.mobile?.trim()
  const email = first.email?.trim()
  const position = first.position?.trim()
  const reach = mobile !== undefined && mobile !== ''
    ? mobile
    : email !== undefined && email !== ''
      ? email
      : position !== undefined && position !== '' ? position : null
  const parts = [first.name, first.is_primary ? '主要联系人' : null, reach].filter(
    (part): part is string => part !== null && part !== undefined && part !== ''
  )
  const extra = contacts.length > 1 ? `\u3000+${contacts.length - 1}` : ''
  return `${parts.join(' · ')}${extra}`
})

const licensesSummary = computed<string>(() => {
  const licenses = customer.value?.licenses ?? []
  if (licenses.length === 0) return ''
  const licensed = licenses.filter((license) => license.license_type != null).length
  if (licensed === 0) return `${licenses.length} 个产品 · 都未授权`
  return `${licenses.length} 个产品 · ${licensed} 个已授权`
})

const membersSummary = computed<string>(() => {
  const ownerName = customer.value?.owner_info?.name?.trim() ?? ''
  const names = [
    ownerName === '' ? null : `${ownerName}（负责人）`,
    ...customerMembers.value
      .filter((member) => member.user_id !== customer.value?.owner_id)
      .map((member) => member.user_info?.name?.trim() ?? '')
      .filter((name) => name !== ''),
  ].filter((name): name is string => name !== null)
  return names.join('、')
})

const invoiceTitlesSummary = computed<string>(() => {
  const titles = invoiceTitles.value
  if (titles.length === 0) return ''
  const defaultTitle = titles.find((title) => title.is_default) ?? null
  return defaultTitle ? `${titles.length} 个抬头 · 默认 ${defaultTitle.title}` : `${titles.length} 个抬头`
})

const namesSummary = (names: string[]): string => {
  const shown = names.filter((name) => name.trim() !== '')
  if (shown.length === 0) return ''
  return shown.length > 2 ? `${shown.slice(0, 2).join('、')} +${shown.length - 2}` : shown.join('、')
}

const canEditCustomerProfile = computed(() => !isSourceMode.value && canEditCurrentCustomer.value)

/**
 * 入口行整行可点：有内容 = 打开清单；还没有 = 整行就是添加（直接弹添加框，不先开空的二级页）；
 * 还没有又没有权限添加 = 不可点、没有箭头、没有「＋」。
 */
const entryInteractive = (hasContent: boolean, canAdd: boolean): boolean => hasContent || canAdd

const isContactEmpty = computed<boolean>(() => (customer.value?.contacts ?? []).length === 0)
const isMemberEmpty = computed<boolean>(() => customerMembers.value.filter((member) => member.user_id !== customer.value?.owner_id).length === 0)
const isInvoiceTitleEmpty = computed<boolean>(() => invoiceTitles.value.length === 0)
const isTradePartyEmpty = computed<boolean>(() => customerTradeParties.value.length === 0)
const isDeploymentEmpty = computed<boolean>(() => deployments.value.length === 0)
const isRelationEmpty = computed<boolean>(() => customerRelations.value.length === 0)
// 授权行永远有内容（每个产品一行：已授权 / 未授权都在清单里）
const hasLicenseRows = computed<boolean>(() => (customer.value?.licenses ?? []).length > 0)

const customerInfoEntries = computed<CustomerInfoEntry[]>(() => [
  {
    key: 'licenses',
    label: '授权',
    icon: ShieldCheck,
    summary: licensesSummary.value,
    addable: canCreateOpportunityForCustomer.value,
    addLabel: '新建商机',
    interactive: entryInteractive(hasLicenseRows.value, canCreateOpportunityForCustomer.value),
    addOnly: !hasLicenseRows.value && canCreateOpportunityForCustomer.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'licenses',
    group: 'business',
    tone: 'success',
  },
  {
    key: 'contacts',
    label: '联系人',
    icon: Contact,
    summary: contactsSummary.value,
    addable: !isSourceMode.value && canCreateContact.value,
    addLabel: '添加联系人',
    interactive: entryInteractive(!isContactEmpty.value, !isSourceMode.value && canCreateContact.value),
    addOnly: isContactEmpty.value && !isSourceMode.value && canCreateContact.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'contacts',
    group: 'people',
    tone: 'info',
  },
  {
    key: 'members',
    label: '团队成员',
    icon: UserRound,
    summary: membersSummary.value,
    addable: canAddCustomerMember.value,
    addLabel: '添加成员',
    interactive: entryInteractive(!isMemberEmpty.value, canAddCustomerMember.value),
    addOnly: isMemberEmpty.value && canAddCustomerMember.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'members',
    group: 'people',
    tone: 'neutral',
  },
  // 没有发票查看权限时整行不出现（与 v1 隐藏分组一致；图 82「部分无权限」）
  ...(canViewInvoices.value ? ([{
    key: 'invoice-titles',
    label: '开票信息',
    icon: ReceiptText,
    summary: invoiceTitlesSummary.value,
    addable: !isSourceMode.value && canCreateInvoiceTitle.value,
    addLabel: '添加开票信息',
    interactive: entryInteractive(!isInvoiceTitleEmpty.value, !isSourceMode.value && canCreateInvoiceTitle.value),
    addOnly: isInvoiceTitleEmpty.value && !isSourceMode.value && canCreateInvoiceTitle.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'invoice-titles',
    group: 'business',
    tone: 'warning',
  }] as CustomerInfoEntry[]) : []),

  {
    key: 'trade-parties',
    label: '交易主体',
    icon: Building2,
    summary: namesSummary(customerTradeParties.value.map((item) => item.trade_party.account_name)),
    addable: canEditCustomerProfile.value,
    addLabel: '添加交易主体',
    interactive: entryInteractive(!isTradePartyEmpty.value, canEditCustomerProfile.value),
    addOnly: isTradePartyEmpty.value && canEditCustomerProfile.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'trade-parties',
    group: 'business',
    tone: 'neutral',
  },
  {
    key: 'deployments',
    label: '部署环境',
    icon: Server,
    summary: namesSummary(deployments.value.map((item) => item.deployment_name)),
    addable: !isSourceMode.value && canCreateDeployment.value,
    addLabel: '添加部署环境',
    interactive: entryInteractive(!isDeploymentEmpty.value, !isSourceMode.value && canCreateDeployment.value),
    addOnly: isDeploymentEmpty.value && !isSourceMode.value && canCreateDeployment.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'deployments',
    group: 'delivery',
    tone: 'success',
  },
  {
    key: 'relations',
    label: '关联客户',
    icon: Link2,
    summary: customerRelations.value.length > 0 ? `${customerRelations.value.length} 个关联客户` : '',
    addable: canEditCustomerProfile.value,
    addLabel: '添加关联客户',
    interactive: entryInteractive(!isRelationEmpty.value, canEditCustomerProfile.value),
    addOnly: isRelationEmpty.value && canEditCustomerProfile.value,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'relations',
    group: 'people',
    tone: 'neutral',
  },
  {
    key: 'archive',
    label: '档案',
    icon: FolderOpen,
    // 图 66：「采购方式、来源、负责人等 7 项」
    summary: archiveSummary.value,
    addable: false,
    addLabel: '',
    interactive: true,
    highlighted: focus.value?.kind === 'list' && focus.value.panel === 'archive',
    group: 'delivery',
    tone: 'neutral',
  },
])

const archiveSummary = computed<string>(() => {
  const items = customerArchiveItems.value
  if (items.length === 0) return ''
  const labels = items.map((item) => item.label).filter((label): label is string => label !== undefined && label.trim() !== '')
  if (labels.length <= 3) return labels.join('、')
  return `${labels.slice(0, 3).join('、')}等 ${items.length} 项`
})

const isEmptyInfoPanel = (panel: CustomerInfoEntryKey): boolean => {
  switch (panel) {
    case 'licenses': return !hasLicenseRows.value
    case 'contacts': return isContactEmpty.value
    case 'members': return isMemberEmpty.value
    case 'invoice-titles': return isInvoiceTitleEmpty.value
    case 'trade-parties': return isTradePartyEmpty.value
    case 'deployments': return isDeploymentEmpty.value
    case 'relations': return isRelationEmpty.value
    default: return false
  }
}

const openInfoPanel = (panel: CustomerInfoEntryKey): void => {
  // 无权限的入口（如开票信息）行不可点：点了也不开右栏
  const entry = customerInfoEntries.value.find((item) => item.key === panel)
  if (entry === undefined || !entry.interactive) return
  // 还没有：整行 = 添加，直接弹添加框，不开一张空清单
  if (isEmptyInfoPanel(panel)) {
    handleInfoPanelAdd(panel)
    return
  }
  openFocus({ kind: 'list', panel })
}

const handleInfoPanelAdd = (panel: CustomerInfoEntryKey): void => {
  switch (panel) {
    case 'licenses':
      handleCreateOpportunity()
      return
    case 'contacts':
      handleCreateContact()
      return
    case 'members':
      // 右栏已经开着团队成员：用那一个实例（正好在看的清单）；没开：用客户信息里常挂着的那个，
      // 直接弹添加框——还没有成员时不先开一张空的二级页
      if (focus.value?.kind === 'list' && focus.value.panel === 'members' && customerMembersFocusRef.value !== null) {
        void customerMembersFocusRef.value.openCreate()
        return
      }
      void customerMembersPanelRef.value?.openCreate()
      return
    case 'invoice-titles':
      handleCreateInvoiceTitle()
      return
    case 'trade-parties':
      handleCreateTradeParty()
      return
    case 'deployments':
      handleCreateDeployment()
      return
    case 'relations':
      handleCreateRelation()
      return
    default:
      return
  }
}

/** 右栏抬头的「＋」：与入口行同一个添加动作 */
const focusAddLabel = computed<string>(() => {
  const current = focus.value
  if (current === null || current.kind !== 'list') return ''
  const entry = customerInfoEntries.value.find((item) => item.key === current.panel)
  return entry !== undefined && entry.addable ? entry.addLabel : ''
})

</script>

<template>
  <DetailSheetSurface
    :open="visible"
    :embedded="embedded"
    :elevated="elevated"
    :split="splitMode === 'split'"
    :title="customer?.account_name || '客户详情'"
    @update:open="handleSurfaceOpenChange"
    @escape-key-down="handleGuardedSplitEscape"
  >
      <ApprovalSourceHeader
        v-if="sourceApproval"
        :source="sourceApproval"
        subject-label="客户详情"
        @back="emit('back')"
      />
      <!-- v2：左栏客户页常驻，右栏换内容（≥1280 并排，768–1279 整屏替换，手机沿用旧下钻栈） -->
      <DetailSplitSheet
        :mode="splitMode"
        :path="splitPath"
        :drilled="splitDrilled"
        close-label="关闭客户详情"
        @back="handleGuardedSplitBack"
        @navigate="handleGuardedSplitNavigate"
        @close="handleSurfaceOpenChange(false)"
      >
      <!-- 抽屉级动作放关闭行行尾（审批来源模式只读，没有） -->
      <template v-if="customer && !isSourceMode" #bar-extra>
        <div class="inline-flex items-center gap-space-1">
          <AskAssistantButton @click="askAssistant" />
          <DropdownMenu v-if="!embedded">
            <DropdownMenuTrigger as-child>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                class="size-control-sm rounded-pill text-muted-foreground hover:text-foreground"
                aria-label="更多操作"
                data-testid="customer-detail-more-btn"
              >
                <MoreHorizontal class="size-4" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" class="min-w-menu">
              <DropdownMenuItem data-testid="customer-detail-add-campaign" @select="addToCampaignOpen = true">
                <ListFilter class="size-4 text-brand" aria-hidden="true" />
                加入专题清单
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </template>
      <template #directory>
      <Transition name="drilldown-fade" mode="out-in">
        <DealJourneyDetailHost v-bind="elevated ? { elevated: true } : {}"
          v-if="isMobile && selectedJourneyId !== null && !isSourceMode"
          :journey-id="selectedJourneyId"
          :journey-name="selectedJourney?.name ?? ''"
          :customer-id="selectedJourneyCustomerId"
          :customer-name="selectedJourneyCustomerName"
          :journey="selectedJourney"
          :context-prefix="customerId === null ? [] : [createCustomerContextNode(customerId)]"
          embedded
          :can-edit-customer-billing="selectedTradePartyJourney !== null ? null : canEditCustomerBilling"
          :customer-member-level="journeyHostCustomerMemberLevel"
          @close="handleContextClose"
          @refresh="handleJourneyDetailRefresh"
          @note-saved="handleCollaborationNoteSaved"
          @view-customer="handleJourneyHostViewCustomer"
        />
      </Transition>

      <template v-if="!isMobile || selectedJourneyId === null || isSourceMode">
        <!-- 移动端统一详情顶栏（仅 < 768px 展示） -->
        <MobileDetailBar
          v-if="!isSourceMode"
          title="客户详情"
          @back="emit('update:visible', false)"
        >
          <template v-if="customer" #right>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              class="mobile-detail-bar-action"
              aria-label="问助手"
              data-ask-assistant
              @click="askAssistant"
            >
              <Sparkles aria-hidden="true" />
            </Button>
            <DetailSheetAddMenu :items="mobileAddItems" @select="handleMobileAddSelect" />
          </template>
        </MobileDetailBar>

        <!-- 桌面顶栏：抽屉本体即唯一白卡（< 768px 由移动顶栏与移动摘要卡承担）；审批来源模式只保留客户名称，不显示导航 -->
        <DetailSheetHead>
          <DetailHero
            :title="customer?.account_name || '客户详情'"
            :initial="customer?.account_name?.charAt(0) || '客'"
            :facts="customerHeroFacts"
          >
            <template v-if="customer" #badge>
              <StatusBadge type="licenseStatus" :status="licenseDisplayStatus(customer)" />
            </template>
          </DetailHero>
          <!-- ContextTabs 导航 -->
          <ContextTabs
            v-if="!isSourceMode"
            :tabs="navTabs"
            :active-tab="activePanel"
            class="w-full"
            @update:activeTab="handleTabChange"
          >
            <!-- 业务旅程页签的「新建商机」：和页签同一行、靠右；清单本身不再有分组标题 -->
            <template v-if="activePanel === 'journeys' && canCreateOpportunityForCustomer" #actions>
              <Button
                type="button"
                variant="outline"
                data-testid="customer-journeys-add"
                @click="handleCreateOpportunity"
              >
                <Plus class="h-3.5 w-3.5" aria-hidden="true" />
                新建商机
              </Button>
            </template>
          </ContextTabs>
        </DetailSheetHead>

        <!-- Content -->
        <ScrollArea class="flex-1" :class="isSourceMode ? 'min-h-0' : undefined">
          <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，页签与内容之间不留空 -->
          <RefreshProgressBar :active="isCustomerRefreshing" label="正在刷新客户详情…" />
          <div v-if="loading && customer === null" class="p-space-6" aria-busy="true" aria-live="polite">
            <DetailSheetSkeleton :cards="2" />
          </div>
          <div v-else-if="detailError" class="p-space-6">
            <div class="flex min-h-[320px] items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1">
              <ErrorState
                :variant="detailError.variant ?? 'error'"
                :title="detailError.title"
                :description="detailError.description"
              >
                <template #action>
                  <Button
                    v-if="detailError.retryable !== false"
                    variant="outline"
                    type="button"
                    @click="customerId !== null && loadAllData(customerId)"
                  >
                    <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                    重新加载
                  </Button>
                </template>
              </ErrorState>
            </div>
          </div>
          <div v-else class="customer-detail-sheet__body relative flex h-full flex-col gap-space-6 p-space-6 max-sm:gap-space-4">
            <!-- 进行中专题清单反显条 -->
            <EntityCampaignBacklinkBar
              v-if="customer && !isSourceMode"
              ref="campaignBacklinkRef"
              entity-type="CUSTOMER"
              :entity-id="customer.public_id || customerId"
              :readonly="isSourceMode"
              :embedded="embedded"
              @navigate="handleSurfaceOpenChange(false)"
            />
            <!-- 移动端 v2 统一 Hero 摘要卡 + 分段 Tabs（仅 < 768px 展示） -->
            <section v-if="customer && !isSourceMode" class="customer-mobile-hero mobile-detail-hero" aria-label="客户摘要">
              <div class="mobile-detail-hero__head">
                <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                  <AvatarFallback>{{ customer.account_name?.charAt(0) || '客' }}</AvatarFallback>
                </Avatar>
                <div class="mobile-detail-hero__heading">
                  <h2 class="mobile-detail-hero__title">
                    {{ customer.account_name || '客户详情' }}
                  </h2>
                  <div class="mobile-detail-hero__meta">
                    <StatusBadge
                      type="licenseStatus"
                      :status="licenseDisplayStatus(customer)"
                    />
                    <span v-if="customer.owner_info?.name">
                      {{ customer.owner_info.name }}
                    </span>
                  </div>
                </div>
              </div>
              <div class="mobile-detail-hero__kpis">
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">授权人数</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ customer.license_authorized_users ?? '-' }}
                  </span>
                </div>
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">业务旅程</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ journeys.length }}
                  </span>
                </div>
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">联系人</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ customer.contacts?.length ?? 0 }}
                  </span>
                </div>
              </div>
            </section>

            <Tabs
              v-if="!isSourceMode"
              :model-value="activePanel"
              class="customer-mobile-tabs mobile-detail-segmented-tabs"
              @update:model-value="setActivePanel"
            >
              <TabsList
                class="mobile-detail-segmented"
                aria-label="客户详情分区"
              >
                <TabsTrigger
                  v-for="tab in navTabs"
                  :key="tab.key"
                  :value="tab.key"
                  class="mobile-detail-segmented__item"
                >
                  <span>{{ tab.label }}<template v-if="tab.key === 'followup' && openTodoCount > 0"> · {{ openTodoCount }}</template></span>
                </TabsTrigger>
              </TabsList>
            </Tabs>

            <template v-if="activePanel === 'customer-info'">
              <div
                v-if="entityChangeNewEntities.length > 0"
                class="customer-entity-change-banner"
                role="status"
              >
                <div
                  v-for="relation in entityChangeNewEntities"
                  :key="relation.id"
                  class="customer-entity-change-banner__row"
                >
                  <div class="customer-entity-change-banner__content">
                    <AlertTriangle class="h-3.5 w-3.5 shrink-0 text-tone-warning" aria-hidden="true" />
                    <span>
                      已变更签约主体 → 新主体：{{ relation.related_customer.account_name }}（{{ formatRelatedCustomerLicenseText(relation.related_customer) }}）
                    </span>
                  </div>
                  <button
                    v-if="!isSourceMode"
                    type="button"
                    class="customer-entity-change-banner__link"
                    @click="handleViewRelatedCustomer(relation.related_customer.id)"
                  >
                    查看新主体 →
                  </button>
                </div>
              </div>
              <!-- 客户分析摘要（待收回款只做信号，不可点）：手机保持卡片网格，桌面为四格信息条 -->
              <section
                v-if="isMobile && customer && !isSourceMode && customerAnalysisSummary"
                class="customer-analysis-summary"
                aria-label="客户分析摘要"
                data-testid="customer-analysis-summary"
              >
                <TooltipProvider :delay-duration="200">
                  <div class="customer-analysis-summary__grid">
                    <div
                      v-for="cell in customerAnalysisSummary.cells"
                      :key="cell.key"
                      class="customer-analysis-summary__cell"
                      :data-testid="`customer-analysis-cell-${cell.key}`"
                    >
                      <span class="customer-analysis-summary__label">{{ cell.label }}</span>
                      <span
                        class="customer-analysis-summary__primary tabular-nums"
                        :data-tone="cell.primaryTone"
                      >
                        <span class="customer-analysis-summary__value-text">{{ cell.primary }}</span>
                        <Tooltip v-if="cell.primaryRiskTip">
                          <TooltipTrigger as-child>
                            <button
                              type="button"
                              class="customer-analysis-summary__risk-trigger"
                              :aria-label="cell.primaryRiskTip"
                              :data-testid="`customer-analysis-risk-tip-${cell.key}-primary`"
                            >
                              <AlertCircle v-if="cell.primaryTone === 'danger'" class="h-3.5 w-3.5" aria-hidden="true" />
                              <AlertTriangle v-else class="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </TooltipTrigger>
                          <TooltipContent side="top" :side-offset="4">
                            {{ cell.primaryRiskTip }}
                          </TooltipContent>
                        </Tooltip>
                      </span>
                      <span
                        class="customer-analysis-summary__secondary tabular-nums"
                        :data-tone="cell.secondaryTone"
                      >
                        <span class="customer-analysis-summary__value-text">{{ cell.secondary }}</span>
                        <Tooltip v-if="cell.secondaryRiskTip">
                          <TooltipTrigger as-child>
                            <button
                              type="button"
                              class="customer-analysis-summary__risk-trigger"
                              :aria-label="cell.secondaryRiskTip"
                              :data-testid="`customer-analysis-risk-tip-${cell.key}-secondary`"
                            >
                              <AlertCircle v-if="cell.secondaryTone === 'danger'" class="h-3 w-3" aria-hidden="true" />
                              <AlertTriangle v-else class="h-3 w-3" aria-hidden="true" />
                            </button>
                          </TooltipTrigger>
                          <TooltipContent side="top" :side-offset="4">
                            {{ cell.secondaryRiskTip }}
                          </TooltipContent>
                        </Tooltip>
                      </span>
                    </div>
                  </div>
                </TooltipProvider>
              </section>
              <DetailInfoStrip
                v-else-if="customer && !isSourceMode && customerAnalysisSummary"
                :items="customerInfoItems"
                class="customer-analysis-summary"
                role="group"
                aria-label="客户分析摘要"
                data-testid="customer-analysis-summary"
              >
                <template v-for="part in customerSummaryParts" :key="part.slot" #[part.slot]>
                  <span class="customer-analysis-summary__value-text">{{ part.text }}</span>
                  <Tooltip v-if="part.riskTip">
                    <TooltipTrigger as-child>
                      <button
                        type="button"
                        class="customer-analysis-summary__risk-trigger"
                        :aria-label="part.riskTip"
                        :data-testid="`customer-analysis-risk-tip-${part.cellKey}-${part.kind}`"
                      >
                        <AlertCircle v-if="part.tone === 'danger'" class="h-3.5 w-3.5" aria-hidden="true" />
                        <AlertTriangle v-else class="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </TooltipTrigger>
                    <TooltipContent side="top" :side-offset="4">
                      {{ part.riskTip }}
                    </TooltipContent>
                  </Tooltip>
                </template>
              </DetailInfoStrip>
              <!-- 客户长期笔记（全客户唯一，对齐 CRM-329 / 设计稿图 2） -->
              <CollaborationNoteCard
                v-if="customer && !isSourceMode"
                :note="customerNote"
                :loading="customerNoteLoading"
                :error="customerNoteError"
                :active-in-split="isCustomerNoteActiveInSplit"
                :compact-mobile="isMobile"
                :force-readonly="isSourceMode"
                scope-hint="customer"
                data-testid="customer-info-long-note-card"
                @open="handleOpenCustomerNote()"
                @open-history="handleOpenCustomerNote({ showHistory: true })"
                @updated="handleCustomerNoteUpdated"
                @retry="loadCustomerNote()"
              />
              <MobileAttributeCard
                v-if="isMobile"
                :title="isSourceMode ? (customer?.account_name || '基本信息') : '基本信息'"
                :tiles="customerMobileTiles"
                :items="customerMobileItems"
                :audit="customerMobileAudit"
              >
                <template #tile-license_status>
                  <StatusBadge
                    type="licenseStatus"
                    :status="licenseDisplayStatus(customer ?? {})"
                  />
                </template>
              </MobileAttributeCard>

              <!-- 授权信息：手机端整组通栏（列表悬停卡「查看全部」进入时滚动到这里）；桌面端收成入口行 -->
              <div v-if="isMobile" ref="licensesAnchor" class="scroll-mt-space-4">
              <!-- 授权信息：整组通栏，紧跟信息条（列表悬停卡「查看全部」进入时滚动到这里） -->
                <CustomerLicensesPanel
                  :key="customerId ?? 'none'"
                  :customer-id="customerId ?? ''"
                  :customer-name="customer?.account_name ?? null"
                  :licenses="customer?.licenses ?? []"
                  :can-create-opportunity="canCreateOpportunityForCustomer"
                  :can-edit-customer="canEditCurrentCustomer && !isSourceMode"
                  :mobile="isMobile"
                  @renew="handleRenewLicense"
                  @edit-customer="handleEdit"
                />
              </div>

              <!-- 桌面：团队成员弹窗归面板自己（右栏打开时也用那一个）；这里挂一个常驻实例，
                   入口行的「＋」或空行点击没开右栏也能直接弹添加框 -->
              <CustomerMembersPanel
                v-if="!isMobile"
                v-show="false"
                ref="customerMembersPanelRef"
                :customer-id="customerId ?? ''"
                :members="customerMembers"
                :can-manage-members="canManageCustomerMembers"
                :readonly="isSourceMode"
                @refresh="refreshCustomerMembers"
              />

              <!-- 桌面（v2）：入口清单；点行在右栏打开清单（窄视口整屏替换） -->
              <CustomerInfoEntryList
                v-if="!isMobile"
                :rows="customerInfoEntries"
                @open="openInfoPanel"
                @add="handleInfoPanelAdd"
              >
                <!-- Q12：「有联系人但未标决策人」的风险提示挂在联系人入口行行尾 -->
                <template v-if="decisionMakerRiskTip" #actions-contacts>
                  <Tooltip>
                    <TooltipTrigger as-child>
                      <button
                        type="button"
                        class="customer-analysis-summary__risk-trigger customer-analysis-summary__risk-trigger--label"
                        data-tone="warning"
                        :aria-label="decisionMakerRiskTip"
                        data-testid="customer-analysis-risk-tip-license_relationship-secondary"
                      >
                        <AlertTriangle class="h-3.5 w-3.5" aria-hidden="true" />
                        未标决策人
                      </button>
                    </TooltipTrigger>
                    <TooltipContent side="top" :side-offset="4">
                      {{ decisionMakerRiskTip }}
                    </TooltipContent>
                  </Tooltip>
                </template>
              </CustomerInfoEntryList>

              <!-- 手机：单列卡片，顺序与空面板收口保持不变 -->
              <template v-if="isMobile">
                <div
                  v-if="panelErrors.customerRelations"
                  class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
                >
                  <ErrorState
                    :variant="panelErrors.customerRelations.variant ?? 'error'"
                    :title="panelErrors.customerRelations.title"
                    :description="panelErrors.customerRelations.description"
                  >
                    <template #action>
                      <Button
                        v-if="panelErrors.customerRelations.retryable !== false"
                        variant="outline"
                        type="button"
                        size="sm"
                        @click="retryPanel('customerRelations')"
                      >
                        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                        重新加载
                      </Button>
                    </template>
                  </ErrorState>
                </div>
                <CustomerRelationsPanel
                  v-else
                  v-show="!isMobileEmptyPanel('relation')"
                  :relations="customerRelations"
                  :loading="panelLoading.customerRelations"
                  :show-add="!isSourceMode && canEditCurrentCustomer"
                  :can-edit="!isSourceMode && canEditCurrentCustomer"
                  :can-delete="!isSourceMode && canEditCurrentCustomer"
                  :can-navigate="!isSourceMode"
                  @add="handleCreateRelation"
                  @edit="handleEditRelation"
                  @delete="handleDeleteRelation"
                  @view-customer="handleViewRelatedCustomer"
                />

                <div
                  v-if="panelErrors.customerTradeParties"
                  class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
                >
                  <ErrorState
                    :variant="panelErrors.customerTradeParties.variant ?? 'error'"
                    :title="panelErrors.customerTradeParties.title"
                    :description="panelErrors.customerTradeParties.description"
                  >
                    <template #action>
                      <Button
                        v-if="panelErrors.customerTradeParties.retryable !== false"
                        variant="outline"
                        type="button"
                        size="sm"
                        @click="retryPanel('customerTradeParties')"
                      >
                        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                        重新加载
                      </Button>
                    </template>
                  </ErrorState>
                </div>
                <CustomerTradePartiesPanel
                  v-else
                  v-show="!isMobileEmptyPanel('trade-party')"
                  :trade-parties="customerTradeParties"
                  :loading="panelLoading.customerTradeParties"
                  :show-add="!isSourceMode && canEditCurrentCustomer"
                  :can-set-default="!isSourceMode && canEditCurrentCustomer"
                  :can-remove="!isSourceMode && canEditCurrentCustomer"
                  :can-navigate="!isSourceMode"
                  @add="handleCreateTradeParty"
                  @set-default="handleSetDefaultTradeParty"
                  @remove="handleRemoveTradeParty"
                  @view-customer="handleViewTradePartyCustomer"
                />

                <ContactsPanel
                  v-show="!isMobileEmptyPanel('contact')"
                  :customer-id="customerId ?? ''"
                  :contacts="customer?.contacts ?? []"
                  :show-add="!isSourceMode && canCreateContact"
                  :can-edit="!isSourceMode && canEditContact"
                  :can-delete="!isSourceMode && canDeleteContact"
                  :can-set-primary="!isSourceMode && canSetPrimaryContact"
                  @add="handleCreateContact"
                  @edit="handleEditContact"
                  @delete="handleDeleteContact"
                  @set-primary="handleSetPrimaryContact"
                />

                <template v-if="canViewInvoices">
                  <div v-if="panelLoading.invoiceTitles && invoiceTitles.length === 0" aria-busy="true" aria-live="polite">
                    <DetailSheetSkeleton :cards="1" />
                  </div>
                  <div
                    v-else-if="panelErrors.invoiceTitles"
                    class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
                  >
                    <ErrorState
                      :variant="panelErrors.invoiceTitles.variant ?? 'error'"
                      :title="panelErrors.invoiceTitles.title"
                      :description="panelErrors.invoiceTitles.description"
                    >
                      <template #action>
                        <Button
                          v-if="panelErrors.invoiceTitles.retryable !== false"
                          variant="outline"
                          type="button"
                          :loading="panelLoading.invoiceTitles"
                          @click="retryPanel('invoiceTitles')"
                        >
                          <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                          重试加载发票抬头
                        </Button>
                      </template>
                    </ErrorState>
                  </div>
                  <InvoicesPanel
                    v-else
                    v-show="!isMobileEmptyPanel('invoice-title')"
                    :customer-id="customerId ?? ''"
                    :invoice-titles="invoiceTitles"
                    :invoice-applications="[]"
                    :show-invoice-applications="false"
                    :show-add-title="!isSourceMode && canCreateInvoiceTitle"
                    :show-title-apply-action="false"
                    :can-edit-title="!isSourceMode && canEditInvoiceTitle"
                    :can-delete-title="!isSourceMode && canDeleteInvoiceTitle"
                    :can-set-default-title="!isSourceMode && canSetDefaultInvoiceTitle"
                    @add="handleCreateInvoiceTitle"
                    @edit="handleEditInvoiceTitle"
                    @delete="handleDeleteInvoiceTitle"
                    @set-default="handleSetDefaultInvoiceTitle"
                  />
                </template>

                <div v-if="panelLoading.deployments && deployments.length === 0" aria-busy="true" aria-live="polite">
                  <DetailSheetSkeleton :cards="1" />
                </div>
                <div
                  v-else-if="panelErrors.deployments"
                  class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
                >
                  <ErrorState
                    :variant="panelErrors.deployments.variant ?? 'error'"
                    :title="panelErrors.deployments.title"
                    :description="panelErrors.deployments.description"
                  >
                    <template #action>
                      <Button
                        v-if="panelErrors.deployments.retryable !== false"
                        variant="outline"
                        type="button"
                        :loading="panelLoading.deployments"
                        @click="retryPanel('deployments')"
                      >
                        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                        重试加载部署信息
                      </Button>
                    </template>
                  </ErrorState>
                </div>
                <LicensePanel
                  v-else
                  v-show="!isMobileEmptyPanel('deployment')"
                  :customer-id="customerId ?? ''"
                  :customer-name="customer?.account_name ?? null"
                  :license-applications="[]"
                  :deployments="deployments"
                  :show-license-applications="false"
                  :show-add-deployment="!isSourceMode && canCreateDeployment"
                  :can-delete-deployment="!isSourceMode && canDeleteDeployment"
                  @add-deployment="handleCreateDeployment"
                  @delete-deployment="handleDeleteDeployment"
                />
              </template>

              <!-- 客户团队：手机是卡片；桌面并入顶栏头像栈，面板保持挂载以打开成员弹窗 -->
              <div v-if="isMobile && panelLoading.customerMembers && customerMembers.length === 0" aria-busy="true" aria-live="polite">
                <DetailSheetSkeleton :cards="1" />
              </div>
              <div
                v-else-if="panelErrors.customerMembers"
                class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
              >
                <ErrorState
                  :variant="panelErrors.customerMembers.variant ?? 'error'"
                  :title="panelErrors.customerMembers.title"
                  :description="panelErrors.customerMembers.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.customerMembers.retryable !== false"
                      variant="outline"
                      type="button"
                      :loading="panelLoading.customerMembers"
                      @click="retryPanel('customerMembers')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重试加载客户团队
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <CustomerMembersPanel
                v-else
                v-show="isMobile && !isMobileEmptyPanel('member')"
                :customer-id="customerId ?? ''"
                :members="customerMembers"
                ref="customerMembersPanelRef"
                :can-manage-members="canManageCustomerMembers"
                :readonly="isSourceMode"
                @refresh="refreshCustomerMembers"
              />

              <div
                v-if="mobileEmptyPanelRows.length > 0"
                class="mobile-empty-group"
                role="list"
                aria-label="暂无内容的模块"
              >
                <template v-for="row in mobileEmptyPanelRows" :key="row.id">
                  <button
                    v-if="row.creatable"
                    type="button"
                    role="listitem"
                    class="mobile-empty-group__row mobile-empty-group__row--action"
                    :aria-label="`${row.label}：暂无，点击新建`"
                    @click="handleMobileAddSelect(row.id)"
                  >
                    <span class="mobile-empty-group__title">{{ row.label }}</span>
                    <span class="mobile-empty-group__hint">
                      暂无
                      <ChevronRight aria-hidden="true" />
                    </span>
                  </button>
                  <div v-else role="listitem" class="mobile-empty-group__row">
                    <span class="mobile-empty-group__title">{{ row.label }}</span>
                    <span class="mobile-empty-group__hint">暂无</span>
                  </div>
                </template>
              </div>
            </template>

            <!-- 根据 activePanel 显示对应面板 -->
            <div v-if="activePanel === 'followup' && panelLoading.followUps && timeline.items.value.length === 0" aria-busy="true" aria-live="polite">
              <DetailSheetSkeleton :cards="1" />
            </div>
            <div
              v-else-if="activePanel === 'followup' && panelErrors.followUps"
              class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
            >
              <ErrorState
                :variant="panelErrors.followUps.variant ?? 'error'"
                :title="panelErrors.followUps.title"
                :description="panelErrors.followUps.description"
              >
                <template #action>
                  <Button
                    v-if="panelErrors.followUps.retryable !== false"
                    variant="outline"
                    type="button"
                    :loading="panelLoading.followUps"
                    @click="retryPanel('followUps')"
                  >
                    <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                    重试加载客户动态
                  </Button>
                </template>
              </ErrorState>
            </div>
            <CustomerTimelinePanel
              v-else-if="activePanel === 'followup' && customerId !== null"
              ref="timelinePanelRef"
              :reader="isMobile ? 'dialog' : 'external'"
              :highlighted-reading-id="focus?.kind === 'reader' ? (timelinePanelRef?.readingItem?.id ?? null) : searchHighlightedActivityId"
              :timeline="timeline"
              :customer-id="customerId"
              :customer-name="customer?.account_name ?? ''"
              :current-user-id="String(userStore.userInfo?.id ?? '')"
              :can-create="canCreateActivity"
              :can-manage-customer-members="canAddCustomerMember"
              :show-quick-input="!isMobile"
              :journeys="journeys"
              :initial-journey-id="targetJourneyId ?? null"
              :readonly="isSourceMode"
              :target-discussion-id="targetDiscussionId ?? null"
              :target-activity-id="targetActivityId ?? null"
              :retrying-ids="retryingActivityIds"
              v-bind="elevated ? { elevated: true } : {}"
              @add="handleCreateFollowUp"
              @created="handleFollowUpSuccess"
              @discussion-mutated="handleMobileDiscussionCreated"
              @quick-input-dirty-change="quickInputDirty = $event"
              @process="handleFollowUpProcess"
              @delete="handleFollowUpDelete"
              @view-journey="handleTimelineViewJourney"
              @filter-change="handleTimelineFilterChange"
              @open-reading="openTimelineReader"
              @todo-count-change="openTodoCount = $event.openCount"
              @todo-changed="emit('refresh')"
              @collaborators-granted="handleDiscussionCollaboratorsGranted"
            />

            <div v-if="activePanel === 'journeys' && panelLoading.journeys && journeys.length === 0" aria-busy="true" aria-live="polite">
              <DetailSheetSkeleton :cards="1" />
            </div>
            <div
              v-else-if="activePanel === 'journeys' && panelErrors.journeys"
              class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
            >
              <ErrorState
                :variant="panelErrors.journeys.variant ?? 'error'"
                :title="panelErrors.journeys.title"
                :description="panelErrors.journeys.description"
              >
                <template #action>
                  <Button
                    v-if="panelErrors.journeys.retryable !== false"
                    variant="outline"
                    type="button"
                    :loading="panelLoading.journeys"
                    @click="retryPanel('journeys')"
                  >
                    <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                    重试加载业务旅程
                  </Button>
                </template>
              </ErrorState>
            </div>
            <template v-else-if="activePanel === 'journeys'">
              <DealJourneysPanel
                :customer-id="customerId ?? ''"
                :journeys="journeys"
                :highlighted-journey-id="focus?.kind === 'journey' ? focus.journeyId : highlightedJourneyId"
                :restore-focus-journey-id="restoreFocusJourneyId"
                :show-add="isMobile && canCreateOpportunityForCustomer"
                :can-copy="canCreateOpportunityForCustomer"
                @add="handleCreateOpportunity"
                @view="handleViewJourney"
                @copy="handleCopyJourney"
              />
              <div
                v-if="panelErrors.tradePartyJourneys"
                class="flex items-center justify-center rounded-lg border border-hairline bg-card p-space-6 shadow-1"
              >
                <ErrorState
                  :variant="panelErrors.tradePartyJourneys.variant ?? 'error'"
                  :title="panelErrors.tradePartyJourneys.title"
                  :description="panelErrors.tradePartyJourneys.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.tradePartyJourneys.retryable !== false"
                      variant="outline"
                      type="button"
                      :loading="panelLoading.tradePartyJourneys"
                      @click="retryPanel('tradePartyJourneys')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重试加载替其他客户签约的业务旅程
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <TradePartyDealJourneysPanel
                v-else-if="tradePartyJourneys.length > 0"
                :journeys="tradePartyJourneys"
                :loading="panelLoading.tradePartyJourneys"
                @view="handleViewJourney($event.public_id)"
              />
            </template>
          </div>
        </ScrollArea>

        <!-- Footer -->
        <!-- 并排 / 原地替换时目录不带底栏（v2：动作跟着右栏走） -->
        <DetailSheetFooter
          v-if="!isSourceMode && splitMode === 'single' && (hasDesktopFooterAction || hasMobileFooterAction)"
          class="customer-detail-sheet__footer mobile-detail-sheet-footer px-space-6 py-space-4 border-t border-hairline"
          :class="{
            'customer-detail-sheet__footer--desktop-empty': !hasDesktopFooterAction,
            'customer-detail-sheet__footer--mobile-empty': !hasMobileFooterAction,
          }"
        >
          <!-- v2：三个页签的桌面底栏统一是「编辑客户」（纯文字）；手机端仍只在客户信息页签显示 -->
          <Button
            v-if="canEditCurrentCustomer && (activePanel === 'customer-info' || !isMobile)"
            variant="outline"
            type="button"
            data-testid="customer-detail-edit"
            @click="handleEdit"
          >
            编辑
          </Button>

          <template v-if="activePanel === 'customer-info' && canCreateActivity">
            <Button
              variant="default"
              type="button"
              class="customer-detail-sheet__footer-mobile-only"
              @click="handleCreateFollowUp"
            >
              <Plus class="h-3.5 w-3.5" aria-hidden="true" />
              记跟进
            </Button>
          </template>

          <template v-else-if="activePanel === 'followup' && canCreateActivity">
            <Button variant="default" type="button" class="customer-detail-sheet__footer-mobile-only" @click="handleCreateFollowUp">
              <Plus class="h-3.5 w-3.5" aria-hidden="true" />
              记跟进
            </Button>
          </template>

          <template v-else-if="activePanel === 'journeys' && canCreateOpportunityForCustomer">
            <Button variant="default" type="button" class="customer-detail-sheet__footer-mobile-only" @click="handleCreateOpportunity">
              <Plus class="h-3.5 w-3.5" aria-hidden="true" />
              新建商机
            </Button>
          </template>
        </DetailSheetFooter>
      </template>
      </template>

        <template #focus>
          <DealJourneyDetailHost
            v-if="focus?.kind === 'journey'"
            ref="splitHostRef"
            v-bind="elevated ? { elevated: true } : {}"
            :journey-id="focus.journeyId"
            :journey-name="selectedJourney?.name ?? ''"
            :customer-id="selectedJourneyCustomerId"
            :customer-name="selectedJourneyCustomerName"
            :journey="selectedJourney"
            embedded
            hide-header
            :max-depth="2"
            :can-edit-customer-billing="selectedTradePartyJourney !== null ? null : canEditCustomerBilling"
            :customer-member-level="journeyHostCustomerMemberLevel"
            @close="closeFocus"
            @refresh="handleJourneyDetailRefresh"
            @note-saved="handleCollaborationNoteSaved"
            @view-customer="handleJourneyHostViewCustomer"
          />

          <div v-else-if="focus?.kind === 'list'" class="customer-focus-pane" data-testid="customer-focus-pane">
            <!-- 客户信息右栏：所有清单都是同一种表结构（PaperList：列名行 + 发丝线分隔的行），
                 抬头已有「标题 · N」和「＋」，这里不再画分组标题；加载 / 出错状态也不套阴影卡 -->
            <template v-if="focus.panel === 'licenses'">
              <CustomerLicensesPane
                :key="customerId ?? 'none'"
                :customer-id="customerId ?? ''"
                :customer-name="customer?.account_name ?? null"
                :licenses="customer?.licenses ?? []"
                :can-create-opportunity="canCreateOpportunityForCustomer"
                :can-edit-customer="canEditCurrentCustomer && !isSourceMode"
                @renew="handleRenewLicense"
                @edit-customer="handleEdit"
              />
            </template>
            <template v-else-if="focus.panel === 'contacts'">
              <CustomerContactsPane
                :contacts="customer?.contacts ?? []"
                :can-edit="!isSourceMode && canEditContact"
                :can-delete="!isSourceMode && canDeleteContact"
                :can-set-primary="!isSourceMode && canSetPrimaryContact"
                @edit="handleEditContact"
                @delete="handleDeleteContact"
                @set-primary="handleSetPrimaryContact"
              />
            </template>
            <template v-else-if="focus.panel === 'members'">
              <CustomerMembersPanel
                ref="customerMembersFocusRef"
                paper
                :customer-id="customerId ?? ''"
                :members="customerMembers"
                :can-manage-members="canManageCustomerMembers"
                :readonly="isSourceMode"
                @refresh="refreshCustomerMembers"
              />
            </template>
            <template v-else-if="focus.panel === 'invoice-titles' && canViewInvoices">
              <div v-if="panelLoading.invoiceTitles && invoiceTitles.length === 0" aria-busy="true" aria-live="polite">
                <DetailSheetSkeleton :cards="1" />
              </div>
              <div v-else-if="panelErrors.invoiceTitles" class="customer-focus-pane__state">
                <ErrorState
                  :variant="panelErrors.invoiceTitles.variant ?? 'error'"
                  :title="panelErrors.invoiceTitles.title"
                  :description="panelErrors.invoiceTitles.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.invoiceTitles.retryable !== false"
                      variant="outline"
                      type="button"
                      :loading="panelLoading.invoiceTitles"
                      @click="retryPanel('invoiceTitles')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重试加载发票抬头
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <CustomerInvoiceTitlesPane
                v-else
                :titles="invoiceTitles"
                :can-edit-title="!isSourceMode && canEditInvoiceTitle"
                :can-delete-title="!isSourceMode && canDeleteInvoiceTitle"
                :can-set-default-title="!isSourceMode && canSetDefaultInvoiceTitle"
                @edit="handleEditInvoiceTitle"
                @delete="handleDeleteInvoiceTitle"
                @set-default="handleSetDefaultInvoiceTitle"
              />
            </template>
            <template v-else-if="focus.panel === 'trade-parties'">
              <div v-if="panelErrors.customerTradeParties" class="customer-focus-pane__state">
                <ErrorState
                  :variant="panelErrors.customerTradeParties.variant ?? 'error'"
                  :title="panelErrors.customerTradeParties.title"
                  :description="panelErrors.customerTradeParties.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.customerTradeParties.retryable !== false"
                      variant="outline"
                      type="button"
                      size="sm"
                      @click="retryPanel('customerTradeParties')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重新加载
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <CustomerTradePartiesPane
                v-else
                :trade-parties="customerTradeParties"
                :can-set-default="!isSourceMode && canEditCurrentCustomer"
                :can-remove="!isSourceMode && canEditCurrentCustomer"
                :can-navigate="!isSourceMode"
                @set-default="handleSetDefaultTradeParty"
                @remove="handleRemoveTradeParty"
                @view-customer="handleViewTradePartyCustomer"
              />
            </template>
            <template v-else-if="focus.panel === 'deployments'">
              <div v-if="panelLoading.deployments && deployments.length === 0" aria-busy="true" aria-live="polite">
                <DetailSheetSkeleton :cards="1" />
              </div>
              <div v-else-if="panelErrors.deployments" class="customer-focus-pane__state">
                <ErrorState
                  :variant="panelErrors.deployments.variant ?? 'error'"
                  :title="panelErrors.deployments.title"
                  :description="panelErrors.deployments.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.deployments.retryable !== false"
                      variant="outline"
                      type="button"
                      :loading="panelLoading.deployments"
                      @click="retryPanel('deployments')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重试加载部署信息
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <CustomerDeploymentsPane
                v-else
                :deployments="deployments"
                :can-delete="!isSourceMode && canDeleteDeployment"
                @delete="handleDeleteDeployment"
              />
            </template>
            <template v-else-if="focus.panel === 'relations'">
              <div v-if="panelErrors.customerRelations" class="customer-focus-pane__state">
                <ErrorState
                  :variant="panelErrors.customerRelations.variant ?? 'error'"
                  :title="panelErrors.customerRelations.title"
                  :description="panelErrors.customerRelations.description"
                >
                  <template #action>
                    <Button
                      v-if="panelErrors.customerRelations.retryable !== false"
                      variant="outline"
                      type="button"
                      size="sm"
                      @click="retryPanel('customerRelations')"
                    >
                      <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
                      重新加载
                    </Button>
                  </template>
                </ErrorState>
              </div>
              <CustomerRelationsPane
                v-else
                :relations="customerRelations"
                :can-edit="!isSourceMode && canEditCurrentCustomer"
                :can-delete="!isSourceMode && canEditCurrentCustomer"
                :can-navigate="!isSourceMode"
                @edit="handleEditRelation"
                @delete="handleDeleteRelation"
                @view-customer="handleViewRelatedCustomer"
              />
            </template>
            <!-- 档案：字段表 + 记录信息行，不是清单；抬头已有「档案」，不再重复分组标题 -->
            <div v-else-if="focus.panel === 'archive'" class="customer-focus-pane__spec">
              <DetailFieldTable :items="customerArchiveItems">
                <template #value-owner>
                  <PersonAvatar
                    :name="customer?.owner_info?.name"
                    :seed="customer?.owner_info?.id ?? customer?.owner_id"
                  />
                </template>
                <template #value-product>
                  <span data-testid="customer-detail-products">{{ customerProductNames }}</span>
                </template>
              </DetailFieldTable>
              <DetailRecordMeta v-if="customer" offset>
                <span class="record-meta__who">
                  <PersonAvatar
                    :name="customer.creator_info?.name"
                    :seed="customer.creator_info?.id ?? customer.creator_id"
                  />
                </span>
                <span>创建 · {{ formatDate(customer.created_time) }}</span>
                <span class="record-meta__sep" aria-hidden="true">·</span>
                <span>最后修改 {{ formatDate(customer.last_modified_time) }}</span>
              </DetailRecordMeta>
            </div>
          </div>

          <CustomerTimelineReader
            v-else-if="focus?.kind === 'reader' && timelinePanelRef?.readingItem"
            :item="timelinePanelRef.readingItem"
            :position="timelinePanelRef.readingIndex + 1"
            :total="timelinePanelRef.readingTotal"
            :has-prev="timelinePanelRef.readingIndex > 0"
            :has-next="timelinePanelRef.readingHasNext"
            :loading-next="timeline.loadingMore.value"
            :can-delete="timelinePanelRef.readingCanDelete"
            :can-process="timelinePanelRef.readingCanProcess"
            :retrying="timelinePanelRef.readingItem !== null && retryingActivityIds.includes(timelinePanelRef.readingItem.activity.id)"
            @prev="timelinePanelRef?.showPrevReading()"
            @next="timelinePanelRef?.showNextReading()"
            @process="timelinePanelRef?.processReading()"
            @delete="timelinePanelRef?.deleteReading()"
            @view-journey="handleTimelineViewJourney"
          />

          <CollaborationNoteSplitPane
            v-else-if="focus?.kind === 'note'"
            ref="notePaneRef"
            :key="`customer-note-${focus.entityType}-${focus.entityId}`"
            :entity-type="focus.entityType"
            :entity-id="focus.entityId"
            :initial-note="focus.initialNote"
            :initial-show-history="focus.initialShowHistory === true"
            :force-readonly="isSourceMode"
            :elevated="elevated"
            @saved="handleCollaborationNoteSaved"
            @updated="handleCustomerNoteUpdated"
            @close="handleSplitBack"
          />
        </template>

        <template v-if="focus?.kind === 'note'" #focus-title>
          <CollaborationNoteHeaderBar part="title" :pane="notePaneRef" />
        </template>

        <template #focus-extra>
          <CollaborationNoteHeaderBar
            v-if="focus?.kind === 'note'"
            part="actions"
            :pane="notePaneRef"
          />
          <template v-else>
            <FieldHelpTip v-if="focusHelp" :label="focusHelp.label">{{ focusHelp.text }}</FieldHelpTip>
            <Tooltip v-if="focusAddLabel !== ''">
              <TooltipTrigger as-child>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  :aria-label="focusAddLabel"
                  data-testid="customer-focus-add"
                  @click="focus?.kind === 'list' && handleInfoPanelAdd(focus.panel)"
                >
                  <Plus class="h-4 w-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent>{{ focusAddLabel }}</TooltipContent>
            </Tooltip>
          </template>
        </template>
      </DetailSplitSheet>
      <ApprovalSourceFooter v-if="isSourceMode" @back="emit('back')" />
  </DetailSheetSurface>

  <!-- Dialogs -->
  <FollowUpFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :open="followUpDialogOpen"
    @update:open="followUpDialogOpen = $event"
    @success="handleFollowUpSuccess"
  />

  <DiscussionCreateDialog
    v-if="customer && !isSourceMode"
    v-model:open="discussionCreateDialogOpen"
    :customer-id="customer.public_id"
    :customer-name="customer.account_name"
    :journeys="journeys"
    v-bind="elevated ? { elevated: true } : {}"
    @created="handleMobileDiscussionCreated"
    @collaborators-granted="handleDiscussionCollaboratorsGranted"
  />

  <CollaborationTodoCreateDialog
    v-if="customer && !isSourceMode"
    v-model:open="todoCreateDialogOpen"
    mode="create"
    :locked-entity="mobileTodoEntityOptions.length === 1 ? mobileTodoEntityOptions[0] ?? null : null"
    :entity-options="mobileTodoEntityOptions.length > 1 ? mobileTodoEntityOptions : []"
    elevated
    @saved="handleCustomerTodoChanged"
  />
  <CustomerFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    mode="edit"
    :customer-id="customerId"
    :customer="customer ?? null"
    :open="customerEditDialogOpen"
    @update:open="customerEditDialogOpen = $event"
    @success="handleCustomerEditSuccess"
  />

  <ContactFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :open="contactDialogOpen"
    :contact="editingContact"
    :available-contacts="customer?.contacts ?? []"
    @update:open="handleContactDialogClose"
    @success="handleContactSuccess"
    @open-existing="handleOpenExistingContact"
  />

  <OpportunityFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :customer-name="customer?.account_name"
    :customer-locked="true"
    :copy-source="copySourceOpportunity"
    :default-product-public-id="renewalPrefill?.productPublicId ?? null"
    :default-purchase-type="renewalPrefill ? PurchaseType.RENEWAL : null"
    :open="opportunityDialogOpen"
    @update:open="handleOpportunityDialogOpenChange"
    @success="handleOpportunitySuccess"
  />

  <InvoiceTitleFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :open="invoiceTitleDialogOpen"
    :invoice-title="editingInvoiceTitle"
    allow-open-existing
    @update:open="handleInvoiceTitleDialogClose"
    @success="handleInvoiceTitleSuccess"
    @open-existing="handleOpenExistingInvoiceTitle"
  />

  <DeploymentInfoFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :open="deploymentDialogOpen"
    @update:open="deploymentDialogOpen = $event"
    @success="handleDeploymentSuccess"
  />

  <CustomerRelationDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :current-customer="customer"
    :open="relationDialogOpen"
    :relation="editingRelation"
    @update:open="handleRelationDialogClose"
    @success="handleRelationSuccess"
  />

  <CustomerTradePartyDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="customerId !== null"
    :customer-id="customerId"
    :current-customer="customer"
    :open="tradePartyDialogOpen"
    @update:open="handleTradePartyDialogClose"
    @success="handleTradePartySuccess"
  />

  <!-- 单条加入专题清单弹窗 -->
  <AddToCampaignDialog
    v-if="customer && !isSourceMode && !embedded"
    v-model:open="addToCampaignOpen"
    entity-type="CUSTOMER"
    :entity-ids="[customer.public_id || String(customerId ?? '')]"
    elevated
    @added="void campaignBacklinkRef?.refresh()"
  />

  <CollaborationNoteModal
    v-if="noteModalTarget !== null"
    :open="noteModalOpen"
    :entity-type="noteModalTarget.entityType"
    :entity-id="noteModalTarget.entityId"
    :initial-note="noteModalTarget.initialNote"
    :initial-show-history="noteModalTarget.initialShowHistory === true"
    :force-readonly="isSourceMode"
    :elevated="true"
    @update:open="noteModalOpen = $event"
    @saved="handleCollaborationNoteSaved"
    @updated="handleCustomerNoteUpdated"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-empty-group {
  overflow: hidden;
  border: 1px solid hsl(var(--border) / 0.55);
  border-radius: var(--mobile-panel-radius);
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow);
}

.mobile-empty-group__row {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  min-height: var(--touch-target);
  padding: 0 14px;
  border: 0;
  background: transparent;
  text-align: left;

  & + &::before {
    content: '';
    position: absolute;
    top: 0;
    left: 14px;
    right: 14px;
    height: 1px;
    background: hsl(var(--border) / 0.7);
  }
}

.mobile-empty-group__row--action {
  cursor: pointer;

  &:active {
    background: hsl(var(--muted) / 0.5);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring));
    outline-offset: -2px;
  }
}

.mobile-empty-group__title {
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

.mobile-empty-group__hint {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground) / 0.75);

  svg {
    width: 14px;
    height: 14px;
  }
}

.drilldown-fade-enter-active,
.drilldown-fade-leave-active {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  transition: opacity var(--duration-base) var(--ease-standard), transform var(--duration-base) var(--ease-standard);
}

.drilldown-fade-enter-from,
.drilldown-fade-leave-to {
  opacity: 0;
  transform: translateX(8px);
}

.customer-entity-change-banner {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding: $space-4;
  border-radius: var(--radius-lg);
  border: 1px solid var(--hairline);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  line-height: 1.5;
}

.customer-entity-change-banner__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  flex-wrap: wrap;
}

.customer-entity-change-banner__content {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.customer-entity-change-banner__link {
  flex-shrink: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--brand));
  font-size: var(--font-size-body);
  font-weight: 500;
  cursor: pointer;

  &:hover {
    text-decoration: underline;
  }
}

// v2 右栏清单：一张纸上滚动的正文
// 右栏正文：清单紧贴抬头（图 73 .ptab 4px 24px 24px）
.customer-focus-pane {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: $space-2;
  min-height: 0;
  padding: $space-1 $space-6 $space-6;
  overflow-y: auto;
}

// 加载失败：一行发丝边的状态框，不带阴影（阴影在右栏里会被裁成半截）
.customer-focus-pane__state {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: $space-6;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
}

// 档案：字段网格，和清单的列名行同一高度起步
.customer-focus-pane__spec {
  margin-top: $space-3;
}

.customer-detail-sheet__footer {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: flex-end;
  gap: $space-2;
}

@media (min-width: $bp-sm) {
  .customer-detail-sheet__footer--desktop-empty {
    display: none;
  }
}

.customer-mobile-hero,
.customer-mobile-tabs,
.customer-detail-sheet__footer-mobile-only {
  display: none;
}

.customer-analysis-summary__value-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

// 风险触发器：桌面信息条里跟随所在值的语气色；挂在联系人分组标题时自带 data-tone
.customer-analysis-summary__risk-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  padding: 0;
  border: none;
  background: transparent;
  cursor: help;
  border-radius: 9999px;
  line-height: 1;

  &:not([data-tone]) {
    color: inherit;
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring));
    outline-offset: 2px;
  }
}

.customer-analysis-summary__risk-trigger--label {
  gap: 4px;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 500;
}

@media (max-width: $bp-sm - 1) {
  // 手机子面板卡沿用改造前的覆盖：无边框、20px 圆角、移动端阴影（原 :deep(.list-card) 规则）
  :deep(.grp--mobile-card) {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .customer-mobile-hero {
    display: flex;
  }

  .customer-mobile-tabs {
    display: block;
  }

  .customer-detail-sheet__body {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    overflow-x: hidden;
  }

  // 手机端分析摘要保持 2×2 卡片网格
  .customer-analysis-summary {
    display: flex;
    flex-direction: column;
    gap: $space-3;
  }

  .customer-analysis-summary__grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: $space-3;
  }

  .customer-analysis-summary__cell {
    display: flex;
    flex-direction: column;
    gap: $space-1;
    min-width: 0;
    padding: $space-3;
    border-radius: var(--radius-md);
    border: 1px solid var(--hairline);
    background: hsl(var(--card));
    box-shadow: var(--shadow-1);
  }

  .customer-analysis-summary__label {
    font-size: var(--font-size-caption);
    color: hsl(var(--muted-foreground));
    line-height: 16px;
  }

  .customer-analysis-summary__primary {
    display: flex;
    align-items: center;
    gap: $space-1;
    min-width: 0;
    max-width: 100%;
    font-size: var(--font-size-body);
    font-weight: 600;
    line-height: 20px;

    &:not([data-tone]) {
      color: hsl(var(--foreground));
    }
  }

  .customer-analysis-summary__secondary {
    display: flex;
    align-items: center;
    gap: $space-1;
    min-width: 0;
    max-width: 100%;
    font-size: var(--font-size-caption);
    line-height: 16px;

    &:not([data-tone]) {
      color: hsl(var(--muted-foreground));
    }
  }

  .customer-detail-sheet__footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    background: hsl(var(--card));
    padding: 10px 16px calc(10px + var(--safe-bottom));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: nowrap;
    justify-content: stretch;
    gap: 10px;

    :deep(button) {
      min-height: var(--touch-target);
      flex: 1 1 0;
    }
  }

  .customer-detail-sheet__footer--mobile-empty {
    display: none;
  }

  .customer-detail-sheet__footer-mobile-only {
    display: inline-flex;
  }
}

</style>
