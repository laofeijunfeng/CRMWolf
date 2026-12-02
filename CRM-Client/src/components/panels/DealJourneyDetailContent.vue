<script setup lang="ts">
/**
 * DealJourneyDetailContent.vue - 业务旅程履约工作台
 *
 * 唯一内容契约：仅 DealJourneyDetailHost 可渲染并编排本组件；Sheet 与客户详情都复用该 Host。
 * 顶栏展示旅程阶段与采购类型；正文复用商机履约面板。页脚无编辑 / 赢单 / 输单；这些动作在商机 ListCard 行内 icon 上。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { AlertCircle, Box, Building2, Calendar, CalendarCheck, CalendarClock, KeyRound, Layers, Pencil, ShieldCheck, ShoppingBag, Trophy, User, Users, Wallet, XCircle } from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import { formatLocalDate } from '@/utils/format'
import { confirmDelete } from '@/utils/confirmDialog'
import { formatOpportunityProductSummary } from '@/utils/opportunityProduct'
import { getStatusPresentation } from '@/utils/statusPresentation'
import { AmountText, HoverInfo } from '@/components/crmwolf'
import { MobileDetailBar } from '@/components/ui/detail-sheet'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger
} from '@/components/ui/accordion'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator
} from '@/components/ui/breadcrumb'
import { ScrollArea } from '@/components/ui/scroll-area'
import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import OpportunityWinDialog from '@/components/dialogs/OpportunityWinDialog.vue'
import OpportunityLoseDialog from '@/components/dialogs/OpportunityLoseDialog.vue'
import PaymentPlanFormDialog from '@/components/dialogs/PaymentPlanFormDialog.vue'
import PaymentRecordDialog from '@/components/dialogs/PaymentRecordDialog.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import LicenseApplicationFormDialog from '@/components/dialogs/LicenseApplicationFormDialog.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ContractsPanel from '@/components/panels/ContractsPanel.vue'
import PaymentsPanel from '@/components/panels/PaymentsPanel.vue'
import InvoicesPanel from '@/components/panels/InvoicesPanel.vue'
import LicensePanel from '@/components/panels/LicensePanel.vue'
import ListCard from '@/components/crmwolf/ListCard.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { Opportunity } from '@/api/opportunity'
import { dealJourneyApi, type DealJourney } from '@/api/dealJourney'
import approvalGenericApi from '@/api/approvalGeneric'
import customerApi, { type CustomerDetailResponse, type CustomerMemberResponse } from '@/api/customer'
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
  type PaymentRecordResponse,
} from '@/api/payment'
import invoiceApi, { type InvoiceApplicationResponse } from '@/api/invoice'
import licenseApplicationApi, { type LicenseApplicationResponse, type LicenseType as LicenseApplicationType } from '@/api/licenseApplication'
import deploymentApi, { type DeploymentInfoResponse } from '@/api/deployment'
import { downloadResolvedInvoice, resolveInvoiceDownload } from '@/utils/invoiceDownload'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'

interface CustomerContext {
  customerId: string
  customerName?: string | undefined
}

interface Props {
  elevated?: boolean
  journeyId: string
  customerId: string
  journey?: DealJourney | null
  embedded?: boolean
  showBreadcrumb?: boolean
  customerContext?: CustomerContext | null
  canEditCustomerContext?: boolean | null
}

const props = withDefaults(defineProps<Props>(), {
  journey: null,
  embedded: false,
  showBreadcrumb: true,
  customerContext: null,
  canEditCustomerContext: null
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
  'create-contract': [{
    opportunityId: string
    customerId: string
    customerName: string
    opportunityName: string
    totalAmount: number
    userCount: number
    licenseType: string
    subscriptionYears: number | null
  }]
}>()

const permissionStore = usePermissionStore()
const userStore = useUserStore()

const loading = ref(false)
const loadError = ref(false)
const contentRootRef = ref<HTMLElement | null>(null)
const journeyDetail = ref<DealJourney | null>(props.journey ?? null)
const opportunity = ref<Opportunity | null>(null)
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
const downloadingInvoiceApplicationId = ref<number | null>(null)
const approvalAccordionValue = ref('approval')
const stageAccordionValue = ref('')
const isStageComplete = ref(false)
const stageWinProbability = ref(0)
const approvedContractStatuses: readonly ContractStatus[] = ['SIGNED']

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
const resolvedCanEditCustomerContext = computed(() => {
  if (props.canEditCustomerContext !== null) return props.canEditCustomerContext
  if (permissionStore.hasPermission('customer:edit:all')) return true
  if (currentCustomerPermissionMember.value?.access_level === 'EDIT') return true
  return customerPermissionDetail.value?.owner_id === currentUserId.value
    && permissionStore.hasPermission('customer:edit:own')
})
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
  resolvedCanEditCustomerContext.value && permissionStore.hasPermission('invoice:title:create')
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
const emptyPrimaryOpportunityText = '该旅程暂无主商机'
const opportunityRowItems = computed<Opportunity[]>(() => opportunity.value === null ? [] : [opportunity.value])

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
    && resolvedCanEditCustomerContext.value
    && opportunity.value?.status === 1
    && isApprovalApproved.value
    && relatedContract.value === null
)
const canCreateLicenseApplication = computed(() => resolvedCanEditCustomerContext.value)
const canDeleteLicenseApplication = computed(() => resolvedCanEditCustomerContext.value)
const relatedContractTotalAmount = computed(() => Number(relatedContract.value?.total_amount ?? 0))
const plannedPaymentAmount = computed(() =>
  paymentPlans.value.reduce((total, plan) => total + Number(plan.planned_amount ?? 0), 0)
)
const isPaymentPlanAmountComplete = computed(() =>
  relatedContractTotalAmount.value > 0
    && plannedPaymentAmount.value >= relatedContractTotalAmount.value - 0.01
)
const canCreatePaymentPlan = computed(() =>
  isRelatedContractApproved.value
    && canCreatePaymentPlanPermission.value
    && !isPaymentPlanAmountComplete.value
)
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
  const planCustomerName = selectedPaymentPlan.value?.customer_name?.trim()
  return planCustomerName !== undefined && planCustomerName !== ''
    ? planCustomerName
    : displayCustomerName.value
})

const canEditContractRow = (contract: ContractListResponse): boolean => {
  if (contract.status !== 'DRAFT') return false
  if (canEditAllContract.value) return true
  return canEditOwnContract.value && contract.owner_id === currentUserId.value
}

const canDeleteContractRow = (contract: ContractListResponse): boolean => {
  if (contract.approval_phase === 'pending_review' || contract.approval_phase === 'approved') return false
  if (contract.status !== 'DRAFT') return false
  if (canDeleteAllContract.value) return true
  return canDeleteOwnContract.value && contract.owner_id === currentUserId.value
}

const canSubmitContractApproval = (contract: ContractListResponse): boolean => {
  return contract.status === 'DRAFT'
}

const canWithdrawContractApproval = (contract: ContractListResponse): boolean => {
  return contract.status === 'PENDING_REVIEW' && contract.creator_id === currentUserId.value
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
  stageAccordionValue.value = isComplete ? '' : 'stage'
}

async function fetchJourneyDetail(): Promise<boolean> {
  loading.value = true
  loadError.value = false
  try {
    const detail = await dealJourneyApi.getDetail(props.journeyId)
    journeyDetail.value = detail.journey
    const data = detail.primary_opportunity
    if (data === null) {
      opportunity.value = null
      relatedContract.value = null
      paymentPlans.value = []
      invoiceApplications.value = []
      deployments.value = []
      await fetchCustomerLicenseApplications()
      return true
    }
    opportunity.value = data
    syncStageStateFromOpportunity(data)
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

async function fetchCustomerLicenseApplications(): Promise<void> {
  relationLoading.value = true
  licenseApplications.value = []
  licenseApplicationsLoadError.value = false
  deployments.value = []
  try {
    const [licensesData, deploymentsData] = await Promise.all([
      licenseApplicationApi.list(props.customerId).then(
        (data) => ({ ok: true as const, data }),
        (error: unknown) => ({ ok: false as const, error })
      ),
      deploymentApi.list(props.customerId).catch(() => [])
    ])
    if (licensesData.ok) {
      licenseApplications.value = licensesData.data.filter(item => item.contract_id === null)
    } else {
      licenseApplicationsLoadError.value = true
      handleApiError(licensesData.error, '获取许可证申请')
    }
    deployments.value = deploymentsData
  } finally {
    relationLoading.value = false
  }
}

async function fetchRelatedContract(opportunityId: string): Promise<void> {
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

async function fetchRelatedBusinessData(opportunityData: Opportunity): Promise<void> {
  relationLoading.value = true
  paymentPlans.value = []
  invoiceApplications.value = []
  licenseApplications.value = []
  licenseApplicationsLoadError.value = false
  deployments.value = []
  if (props.canEditCustomerContext === null) {
    customerPermissionDetail.value = null
    customerPermissionMembers.value = []
  }

  const contract = relatedContract.value
  try {
    const hasApprovedContract = contract !== null && approvedContractStatuses.includes(contract.status)
    const [
      plansData,
      invoicesData,
      licensesData,
      deploymentsData,
      customerPermissionData
    ] = await Promise.all([
      hasApprovedContract ? paymentApi.getPaymentPlans(contract.id).catch(() => []) : Promise.resolve([]),
      hasApprovedContract
        ? invoiceApi.getInvoiceApplications({
          contract_id: contract.id,
          page: 1,
          page_size: 100,
          order_by: 'created_time',
          order_dir: 'desc'
        }).catch(() => ({ items: [], total: 0, page: 1, page_size: 100 }))
        : Promise.resolve({ items: [], total: 0, page: 1, page_size: 100 }),
      licenseApplicationApi.list(opportunityData.customer_id).then(
        (data) => ({ ok: true as const, data }),
        (error: unknown) => ({ ok: false as const, error })
      ),
      deploymentApi.list(opportunityData.customer_id).catch(() => []),
      props.canEditCustomerContext === null
        ? fetchCustomerPermissionContext(opportunityData.customer_id)
        : Promise.resolve(null)
    ])

    paymentPlans.value = plansData
    invoiceApplications.value = invoicesData.items ?? []
    if (licensesData.ok) {
      licenseApplicationsLoadError.value = false
      licenseApplications.value = hasApprovedContract
        ? licensesData.data.filter(item => item.contract_id === null || item.contract_id === contract.id)
        : licensesData.data.filter(item => item.contract_id === null)
    } else {
      licenseApplicationsLoadError.value = true
      licenseApplications.value = []
      handleApiError(licensesData.error, '获取许可证申请')
    }
    deployments.value = deploymentsData
    if (customerPermissionData !== null) {
      customerPermissionDetail.value = customerPermissionData.detail
      customerPermissionMembers.value = customerPermissionData.members
    }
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
    subscriptionYears: opportunity.value.subscription_years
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
  return canEditPaymentPlanPermission.value && plan.status !== 'COMPLETED'
}

function canDeletePaymentPlan(plan: PaymentPlanResponse): boolean {
  return canDeletePaymentPlanPermission.value
    && plan.status !== 'COMPLETED'
    && plan.payment_records.length === 0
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
    toast.error('你没有在该客户下申请 License 的权限')
    return
  }
  licenseApplicationDialogOpen.value = true
}

async function handleDeleteLicenseApplication(applicationId: number): Promise<void> {
  if (!canDeleteLicenseApplication.value) {
    toast.error('你没有删除该许可证申请的权限')
    return
  }

  const application = licenseApplications.value.find(item => item.id === applicationId)
  if (application === undefined || application.status !== 'DRAFT') {
    toast.warning('仅草稿状态的许可证申请可以删除')
    return
  }
  if (deletingLicenseApplicationId.value !== null) return

  const confirmed = await confirmDelete(`许可证申请"${application.application_number}"`)
  if (!confirmed) return

  deletingLicenseApplicationId.value = applicationId
  try {
    await licenseApplicationApi.deleteApplication(applicationId)
    const refreshed = await fetchJourneyDetail()
    toast.success('许可证申请已删除', refreshed ? undefined : {
      description: '许可证申请已删除，但旅程详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error) {
    handleApiError(error, '删除许可证申请')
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
    toast.warning('许可证申请已保存，但旅程详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

function normalizeAccordionValue(value: string | string[] | undefined): string {
  return typeof value === 'string' ? value : ''
}

function handleApprovalAccordionUpdate(value: string | string[] | undefined): void {
  approvalAccordionValue.value = normalizeAccordionValue(value)
}

function handleStageAccordionUpdate(value: string | string[] | undefined): void {
  stageAccordionValue.value = normalizeAccordionValue(value)
}

function handleStageStatusChange(status: { currentWinProbability: number; isComplete: boolean }): void {
  const wasComplete = isStageComplete.value
  stageWinProbability.value = status.currentWinProbability
  isStageComplete.value = status.isComplete
  if (!status.isComplete) {
    stageAccordionValue.value = 'stage'
    return
  }
  if (!wasComplete) {
    stageAccordionValue.value = ''
  }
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

defineExpose({
  refresh: fetchJourneyDetail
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

watch(() => [props.customerId, props.journeyId] as const, () => {
  journeyDetail.value = props.journey ?? null
  opportunity.value = null
  relatedContract.value = null
  paymentPlans.value = []
  invoiceApplications.value = []
  licenseApplications.value = []
  deployments.value = []
  stageWinProbability.value = 0
  isStageComplete.value = false
  fetchJourneyDetail()
  focusBackButton()
}, { immediate: true })

watch(approvalPhase, phase => {
  approvalAccordionValue.value = phase === 'approved' ? '' : 'approval'
  if (phase !== 'approved') {
    stageAccordionValue.value = ''
    isStageComplete.value = false
    return
  }
  if (opportunity.value) {
    syncStageStateFromOpportunity(opportunity.value)
  }
})

const isMobile = useMobileViewport()

const dealJourneyMobileTiles = computed<MobileAttributeTile[]>(() => {
  if (!opportunity.value) return []
  return [
    { key: 'approval_phase', label: '审批状态', icon: ShieldCheck, emphasis: true, empty: false },
    { key: 'unit_price', label: '标准单价', icon: Wallet, emphasis: true, numeric: true, empty: opportunity.value.unit_price == null },
    { key: 'expected_closing_date', label: '预计成交日期', value: formatDate(opportunity.value.expected_closing_date), icon: Calendar, numeric: true },
    { key: 'owner', label: '负责人', value: opportunity.value.owner_info?.name || '待分配', icon: User },
  ]
})

const dealJourneyMobileItems = computed<MobileAttributeItem[]>(() => {
  if (!opportunity.value) return []
  const items: MobileAttributeItem[] = [
    { key: 'customer', label: '客户名称', value: displayCustomerName.value, icon: Building2 },
    { key: 'product', label: '产品', value: formatOpportunityProductSummary(opportunity.value), icon: Box },
    {
      key: 'modules',
      label: '产品模块',
      value: opportunity.value.product_modules?.length
        ? opportunity.value.product_modules.map(module => module.name).join('、')
        : null,
      icon: Layers,
      wide: true,
    },
    {
      key: 'user_count',
      label: '采购用户数',
      value: opportunity.value.user_count ? `${opportunity.value.user_count} 人` : null,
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
      value: opportunity.value.subscription_years ? `${opportunity.value.subscription_years} 年` : null,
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
  ]
  if (opportunity.value.status === 2) {
    items.push({
      key: 'loss_reason',
      label: '输单原因',
      value: opportunity.value.loss_reason,
      icon: AlertCircle,
      wide: true,
    })
  }
  return items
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
    />
    <div
      class="deal-journey-detail-header p-6 pb-4 border-b border-border"
      data-testid="deal-journey-header"
    >
      <Breadcrumb v-if="embedded && showBreadcrumb" class="detail-breadcrumb">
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

      <div class="flex items-center gap-4">
        <div v-if="journeyDetail" class="title-avatar">
          {{ displayJourneyName.charAt(0) || '旅' }}
        </div>
        <div class="flex-1 min-w-0">
          <h2 class="text-lg font-semibold truncate text-foreground">
            {{ displayJourneyName }}
          </h2>
          <div class="flex flex-wrap items-center gap-2 mt-1">
            <StatusBadge v-if="journeyDetail?.current_board_stage" type="businessJourney" :status="journeyDetail.current_board_stage" />
            <StatusBadge v-if="displayPurchaseType" type="procurementType" :status="displayPurchaseType" />
          </div>
        </div>
        <div v-if="journeyDetail" class="deal-journey-detail-header-metric text-right">
          <div class="text-xs text-muted-foreground">预计金额</div>
          <AmountText :value="displayJourneyAmount" size="lg" tone="primary" />
        </div>
      </div>
    </div>

    <ScrollArea class="flex-1">
      <div class="deal-journey-detail-body p-6 sm:space-y-6">
        <div
          v-if="loading"
          role="status"
          aria-live="polite"
          class="py-8 text-center text-muted-foreground"
        >
          加载中...
        </div>

        <div
          v-else-if="loadError"
          role="alert"
          class="py-8 text-center"
        >
          <p class="text-sm text-danger mb-4">业务旅程详情加载失败，请稍后重试</p>
          <Button
            type="button"
            variant="outline"
            data-testid="retry-deal-journey-detail"
            @click="retryFetchJourneyDetail"
          >
            重试
          </Button>
        </div>

        <template v-else-if="journeyDetail">
          <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
          <section class="deal-journey-mobile-hero mobile-detail-hero" aria-label="业务旅程摘要">
            <div class="mobile-detail-hero__head">
              <div class="mobile-detail-hero__avatar">
                {{ displayJourneyName.charAt(0) || '旅' }}
              </div>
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
                <span class="mobile-detail-hero__kpi-label">预计金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="displayJourneyAmount" size="sm" tone="primary" class="tabular-nums" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">商机进度</span>
                <span class="mobile-detail-hero__kpi-value tabular-nums">
                  {{ isApprovalApproved ? stageProgressText : (displayCustomerName || '-') }}
                </span>
              </div>
            </div>
          </section>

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
          <Card v-else class="info-card">
            <CardContent class="p-0">
              <div class="p-4 border-b border-border">
                <h3 class="text-sm font-semibold text-foreground">基本信息</h3>
              </div>
              <div v-if="!hasPrimaryOpportunity" class="p-4 text-sm text-muted-foreground">
                {{ NO_PRIMARY_OPPORTUNITY_COPY }}
              </div>
              <div v-else-if="opportunity" class="p-4">
                <div class="attributes-grid">
                  <div class="attribute-item">
                    <div class="attribute-label">客户名称</div>
                    <span class="attribute-value">{{ displayCustomerName }}</span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">产品</div>
                    <span class="attribute-value" :class="{ 'not-filled': formatOpportunityProductSummary(opportunity) === '-' }">
                      {{ formatOpportunityProductSummary(opportunity) }}
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">产品模块</div>
                    <span class="attribute-value" :class="{ 'not-filled': !opportunity.product_modules?.length }">
                      {{ opportunity.product_modules?.length ? opportunity.product_modules.map(module => module.name).join('、') : '-' }}
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">审批状态</div>
                    <span class="attribute-value">
                      <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">负责人</div>
                    <span class="attribute-value" :class="{ 'not-filled': !opportunity.owner_info?.name }">
                      {{ opportunity.owner_info?.name || '待分配' }}
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">采购用户数</div>
                    <span class="attribute-value">{{ opportunity.user_count || '-' }} 人</span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">标准单价</div>
                    <span class="attribute-value">
                      <AmountText :value="opportunity.unit_price" tone="primary" />
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">采购方式</div>
                    <span class="attribute-value">
                      <Badge
                        v-if="opportunity.current_stage_snapshot?.procurement_method?.name"
                        variant="status"
                        class="status-badge"
                        data-tone="info"
                      >
                        {{ opportunity.current_stage_snapshot.procurement_method.name }}
                      </Badge>
                      <span v-else>-</span>
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">预计成交日期</div>
                    <span class="attribute-value">{{ formatDate(opportunity.expected_closing_date) }}</span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">授权模式</div>
                    <span class="attribute-value">{{ getLicenseTypeText(opportunity.license_type) }}</span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">订阅年限</div>
                    <span class="attribute-value" :class="{ 'not-filled': !opportunity.subscription_years }">
                      {{ opportunity.subscription_years ? `${opportunity.subscription_years} 年` : '-' }}
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">实际成交日期</div>
                    <span class="attribute-value" :class="{ 'not-filled': !opportunity.actual_closing_date }">
                      {{ formatDate(opportunity.actual_closing_date) }}
                    </span>
                  </div>

                  <div class="attribute-item">
                    <div class="attribute-label">创建时间</div>
                    <span class="attribute-value">{{ formatDateTime(opportunity.created_time) }}</span>
                  </div>

                  <div v-if="opportunity.status === 2" class="attribute-item">
                    <div class="attribute-label">输单原因</div>
                    <span class="attribute-value" :class="{ 'not-filled': !opportunity.loss_reason }">
                      {{ opportunity.loss_reason || '-' }}
                    </span>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card v-if="!hasPrimaryOpportunity" class="info-card">
            <CardContent class="p-4">
              <h3 class="text-sm font-semibold text-foreground mb-2">审批进度</h3>
              <p class="text-sm text-muted-foreground">{{ NO_PRIMARY_OPPORTUNITY_COPY }}</p>
            </CardContent>
          </Card>
          <Accordion
            v-else-if="opportunity"
            :model-value="approvalAccordionValue"
            type="single"
            collapsible
            class="approval-accordion"
            @update:model-value="handleApprovalAccordionUpdate"
          >
            <AccordionItem value="approval">
              <AccordionTrigger class="px-4 py-3 hover:no-underline">
                <div class="flex items-center gap-2 w-full">
                  <span class="text-sm font-semibold text-foreground">审批进度</span>
                  <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
                </div>
              </AccordionTrigger>
              <AccordionContent class="px-4 pb-4">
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
              </AccordionContent>
            </AccordionItem>
          </Accordion>

          <Card v-if="isJourneyApprovalRejected" class="info-card">
            <CardContent class="p-4">
              <div class="flex items-center gap-2">
                <h3 class="text-sm font-semibold text-foreground">商机进度</h3>
                <Badge variant="status" :data-tone="getStatusPresentation('businessJourney', 'approval_rejected').tone">0%</Badge>
              </div>
              <p class="mt-2 text-sm text-muted-foreground">暂停销售推进，修改并重新提交审批通过后继续。</p>
            </CardContent>
          </Card>

          <Card v-if="!hasPrimaryOpportunity" class="info-card">
            <CardContent class="p-4">
              <h3 class="text-sm font-semibold text-foreground mb-2">商机进度</h3>
              <p class="text-sm text-muted-foreground">{{ NO_PRIMARY_OPPORTUNITY_COPY }}</p>
            </CardContent>
          </Card>
          <ListCard
            v-if="!hasPrimaryOpportunity"
            title="商机"
            :items="[]"
            empty-text="该旅程暂无主商机"
          />
          <ListCard
            v-else-if="opportunity && !isApprovalApproved"
            title="商机"
            :items="opportunityRowItems"
            empty-text="该旅程暂无主商机"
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
              <span> · 预计成交: {{ formatDate(item.expected_closing_date) }}</span>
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
                <HoverInfo
                  v-if="canShowOpportunityEdit"
                  side="top"
                  align="center"
                  content-class="opportunity-action-hover-card"
                >
                  <template #trigger>
                    <Button
                      variant="ghost"
                      size="icon"
                      class="opportunity-action-button opportunity-action-button--primary"
                      :aria-label="`编辑商机 ${item.opportunity_name}`"
                      @click="handleEdit"
                    >
                      <Pencil class="w-4 h-4" />
                    </Button>
                  </template>
                  <span class="opportunity-action-hover-text">编辑</span>
                </HoverInfo>
              </div>
            </template>
          </ListCard>
          <template v-else-if="opportunity && isApprovalApproved">
            <Accordion
              :model-value="stageAccordionValue"
              type="single"
              collapsible
              class="stage-accordion"
              @update:model-value="handleStageAccordionUpdate"
            >
              <AccordionItem value="stage">
                <AccordionTrigger class="px-4 py-3 hover:no-underline">
                  <div class="flex items-center gap-2 w-full">
                    <span class="text-sm font-semibold text-foreground">商机进度</span>
                    <Badge variant="status" class="status-badge" :data-tone="isStageComplete ? 'success' : 'info'">
                      {{ stageProgressText }}
                    </Badge>
                  </div>
                </AccordionTrigger>
                <AccordionContent class="px-4 pb-4">
                  <OpportunityStageStepper
                    :opportunity-id="opportunity.id"
                    embedded
                    :can-advance="canAdvanceOpportunityStage"
                    @advanced="handleStageAdvanced"
                    @stage-status-change="handleStageStatusChange"
                  />
                </AccordionContent>
              </AccordionItem>
            </Accordion>

            <ListCard
              title="商机"
              :items="opportunityRowItems"
              empty-text="该旅程暂无主商机"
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
                <span> · 预计成交: {{ formatDate(item.expected_closing_date) }}</span>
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
                  <HoverInfo
                    v-if="canShowOpportunityEdit"
                    side="top"
                    align="center"
                    content-class="opportunity-action-hover-card"
                  >
                    <template #trigger>
                      <Button
                        variant="ghost"
                        size="icon"
                        class="opportunity-action-button opportunity-action-button--primary"
                        :aria-label="`编辑商机 ${item.opportunity_name}`"
                        @click="handleEdit"
                      >
                        <Pencil class="w-4 h-4" />
                      </Button>
                    </template>
                    <span class="opportunity-action-hover-text">编辑</span>
                  </HoverInfo>
                  <HoverInfo
                    v-if="canShowOpportunityWin"
                    side="top"
                    align="center"
                    content-class="opportunity-action-hover-card"
                  >
                    <template #trigger>
                      <Button
                        variant="ghost"
                        size="icon"
                        class="opportunity-action-button opportunity-action-button--primary"
                        :aria-label="`赢单 ${item.opportunity_name}`"
                        @click="winDialogOpen = true"
                      >
                        <Trophy class="w-4 h-4" />
                      </Button>
                    </template>
                    <span class="opportunity-action-hover-text">赢单</span>
                  </HoverInfo>
                  <HoverInfo
                    v-if="canShowOpportunityLose && !lossUnavailableReason"
                    side="top"
                    align="center"
                    content-class="opportunity-action-hover-card"
                  >
                    <template #trigger>
                      <Button
                        variant="ghost"
                        size="icon"
                        class="opportunity-action-button opportunity-action-button--danger"
                        :aria-label="`输单 ${item.opportunity_name}`"
                        @click="loseDialogOpen = true"
                      >
                        <XCircle class="w-4 h-4" />
                      </Button>
                    </template>
                    <span class="opportunity-action-hover-text">输单</span>
                  </HoverInfo>
                  <span
                    v-else-if="canShowOpportunityLose"
                    class="inline-flex items-center"
                    :title="lossUnavailableReason"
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
                </div>
              </template>
            </ListCard>

            <template v-if="isStageComplete">
              <ContractsPanel
                :customer-id="opportunity.customer_id"
                :contracts="relatedContracts"
                :loading="contractLoading"
                :show-add="canCreateRelatedContract"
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
                  :customer-id="opportunity.customer_id"
                  :payments="paymentPlans"
                  :loading="relationLoading"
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

                <InvoicesPanel
                  :customer-id="opportunity.customer_id"
                  :invoice-titles="[]"
                  :invoice-applications="invoiceApplications"
                  :downloading-application-id="downloadingInvoiceApplicationId"
                  :show-invoice-titles="false"
                  :show-add-application="canCreateInvoice"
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
          </template>

          <LicensePanel
            :customer-id="customerId"
            :customer-name="displayCustomerName"
            :license-applications="licenseApplications"
            :deployments="deployments"
            :load-error="licenseApplicationsLoadError"
            :show-deployments="false"
            :show-apply="canCreateLicenseApplication && hasPrimaryOpportunity"
            :can-delete-application="canDeleteLicenseApplication"
            @add-deployment="handleAddDeployment"
            @delete-application="handleDeleteLicenseApplication"
            @apply="handleApplyLicense"
          />
        </template>
      </div>
    </ScrollArea>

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

.title-avatar {
  width: 48px;
  height: 48px;
  border-radius: 9999px;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 600;
  flex-shrink: 0;
}

.detail-breadcrumb {
  margin-bottom: $space-3;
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

.approval-accordion,
.stage-accordion {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  overflow: hidden;
}

.attributes-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: $space-3 $space-4;

  @media (max-width: $bp-md - 1) {
    grid-template-columns: repeat(2, 1fr);
  }

  @media (max-width: $bp-sm - 1) {
    grid-template-columns: 1fr;
  }
}

.attribute-item {
  display: flex;
  flex-direction: column;
  gap: $space-1;
}

.attribute-label {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}

.attribute-value {
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  font-weight: 500;
  word-break: break-all;

  &.not-filled {
    color: hsl(var(--muted-foreground));
  }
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

.deal-journey-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .deal-journey-detail-content {
    background: hsl(var(--background));
    overflow-x: hidden;
  }

  .deal-journey-detail-header {
    display: none;
  }

  .deal-journey-detail-body {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    overflow-x: hidden;
  }

  .deal-journey-mobile-hero {
    display: flex;
  }

  .info-card,
  .approval-accordion,
  .stage-accordion,
  :deep(.list-card) {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .info-card :deep(.border-b) {
    border-bottom: none;
  }

  .opportunity-action-button {
    min-width: var(--touch-target);
    min-height: var(--touch-target);
  }
}

.opportunity-actions {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  min-width: 0;
}

.opportunity-action-button {
  width: 32px;
  height: 32px;
  color: hsl(var(--muted-foreground));
}

.opportunity-action-button--primary {
  &:hover {
    color: hsl(var(--brand));
  }
}

.opportunity-action-button--danger {
  &:hover {
    color: hsl(var(--status-danger));
  }
}

:global(.opportunity-action-hover-card) {
  width: auto;
  padding: 6px 10px;
}

.opportunity-action-hover-text {
  display: inline-flex;
  white-space: nowrap;
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--foreground));
}

@media (prefers-reduced-motion: reduce) {
  * {
    transition-duration: 0.01ms;
  }
}
</style>
