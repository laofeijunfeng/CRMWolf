<script setup lang="ts">
/**
 * DealJourneyDetailContent.vue - 业务旅程详情（全站唯一把一笔交易的单据放在一起的地方）
 *
 * 唯一内容契约：仅 DealJourneyDetailHost 可渲染并编排本组件；Sheet 与客户详情都复用该 Host。
 * 桌面：白色顶栏（旅程名 / 阶段徽标 / 客户 / 预计金额 + 摘要四格）→ 灰画布上单列白卡：
 * 采购阶段 → 商机 → 合同 → 回款计划 → 回款记录 → 发票 → 授权 → 档案 → 客户长期笔记 → 审批进度。
 * 高频动作在各自行尾（复制商机、编辑 / 删除合同、登记回款、预览凭证、下载发票、下载授权），点行在右栏打开那张单据；
 * 流转与编辑在底栏：推进阶段（黑）/ 赢单 / 输单 / 编辑。
 * 移动端（< 768px）沿用移动 hero、属性卡与卡片皮肤，商机行内「···」菜单与底栏「复制」不变。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { AlertCircle, Box, FileText, FolderOpen, ReceiptText, Building2, Calendar, CalendarCheck, CalendarClock, CircleCheck, Copy, KeyRound, Layers, Pencil, RefreshCw, ShieldCheck, ShoppingBag, Target, Trophy, User, Users, Wallet, XCircle } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import { formatCurrency, formatLocalDate } from '@/utils/format'
import { isPaymentPlanDeletable, isPaymentPlanEditable } from '@/utils/paymentPlanActions'
import { confirmDelete } from '@/utils/confirmDialog'
import { formatOpportunityProductSummary } from '@/utils/opportunityProduct'
import { getStatusPresentation, type StatusTone } from '@/utils/statusPresentation'
import { AmountText, PersonAvatar } from '@/components/crmwolf'
import { Progress } from '@/components/ui/progress'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailIconButton,
  DetailInfoStrip,
  DetailRecordMeta,
  DetailRecordRow,
  DetailRowList,
  DetailSheetAddMenu,
  DetailSheetCanvas,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  MobileDetailBar,
  type DetailGroupState,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator
} from '@/components/ui/breadcrumb'
import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import OpportunityWinDialog from '@/components/dialogs/OpportunityWinDialog.vue'
import OpportunityLoseDialog from '@/components/dialogs/OpportunityLoseDialog.vue'
import PaymentPlanFormDialog from '@/components/dialogs/PaymentPlanFormDialog.vue'
import PaymentRecordDialog from '@/components/dialogs/PaymentRecordDialog.vue'
import EntityCampaignBacklinkBar from '@/components/campaigns/EntityCampaignBacklinkBar.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import LicenseApplicationFormDialog from '@/components/dialogs/LicenseApplicationFormDialog.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ApprovalProgressCard from '@/components/ApprovalProgressCard.vue'
import ContractsPanel from '@/components/panels/ContractsPanel.vue'
import PaymentsPanel from '@/components/panels/PaymentsPanel.vue'
import JourneyPaymentRecordsPanel from '@/components/panels/JourneyPaymentRecordsPanel.vue'
import InvoicesPanel from '@/components/panels/InvoicesPanel.vue'
import LicensePanel from '@/components/panels/LicensePanel.vue'
import RefreshProgressBar from '@/components/crmwolf/RefreshProgressBar.vue'
import CollaborationNoteCard from '@/components/notes/CollaborationNoteCard.vue'
import { collaborationNoteApi, type CollaborationNoteResponse } from '@/api/collaborationNote'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { Opportunity } from '@/api/opportunity'
import { dealJourneyApi, type BusinessJourneyContractSummary, type BusinessJourneyDetailResponse, type BusinessJourneyPaymentSummary, type DealJourney } from '@/api/dealJourney'
import { resolveJourneyPaymentMetrics } from '@/components/business-journey/businessJourneyMetrics'
import approvalGenericApi from '@/api/approvalGeneric'
import customerApi, {
  type CustomerDetailResponse,
  type CustomerMemberAccessLevel,
  type CustomerMemberResponse,
} from '@/api/customer'
import contractApi, { type ContractListResponse, type ContractStatus } from '@/api/contract'
import {
  createCommandRequestOptions,
  isNetworkOrTimeoutError,
  isPendingCommandResponse,
  operationIdFromError,
  pollCommandStatus,
  type CommandExecutionResponse,
  type CommandRequestOptions,
} from '@/api/command'
import paymentApi, {
  type PaymentPlanResponse,
  type PaymentRecordCreate,
  type PaymentRecordInfo,
  type PaymentRecordResponse,
} from '@/api/payment'
import invoiceApi, { type InvoiceApplicationResponse } from '@/api/invoice'
import licenseApplicationApi, { type LicenseApplicationResponse, type LicenseType as LicenseApplicationType } from '@/api/licenseApplication'
import deploymentApi, { type DeploymentInfoResponse } from '@/api/deployment'
import { downloadResolvedInvoice, resolveInvoiceDownload } from '@/utils/invoiceDownload'
import { usePermissionStore } from '@/stores/permissions'
import { hasCustomerRight } from '@/utils/customerRights'
import { useUserStore } from '@/stores/user'

interface CustomerContext {
  customerId: string
  customerName?: string | undefined
}

/** 点行能在右栏打开的六类单据 */
type JourneyRecordKind = 'opportunity' | 'contract' | 'payment-plan' | 'payment-record' | 'invoice' | 'license'

interface JourneyActiveRecord {
  kind: JourneyRecordKind
  id: number | string
}

interface Props {
  elevated?: boolean
  journeyId: string
  customerId: string
  journey?: DealJourney | null
  embedded?: boolean
  showBreadcrumb?: boolean
  customerContext?: CustomerContext | null
  canEditCustomerBilling?: boolean | null
  /**
   * 当前用户在该客户的协作成员级别 (CRM-302)：宿主已算好时传入，null = 宿主已确认不是成员；
   * 不传 = 宿主不知道，组件在请求合同之前自己拉成员列表。
   */
  customerMemberLevel?: CustomerMemberAccessLevel | null | undefined
  /** 右栏正打开的那条记录（宿主从路径推出来）：它那一行高亮，被折叠住时列表自动展开 */
  activeRecord?: JourneyActiveRecord | null
  /** 作为并排左栏的目录时不带底栏（整屏只留右栏那一条） */
  hideFooter?: boolean
  /** 右栏正在查看或微调客户长期笔记时高亮左栏卡片 */
  noteActiveInSplit?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  journey: null,
  embedded: false,
  showBreadcrumb: true,
  customerContext: null,
  canEditCustomerBilling: null,
  customerMemberLevel: undefined,
  activeRecord: null,
  hideFooter: false,
  noteActiveInSplit: false,
})

const emit = defineEmits<{
  'back': []
  'close': []
  'refresh': []
  'edit-contract': [contract: ContractListResponse]
  'submit-contract-approval': [contract: ContractListResponse]
  'withdraw-contract-approval': [contract: ContractListResponse]
  'delete-contract': [contract: ContractListResponse]
  'view-contract': [contract: ContractListResponse]
  'view-payment-plan': [planId: number, plan: PaymentPlanResponse]
  'view-payment-record': [record: PaymentRecordInfo, plan: PaymentPlanResponse]
  'view-invoice': [application: InvoiceApplicationResponse]
  'view-license': [application: LicenseApplicationResponse]
  'view-opportunity': [opportunity: Opportunity]
  /** 在行尾删掉了一条：它若正开在右栏，宿主要退回旅程 */
  'record-deleted': [kind: JourneyRecordKind, id: number]
  'open-note': [note: CollaborationNoteResponse | null]
  'open-note-history': [note: CollaborationNoteResponse | null]
  'create-contract': [{
    opportunityId: string
    customerId: string
    customerName: string
    opportunityName: string
    totalAmount: number
    userCount: number
    licenseType: string
    subscriptionYears: number | null
    tradePartyCustomerId: string | null
    tradePartyName: string | null
    tradePartyHidden: boolean
  }]
}>()

const permissionStore = usePermissionStore()
const userStore = useUserStore()

const loading = ref(false)
const loadError = ref(false)
const contentRootRef = ref<HTMLElement | null>(null)
const journeyDetail = ref<DealJourney | null>(props.journey ?? null)
const opportunity = ref<Opportunity | null>(null)
const contractSummary = ref<BusinessJourneyContractSummary | null>(null)
const paymentSummary = ref<BusinessJourneyPaymentSummary | null>(null)
/** 服务端按登记口径给出的三个派生值；加载前与无权限/无依据时都是空，界面显示「-」。 */
const journeyMetricFields = ref<Pick<
  BusinessJourneyDetailResponse,
  'contract_amount' | 'payment_remaining_amount' | 'payment_progress' | 'hidden_metrics'
> | null>(null)
const relatedContract = ref<ContractListResponse | null>(null)
const contractLoading = ref(false)
const relationLoading = ref(false)
const paymentPlans = ref<PaymentPlanResponse[]>([])
const invoiceApplications = ref<InvoiceApplicationResponse[]>([])
const licenseApplications = ref<LicenseApplicationResponse[]>([])
const licenseApplicationsLoadError = ref(false)
const deployments = ref<DeploymentInfoResponse[]>([])
const customerPermissionDetail = ref<CustomerDetailResponse | null>(null)
const customerPermissionMembers = ref<CustomerMemberResponse[]>([])
/** 上面这份成员列表属于哪个客户：换了客户才清空，同一客户刷新时沿用 (协作成员的合同行不闪没) */
const customerPermissionCustomerId = ref<string | null>(null)
const downloadingInvoiceApplicationId = ref<number | null>(null)
const isStageComplete = ref(false)
const stageWinProbability = ref(0)
const approvedContractStatuses: readonly ContractStatus[] = ['SIGNED']
const dealNote = ref<CollaborationNoteResponse | null>(null)
const dealNoteLoading = ref(false)
const dealNoteError = ref<string | null>(null)
const customerNoteHiddenByPermission = ref(false)
let dealNoteRequestId = 0

async function loadDealNote(): Promise<void> {
  const jid = props.journeyId
  if (!jid) return
  const reqId = ++dealNoteRequestId
  dealNoteLoading.value = true
  dealNoteError.value = null
  customerNoteHiddenByPermission.value = false
  try {
    const resp = await collaborationNoteApi.get({
      entityType: 'DEAL_JOURNEY',
      entityId: jid,
    })
    if (reqId !== dealNoteRequestId) return
    dealNote.value = resp
  } catch (error: unknown) {
    if (reqId !== dealNoteRequestId) return
    if (hasResponseStatus(error, 403) || hasResponseStatus(error, 404)) {
      dealNote.value = null
      customerNoteHiddenByPermission.value = true
    } else {
      dealNoteError.value = '加载客户长期笔记失败'
    }
  } finally {
    if (reqId === dealNoteRequestId) {
      dealNoteLoading.value = false
    }
  }
}

function syncDealNote(saved: CollaborationNoteResponse): void {
  dealNote.value = saved
  customerNoteHiddenByPermission.value = false
}

const winDialogOpen = ref(false)
const loseDialogOpen = ref(false)
const paymentPlanDialogOpen = ref(false)
const paymentPlanDialogMode = ref<'create' | 'edit'>('create')
const editingPaymentPlan = ref<PaymentPlanResponse | null>(null)
const selectedPaymentPlan = ref<PaymentPlanResponse | null>(null)
const paymentRecordDialogOpen = ref(false)
const paymentRecordIdempotencyKey = ref<string | null>(null)
const paymentRecordCommandOptions = ref<CommandRequestOptions | null>(null)
const paymentRecordSubmitting = ref(false)
const paymentPlanDeleting = ref(false)
const invoiceApplicationDialogOpen = ref(false)
const licenseApplicationDialogOpen = ref(false)
const deletingLicenseApplicationId = ref<number | null>(null)

// 编辑弹窗状态
const editDialogOpen = ref(false)
const copyDialogOpen = ref(false)
const editMode = ref<'normal' | 'resubmit'>('normal')
const pendingResubmitAfterEdit = ref(false)
const approvalProcessReloadKey = ref(0)

const currentUserId = computed(() => String(userStore.userInfo?.id ?? ''))
const isOwner = computed(() =>
  opportunity.value !== null && opportunity.value.owner_id === currentUserId.value
)
const currentCustomerPermissionMember = computed(() =>
  customerPermissionMembers.value.find(member => member.user_id === currentUserId.value)
)
/**
 * 当前用户在该客户的协作成员级别：宿主给了就用 (null = 已确认不是成员)；否则看自己拉的成员列表。
 * 列表还没到位时按「不是成员」处理: 只影响能不能凭成员身份看到合同 (看不到), 写入口另有不依赖它的判定。
 */
const resolvedMemberLevel = computed<CustomerMemberAccessLevel | null | undefined>(() => {
  if (props.customerMemberLevel !== undefined) return props.customerMemberLevel
  return currentCustomerPermissionMember.value?.access_level ?? null
})
const isCustomerCollaborator = computed(() => resolvedMemberLevel.value !== undefined && resolvedMemberLevel.value !== null)
/**
 * 只凭客户协作成员身份看合同 (CRM-302)：是成员、没有「查看所有合同」、也不是合同负责人。
 * 这种查看者只看合同：回款 / 发票区块不显示 (后端对非合同负责人同样会拒), 商机还没有合同时也不给「添加合同」
 * (商机负责人除外, 见 canCreateRelatedContract)。合同负责人与成员身份取并集, 不因为同时是成员就被当成只读。
 * 成员级别未知时为 false，按原规则显示 (后端对创建合同本就只看 contract:create)。
 */
const ownsRelatedContract = computed(() =>
  relatedContract.value !== null && relatedContract.value.owner_id === currentUserId.value
)
const seesContractsByMembershipOnly = computed(() =>
  isCustomerCollaborator.value
  && !permissionStore.hasPermission('contract:view:all')
  && !ownsRelatedContract.value
)
/**
 * 协作成员只读 (CRM-302)：合同看得到、没有「查看所有合同」、也不是负责人，那只可能是凭客户协作成员身份看到的。
 * 这种查看者只看合同，不出现任何合同写入口；判定只看合同本身，成员列表没到位或拉取失败也不会漏出写入口。
 */
const contractReadOnlyByMembership = computed(() =>
  relatedContract.value !== null && !permissionStore.hasPermission('contract:view:all') && !ownsRelatedContract.value
)
const resolvedCanEditCustomerBilling = computed(() => {
  if (props.canEditCustomerBilling !== null) return props.canEditCustomerBilling
  return hasCustomerRight('billing', {
    hasPermission: permissionStore.hasPermission,
    isOwner: customerPermissionDetail.value?.owner_id === currentUserId.value,
    memberLevel: currentCustomerPermissionMember.value?.access_level
  })
})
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
const canViewContracts = computed(() =>
  permissionStore.hasAnyPermission(['contract:view:all', 'contract:view:own']) || isCustomerCollaborator.value
)
/**
 * 回款 / 发票区块不随协作成员身份放开：只凭成员身份看合同的人，按「查看自己的」范围不给看
 * (后端同样会拒)；角色本身有「查看所有」的照旧显示。
 */
const canViewPayments = computed(() =>
  permissionStore.hasPermission('payment:view:all')
    || (permissionStore.hasPermission('payment:view:own') && !seesContractsByMembershipOnly.value)
)
const canViewInvoices = computed(() =>
  permissionStore.hasPermission('invoice:view:all')
    || (permissionStore.hasPermission('invoice:view:own') && !seesContractsByMembershipOnly.value)
)
const canCreateContractPermission = computed(() => permissionStore.hasPermission('contract:create'))
const canEditAllContract = computed(() => permissionStore.hasPermission('contract:edit:all'))
const canEditOwnContract = computed(() => permissionStore.hasPermission('contract:edit:own'))
const canDeleteAllContract = computed(() => permissionStore.hasPermission('contract:delete:all'))
const canDeleteOwnContract = computed(() => permissionStore.hasPermission('contract:delete:own'))
const canCreatePaymentPlanPermission = computed(() => permissionStore.hasPermission('payment:plan:create'))
const canEditPaymentPlanPermission = computed(() => permissionStore.hasPermission('payment:plan:edit'))
const canDeletePaymentPlanPermission = computed(() => permissionStore.hasPermission('payment:plan:delete'))
const canRecordPaymentPermission = computed(() => permissionStore.hasPermission('payment:confirm'))
const canCreateInvoice = computed(() => permissionStore.hasPermission('invoice:create'))
const canCreateInvoiceTitle = computed(() =>
  resolvedCanEditCustomerBilling.value && permissionStore.hasPermission('invoice:title:create')
)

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
const canShowOpportunityEdit = computed(() =>
  canEditOpportunity.value && !isApprovalPending.value && !isApprovalRejected.value
)
const canShowOpportunityWin = computed(() =>
  isActive.value && canWin.value && isApprovalApproved.value
)
const lossUnavailableReason = computed(() => {
  const reason = opportunity.value?.loss_unavailable_reason
  return typeof reason === 'string' && reason.trim() !== '' ? reason.trim() : undefined
})
const canShowOpportunityLose = computed(() =>
  (opportunity.value?.status === 0 || opportunity.value?.status === 1)
    && canLose.value
    && isApprovalApproved.value
)
const hasPrimaryOpportunity = computed(() => journeyDetail.value?.primary_opportunity !== null && journeyDetail.value?.primary_opportunity !== undefined)
const canCopyOpportunity = computed(() =>
  canCreateOpportunity.value && hasPrimaryOpportunity.value && opportunity.value !== null,
)
const emptyPrimaryOpportunityText = '还没有主商机'
const opportunityRowItems = computed<Opportunity[]>(() => opportunity.value === null ? [] : [opportunity.value])
const opportunityRowActions = (): ActionConfig[] => [
  { id: 'edit', label: '编辑', icon: Pencil, visible: canShowOpportunityEdit.value, handler: (): void => { handleEdit() } },
  { id: 'win', label: '赢单', icon: Trophy, visible: canShowOpportunityWin.value, handler: (): void => { winDialogOpen.value = true } },
  {
    id: 'lose',
    label: '输单',
    icon: XCircle,
    destructive: true,
    separator: true,
    visible: canShowOpportunityLose.value,
    disabled: lossUnavailableReason.value !== undefined,
    disabledReason: lossUnavailableReason.value,
    handler: (): void => { loseDialogOpen.value = true }
  }
]

const relatedContracts = computed<ContractListResponse[]>(() =>
  relatedContract.value === null ? [] : [relatedContract.value]
)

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

const displayJourneyName = computed(() => journeyDetail.value?.name ?? '业务旅程')
const displayJourneyAmount = computed(() => journeyDetail.value?.amount ?? opportunity.value?.total_amount ?? 0)
const journeyMetrics = computed(() =>
  resolveJourneyPaymentMetrics(journeyMetricFields.value)
)
const journeyContractAmountText = computed(() =>
  journeyMetrics.value.contractAmount === null ? null : formatCurrency(journeyMetrics.value.contractAmount)
)
const journeyRemainingAmountText = computed(() =>
  journeyMetrics.value.remainingAmount === null ? null : formatCurrency(journeyMetrics.value.remainingAmount)
)
const journeyPaymentProgressLabel = computed(() =>
  journeyMetrics.value.paymentProgress === null
    ? `${displayJourneyName.value} 回款进度`
    : `${displayJourneyName.value} 回款进度 ${journeyMetrics.value.paymentProgress}%`
)
const displayPurchaseType = computed(() => journeyDetail.value?.purchase_type ?? opportunity.value?.purchase_type)
const isJourneyApprovalRejected = computed(() => journeyDetail.value?.current_board_stage === 'approval_rejected')
const NO_PRIMARY_OPPORTUNITY_COPY = emptyPrimaryOpportunityText

const stageProgressText = computed(() => `${Math.round(stageWinProbability.value)}%`)
const isRelatedContractApproved = computed(() =>
  relatedContract.value !== null && approvedContractStatuses.includes(relatedContract.value.status)
)
const approvedRelatedContract = computed<ContractListResponse | null>(() =>
  isRelatedContractApproved.value ? relatedContract.value : null
)
const defaultLicenseApplicationType = computed<LicenseApplicationType>(() =>
  approvedRelatedContract.value !== null ? 'OFFICIAL' : 'TRIAL'
)
const canCreateRelatedContract = computed(() =>
  canCreateContractPermission.value
    && opportunity.value?.status === 1
    && isApprovalApproved.value
    && relatedContract.value === null
    && !(seesContractsByMembershipOnly.value && !isOwner.value)
)
const canCreateLicenseApplication = computed(() => resolvedCanEditCustomerBilling.value)
const canDeleteLicenseApplication = computed(() => resolvedCanEditCustomerBilling.value)
const relatedContractTotalAmount = computed(() => Number(relatedContract.value?.total_amount ?? 0))
const plannedPaymentAmount = computed(() =>
  paymentPlans.value.reduce((total, plan) => total + Number(plan.planned_amount ?? 0), 0)
)
const isPaymentPlanAmountComplete = computed(() =>
  relatedContractTotalAmount.value > 0
    && plannedPaymentAmount.value >= relatedContractTotalAmount.value - 0.01
)

// ==================== 纸面抽屉（桌面）====================
// 抬头事实行只写客户；产品、负责人在「档案」
const journeyFacts = computed<string[]>(() => [displayCustomerName.value])

/** 已回款金额取旅程接口按登记口径给的汇总（已确认入账），不再把各计划的已审批金额相加。 */
const paidPaymentAmount = computed(() => paymentSummary.value?.paid_amount ?? 0)
const rejectedStageTone = getStatusPresentation('businessJourney', 'approval_rejected').tone
const pendingStageSub = computed(() => {
  const phase = approvalPhase.value
  return phase === undefined ? undefined : getStatusPresentation('approvalPhase', phase).label
})

const contractStatusLabel = computed<string | null>(() => {
  const contract = relatedContract.value
  return contract === null ? null : getStatusPresentation('contract', mapContractStatus(contract.status)).label
})

/** 商机当前阶段名：和商机抽屉同一口径，先看阶段快照，快照里没有再看商机上的阶段名 */
const opportunityStageName = computed<string>(() => {
  const data = opportunity.value
  const names = [data?.current_stage_snapshot?.stage_name, data?.stage_name].map(name => name?.trim() ?? '')
  return names.find(name => name !== '') ?? ''
})

// 摘要四格：阶段 / 赢率 / 合同 / 回款。赢率格与 stageProgressText 的切换逻辑一致：驳回旅程强制 0%，只有审批通过后才展示赢率
const journeyInfoItems = computed<DetailInfoItem[]>(() => {
  const data = opportunity.value
  const journey = journeyDetail.value
  const rejected = isJourneyApprovalRejected.value
  const items: DetailInfoItem[] = []
  if (journey !== null) {
    items.push(rejected
      ? { key: 'stage', label: '阶段', value: journey.current_board_stage_label, tone: rejectedStageTone, sub: '暂停销售推进' }
      : {
          key: 'stage',
          label: '阶段',
          value: journey.current_board_stage_label,
          sub: `进度 ${journey.cumulative_progress_percent}%`,
        })
  }
  if (rejected) {
    items.push({ key: 'win_rate', label: '赢率', value: '0%', tone: rejectedStageTone })
  } else if (data !== null && isApprovalApproved.value) {
    items.push({
      key: 'win_rate',
      label: '赢率',
      value: stageProgressText.value,
      // v2 调色板没有 info：未完成时中性，完成才是好色
      tone: isStageComplete.value ? 'success' : undefined,
      sub: opportunityStageName.value !== '' ? opportunityStageName.value : undefined,
    })
  } else {
    items.push({ key: 'win_rate', label: '赢率', value: '-', sub: pendingStageSub.value })
  }
  // 合同金额（CRM-301）：合同状态与编号放次行
  const contract = relatedContract.value
  const contractSub = contract === null || contractStatusLabel.value === null
    ? undefined
    : [contractStatusLabel.value, contract.contract_number].filter(Boolean).join(' · ')
  items.push(journeyContractAmountText.value === null
    ? { key: 'contract', label: '合同', value: '-', sub: contractSub, subClass: 'truncate' }
    : { key: 'contract', label: '合同', value: journeyContractAmountText.value, sub: contractSub, subClass: 'truncate' })
  // 回款：已回款金额，次行待回款金额与百分比（CRM-301）
  const paymentProgress = journeyMetrics.value.paymentProgress
  const paymentSub = [
    journeyRemainingAmountText.value === null ? null : `待回款 ${journeyRemainingAmountText.value}`,
    paymentProgress === null ? null : `${paymentProgress}%`,
  ].filter((part): part is string => part !== null).join(' · ')
  items.push({
    key: 'payment',
    label: '回款',
    value: isRelatedContractApproved.value && canViewPayments.value && paymentPlans.value.length > 0
      ? formatCurrency(paymentSummary.value?.paid_amount ?? 0)
      : '-',
    sub: paymentSub === '' ? undefined : paymentSub,
  })
  return items
})

// 产品模块、实际成交日期在商机详情里看，这里不重复
const journeySpecItems = computed<SpecTableItem[]>(() => {
  const data = opportunity.value
  if (data === null) return []
  return [
    { key: 'customer', label: '客户名称', value: displayCustomerName.value },
    { key: 'product', label: '产品', value: formatOpportunityProductSummary(data) },
    { key: 'owner', label: '负责人' },
    { key: 'user_count', label: '采购用户数', value: `${data.user_count || '-'} 人` },
    { key: 'unit_price', label: '标准单价', value: formatCurrency(data.unit_price) },
    { key: 'procurement', label: '采购方式' },
    { key: 'license_type', label: '授权模式', value: getLicenseTypeText(data.license_type) },
    { key: 'subscription_years', label: '订阅年限', value: (data.subscription_years ?? 0) > 0 ? `${data.subscription_years} 年` : '-' },
    { key: 'expected_closing_date', label: '预计成交日期', value: formatDate(data.expected_closing_date) },
    { key: 'approval_phase', label: '审批状态' },
    ...(data.status === 2 ? [{ key: 'loss_reason', label: '输单原因', value: firstNonEmpty(data.loss_reason), wide: true }] : []),
  ]
})

// ==================== 单据卡片（桌面单列）====================
/** 右栏正打开的那条记录的 id；路径里的 id 是字符串，这四类单据的 id 是数字 */
const activeRecordId = (kind: Exclude<JourneyRecordKind, 'opportunity'>): number | null =>
  props.activeRecord?.kind === kind ? Number(props.activeRecord.id) : null
const activeOpportunityId = computed<string | null>(() =>
  props.activeRecord?.kind === 'opportunity' ? String(props.activeRecord.id) : null)

/** 商机行的徽标：审批通过前写审批状态，通过后写赢率，驳回固定 0%（与摘要的赢率格同口径） */
const opportunityWinRate = computed<{ text: string; tone: StatusTone | 'brand' } | null>(() => {
  if (isJourneyApprovalRejected.value) return { text: '赢率 0%', tone: rejectedStageTone }
  if (!isApprovalApproved.value) return null
  return { text: `赢率 ${stageProgressText.value}`, tone: isStageComplete.value ? 'success' : 'brand' }
})
const opportunityMeta = (data: Opportunity): string => [
  opportunityStageName.value,
  formatOpportunityProductSummary(data),
  `预计成交 ${formatDate(data.expected_closing_date)}`,
].filter(part => part !== '' && part !== '-').join(' · ')

const paymentPlanSummary = computed<string | undefined>(() => (paymentPlans.value.length === 0
  ? undefined
  : `已回 ${formatCurrency(paidPaymentAmount.value)} · 待回 ${journeyRemainingAmountText.value ?? '-'}`))

const licenseState = computed<DetailGroupState>(() => {
  if (licenseApplicationsLoadError.value) return 'error'
  return (loading.value || relationLoading.value) && licenseApplications.value.length === 0 ? 'loading' : 'ready'
})

const canCreatePaymentPlan = computed(() =>
  isRelatedContractApproved.value
    && canCreatePaymentPlanPermission.value
    && !isPaymentPlanAmountComplete.value
)
// 移动端顶栏唯一 `+`：与下方子面板的阶段/权限门控保持一致
const mobileAddItems = computed<DetailSheetAddMenuItem[]>(() => {
  const stageReady = isStageComplete.value
  const contractApproved = stageReady && isRelatedContractApproved.value
  return [
    { id: 'contract', label: '合同', icon: FileText, tone: 'info', visible: stageReady && canViewContracts.value && canCreateRelatedContract.value },
    { id: 'payment-plan', label: '回款计划', icon: Wallet, tone: 'success', visible: contractApproved && canViewPayments.value && canCreatePaymentPlan.value },
    { id: 'invoice', label: '发票申请', icon: ReceiptText, tone: 'warning', visible: contractApproved && canViewInvoices.value && canCreateInvoice.value },
    { id: 'license', label: '授权申请', icon: KeyRound, tone: 'neutral', visible: canCreateLicenseApplication.value && hasPrimaryOpportunity.value },
  ]
})

function handleMobileAddSelect(id: string): void {
  if (id === 'contract') handleCreateContract()
  else if (id === 'payment-plan') handleCreatePaymentPlan()
  else if (id === 'invoice') handleCreateInvoiceApplication()
  else if (id === 'license') handleApplyLicense()
}

const fixedContractForPaymentPlan = computed(() => {
  const contract = relatedContract.value
  if (contract === null) return null
  return {
    id: contract.id,
    contract_name: contract.contract_name,
    total_amount: contract.total_amount,
    customer_name: displayCustomerName.value,
    opportunity_id: opportunity.value?.id ?? contract.opportunity_id,
    expected_closing_date: opportunity.value?.expected_closing_date ?? null,
  }
})
const paymentRecordDefaultAmount = computed(() => {
  const plan = selectedPaymentPlan.value
  if (plan === null) return null
  return Number(plan.remaining_amount ?? plan.planned_amount)
})
const paymentRecordDefaultPayerName = computed(() => {
  // 实际付款方默认取交易主体；未指定或看不到主体时回落客户名
  const planTradePartyName = selectedPaymentPlan.value?.trade_party_name?.trim()
  if (planTradePartyName !== undefined && planTradePartyName !== '') {
    return planTradePartyName
  }
  const planCustomerName = selectedPaymentPlan.value?.customer_name?.trim()
  return planCustomerName !== undefined && planCustomerName !== ''
    ? planCustomerName
    : displayCustomerName.value
})

const canEditContractRow = (contract: ContractListResponse): boolean => {
  if (contractReadOnlyByMembership.value) return false
  if (contract.status !== 'DRAFT') return false
  if (canEditAllContract.value) return true
  return canEditOwnContract.value && contract.owner_id === currentUserId.value
}

const canDeleteContractRow = (contract: ContractListResponse): boolean => {
  if (contractReadOnlyByMembership.value) return false
  if (contract.approval_phase === 'pending_review' || contract.approval_phase === 'approved') return false
  if (contract.status !== 'DRAFT') return false
  if (canDeleteAllContract.value) return true
  return canDeleteOwnContract.value && contract.owner_id === currentUserId.value
}

const canSubmitContractApproval = (contract: ContractListResponse): boolean => {
  return contract.status === 'DRAFT' && !contractReadOnlyByMembership.value
}

const canWithdrawContractApproval = (contract: ContractListResponse): boolean => {
  return contract.status === 'PENDING_REVIEW' && contract.creator_id === currentUserId.value
    && !contractReadOnlyByMembership.value
}

interface ResponseStatusError {
  response?: {
    status?: number
  }
}

function hasResponseStatus(error: unknown, status: number): boolean {
  if (typeof error !== 'object' || error === null) return false
  const candidate = error as ResponseStatusError
  return candidate.response?.status === status
}

function syncStageStateFromOpportunity(opportunityData: Opportunity): void {
  const winProbability = opportunityData.win_probability ?? 0
  const isComplete = winProbability >= 100
  stageWinProbability.value = winProbability
  isStageComplete.value = isComplete
}

async function fetchJourneyDetail(): Promise<boolean> {
  loading.value = true
  loadError.value = false
  try {
    const detail = await dealJourneyApi.getDetail(props.journeyId)
    journeyDetail.value = detail.journey
    contractSummary.value = detail.contract_summary
    paymentSummary.value = detail.payment_summary
    journeyMetricFields.value = {
      contract_amount: detail.contract_amount,
      payment_remaining_amount: detail.payment_remaining_amount,
      payment_progress: detail.payment_progress,
      hidden_metrics: detail.hidden_metrics,
    }
    const data = detail.primary_opportunity
    if (data === null) {
      opportunity.value = null
      relatedContract.value = null
      paymentPlans.value = []
      invoiceApplications.value = []
      licenseApplications.value = []
      licenseApplicationsLoadError.value = false
      deployments.value = []
      return true
    }
    opportunity.value = data
    syncStageStateFromOpportunity(data)
    await ensurePermissionsLoaded()
    await resolveCustomerPermissionContext(data.customer_id)
    await fetchRelatedContract(data.id)
    await fetchRelatedBusinessData(data)
    return true
  } catch (error) {
    loadError.value = true
    opportunity.value = null
    handleApiError(error, '获取业务旅程详情')
    return false
  } finally {
    loading.value = false
  }
}

/**
 * 从链接直接打开（或刷新页面）时，旅程详情可能比权限先回来：等权限到位再决定取哪些单据，
 * 否则会把「还没取到权限」显示成「还没有合同」，并连带隐藏回款和发票。取不到权限时照旧按没有权限处理。
 */
async function ensurePermissionsLoaded(): Promise<void> {
  if (permissionStore.loadState === 'ready') return
  await permissionStore.fetchPermissions().catch(() => undefined)
}

async function fetchRelatedContract(opportunityId: string): Promise<void> {
  if (!canViewContracts.value) {
    relatedContract.value = null
    return
  }
  contractLoading.value = true
  try {
    relatedContract.value = await contractApi.getContractByOpportunity(opportunityId)
  } catch (error: unknown) {
    if (!hasResponseStatus(error, 404)) {
      handleApiError(error, '获取关联合同')
    }
    relatedContract.value = null
  } finally {
    contractLoading.value = false
  }
}

/**
 * 成员身份先于合同请求解析 (CRM-302)：协作成员能不能看合同取决于这份成员列表，
 * 所以它必须在 fetchRelatedContract 之前到位；宿主已给出成员级别时不再请求。
 */
async function resolveCustomerPermissionContext(customerId: string): Promise<void> {
  if (props.customerMemberLevel !== undefined) return
  if (customerPermissionCustomerId.value !== customerId) {
    customerPermissionDetail.value = null
    customerPermissionMembers.value = []
  }
  const context = await fetchCustomerPermissionContext(customerId)
  customerPermissionDetail.value = context.detail
  customerPermissionMembers.value = context.members
  customerPermissionCustomerId.value = customerId
}

async function fetchRelatedBusinessData(opportunityData: Opportunity): Promise<void> {
  relationLoading.value = true
  // 刷新期间保留旧数据，免得几张白卡先收成一行再撑开；换旅程时由下面的 watch 清空
  const contract = relatedContract.value
  try {
    const hasApprovedContract = contract !== null && approvedContractStatuses.includes(contract.status)
    const [
      plansData,
      invoicesData,
      licensesData,
      deploymentsData
    ] = await Promise.all([
      hasApprovedContract && canViewPayments.value
        ? paymentApi.getPaymentPlans(contract.id).catch(() => [])
        : Promise.resolve([]),
      hasApprovedContract && canViewInvoices.value
        ? invoiceApi.getInvoiceApplications({
          contract_id: contract.id,
          page: 1,
          page_size: 100,
          order_by: 'created_time',
          order_dir: 'desc'
        }).catch(() => ({ items: [], total: 0, page: 1, page_size: 100 }))
        : Promise.resolve({ items: [], total: 0, page: 1, page_size: 100 }),
      licenseApplicationApi.list(opportunityData.customer_id, opportunityData.id).then(
        (data) => ({ ok: true as const, data }),
        (error: unknown) => ({ ok: false as const, error })
      ),
      deploymentApi.list(opportunityData.customer_id).catch(() => [])
    ])

    paymentPlans.value = plansData
    invoiceApplications.value = invoicesData.items ?? []
    if (licensesData.ok) {
      licenseApplicationsLoadError.value = false
      licenseApplications.value = licensesData.data
    } else {
      licenseApplicationsLoadError.value = true
      licenseApplications.value = []
      handleApiError(licensesData.error, '获取授权申请')
    }
    deployments.value = deploymentsData
  } finally {
    relationLoading.value = false
  }
}

async function fetchCustomerPermissionContext(customerId: string): Promise<{
  detail: CustomerDetailResponse | null
  members: CustomerMemberResponse[]
}> {
  const [detail, members] = await Promise.all([
    customerApi.getCustomerDetail(customerId).catch(() => null),
    customerApi.getCustomerMembers(customerId).catch(() => [])
  ])
  return { detail, members }
}

// 编辑功能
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

// 编辑成功回调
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

  const refreshed = await fetchJourneyDetail()
  approvalProcessReloadKey.value += 1
  if (!refreshed) {
    toast.warning('商机已保存，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

// 赢单成功回调
async function handleWinSuccess(): Promise<void> {
  winDialogOpen.value = false
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('商机已标记为赢单，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

async function handleStageAdvanced(): Promise<void> {
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('商机阶段已推进，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

// 输单成功回调
async function handleLoseSuccess(): Promise<void> {
  loseDialogOpen.value = false
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('商机已标记为输单，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

function handleCreateContract(): void {
  if (!opportunity.value) return
  if (!canCreateRelatedContract.value) {
    toast.error('你没有在该商机下创建合同的权限')
    return
  }
  if (!isApprovalApproved.value) {
    toast.warning('商机审批通过后才能创建合同')
    return
  }
  emit('create-contract', {
    opportunityId: opportunity.value.id,
    customerId: opportunity.value.customer_id,
    customerName: opportunity.value.customer_info?.account_name ?? opportunity.value.customer_name ?? '',
    opportunityName: opportunity.value.opportunity_name,
    totalAmount: opportunity.value.total_amount,
    userCount: opportunity.value.user_count,
    licenseType: opportunity.value.license_type,
    subscriptionYears: opportunity.value.subscription_years,
    // 合同的签约人按交易主体取联系人，和从客户列表选商机时用同一份主体信息
    tradePartyCustomerId: opportunity.value.trade_party_customer_id ?? null,
    tradePartyName: opportunity.value.trade_party_name ?? null,
    tradePartyHidden: opportunity.value.trade_party_hidden === true
  })
}

function handleViewContract(contractId?: number): void {
  if (contractId === undefined) return
  const contract = relatedContracts.value.find(item => item.id === contractId)
  if (contract === undefined) return
  emit('view-contract', contract)
}

function handleEditContract(contract: ContractListResponse): void {
  emit('edit-contract', contract)
}

function handleSubmitContractApproval(contract: ContractListResponse): void {
  emit('submit-contract-approval', contract)
}

function handleWithdrawContractApproval(contract: ContractListResponse): void {
  emit('withdraw-contract-approval', contract)
}

function handleDeleteContract(contract: ContractListResponse): void {
  emit('delete-contract', contract)
}

function handleViewPaymentPlan(planId?: number, plan?: PaymentPlanResponse): void {
  if (planId === undefined) return
  const paymentPlan = plan ?? paymentPlans.value.find(item => item.id === planId)
  if (paymentPlan === undefined) return
  emit('view-payment-plan', planId, paymentPlan)
}

function canRecordPaymentPlan(plan: PaymentPlanResponse): boolean {
  return canRecordPaymentPermission.value && plan.status !== 'COMPLETED'
}

function canEditPaymentPlan(plan: PaymentPlanResponse): boolean {
  return canEditPaymentPlanPermission.value && isPaymentPlanEditable(plan)
}

function canDeletePaymentPlan(plan: PaymentPlanResponse): boolean {
  return canDeletePaymentPlanPermission.value && isPaymentPlanDeletable(plan)
}

function handleCreatePaymentPlan(): void {
  if (!canCreatePaymentPlan.value) return
  editingPaymentPlan.value = null
  paymentPlanDialogMode.value = 'create'
  paymentPlanDialogOpen.value = true
}

function handleEditPaymentPlan(plan: PaymentPlanResponse): void {
  if (!canEditPaymentPlan(plan)) return
  editingPaymentPlan.value = plan
  paymentPlanDialogMode.value = 'edit'
  paymentPlanDialogOpen.value = true
}

async function handleRequestDeletePaymentPlan(plan: PaymentPlanResponse): Promise<void> {
  if (!canDeletePaymentPlan(plan)) {
    if (plan.payment_records.length > 0) {
      toast.warning('存在回款记录的计划不能删除')
    }
    return
  }
  if (paymentPlanDeleting.value) return
  if (!(await confirmDelete(`回款计划“${plan.stage_name}”`))) return

  paymentPlanDeleting.value = true
  try {
    await paymentApi.deletePaymentPlan(plan.id)
    emit('record-deleted', 'payment-plan', plan.id)
    const refreshed = await fetchJourneyDetail()
    toast.success('回款计划删除成功', refreshed ? undefined : {
      description: '回款计划已删除，但旅程详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除回款计划')
  } finally {
    paymentPlanDeleting.value = false
  }
}

function handlePaymentPlanDialogOpenChange(open: boolean): void {
  paymentPlanDialogOpen.value = open
  if (!open) {
    editingPaymentPlan.value = null
  }
}

async function handlePaymentPlanSaved(): Promise<void> {
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('回款计划已保存，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

function handleRecordPayment(plan: PaymentPlanResponse): void {
  if (!canRecordPaymentPlan(plan)) return
  selectedPaymentPlan.value = plan
  paymentRecordDialogOpen.value = true
  const commandOptions = createCommandRequestOptions()
  paymentRecordCommandOptions.value = commandOptions
  paymentRecordIdempotencyKey.value = commandOptions.idempotencyKey ?? null
}

function handlePaymentRecordDialogOpenChange(open: boolean): void {
  paymentRecordDialogOpen.value = open
  if (!open && !paymentRecordSubmitting.value) {
    selectedPaymentPlan.value = null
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

async function handlePaymentRecordSubmit(payload: PaymentRecordCreate): Promise<void> {
  const plan = selectedPaymentPlan.value
  if (plan === null) return

  paymentRecordSubmitting.value = true
  try {
    const commandOptions = paymentRecordCommandOptions.value ?? createCommandRequestOptions()
    paymentRecordCommandOptions.value = commandOptions
    paymentRecordIdempotencyKey.value = commandOptions.idempotencyKey ?? null
    let response: PaymentRecordResponse | null = null
    try {
      const result = await paymentApi.createPaymentRecord(plan.id, payload, commandOptions)
      response = isPendingCommandResponse(result)
        ? await recoverPaymentRecord(commandOptions)
        : result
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
    paymentRecordDialogOpen.value = false
    selectedPaymentPlan.value = null
    paymentRecordIdempotencyKey.value = null
    paymentRecordCommandOptions.value = null
    const refreshed = await fetchJourneyDetail()
    toast.success('回款登记成功', {
      description: refreshed
        ? '旅程详情已同步。'
        : '回款已登记，但旅程详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error) {
    handleApiError(error, '登记回款')
  } finally {
    paymentRecordSubmitting.value = false
  }
}

function handleAddInvoiceTitle(): void {
  toast.info('请先在客户详情中维护发票抬头')
}

function handleInvoiceTitleAction(..._args: unknown[]): void {
  toast.info('旅程详情仅展示关联发票申请')
}

function handleCreateInvoiceApplication(): void {
  if (!canCreateInvoice.value) return
  if (!isRelatedContractApproved.value) {
    toast.warning('合同审批通过后才能申请发票')
    return
  }
  invoiceApplicationDialogOpen.value = true
}

function handleInvoiceApplicationDialogOpenChange(open: boolean): void {
  invoiceApplicationDialogOpen.value = open
}

async function handleInvoiceApplicationSuccess(): Promise<void> {
  invoiceApplicationDialogOpen.value = false
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('发票申请已保存，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

async function handleDownloadInvoiceApplication(application: InvoiceApplicationResponse): Promise<void> {
  if (downloadingInvoiceApplicationId.value !== null) return
  const download = resolveInvoiceDownload(application)
  if (typeof download === 'string') {
    toast.warning(download)
    return
  }

  downloadingInvoiceApplicationId.value = application.id
  try {
    await downloadResolvedInvoice(download)
    toast.success('发票文件已开始下载')
  } catch (error) {
    handleApiError(error, '下载发票文件')
  } finally {
    downloadingInvoiceApplicationId.value = null
  }
}

function handleAddDeployment(): void {
  toast.info('请先在客户详情中维护部署信息')
}

function handleApplyLicense(): void {
  if (!canCreateLicenseApplication.value) {
    toast.error('你没有在该客户下申请授权的权限')
    return
  }
  licenseApplicationDialogOpen.value = true
}

async function handleDeleteLicenseApplication(applicationId: number): Promise<void> {
  if (!canDeleteLicenseApplication.value) {
    toast.error('你没有删除该授权申请的权限')
    return
  }

  const application = licenseApplications.value.find(item => item.id === applicationId)
  if (application === undefined || application.status !== 'DRAFT') {
    toast.warning('仅草稿状态的授权申请可以删除')
    return
  }
  if (deletingLicenseApplicationId.value !== null) return

  const confirmed = await confirmDelete(`授权申请"${application.application_number}"`)
  if (!confirmed) return

  deletingLicenseApplicationId.value = applicationId
  try {
    await licenseApplicationApi.deleteApplication(applicationId)
    emit('record-deleted', 'license', applicationId)
    const refreshed = await fetchJourneyDetail()
    toast.success('授权申请已删除', refreshed ? undefined : {
      description: '授权申请已删除，但旅程详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除授权申请')
  } finally {
    deletingLicenseApplicationId.value = null
  }
}

function handleLicenseApplicationDialogOpenChange(open: boolean): void {
  licenseApplicationDialogOpen.value = open
}

function handleLicenseDeploymentCreated(deployment: DeploymentInfoResponse): void {
  deployments.value = [
    ...deployments.value.filter((item) => item.id !== deployment.id),
    deployment,
  ]
}

async function handleLicenseApplicationSuccess(): Promise<void> {
  licenseApplicationDialogOpen.value = false
  const refreshed = await fetchJourneyDetail()
  if (!refreshed) {
    toast.warning('授权申请已保存，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

function handleStageStatusChange(status: { currentWinProbability: number; isComplete: boolean }): void {
  stageWinProbability.value = status.currentWinProbability
  isStageComplete.value = status.isComplete
}

async function focusBackButton(): Promise<void> {
  if (!props.embedded) return
  await nextTick()
  const button = contentRootRef.value?.querySelector<HTMLElement>('[data-testid="deal-journey-detail-back"]')
  button?.focus()
}

function retryFetchJourneyDetail(): void {
  fetchJourneyDetail()
}
const campaignBacklinkRef = ref<{ refresh: () => Promise<void> } | null>(null)


defineExpose({
  refresh: async (): Promise<boolean> => {
    void loadDealNote()
    void campaignBacklinkRef.value?.refresh()
    return fetchJourneyDetail()
  },
  refreshNote: loadDealNote,
  refreshCampaignBacklinks: async (): Promise<void> => {
    await campaignBacklinkRef.value?.refresh()
  },
  syncDealNote,
  canDeleteLicenseApplication,
  /** 加载到的旅程名：宿主没拿到名字（商机 / 记录只有旅程 id）时，路径第一段靠它补 */
  journeyName: displayJourneyName,
  hasMobileAddTarget: computed(() => Boolean(journeyDetail.value || opportunity.value)),
  mobileAddItems,
  handleMobileAddSelect,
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

// 合同状态键：与 ContractsPanel 的映射一致（后端枚举 → statusPresentation 的 contract 键）
const mapContractStatus = (status: ContractStatus): string => {
  const statusMap: Record<ContractStatus, string> = {
    DRAFT: 'draft',
    PENDING_REVIEW: 'pending_review',
    SIGNED: 'signed',
    EFFECTIVE: 'signed',
    EXPIRED: 'expired',
    TERMINATED: 'terminated',
    REVOKED: 'revoked',
  }
  return Object.prototype.hasOwnProperty.call(statusMap, status) ? statusMap[status] : status
}

function getLicenseTypeText(type: string | undefined): string {
  if (type === undefined || type.trim() === '') return '-'
  return type === 'SUBSCRIPTION' ? '订阅制' : '买断制'
}

watch(() => [props.customerId, props.journeyId] as const, () => {
  journeyDetail.value = props.journey ?? null
  opportunity.value = null
  relatedContract.value = null
  paymentPlans.value = []
  invoiceApplications.value = []
  licenseApplications.value = []
  licenseApplicationsLoadError.value = false
  deployments.value = []
  stageWinProbability.value = 0
  isStageComplete.value = false
  fetchJourneyDetail()
  dealNote.value = null
  void loadDealNote()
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

// ==================== 底栏（桌面）====================
/** OpportunityStageStepper 经 defineExpose 暴露给底栏的接口（模板引用拿到的实例已把 ref 解包） */
interface StageStepperApi {
  advanceToNext: () => Promise<void>
  canAdvanceToNext: boolean
}

const stageStepperRef = ref<StageStepperApi | null>(null)
const canAdvanceStage = computed<boolean>(() => stageStepperRef.value?.canAdvanceToNext === true)
const hasDesktopFooterActions = computed<boolean>(() =>
  canAdvanceStage.value || canShowOpportunityWin.value || canShowOpportunityLose.value || canShowOpportunityEdit.value
)
// 手机嵌在客户详情里时没有底栏（流转在商机行的「···」菜单里）；桌面并排右栏虽是 embedded，底栏仍要显示；
// 作为并排左栏的目录（hideFooter）时不带底栏。
// 手机端底栏与 v1 完全一致：只有「复制」一个自然宽度的按钮
const showJourneyFooter = computed<boolean>(() => {
  if (props.hideFooter) return false
  return isMobile.value ? (!props.embedded && canCopyOpportunity.value) : hasDesktopFooterActions.value
})

const dealJourneyMobileTiles = computed<MobileAttributeTile[]>(() => {
  if (!opportunity.value) return []
  return [
    { key: 'approval_phase', label: '审批状态', icon: ShieldCheck, emphasis: true, empty: false },
    { key: 'unit_price', label: '标准单价', icon: Wallet, emphasis: true, numeric: true, empty: opportunity.value.unit_price == null },
    { key: 'expected_closing_date', label: '预计成交日期', value: formatDate(opportunity.value.expected_closing_date), icon: Calendar, numeric: true },
    { key: 'owner', label: '负责人', value: (opportunity.value.owner_info?.name ?? '') !== '' ? opportunity.value.owner_info?.name : '待分配', icon: User },
  ]
})

const dealJourneyMobileItems = computed<MobileAttributeItem[]>(() => {
  if (!opportunity.value) return []
  return [
    { key: 'customer', label: '客户名称', value: displayCustomerName.value, icon: Building2 },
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

const dealJourneyMobileAudit = computed<MobileAttributeAudit | null>(() => {
  if (!opportunity.value) return null
  return {
    createdAt: formatDateTime(opportunity.value.created_time),
  }
})
</script>

<template>
  <div
    ref="contentRootRef"
    class="deal-journey-detail-content"
    data-testid="deal-journey-detail"
    :data-journey-id="journeyId"
  >
    <MobileDetailBar
      v-if="!embedded"
      title="业务旅程"
      @back="emit('close')"
    >
      <template #right>
        <DetailSheetAddMenu v-if="journeyDetail || opportunity" :items="mobileAddItems" @select="handleMobileAddSelect" />
      </template>
    </MobileDetailBar>
    <!-- 桌面顶栏：名称、金额与摘要四格（< 768px 由移动顶栏与移动摘要卡承担） -->
    <DetailSheetHead data-testid="deal-journey-header">
      <Breadcrumb v-if="embedded && showBreadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink as-child>
              <button
                type="button"
                class="detail-breadcrumb-link"
                aria-label="返回客户详情"
                data-testid="deal-journey-detail-back"
                @click="emit('back')"
              >
                客户详情
              </button>
            </BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>业务旅程</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>

      <DetailHero
        :title="displayJourneyName"
        :initial="journeyDetail ? '旅' : undefined"
        :facts="journeyFacts"
      >
        <template #badge>
          <StatusBadge v-if="journeyDetail?.current_board_stage" type="businessJourney" :status="journeyDetail.current_board_stage" />
          <StatusBadge v-if="displayPurchaseType" type="procurementType" :status="displayPurchaseType" />
        </template>
        <template v-if="journeyDetail" #kpi>
          <DetailSheetKpiBox label="预计金额" :value="formatCurrency(displayJourneyAmount)" />
        </template>
      </DetailHero>
      <DetailInfoStrip v-if="!isMobile && journeyDetail && !loadError" :items="journeyInfoItems" />
    </DetailSheetHead>
    <DetailSheetCanvas>
      <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap -->
      <RefreshProgressBar :active="loading && Boolean(journeyDetail)" label="正在刷新业务旅程详情…" />
      <div class="deal-journey-detail-content__body sheet-canvas__body relative flex h-full flex-col">
        <DetailSheetSkeleton v-if="loading && !journeyDetail" :cards="3" />

        <!-- 错误态：普通卡片容器承载，不走分组骨架 -->
        <div
          v-else-if="loadError"
          role="alert"
          class="flex flex-col items-center justify-center gap-space-3 overflow-hidden rounded-lg border border-hairline bg-card p-space-6 text-center shadow-1"
        >
          <AlertCircle class="h-8 w-8 text-tone-danger" aria-hidden="true" />
          <p class="m-0 text-body font-medium text-foreground">业务旅程详情加载失败，请稍后重试</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="retry-deal-journey-detail"
            @click="retryFetchJourneyDetail"
          >
            <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
            重试
          </Button>
        </div>

        <template v-else-if="journeyDetail">
          <!-- 进行中专题清单反显条 -->
          <EntityCampaignBacklinkBar
            ref="campaignBacklinkRef"
            entity-type="DEAL_JOURNEY"
            :entity-id="journeyId"
            :embedded="embedded"
            @navigate="emit('close')"
          />
          <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
          <section class="deal-journey-mobile-hero mobile-detail-hero" aria-label="业务旅程摘要">
            <div class="mobile-detail-hero__head">
              <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                <AvatarFallback>{{ displayJourneyName.charAt(0) || '旅' }}</AvatarFallback>
              </Avatar>
              <div class="mobile-detail-hero__heading">
                <h2 class="mobile-detail-hero__title">
                  {{ displayJourneyName }}
                </h2>
                <div class="mobile-detail-hero__meta">
                  <StatusBadge v-if="journeyDetail?.current_board_stage" type="businessJourney" :status="journeyDetail.current_board_stage" />
                  <StatusBadge v-if="displayPurchaseType" type="procurementType" :status="displayPurchaseType" />
                </div>
              </div>
            </div>
            <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">商机金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="displayJourneyAmount" size="sm" tone="primary" class="tabular-nums" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">合同金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="journeyMetrics.contractAmount" size="sm" class="tabular-nums" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">待回款金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="journeyMetrics.remainingAmount" size="sm" class="tabular-nums" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">商机进度</span>
                <span class="mobile-detail-hero__kpi-value tabular-nums">
                  {{ isApprovalApproved ? stageProgressText : (displayCustomerName || '-') }}
                </span>
              </div>
              <div
                class="deal-journey-mobile-hero__payment-row"
                role="group"
                :aria-label="journeyPaymentProgressLabel"
                data-testid="deal-journey-payment-progress"
              >
                <span class="mobile-detail-hero__kpi-label">回款进度</span>
                <template v-if="journeyMetrics.paymentProgress !== null">
                  <Progress
                    :model-value="journeyMetrics.paymentProgress"
                    indicator-class="bg-primary"
                    class="h-1.5 min-w-0 flex-1"
                    :aria-label="journeyPaymentProgressLabel"
                  />
                  <span class="mobile-detail-hero__kpi-value">{{ journeyMetrics.paymentProgress }}%</span>
                </template>
                <span v-else class="mobile-detail-hero__kpi-value">-</span>
              </div>
            </div>
          </section>

          <!-- 移动端属性卡（桌面由摘要四格与「档案」承担） -->
          <MobileAttributeCard
            v-if="isMobile && hasPrimaryOpportunity && opportunity"
            title="基本信息"
            :tiles="dealJourneyMobileTiles"
            :items="dealJourneyMobileItems"
            :audit="dealJourneyMobileAudit"
          >
            <template #tile-approval_phase>
              <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
            </template>
            <template #tile-unit_price>
              <AmountText :value="opportunity.unit_price" tone="primary" />
            </template>
            <template #item-procurement>
              <Badge
                v-if="opportunity.current_stage_snapshot?.procurement_method?.name"
                variant="status"
                class="status-badge"
                data-tone="info"
              >
                {{ opportunity.current_stage_snapshot.procurement_method.name }}
              </Badge>
              <template v-else>未填写</template>
            </template>
          </MobileAttributeCard>

          <!-- 桌面单列白卡；换旅程整组重建，上一条旅程展开过的列表不带过来 -->
          <div v-if="!isMobile" :key="journeyId" class="contents">
            <!-- 采购阶段：色块自己说明是什么，不画标题；驳回时只留 0% 与暂停说明 -->
            <DetailGroup
              v-if="opportunity && (isApprovalApproved || isJourneyApprovalRejected)"
              title="采购阶段"
              :show-head="false"
              data-testid="deal-journey-stages"
            >
              <p v-if="isJourneyApprovalRejected" class="deal-journey-note m-0 flex flex-wrap items-center gap-space-2 text-body text-muted-foreground">
                <Badge variant="status" class="tabular-nums" :data-tone="rejectedStageTone">0%</Badge>
                暂停销售推进，修改并重新提交审批通过后继续。
              </p>
              <OpportunityStageStepper
                v-if="isApprovalApproved"
                ref="stageStepperRef"
                :opportunity-id="opportunity.id"
                embedded
                :can-advance="canAdvanceOpportunityStage"
                @advanced="handleStageAdvanced"
                @stage-status-change="handleStageStatusChange"
              />
            </DetailGroup>

            <DetailGroup
              title="商机"
              :count="opportunityRowItems.length"
              :icon="Target"
              tone="success"
              :state="loading && opportunity === null ? 'loading' : 'ready'"
              :empty-text="NO_PRIMARY_OPPORTUNITY_COPY"
            >
              <DetailRowList
                :items="opportunityRowItems"
                row-interactive
                :highlighted-item-id="activeOpportunityId"
                @row-click="emit('view-opportunity', $event)"
              >
                <template #itemMain="{ item }">
                  <DetailRecordRow
                    :name="item.opportunity_name"
                    :sub="opportunityMeta(item)"
                    :icon="Target"
                    tone="success"
                    :amount="formatCurrency(item.total_amount)"
                    chevron
                  >
                    <template #badges>
                      <Badge v-if="opportunityWinRate" variant="status" class="tabular-nums" :data-tone="opportunityWinRate.tone">{{ opportunityWinRate.text }}</Badge>
                      <StatusBadge v-else-if="item.approval_phase" type="approvalPhase" :status="item.approval_phase" size="small" />
                    </template>
                    <template v-if="canCopyOpportunity" #actions>
                      <DetailIconButton
                        :icon="Copy"
                        :label="`复制商机 ${item.opportunity_name}`"
                        tip="复制商机"
                        data-testid="copy-deal-journey-opportunity-entry"
                        @click="copyDialogOpen = true"
                      />
                    </template>
                  </DetailRecordRow>
                </template>
              </DetailRowList>
            </DetailGroup>

            <!-- 合同：赢单后才出现；回款计划 / 回款记录 / 发票：合同审批通过后才出现 -->
            <template v-if="opportunity && isStageComplete">
              <ContractsPanel
                v-if="canViewContracts"
                :customer-id="opportunity.customer_id"
                :contracts="relatedContracts"
                :loading="contractLoading"
                :active-contract-id="activeRecordId('contract')"
                :show-add="canCreateRelatedContract"
                :can-edit="canEditContractRow"
                :can-delete="canDeleteContractRow"
                @add="handleCreateContract"
                @view="handleViewContract"
                @edit="handleEditContract"
                @delete="handleDeleteContract"
              />

              <template v-if="isRelatedContractApproved">
                <template v-if="canViewPayments">
                  <PaymentsPanel
                    :customer-id="opportunity.customer_id"
                    :payments="paymentPlans"
                    :loading="relationLoading"
                    :summary="paymentPlanSummary"
                    :active-plan-id="activeRecordId('payment-plan')"
                    :show-add="canCreatePaymentPlan"
                    :can-record="canRecordPaymentPlan"
                    :can-edit="canEditPaymentPlan"
                    :can-delete="canDeletePaymentPlan"
                    @add="handleCreatePaymentPlan"
                    @record="handleRecordPayment"
                    @view="handleViewPaymentPlan"
                    @edit="handleEditPaymentPlan"
                    @delete="handleRequestDeletePaymentPlan"
                  />
                  <JourneyPaymentRecordsPanel
                    :plans="paymentPlans"
                    :loading="relationLoading"
                    :active-record-id="activeRecordId('payment-record')"
                    @view="(record, plan) => emit('view-payment-record', record, plan)"
                  />
                </template>

                <InvoicesPanel
                  v-if="canViewInvoices"
                  :customer-id="opportunity.customer_id"
                  :invoice-titles="[]"
                  :invoice-applications="invoiceApplications"
                  :state="relationLoading && invoiceApplications.length === 0 ? 'loading' : 'ready'"
                  :active-application-id="activeRecordId('invoice')"
                  :downloading-application-id="downloadingInvoiceApplicationId"
                  :show-invoice-titles="false"
                  :show-add-application="canCreateInvoice"
                  @add-application="handleCreateInvoiceApplication"
                  @view-application="emit('view-invoice', $event)"
                  @download-application="handleDownloadInvoiceApplication"
                />
              </template>
            </template>

            <!-- 授权：没有主商机时也显示，只是不能添加 -->
            <LicensePanel
              :customer-id="customerId"
              :customer-name="displayCustomerName === '-' ? null : displayCustomerName"
              :license-applications="licenseApplications"
              :deployments="deployments"
              :state="licenseState"
              :active-application-id="activeRecordId('license')"
              :show-deployments="false"
              :show-apply="canCreateLicenseApplication && hasPrimaryOpportunity"
              :can-delete-application="canDeleteLicenseApplication"
              @view-application="emit('view-license', $event)"
              @delete-application="handleDeleteLicenseApplication"
              @apply="handleApplyLicense"
              @retry="fetchJourneyDetail"
            />

            <DetailGroup v-if="opportunity" title="档案" :icon="FolderOpen">
              <DetailFieldTable :items="journeySpecItems">
                <template #value-owner>
                  <PersonAvatar
                    :name="opportunity.owner_info?.name"
                    :avatar-url="opportunity.owner_info?.avatar_url"
                    :seed="opportunity.owner_info?.id ?? opportunity.owner_id"
                    empty-text="待分配"
                  />
                </template>
                <template #value-procurement>
                  <Badge v-if="opportunity.current_stage_snapshot?.procurement_method?.name" variant="status" data-tone="brand">
                    {{ opportunity.current_stage_snapshot.procurement_method.name }}
                  </Badge>
                  <span v-else>-</span>
                </template>
                <template #value-approval_phase>
                  <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" size="small" />
                </template>
              </DetailFieldTable>
            </DetailGroup>

            <!-- 客户长期笔记全客户唯一，这里是同一篇（按旅程的查看权限给） -->
            <CollaborationNoteCard
              v-if="journeyId && !customerNoteHiddenByPermission"
              :note="dealNote"
              :loading="dealNoteLoading"
              :error="dealNoteError"
              :active-in-split="noteActiveInSplit"
              scope-hint="customer"
              data-testid="deal-journey-customer-note-card"
              @open="emit('open-note', dealNote)"
              @open-history="emit('open-note-history', dealNote)"
              @updated="syncDealNote"
              @retry="loadDealNote"
            />

            <ApprovalProgressCard
              v-if="opportunity"
              :key="`${opportunity.id}-${approvalProcessReloadKey}`"
              entity-type="OPPORTUNITY"
              :entity-id="opportunity.id"
              :is-submitter="canSubmitApproval"
              @submitted="fetchJourneyDetail"
              @approved="fetchJourneyDetail"
              @rejected="fetchJourneyDetail"
              @withdrawn="fetchJourneyDetail"
              @resubmit="handleResubmitEdit"
            />
            <DetailGroup v-else-if="!loading" title="审批进度" :icon="CircleCheck" tone="info" :summary="NO_PRIMARY_OPPORTUNITY_COPY" />

            <DetailRecordMeta v-if="opportunity">
              <span>创建 · {{ formatDateTime(opportunity.created_time) }}</span>
            </DetailRecordMeta>
          </div>

          <!-- 手机（< 768px）：沿用原「两栏收成单列」的卡片顺序（基本信息 / 审批进度 → 商机进度 → 关联面板），皮肤不变 -->
          <div v-else class="deal-journey-mobile-groups">
            <CollaborationNoteCard
              v-if="journeyId && !customerNoteHiddenByPermission"
              compact-mobile
              :note="dealNote"
              :loading="dealNoteLoading"
              :error="dealNoteError"
              scope-hint="customer"
              data-testid="deal-journey-customer-note-card"
              @open="emit('open-note', dealNote)"
              @open-history="emit('open-note-history', dealNote)"
              @updated="syncDealNote"
              @retry="loadDealNote"
            />
            <DetailGroup v-if="!hasPrimaryOpportunity || opportunity === null" title="基本信息" mobile-card>
              <p v-if="!hasPrimaryOpportunity" class="deal-journey-note m-0 text-body text-muted-foreground">
                {{ NO_PRIMARY_OPPORTUNITY_COPY }}
              </p>
            </DetailGroup>

            <!-- 审批进度：常显（无手风琴），紧凑形态只读进度点 + 可用操作 -->
            <DetailGroup title="审批进度" mobile-card>
              <p v-if="!opportunity" class="deal-journey-note m-0 text-body text-muted-foreground">
                {{ NO_PRIMARY_OPPORTUNITY_COPY }}
              </p>
              <div v-else class="deal-journey-approval">
                <ApprovalProcessGeneric
                  :key="`${opportunity.id}-${approvalProcessReloadKey}`"
                  entity-type="OPPORTUNITY"
                  :entity-id="opportunity.id"
                  :is-submitter="canSubmitApproval"
                  @submitted="fetchJourneyDetail"
                  @approved="fetchJourneyDetail"
                  @rejected="fetchJourneyDetail"
                  @withdrawn="fetchJourneyDetail"
                  @resubmit="handleResubmitEdit"
                />
              </div>
            </DetailGroup>

            <DetailGroup title="商机进度" mobile-card>
              <template v-if="isJourneyApprovalRejected" #headerExtra>
                <Badge variant="status" class="status-badge tabular-nums" :data-tone="rejectedStageTone">
                  0%
                </Badge>
              </template>

              <p v-if="isJourneyApprovalRejected" class="deal-journey-note m-0 text-body text-muted-foreground">
                暂停销售推进，修改并重新提交审批通过后继续。
              </p>
              <p v-else-if="!opportunity" class="deal-journey-note m-0 text-body text-muted-foreground">
                {{ NO_PRIMARY_OPPORTUNITY_COPY }}
              </p>

              <template v-if="opportunity">
                <!-- 手机上阶段步骤超出卡片宽度时允许横向滚动，避免被卡片 overflow 裁掉 -->
                <div v-if="isApprovalApproved" class="deal-journey-stepper">
                  <OpportunityStageStepper
                    :opportunity-id="opportunity.id"
                    embedded
                    :can-advance="canAdvanceOpportunityStage"
                    @advanced="handleStageAdvanced"
                    @stage-status-change="handleStageStatusChange"
                  />
                </div>

                <DetailRowList
                  :items="opportunityRowItems"
                  :row-actions="isMobile && isApprovalApproved ? opportunityRowActions : undefined"
                >
                  <template #itemMain="{ item }">
                    <span class="font-medium text-foreground truncate">
                      {{ item.opportunity_name }}
                    </span>
                  </template>
                  <template #itemMeta="{ item }">
                    <AmountText :value="item.total_amount" size="sm" tone="primary" />
                    <span> · {{ item.stage_name ?? '-' }}</span>
                    <span> · {{ formatOpportunityProductSummary(item) }}</span>
                    <span> · 预计成交: <span class="tabular-nums">{{ formatDate(item.expected_closing_date) }}</span></span>
                  </template>
                  <template #itemBadges="{ item }">
                    <StatusBadge
                      :status="mapOpportunityStatus(item.status)"
                      type="opportunity"
                      size="small"
                    />
                  </template>
                  <template #itemActions="{ item }">
                    <div class="opportunity-actions" data-testid="journey-opportunity-actions" @click.stop>
                      <Tooltip v-if="canShowOpportunityEdit">
                        <TooltipTrigger as-child>
                          <Button
                            variant="ghost"
                            size="icon"
                            class="opportunity-action-button opportunity-action-button--primary"
                            :aria-label="`编辑商机 ${item.opportunity_name}`"
                            @click="handleEdit"
                          >
                            <Pencil class="w-4 h-4" />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>编辑</TooltipContent>
                      </Tooltip>
                      <Tooltip v-if="canShowOpportunityWin">
                        <TooltipTrigger as-child>
                          <Button
                            variant="ghost"
                            size="icon"
                            class="opportunity-action-button opportunity-action-button--primary"
                            :aria-label="`赢单 ${item.opportunity_name}`"
                            @click="winDialogOpen = true"
                          >
                            <Trophy class="w-4 h-4" />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>赢单</TooltipContent>
                      </Tooltip>
                      <Tooltip v-if="canShowOpportunityLose && !lossUnavailableReason">
                        <TooltipTrigger as-child>
                          <Button
                            variant="ghost"
                            size="icon"
                            class="opportunity-action-button opportunity-action-button--danger"
                            :aria-label="`输单 ${item.opportunity_name}`"
                            @click="loseDialogOpen = true"
                          >
                            <XCircle class="w-4 h-4" />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>输单</TooltipContent>
                      </Tooltip>
                      <Tooltip v-else-if="canShowOpportunityLose">
                        <TooltipTrigger as-child>
                          <span
                            class="inline-flex items-center"
                            tabindex="0"
                            role="group"
                            :aria-label="`输单不可用：${lossUnavailableReason}`"
                          >
                            <Button
                              variant="ghost"
                              size="icon"
                              class="opportunity-action-button opportunity-action-button--danger"
                              disabled
                              :aria-label="`输单（${lossUnavailableReason}）`"
                            >
                              <XCircle class="w-4 h-4" />
                            </Button>
                            <span class="sr-only">{{ lossUnavailableReason }}</span>
                          </span>
                        </TooltipTrigger>
                        <TooltipContent>{{ lossUnavailableReason }}</TooltipContent>
                      </Tooltip>
                    </div>
                  </template>
                </DetailRowList>
              </template>
            </DetailGroup>

            <!-- 关联合同 / 回款 / 发票：面板自带分组标题与创建入口（赢单后才出现） -->
            <template v-if="opportunity && isStageComplete">
              <ContractsPanel
                v-if="canViewContracts"
                :customer-id="opportunity.customer_id"
                :contracts="relatedContracts"
                :loading="contractLoading"
                :show-add="false"
                :can-edit="canEditContractRow"
                :can-submit-approval="canSubmitContractApproval"
                :can-withdraw-approval="canWithdrawContractApproval"
                :can-delete="canDeleteContractRow"
                @add="handleCreateContract"
                @view="handleViewContract"
                @edit="handleEditContract"
                @submit-approval="handleSubmitContractApproval"
                @withdraw-approval="handleWithdrawContractApproval"
                @delete="handleDeleteContract"
              />

              <template v-if="isRelatedContractApproved">
                <PaymentsPanel
                  v-if="canViewPayments"
                  :customer-id="opportunity.customer_id"
                  :payments="paymentPlans"
                  :loading="relationLoading"
                  :show-add="false"
                  :can-record="canRecordPaymentPlan"
                  :can-edit="canEditPaymentPlan"
                  :can-delete="canDeletePaymentPlan"
                  @add="handleCreatePaymentPlan"
                  @record="handleRecordPayment"
                  @view="handleViewPaymentPlan"
                  @edit="handleEditPaymentPlan"
                  @delete="handleRequestDeletePaymentPlan"
                />

                <InvoicesPanel
                  v-if="canViewInvoices"
                  :customer-id="opportunity.customer_id"
                  :invoice-titles="[]"
                  :invoice-applications="invoiceApplications"
                  :downloading-application-id="downloadingInvoiceApplicationId"
                  :show-invoice-titles="false"
                  :show-add-application="false"
                  @add="handleAddInvoiceTitle"
                  @add-application="handleCreateInvoiceApplication"
                  @edit="handleInvoiceTitleAction"
                  @delete="handleInvoiceTitleAction"
                  @set-default="handleInvoiceTitleAction"
                  @apply="handleInvoiceTitleAction"
                  @download-application="handleDownloadInvoiceApplication"
                />
              </template>
            </template>

            <!-- 许可：恒渲染（无主商机时仍可见） -->
            <LicensePanel
              :customer-id="customerId"
              :customer-name="displayCustomerName === '-' ? null : displayCustomerName"
              :license-applications="licenseApplications"
              :deployments="deployments"
              :state="licenseApplicationsLoadError ? 'error' : 'ready'"
              :show-deployments="false"
              :show-apply="false"
              :can-delete-application="canDeleteLicenseApplication"
              @add-deployment="handleAddDeployment"
              @delete-application="handleDeleteLicenseApplication"
              @apply="handleApplyLicense"
            />

          </div>
        </template>
      </div>
    </DetailSheetCanvas>

    <!-- 底栏：左 推进阶段（黑，有下一阶段才出现）/ 赢单 / 输单 ｜ 右 编辑；手机只留「复制」 -->
    <DetailSheetFooter
      v-if="showJourneyFooter"
      class="deal-journey-detail-footer shrink-0 items-center gap-space-2 border-t border-hairline bg-card px-space-6 py-space-4"
      :class="isMobile ? 'flex-row justify-end' : 'mobile-detail-sheet-footer'"
      data-testid="deal-journey-detail-footer"
    >
      <div v-if="hasDesktopFooterActions" class="mr-auto hidden items-center gap-space-2 sm:flex">
        <Button
          v-if="canAdvanceStage"
          type="button"
          variant="default"
          data-testid="advance-deal-journey-stage"
          @click="stageStepperRef?.advanceToNext()"
        >
          推进阶段
        </Button>
        <Button
          v-if="canShowOpportunityWin"
          type="button"
          variant="outline"
          :aria-label="`赢单 ${opportunity?.opportunity_name ?? ''}`"
          @click="winDialogOpen = true"
        >
          赢单
        </Button>
        <Tooltip v-if="canShowOpportunityLose && lossUnavailableReason">
          <TooltipTrigger as-child>
            <span
              class="inline-flex items-center"
              tabindex="0"
              role="group"
              :aria-label="`输单不可用：${lossUnavailableReason}`"
            >
              <Button
                type="button"
                variant="outline-danger"
                disabled
                :aria-label="`输单（${lossUnavailableReason}）`"
              >
                输单
              </Button>
              <span class="sr-only">{{ lossUnavailableReason }}</span>
            </span>
          </TooltipTrigger>
          <TooltipContent>{{ lossUnavailableReason }}</TooltipContent>
        </Tooltip>
        <Button
          v-else-if="canShowOpportunityLose"
          type="button"
          variant="outline-danger"
          :aria-label="`输单 ${opportunity?.opportunity_name ?? ''}`"
          @click="loseDialogOpen = true"
        >
          输单
        </Button>
      </div>
      <Button
        v-if="canShowOpportunityEdit"
        type="button"
        variant="outline"
        class="hidden sm:inline-flex"
        :aria-label="`编辑商机 ${opportunity?.opportunity_name ?? ''}`"
        @click="handleEdit"
      >
        编辑
      </Button>
      <Button
        v-if="canCopyOpportunity"
        type="button"
        variant="outline"
        class="sm:hidden"
        data-testid="copy-deal-journey-opportunity"
        @click="copyDialogOpen = true"
      >
        <Copy class="h-3.5 w-3.5" aria-hidden="true" />
        复制
      </Button>
    </DetailSheetFooter>

    <!-- 赢单弹窗 -->
    <OpportunityWinDialog v-bind="elevated ? { elevated: true } : {}"
      :opportunity-id="opportunity?.id ?? null"
      :open="winDialogOpen"
      @update:open="winDialogOpen = $event"
      @success="handleWinSuccess"
    />

    <!-- 输单弹窗 -->
    <OpportunityLoseDialog v-bind="elevated ? { elevated: true } : {}"
      :opportunity-id="opportunity?.id ?? null"
      :open="loseDialogOpen"
      @update:open="loseDialogOpen = $event"
      @success="handleLoseSuccess"
    />

    <!-- 编辑商机弹窗 -->
    <OpportunityFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity"
      :open="editDialogOpen"
      :opportunity="opportunity"
      :dialog-title="editMode === 'resubmit' ? '修改并重新提交商机' : undefined"
      :submit-text="editMode === 'resubmit' ? '重新提交审批' : undefined"
      :success-message="editMode === 'resubmit' ? null : undefined"
      customer-locked
      @update:open="handleEditDialogOpenChange"
      @success="handleEditSuccess"
    />

    <!-- 复制商机弹窗 -->
    <OpportunityFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity"
      :open="copyDialogOpen"
      :copy-source="opportunity"
      @update:open="copyDialogOpen = $event"
      @success="copyDialogOpen = false; emit('refresh')"
    />

    <PaymentPlanFormDialog v-bind="elevated ? { elevated: true } : {}"
      :open="paymentPlanDialogOpen"
      :mode="paymentPlanDialogMode"
      :plan="editingPaymentPlan"
      :fixed-contract="fixedContractForPaymentPlan"
      @update:open="handlePaymentPlanDialogOpenChange"
      @success="handlePaymentPlanSaved"
    />

    <PaymentRecordDialog v-bind="elevated ? { elevated: true } : {}"
      :open="paymentRecordDialogOpen"
      :payment-plan-id="selectedPaymentPlan?.id ?? null"
      :default-amount="paymentRecordDefaultAmount"
      :default-payer-name="paymentRecordDefaultPayerName"
      :submitting="paymentRecordSubmitting"
      @update:open="handlePaymentRecordDialogOpenChange"
      @submit="handlePaymentRecordSubmit"
    />

    <InvoiceApplicationFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity !== null"
      mode="create"
      :open="invoiceApplicationDialogOpen"
      :fixed-customer="{ id: opportunity.customer_id, account_name: displayCustomerName }"
      :fixed-contract-id="relatedContract?.id ?? null"
      :can-create-invoice-title="canCreateInvoiceTitle"
      @update:open="handleInvoiceApplicationDialogOpenChange"
      @success="handleInvoiceApplicationSuccess"
    />

    <LicenseApplicationFormDialog v-bind="elevated ? { elevated: true } : {}"
      v-if="opportunity !== null"
      :customer-id="opportunity.customer_id"
      :opportunity-id="opportunity.id"
      :open="licenseApplicationDialogOpen"
      :deployments="deployments"
      :contracts="relatedContracts"
      :default-license-type="defaultLicenseApplicationType"
      :default-contract-id="approvedRelatedContract?.id ?? null"
      :can-create-deployment="canCreateLicenseApplication"
      :opportunity-product-public-id="opportunity.product_public_id ?? null"
      :opportunity-product-name="opportunity.product_name ?? null"
      @update:open="handleLicenseApplicationDialogOpenChange"
      @deployment-created="handleLicenseDeploymentCreated"
      @success="handleLicenseApplicationSuccess"
    />


  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.deal-journey-detail-content {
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

.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  font-size: var(--font-size-caption);
  font-weight: 500;
  border-radius: 9999px;
  white-space: nowrap;
}

.deal-journey-mobile-hero {
  display: none;
}

.opportunity-actions {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  min-width: 0;
}

// 商机行内操作图标（只有手机分支渲染；桌面流转在底栏）：与行型库同规格 28px，移动端撑到触控目标
.opportunity-action-button {
  width: 28px;
  height: 28px;
  color: hsl(var(--muted-foreground));
}

.opportunity-action-button--primary {
  &:hover {
    color: hsl(var(--brand));
  }
}

.opportunity-action-button--danger {
  &:hover {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

@media (max-width: $bp-sm - 1) {
  .deal-journey-detail-content {
    background: hsl(var(--background));
    overflow-x: hidden;
  }

  .deal-journey-detail-content__body {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    overflow-x: hidden;
  }

  .deal-journey-mobile-hero {
    display: flex;
  }

  .deal-journey-mobile-hero__payment-row {
    display: flex;
    grid-column: 1 / -1;
    min-width: 0;
    align-items: center;
    gap: var(--mobile-tile-gap);
  }

  // 原「两栏收成单列」的卡片顺序（基本信息 / 审批进度 → 商机进度 → 关联面板）；卡片间距与旧移动端一致
  .deal-journey-mobile-groups {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
  }

  // 手机卡皮肤与改造前一致（原 .info-card / 手风琴 / :deep(.list-card) 覆盖）：无边框、20px 圆角、移动端阴影
  .deal-journey-detail-content__body :deep(.grp--mobile-card) {
    border: none;
    border-radius: var(--mobile-card-radius);
    box-shadow: var(--mobile-card-shadow);
  }

  // mobile-card 分组本体无内边距：非行型内容（说明 / 阶段步骤 / 审批块）在手机上自带 16px 内边距
  .deal-journey-note,
  .deal-journey-stepper,
  .deal-journey-approval {
    padding-left: $space-4;
    padding-right: $space-4;
  }

  .deal-journey-note,
  .deal-journey-approval {
    padding-bottom: $space-4;
  }

  // 手机上阶段步骤超出卡片宽度时允许横向滚动，避免被卡片 overflow 裁掉
  .deal-journey-stepper {
    overflow-x: auto;
    scrollbar-width: none;
  }

  .opportunity-action-button {
    min-width: var(--touch-target);
    min-height: var(--touch-target);
  }
}
</style>
