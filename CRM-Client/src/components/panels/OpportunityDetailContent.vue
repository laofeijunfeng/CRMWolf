<script setup lang="ts">
/**
 * OpportunityDetailContent.vue - 可复用商机详情内容组件
 *
 * 仅负责商机自己的基本信息、审批进度、商机进度与编辑 / 赢 / 输。
 * 合同 / 回款 / 发票 / License 在客户 → 业务旅程里操作。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import {
  AlertCircle,
  Box,
  Building2,
  Calendar,
  CalendarCheck,
  CalendarClock,
  Handshake,
  KeyRound,
  Layers,
  ListChecks,
  ListFilter,
  MoreHorizontal,
  RefreshCw,
  Route,
  ShieldCheck,
  ShoppingBag,
  Target,
  Sparkles,
  User,
  Users,
  Wallet
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { daysUntilText, formatCurrency, formatLocalDate } from '@/utils/format'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { formatOpportunityProductName, formatOpportunityProductSummary } from '@/utils/opportunityProduct'
import { AmountText, PersonAvatar } from '@/components/crmwolf'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRecordMeta,
  DetailSheetAddMenu,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  MobileDetailBar,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem
} from '@/components/ui/detail-sheet'
import EntityCollaborationTodosGroup from '@/components/todo/EntityCollaborationTodosGroup.vue'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import AddToCampaignDialog from '@/components/campaigns/AddToCampaignDialog.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator
} from '@/components/ui/breadcrumb'
import { ScrollArea } from '@/components/ui/scroll-area'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import RefreshProgressBar from '@/components/crmwolf/RefreshProgressBar.vue'
import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import OpportunityWinDialog from '@/components/dialogs/OpportunityWinDialog.vue'
import OpportunityLoseDialog from '@/components/dialogs/OpportunityLoseDialog.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import EntityDiscussionSection from '@/components/discussions/EntityDiscussionSection.vue'
import DiscussionInboxTrigger from '@/components/discussions/DiscussionInboxTrigger.vue'
import CollaborationNoteCard from '@/components/notes/CollaborationNoteCard.vue'
import RecentFormalActivitiesSection from '@/components/notes/RecentFormalActivitiesSection.vue'
import { collaborationNoteApi, type CollaborationNoteResponse } from '@/api/collaborationNote'
import { opportunityApi, type Opportunity } from '@/api/opportunity'
import approvalGenericApi from '@/api/approvalGeneric'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { customerDetailRoute } from '@/utils/customerRoutes'
import { askAssistantRoute, stashContextRecord } from '@/components/agent/askAssistantRoute'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { DealJourneyLink } from '@/components/panels/journeyLink'

interface CustomerContext {
  customerId: string
  customerName?: string | undefined
}

/** 底栏「推进阶段」只依赖步骤器暴露的这两项 */
interface OpportunityStageStepperExpose {
  advanceToNext: () => Promise<void>
  canAdvanceToNext: boolean
}

interface Props {
  elevated?: boolean
  opportunityId: string
  embedded?: boolean
  showBreadcrumb?: boolean
  customerContext?: CustomerContext | null
  /** 只读查看（审批下钻）：隐藏所有变更、审批与跳转入口 */
  readonly?: boolean
  /** 从业务旅程打开时传 true：抬头右侧不再放「所属旅程 ›」（路径里已有旅程） */
  hideJourneyLink?: boolean
  /** 并排右栏开着时传 true：目录（这条商机）不带底栏 */
  hideFooter?: boolean
  /** 从内部讨论直达（@提醒或 URL discussionId）打开时定位并高亮目标讨论 */
  targetDiscussionId?: string | null | undefined
  /** 右栏正在编辑或查看当前商机的大单协作笔记时高亮左栏卡片 */
  noteActiveInSplit?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  showBreadcrumb: true,
  customerContext: null,
  readonly: false,
  hideJourneyLink: false,
  hideFooter: false,
  targetDiscussionId: null,
  noteActiveInSplit: false,
})

const emit = defineEmits<{
  'back': []
  'close': []
  'refresh': []
  'edit': [opportunityId: string]
  'view-journey': [link: DealJourneyLink]
  'open-note': [note: CollaborationNoteResponse | null]
}>()

const permissionStore = usePermissionStore()
const userStore = useUserStore()

const loading = ref(false)
const loadError = ref(false)
/** 只读模式下 403/404 的内联错误；其它错误仍走原有提示 */
const loadFeedbackError = ref<FeedbackError | null>(null)
const contentRootRef = ref<HTMLElement | null>(null)
const opportunity = ref<Opportunity | null>(null)
const isStageComplete = ref(false)
const stageWinProbability = ref(0)

const winDialogOpen = ref(false)
const loseDialogOpen = ref(false)

const editDialogOpen = ref(false)
const copyDialogOpen = ref(false)
const editMode = ref<'normal' | 'resubmit'>('normal')
const dealNote = ref<CollaborationNoteResponse | null>(null)
const dealNoteLoading = ref(false)
const dealNoteError = ref<string | null>(null)
let dealNoteRequestId = 0

async function loadDealNote(entityId?: string): Promise<void> {
  const targetId = (entityId !== undefined && entityId !== '')
    ? entityId
    : (opportunity.value?.public_id ?? props.opportunityId)
  if (targetId === '') return
  const reqId = ++dealNoteRequestId
  dealNoteLoading.value = true
  dealNoteError.value = null
  try {
    const resp = await collaborationNoteApi.get({
      entityType: 'OPPORTUNITY',
      entityId: targetId,
      includeRecentActivities: true,
    })
    if (reqId !== dealNoteRequestId) return
    dealNote.value = resp
  } catch {
    if (reqId !== dealNoteRequestId) return
    dealNoteError.value = '加载大单协作笔记失败'
  } finally {
    if (reqId === dealNoteRequestId) {
      dealNoteLoading.value = false
    }
  }
}

function syncDealNote(saved: CollaborationNoteResponse): void {
  const existingActivities = dealNote.value?.recent_activities ?? []
  dealNote.value = {
    ...saved,
    recent_activities: saved.recent_activities.length > 0 ? saved.recent_activities : existingActivities,
  }
}
const pendingResubmitAfterEdit = ref(false)
const approvalProcessReloadKey = ref(0)

/** 桌面「阶段进度」里的步骤器；手机端步骤器不挂这个 ref，所以手机底栏不出「推进阶段」 */
const stageStepperRef = ref<OpportunityStageStepperExpose | null>(null)
const stageAdvancing = ref(false)

const currentUserId = computed(() => String(userStore.userInfo?.id ?? ''))
const isOwner = computed(() =>
  opportunity.value !== null && opportunity.value.owner_id === currentUserId.value
)
const canCreateOpportunity = computed(() => permissionStore.hasPermission('opportunity:create'))
const canEditOpportunity = computed(() => {
  if (opportunity.value === null) return false
  if (permissionStore.hasPermission('opportunity:edit:all')) return true
  return permissionStore.hasPermission('opportunity:edit:own') && isOwner.value
})
const canAdvanceOpportunityStage = computed(() =>
  canEditOpportunity.value && isActive.value && isApprovalApproved.value
)
const canWin = computed(() =>
  canEditOpportunity.value && permissionStore.hasPermission('opportunity:win')
)
const canLose = computed(() =>
  canEditOpportunity.value && permissionStore.hasPermission('opportunity:lose')
)
const lossUnavailableReason = computed(() => {
  const reason = opportunity.value?.loss_unavailable_reason
  return typeof reason === 'string' && reason.trim() !== '' ? reason.trim() : undefined
})

const isActive = computed(() => opportunity.value?.status === 0)
const approvalPhase = computed(() => opportunity.value?.approval_phase)
const isApprovalPending = computed(() => approvalPhase.value === 'pending_review')
const isApprovalApproved = computed(() => approvalPhase.value === 'approved')
const isApprovalRejected = computed(() => approvalPhase.value === 'rejected')
const isApprovalSubmitter = computed(() =>
  opportunity.value?.creator_id === String(userStore.userInfo?.id)
)
const canSubmitApproval = computed(() => {
  if (isApprovalSubmitter.value) return true
  if (permissionStore.hasPermission('opportunity:edit:all')) return true
  return permissionStore.hasPermission('opportunity:edit:own')
    && opportunity.value?.owner_id === currentUserId.value
})
const canShowFooterEdit = computed(() =>
  canEditOpportunity.value && !isApprovalPending.value && !isApprovalRejected.value
)
const canShowFooterCopy = computed(() =>
  !props.readonly && opportunity.value !== null && canCreateOpportunity.value,
)
const canShowFooterWin = computed(() =>
  isActive.value && canWin.value && isApprovalApproved.value
)
/** 输单不可用（如已有有效合同）时隐藏，不再用禁用钮加提示 */
const canShowFooterLose = computed(() =>
  (opportunity.value?.status === 0 || opportunity.value?.status === 1)
  && canLose.value
  && isApprovalApproved.value
  && lossUnavailableReason.value === undefined
)
/** 推进请求进行中步骤器会报「不可推进」，按钮留在原位，底栏不跳 */
const showAdvanceStage = computed(() =>
  stageAdvancing.value || stageStepperRef.value?.canAdvanceToNext === true
)
/** 确认弹窗开着时步骤器仍报「可推进」，这时不转圈；真正发出请求后才转 */
const advanceStageInFlight = computed(() =>
  stageAdvancing.value && stageStepperRef.value?.canAdvanceToNext !== true
)
/** 「推进阶段」只挂在桌面步骤器上，手机底栏只看其余四项 */
const hasMobileFooterActions = computed(() =>
  canShowFooterWin.value || canShowFooterLose.value || canShowFooterEdit.value || canShowFooterCopy.value
)
const hasOpportunityFooterActions = computed<boolean>(() =>
  hasMobileFooterActions.value || showAdvanceStage.value
)
const canViewDealJourney = computed(() => {
  const journeyId = opportunity.value?.deal_journey_id
  return typeof journeyId === 'string' && journeyId.length > 0
})

/** 带着当前商机进助手：本次会话默认带着它问答（商机带入只服务只读问答）。 */
const askAssistantTarget = computed(() => (
  opportunity.value === null ? null : askAssistantRoute({ kind: 'opportunity', id: opportunity.value.public_id })
))

/** 链接跳转前先把商机名称交给助手页；地址栏里只带 id。 */
const stashOpportunityRecord = (): void => {
  const current = opportunity.value
  if (current === null) return
  stashContextRecord({ kind: 'opportunity', id: current.public_id, name: current.opportunity_name })
}

function firstNonEmpty(...values: (string | null | undefined)[]): string {
  const value = values.find(item => item !== undefined && item !== null && item.trim() !== '')
  return value ?? '-'
}

const displayCustomerName = computed(() =>
  firstNonEmpty(
    props.customerContext?.customerName,
    opportunity.value?.customer_info?.account_name,
    opportunity.value?.customer_name
  )
)

/** 交易主体：未设置即客户自己；设置了但无权查看时只说明看不到，不显示名称。 */
const displayTradePartyName = computed<string>(() => {
  if (opportunity.value?.trade_party_hidden === true) return '无权查看'
  return firstNonEmpty(opportunity.value?.trade_party_name, displayCustomerName.value)
})

const stageProgressText = computed(() => `${Math.round(stageWinProbability.value)}%`)

function syncStageStateFromOpportunity(opportunityData: Opportunity): void {
  const winProbability = opportunityData.win_probability ?? 0
  const isComplete = winProbability >= 100
  stageWinProbability.value = winProbability
  isStageComplete.value = isComplete
}

async function fetchOpportunityDetail(): Promise<boolean> {
  loading.value = true
  loadError.value = false
  loadFeedbackError.value = null
  try {
    const data = await opportunityApi.getOpportunity(props.opportunityId)
    opportunity.value = data
    syncStageStateFromOpportunity(data)
    void loadDealNote(data.public_id || data.id)
    return true
  } catch (error) {
    loadError.value = true
    opportunity.value = null
    const status = (error as { response?: { status?: number } } | null)?.response?.status
    if (props.readonly && (status === 403 || status === 404)) {
      loadFeedbackError.value = toFeedbackError(error, '商机')
    } else {
      handleApiError(error, '获取商机详情')
    }
    return false
  } finally {
    loading.value = false
  }
}

function handleEdit(): void {
  if (!opportunity.value) return
  if (isApprovalPending.value) {
    toast.warning('商机审批中，暂不能编辑')
    return
  }
  if (!canEditOpportunity.value) {
    toast.error('你没有编辑该商机的权限')
    return
  }
  editMode.value = 'normal'
  pendingResubmitAfterEdit.value = false
  editDialogOpen.value = true
}

function handleResubmitEdit(): void {
  if (!opportunity.value) return
  if (!isApprovalRejected.value) {
    toast.warning('当前商机不需要重新提交审批')
    return
  }
  if (!canSubmitApproval.value) {
    toast.error('你没有重新提交该商机审批的权限')
    return
  }
  if (!canEditOpportunity.value) {
    toast.error('你没有编辑该商机的权限')
    return
  }
  editMode.value = 'resubmit'
  pendingResubmitAfterEdit.value = true
  editDialogOpen.value = true
}

function handleEditDialogOpenChange(open: boolean): void {
  editDialogOpen.value = open
  if (!open) editMode.value = 'normal'
}

async function handleEditSuccess(): Promise<void> {
  const shouldResubmit = pendingResubmitAfterEdit.value
  const savedOpportunityId = opportunity.value?.id
  editDialogOpen.value = false
  editMode.value = 'normal'
  pendingResubmitAfterEdit.value = false

  if (shouldResubmit && savedOpportunityId !== undefined) {
    try {
      await approvalGenericApi.submitApproval('OPPORTUNITY', savedOpportunityId)
      toast.success('商机已重新提交审批')
    } catch (error) {
      handleApiError(error, '重新提交商机审批')
    }
  }

  const refreshed = await fetchOpportunityDetail()
  approvalProcessReloadKey.value += 1
  if (!refreshed) {
    toast.warning('商机已保存，但详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

async function handleWinSuccess(): Promise<void> {
  winDialogOpen.value = false
  const refreshed = await fetchOpportunityDetail()
  if (!refreshed) {
    toast.warning('商机已标记为赢单，但详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

async function handleStageAdvanced(): Promise<void> {
  const refreshed = await fetchOpportunityDetail()
  if (!refreshed) {
    toast.warning('商机阶段已推进，但详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

/** 底栏「推进阶段」= 点步骤器里的下一阶段（确认弹窗与请求都在步骤器内） */
async function handleAdvanceStage(): Promise<void> {
  const stepper = stageStepperRef.value
  if (stepper === null || stageAdvancing.value) return
  stageAdvancing.value = true
  try {
    await stepper.advanceToNext()
  } finally {
    stageAdvancing.value = false
  }
}

async function handleLoseSuccess(): Promise<void> {
  loseDialogOpen.value = false
  const refreshed = await fetchOpportunityDetail()
  if (!refreshed) {
    toast.warning('商机已标记为输单，但详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

function handleCopySuccess(): void {
  copyDialogOpen.value = false
  emit('refresh')
}

/** 商机不带旅程名：链接里只有两把钥匙 + 客户名，旅程名由旅程宿主自己取 */
function handleViewJourney(): void {
  const current = opportunity.value
  const journeyPublicId = current?.deal_journey_id
  if (current === null || typeof journeyPublicId !== 'string' || journeyPublicId.length === 0) return
  emit('view-journey', {
    customerId: current.customer_id,
    journeyPublicId,
    journeyName: '',
    customerName: current.customer_name ?? '',
  })
}

function handleStageStatusChange(status: { currentWinProbability: number; isComplete: boolean }): void {
  stageWinProbability.value = status.currentWinProbability
  isStageComplete.value = status.isComplete
}

async function focusBackButton(): Promise<void> {
  if (!props.embedded || !props.showBreadcrumb) return
  await nextTick()
  const button = contentRootRef.value?.querySelector<HTMLElement>('[data-testid="opportunity-detail-back"]')
  button?.focus()
}

function retryFetchOpportunityDetail(): void {
  fetchOpportunityDetail()
}

/** 路径第一段用的商机名；宿主在它为空时回落到类型名 */
const title = computed<string>(() => opportunity.value?.opportunity_name?.trim() ?? '')

defineExpose({
  refresh: fetchOpportunityDetail,
  refreshNote: () => loadDealNote(),
  syncDealNote,
  title
})

function formatDate(dateStr: string | undefined | null): string {
  if (dateStr === undefined || dateStr === null || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'
  return formatLocalDate(date)
}

function formatDateTime(dateStr: string | undefined | null): string {
  if (dateStr === undefined || dateStr === null || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

function mapOpportunityStatus(status: number): string {
  if (status === 0) return 'active'
  if (status === 1) return 'won'
  if (status === 2) return 'lost'
  return String(status)
}

function getLicenseTypeText(type: string | undefined): string {
  if (type === undefined || type.trim() === '') return '-'
  return type === 'SUBSCRIPTION' ? '订阅制' : '买断制'
}

watch(() => props.opportunityId, () => {
  opportunity.value = null
  dealNote.value = null
  stageWinProbability.value = 0
  isStageComplete.value = false
  fetchOpportunityDetail()
  focusBackButton()
}, { immediate: true })

watch(approvalPhase, phase => {
  if (phase !== 'approved') {
    isStageComplete.value = false
    return
  }
  if (opportunity.value) {
    syncStageStateFromOpportunity(opportunity.value)
  }
})

const isMobile = useMobileViewport()

const opportunityMobileTiles = computed<MobileAttributeTile[]>(() => {
  if (!opportunity.value) return []
  return [
    { key: 'approval_phase', label: '审批状态', icon: ShieldCheck, emphasis: true, empty: false },
    { key: 'unit_price', label: '标准单价', icon: Wallet, emphasis: true, numeric: true, empty: opportunity.value.unit_price == null },
    { key: 'expected_closing_date', label: '预计成交日期', value: formatDate(opportunity.value.expected_closing_date), icon: Calendar, numeric: true },
    { key: 'owner', label: '负责人', value: (opportunity.value.owner_info?.name ?? '') !== '' ? opportunity.value.owner_info?.name : '待分配', icon: User },
  ]
})

const opportunityMobileItems = computed<MobileAttributeItem[]>(() => {
  if (!opportunity.value) return []
  return [
    { key: 'customer', label: '客户名称', value: displayCustomerName.value, icon: Building2 },
    { key: 'trade_party', label: '交易主体', value: displayTradePartyName.value, icon: Handshake },
    { key: 'product', label: '产品', value: formatOpportunityProductSummary(opportunity.value), icon: Box },
    {
      key: 'modules',
      label: '产品模块',
      value: (opportunity.value.product_modules?.length ?? 0) > 0
        ? (opportunity.value.product_modules ?? []).map(module => module.name).join('、')
        : null,
      icon: Layers,
      wide: true,
    },
    {
      key: 'user_count',
      label: '采购用户数',
      value: (opportunity.value.user_count ?? 0) > 0 ? `${opportunity.value.user_count} 人` : null,
      icon: Users,
      numeric: true,
    },
    {
      key: 'procurement',
      label: '采购方式',
      value: opportunity.value.current_stage_snapshot?.procurement_method?.name,
      icon: ShoppingBag,
    },
    { key: 'license_type', label: '授权模式', value: getLicenseTypeText(opportunity.value.license_type), icon: KeyRound },
    {
      key: 'subscription_years',
      label: '订阅年限',
      value: (opportunity.value.subscription_years ?? 0) > 0 ? `${opportunity.value.subscription_years} 年` : null,
      icon: CalendarClock,
      numeric: true,
    },
    {
      key: 'actual_closing_date',
      label: '实际成交日期',
      value: formatDate(opportunity.value.actual_closing_date),
      icon: CalendarCheck,
      numeric: true,
    },
    ...(opportunity.value.status === 2
      ? [{
          key: 'loss_reason',
          label: '输单原因',
          value: opportunity.value.loss_reason,
          icon: AlertCircle,
          wide: true,
        }]
      : []),
  ]
})

const opportunityMobileAudit = computed<MobileAttributeAudit | null>(() => {
  if (!opportunity.value) return null
  return {
    createdAt: formatDateTime(opportunity.value.created_time),
  }
})

// ==================== 纸面抽屉（桌面）====================
const opportunityStageName = computed<string>(() =>
  firstNonEmpty(opportunity.value?.current_stage_snapshot?.stage_name, opportunity.value?.stage_name)
)

/** 事实行（v2 图 77）只放客户；阶段、赢率、审批、预计成交在信息条 */
const opportunityFacts = computed<string[]>(() => {
  if (!opportunity.value) return []
  return [displayCustomerName.value]
})

/** 信息条（v2 图 77）：阶段 / 赢率 / 审批 / 预计成交；预计金额已是抬头关键数字 */
const opportunityInfoItems = computed<DetailInfoItem[]>(() => {
  const current = opportunity.value
  if (!current) return []
  const expectedClosingDate = formatDate(current.expected_closing_date)
  const phase = current.approval_phase ?? null
  return [
    {
      key: 'stage',
      label: '阶段',
      value: opportunityStageName.value,
      sub: current.current_stage_snapshot?.procurement_method?.name,
    },
    {
      key: 'win_rate',
      label: '赢率',
      value: stageProgressText.value,
      progress: stageWinProbability.value,
    },
    { key: 'approval', label: '审批', value: phase === null ? '-' : getStatusPresentation('approvalPhase', phase).label },
    {
      key: 'expected_closing',
      label: '预计成交',
      value: expectedClosingDate,
      sub: expectedClosingDate === '-' ? undefined : daysUntilText(current.expected_closing_date),
    },
  ]
})

const opportunitySpecItems = computed<SpecTableItem[]>(() => {
  const current = opportunity.value
  if (!current) return []
  const modules = current.product_modules ?? []
  return [
    { key: 'amount', label: '预计金额', value: formatCurrency(current.total_amount) },
    { key: 'product', label: '产品', value: formatOpportunityProductName(current) },
    { key: 'unit_price', label: '标准单价' },
    { key: 'user_count', label: '采购用户数', value: current.user_count > 0 ? `${current.user_count} 人` : '-' },
    { key: 'license_type', label: '授权模式', value: getLicenseTypeText(current.license_type) },
    {
      key: 'subscription_years',
      label: '订阅年限',
      value: (current.subscription_years ?? 0) > 0 ? `${current.subscription_years} 年` : '-',
    },
    { key: 'procurement', label: '采购方式' },
    {
      key: 'modules',
      label: '产品模块',
      value: modules.length > 0 ? modules.map(module => module.name).join('、') : '-',
      wide: true,
    },
    { key: 'trade_party', label: '交易主体', wide: true },
    { key: 'owner', label: '负责人' },
    ...(current.status === 1
      ? [{ key: 'actual_closing_date', label: '实际成交日期', value: formatDate(current.actual_closing_date), mono: true }]
      : []),
    ...(current.status === 2
      ? [{ key: 'loss_reason', label: '输单原因', value: firstNonEmpty(current.loss_reason), wide: true }]
      : []),
  ]
})
const opportunityTodosGroupRef = ref<{ refresh: () => Promise<void>; openMobileCreate: () => void } | null>(null)
const addToCampaignOpen = ref(false)
const campaignBacklinkRef = ref<{ refresh: () => Promise<void> } | null>(null)
const opportunityMobileAddItems = computed<DetailSheetAddMenuItem[]>(() => [
  { id: 'collaboration-todo', label: '协作待办', icon: ListChecks, featured: true, tone: 'info', visible: !props.readonly },
])
function handleOpportunityMobileAddSelect(id: string): void {
  if (id === 'collaboration-todo') opportunityTodosGroupRef.value?.openMobileCreate()
}
</script>

<template>
  <div
    ref="contentRootRef"
    class="opportunity-detail-content"
    data-testid="opportunity-detail-content"
    :data-opportunity-id="opportunityId"
  >
    <MobileDetailBar
      v-if="!readonly && !embedded"
      title="商机详情"
      @back="embedded ? emit('back') : emit('close')"
    >
      <template v-if="opportunity" #right>
        <DiscussionInboxTrigger variant="mobile-bar" />
        <Button
          v-if="askAssistantTarget !== null"
          as-child
          variant="ghost"
          class="mobile-detail-bar-action"
          aria-label="问助手"
          data-ask-assistant
        >
          <RouterLink :to="askAssistantTarget" @click="stashOpportunityRecord">
            <Sparkles aria-hidden="true" />
          </RouterLink>
        </Button>
        <DetailSheetAddMenu
          v-if="!readonly"
          :items="opportunityMobileAddItems"
          @select="handleOpportunityMobileAddSelect"
        />
      </template>
    </MobileDetailBar>

    <!-- 桌面顶栏：抽屉本体即唯一白卡，顶栏不再叠卡（< 768px 由移动顶栏与移动摘要卡承担） -->
    <DetailSheetHead>
      <Breadcrumb v-if="embedded && showBreadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink as-child>
              <button
                type="button"
                class="detail-breadcrumb-link"
                aria-label="返回客户详情"
                data-testid="opportunity-detail-back"
                @click="emit('back')"
              >
                客户详情
              </button>
            </BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>商机详情</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>

      <DetailHero
        :title="opportunity?.opportunity_name || '商机详情'"
        :initial="opportunity?.opportunity_name?.charAt(0) || '商'"
        :facts="opportunityFacts"
      >
        <template v-if="opportunity" #badge>
          <StatusBadge type="opportunity" :status="mapOpportunityStatus(opportunity.status)" />
          <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
          <StatusBadge type="procurementType" :status="opportunity.purchase_type" />
        </template>
        <template v-if="!readonly && opportunity" #journey>
          <Button v-if="askAssistantTarget !== null" as-child variant="outline" data-ask-assistant>
            <RouterLink :to="askAssistantTarget" @click="stashOpportunityRecord">
              <Sparkles aria-hidden="true" />
              问助手
            </RouterLink>
          </Button>
          <Button
            v-if="canViewDealJourney && !hideJourneyLink"
            type="button"
            variant="link"
            data-testid="view-deal-journey"
            aria-label="所属旅程"
            @click="handleViewJourney"
          >
            所属旅程 ›
          </Button>
          <DropdownMenu v-if="!embedded">
            <DropdownMenuTrigger as-child>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                class="size-control-sm rounded-pill text-muted-foreground hover:text-foreground"
                aria-label="更多操作"
                data-testid="opportunity-detail-more-btn"
              >
                <MoreHorizontal class="size-4" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" class="min-w-menu">
              <DropdownMenuItem data-testid="opportunity-detail-add-campaign" @select="addToCampaignOpen = true">
                <ListFilter class="size-4 text-brand" aria-hidden="true" />
                加入专题清单
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </template>
        <template v-if="opportunity" #kpi>
          <DetailSheetKpiBox label="预计金额" :value="formatCurrency(opportunity.total_amount)" />
        </template>
      </DetailHero>
    </DetailSheetHead>

    <ScrollArea class="flex-1">
      <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，抬头与信息条之间不留空 -->
      <RefreshProgressBar :active="loading && Boolean(opportunity)" label="正在刷新商机详情…" />
      <div class="opportunity-detail-body relative flex h-full flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
        <div v-if="loading && !opportunity" role="status" aria-live="polite" aria-busy="true">
          <span class="sr-only">正在加载商机详情，加载中...</span>
          <DetailSheetSkeleton :cards="2" />
        </div>

        <div v-else-if="loadError && loadFeedbackError" class="state-card">
          <div class="state-card-content">
            <ErrorState
              :variant="loadFeedbackError.variant ?? 'error'"
              :title="loadFeedbackError.title"
              :description="loadFeedbackError.description"
            />
          </div>
        </div>

        <div v-else-if="loadError" class="state-card" role="alert">
          <div class="state-card-content">
            <ErrorState
              variant="error"
              title="商机详情加载失败，请稍后重试"
              description="请检查网络连接后重试。"
            >
              <template #action>
                <Button
                  type="button"
                  variant="outline"
                  data-testid="retry-opportunity-detail"
                  @click="retryFetchOpportunityDetail"
                >
                  <RefreshCw class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
                  重试
                </Button>
              </template>
            </ErrorState>
          </div>
        </div>

        <template v-else-if="opportunity">
          <!-- 进行中专题清单反显条 -->
          <EntityCampaignBacklinkBar
            ref="campaignBacklinkRef"
            entity-type="OPPORTUNITY"
            :entity-id="opportunity.id || opportunityId"
            :readonly="readonly"
            :embedded="embedded"
            @navigate="emit('close')"
          />
          <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
          <section class="opportunity-mobile-hero mobile-detail-hero" aria-label="商机摘要">
            <div class="mobile-detail-hero__head">
              <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                <AvatarFallback>{{ opportunity.opportunity_name?.charAt(0) || '商' }}</AvatarFallback>
              </Avatar>
              <div class="mobile-detail-hero__heading">
                <h2 class="mobile-detail-hero__title">
                  {{ opportunity.opportunity_name || '商机详情' }}
                </h2>
                <div class="mobile-detail-hero__meta">
                  <StatusBadge type="opportunity" :status="mapOpportunityStatus(opportunity.status)" />
                  <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
                  <StatusBadge type="procurementType" :status="opportunity.purchase_type" />
                </div>
              </div>
            </div>
            <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">预计金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="opportunity.total_amount" size="sm" tone="primary" class="tabular-nums" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">采购用户数</span>
                <span class="mobile-detail-hero__kpi-value tabular-nums">
                  {{ opportunity.user_count || '-' }} 人
                </span>
              </div>
            </div>
            <Button
              v-if="canViewDealJourney && !readonly"
              type="button"
              variant="outline"
              class="opportunity-mobile-hero__action"
              @click="handleViewJourney"
            >
              查看业务旅程
            </Button>
          </section>

          <div
            v-if="opportunity.status === 1 && !lossUnavailableReason && opportunity.revoked_contract_number"
            class="rounded-lg border border-success/40 bg-success/10 px-4 py-3 text-sm text-tone-success"
            data-testid="opportunity-revoked-contract-banner"
          >
            原合同（{{ opportunity.revoked_contract_number }}）已撤销，现可标记输单或重签合同。
          </div>

          <MobileAttributeCard
            v-if="isMobile"
            title="基本信息"
            :tiles="opportunityMobileTiles"
            :items="opportunityMobileItems"
            :audit="opportunityMobileAudit"
          >
            <template #tile-approval_phase>
              <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
            </template>
            <template #tile-unit_price>
              <AmountText :value="opportunity.unit_price" tone="primary" />
            </template>
            <template #item-customer>
              <RouterLink
                v-if="opportunity.customer_info && !embedded && !readonly"
                :to="customerDetailRoute(opportunity.customer_id)"
                class="mobile-kv-row__link"
                @click="emit('close')"
              >
                {{ opportunity.customer_info?.account_name || '-' }}
              </RouterLink>
              <template v-else>{{ displayCustomerName }}</template>
            </template>
            <template #item-trade_party>
              <RouterLink
                v-if="opportunity.trade_party_customer_id && !embedded && !readonly"
                :to="customerDetailRoute(opportunity.trade_party_customer_id)"
                class="mobile-kv-row__link"
                @click="emit('close')"
              >
                {{ opportunity.trade_party_name || '-' }}
              </RouterLink>
              <template v-else>{{ displayTradePartyName }}</template>
            </template>
            <template #item-procurement>
              <Badge
                v-if="opportunity.current_stage_snapshot?.procurement_method?.name"
                variant="status"
                class="status-badge"
              >
                {{ opportunity.current_stage_snapshot.procurement_method.name }}
              </Badge>
              <template v-else>未填写</template>
            </template>
          </MobileAttributeCard>
          <CollaborationNoteCard
            v-if="isMobile && opportunity"
            compact-mobile
            :note="dealNote"
            :loading="dealNoteLoading"
            :error="dealNoteError"
            :force-readonly="readonly"
            scope-hint="deal"
            @open="emit('open-note', dealNote)"
            @retry="loadDealNote()"
          />
          <EntityCollaborationTodosGroup
            v-if="isMobile && opportunity"
            ref="opportunityTodosGroupRef"
            entity-type="OPPORTUNITY"
            :entity-id="opportunity.public_id || opportunity.id"
            :entity-label="opportunity.opportunity_name || opportunity.opportunity_number"
            :readonly="readonly"
            @changed="emit('refresh')"
          />
          <!-- 桌面纸面骨架：信息条 + 单栏分组（基本信息 → 阶段进度 → 审批进度 → 档案），分组直接相邻靠发丝线分隔 -->
          <template v-if="!isMobile">
            <DetailInfoStrip :items="opportunityInfoItems" />

            <div class="flex min-w-0 flex-col">
              <DetailGroup title="商机信息" :icon="Target" tone="success">
                <DetailFieldTable :items="opportunitySpecItems">
                  <template #value-trade_party>
                    <RouterLink
                      v-if="opportunity.trade_party_customer_id && !embedded && !readonly"
                      :to="customerDetailRoute(opportunity.trade_party_customer_id)"
                      class="link-text"
                      @click="emit('close')"
                    >
                      {{ opportunity.trade_party_name || '-' }}
                    </RouterLink>
                    <template v-else>{{ displayTradePartyName }}</template>
                  </template>
                  <template #value-owner>
                    <PersonAvatar
                      :name="opportunity.owner_info?.name"
                      :avatar-url="opportunity.owner_info?.avatar_url"
                      :seed="opportunity.owner_info?.id ?? opportunity.owner_id"
                      empty-text="待分配"
                    />
                  </template>
                  <template #value-unit_price>
                    <span class="tabular-nums">{{ formatCurrency(opportunity.unit_price) }}</span>
                  </template>
                  <template #value-procurement>
                    <Badge
                      v-if="opportunity.current_stage_snapshot?.procurement_method?.name"
                      variant="status"
                      class="status-badge"
                      data-tone="info"
                    >
                      {{ opportunity.current_stage_snapshot.procurement_method.name }}
                    </Badge>
                    <span v-else class="font-normal text-muted-foreground">-</span>
                  </template>
                </DetailFieldTable>
              </DetailGroup>

              <!-- 大单协作笔记（CRM-325：与所属业务旅程共用同一份） -->
              <CollaborationNoteCard
                :note="dealNote"
                :loading="dealNoteLoading"
                :error="dealNoteError"
                :active-in-split="noteActiveInSplit"
                :force-readonly="readonly"
                scope-hint="deal"
                @open="emit('open-note', dealNote)"
                @retry="loadDealNote()"
              />

              <!-- 最近正式客户跟进（对照只读，Q5=A） -->
              <RecentFormalActivitiesSection
                :activities="dealNote?.recent_activities ?? []"
                :loading="dealNoteLoading"
              />

              <EntityCollaborationTodosGroup
                ref="opportunityTodosGroupRef"
                entity-type="OPPORTUNITY"
                :entity-id="opportunity.public_id || opportunity.id"
                :entity-label="opportunity.opportunity_name || opportunity.opportunity_number"
                :readonly="readonly"
                @changed="emit('refresh')"
              />

              <DetailGroup v-if="isApprovalApproved" title="阶段进度" :icon="Route" tone="neutral">
                <template #headerExtra>
                  <span class="text-caption leading-4 text-muted-foreground tabular-nums">{{ stageProgressText }}</span>
                </template>
                <OpportunityStageStepper
                  ref="stageStepperRef"
                  :opportunity-id="opportunity.id"
                  embedded
                  :can-advance="canAdvanceOpportunityStage && !readonly"
                  @advanced="handleStageAdvanced"
                  @stage-status-change="handleStageStatusChange"
                />
              </DetailGroup>

              <EntityDiscussionSection
                v-if="opportunity && !readonly"
                entity-type="OPPORTUNITY"
                :entity-id="opportunity.public_id"
                :target-discussion-id="targetDiscussionId"
                :readonly="readonly"
              />

              <DetailGroup v-if="!readonly" title="审批进度" :icon="ListChecks" tone="info">
                <ApprovalProcessGeneric
                  :key="`${opportunity.id}-${approvalProcessReloadKey}`"
                  entity-type="OPPORTUNITY"
                  :entity-id="opportunity.id"
                  :is-submitter="canSubmitApproval"
                  @submitted="fetchOpportunityDetail"
                  @approved="fetchOpportunityDetail"
                  @rejected="fetchOpportunityDetail"
                  @withdrawn="fetchOpportunityDetail"
                  @resubmit="handleResubmitEdit"
                />
              </DetailGroup>

              <!-- 档案：谁创建、什么时候——字段表底下一行，不再单独成组 -->
              <DetailRecordMeta v-if="opportunity">
                <span class="record-meta__who">
                  <PersonAvatar
                    :name="opportunity.creator_info?.name"
                    :avatar-url="opportunity.creator_info?.avatar_url"
                    :seed="opportunity.creator_info?.id ?? opportunity.creator_id"
                  />
                </span>
                <span>创建 · {{ formatDateTime(opportunity.created_time) }}</span>
                <span class="record-meta__sep" aria-hidden="true">·</span>
                <span>最后修改 {{ formatDateTime(opportunity.updated_time) }}</span>
              </DetailRecordMeta>
            </div>
          </template>

          <!-- 移动端进度卡（桌面由「审批进度」「阶段进度」分组承担） -->
          <template v-else>
            <section v-if="!readonly" class="opportunity-progress-card">
              <header class="flex items-center gap-space-2 border-b border-border px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">审批进度</h3>
                <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
              </header>
              <div class="p-space-4">
                <ApprovalProcessGeneric
                  :key="`${opportunity.id}-${approvalProcessReloadKey}`"
                  entity-type="OPPORTUNITY"
                  :entity-id="opportunity.id"
                  :is-submitter="canSubmitApproval"
                  @submitted="fetchOpportunityDetail"
                  @approved="fetchOpportunityDetail"
                  @rejected="fetchOpportunityDetail"
                  @withdrawn="fetchOpportunityDetail"
                  @resubmit="handleResubmitEdit"
                />
              </div>
            </section>

            <section v-if="isApprovalApproved" class="opportunity-progress-card">
              <header class="flex items-center gap-space-2 border-b border-border px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">商机进度</h3>
                <Badge
                  variant="status"
                  class="status-badge tabular-nums"
                  :data-tone="isStageComplete ? 'success' : 'info'"
                >
                  {{ stageProgressText }}
                </Badge>
              </header>
              <div class="p-space-4">
                <OpportunityStageStepper
                  :opportunity-id="opportunity.id"
                  embedded
                  :can-advance="canAdvanceOpportunityStage && !readonly"
                  @advanced="handleStageAdvanced"
                  @stage-status-change="handleStageStatusChange"
                />
              </div>
            </section>

            <div v-if="opportunity && !readonly" class="rounded-[var(--mobile-card-radius)] bg-card px-space-4 pb-space-4 shadow-[var(--mobile-card-shadow)]">
              <EntityDiscussionSection
                entity-type="OPPORTUNITY"
                :entity-id="opportunity.public_id"
                :target-discussion-id="targetDiscussionId"
                :readonly="readonly"
              />
            </div>
          </template>
        </template>
      </div>
    </ScrollArea>

    <!-- 底栏配方：左 推进阶段（黑，至多一个）→ 复制 / 赢单（描边）→ 输单（描边红字）；右 编辑。纯文字，无权限即隐藏 -->
    <DetailSheetFooter
      v-if="!readonly && hasOpportunityFooterActions && !hideFooter"
      class="items-center gap-space-2 border-t border-hairline px-space-6 py-space-4 mobile-detail-sheet-footer"
      :class="{ 'mobile-detail-sheet-footer--empty': !hasMobileFooterActions }"
    >
      <Button
        v-if="showAdvanceStage"
        type="button"
        class="sm:order-1"
        :loading="advanceStageInFlight"
        @click="handleAdvanceStage"
      >
        推进阶段
      </Button>
      <!-- 手机端顺序与变体同 v1：输单 › 复制 › 编辑 › 赢单（黑）；桌面按 v2 配方：复制 / 赢单 描边，编辑靠右 -->
      <Button
        v-if="canShowFooterLose"
        type="button"
        variant="outline-danger"
        class="max-sm:order-1 sm:order-4"
        aria-label="输单"
        @click="loseDialogOpen = true"
      >
        输单
      </Button>
      <Button
        v-if="canShowFooterCopy"
        type="button"
        variant="outline"
        class="max-sm:order-2 sm:order-2"
        data-testid="copy-opportunity-button"
        @click="copyDialogOpen = true"
      >
        复制
      </Button>
      <Button
        v-if="canShowFooterEdit"
        type="button"
        variant="outline"
        class="max-sm:order-3 sm:order-5 sm:ml-auto"
        @click="handleEdit"
      >
        编辑
      </Button>
      <Button
        v-if="canShowFooterWin"
        type="button"
        variant="default"
        class="max-sm:order-4 sm:hidden"
        @click="winDialogOpen = true"
      >
        赢单
      </Button>
      <Button
        v-if="canShowFooterWin"
        type="button"
        variant="outline"
        class="hidden sm:inline-flex sm:order-3"
        @click="winDialogOpen = true"
      >
        赢单
      </Button>
    </DetailSheetFooter>

    <OpportunityWinDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="!readonly"
      :opportunity-id="opportunity?.id ?? null"
      :open="winDialogOpen"
      @update:open="winDialogOpen = $event"
      @success="handleWinSuccess"
    />

    <OpportunityLoseDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="!readonly"
      :opportunity-id="opportunity?.id ?? null"
      :open="loseDialogOpen"
      @update:open="loseDialogOpen = $event"
      @success="handleLoseSuccess"
    />

    <OpportunityFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity && !readonly"
      :open="editDialogOpen"
      :opportunity="opportunity"
      :dialog-title="editMode === 'resubmit' ? '修改并重新提交商机' : undefined"
      :submit-text="editMode === 'resubmit' ? '重新提交审批' : undefined"
      :success-message="editMode === 'resubmit' ? null : undefined"
      customer-locked
      @update:open="handleEditDialogOpenChange"
      @success="handleEditSuccess"
    />

    <OpportunityFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity && !readonly"
      :open="copyDialogOpen"
      :copy-source="opportunity"
      @update:open="copyDialogOpen = $event"
      @success="handleCopySuccess"
    />

    <!-- 单条加入专题清单弹窗 -->
    <AddToCampaignDialog
      v-if="opportunity && !readonly && !embedded"
      v-model:open="addToCampaignOpen"
      entity-type="OPPORTUNITY"
      :entity-ids="[opportunity.id || String(opportunityId ?? '')]"
      elevated
      @added="void campaignBacklinkRef?.refresh()"
    />
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.opportunity-detail-content {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: hsl(var(--card));
}

.detail-breadcrumb-link {
  border: 0;
  background: transparent;
  padding: 0;
  color: hsl(var(--brand));
  cursor: pointer;
  font: inherit;

  &:hover {
    color: hsl(var(--brand));
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
    border-radius: var(--radius-md);
  }
}

.state-card {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
  overflow: hidden;
}

.state-card-content {
  min-height: 280px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: $space-3;
  padding: $space-6;
}

.link-text {
  color: hsl(var(--brand));
  cursor: pointer;
  font-weight: 500;

  &:hover {
    color: hsl(var(--brand));
  }
}

.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  font-size: var(--font-size-caption);
  font-weight: 500;
  border-radius: 9999px;
  white-space: nowrap;
}

.opportunity-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .opportunity-detail-content {
    background: hsl(var(--background));
    overflow-x: hidden;
  }

  .opportunity-detail-body {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    overflow-x: hidden;
  }

  .opportunity-mobile-hero {
    display: flex;
  }

  .opportunity-mobile-hero__action {
    width: 100%;
    min-height: var(--touch-target);
  }

  .opportunity-progress-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }
}

</style>
