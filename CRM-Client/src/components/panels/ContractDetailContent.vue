<script setup lang="ts">
/**
 * ContractDetailContent.vue - 可复用合同详情内容组件
 *
 * 仅负责合同详情内容、数据加载与业务动作意图，不包含 Sheet 外壳。
 * 可被 ContractDetailSheet 和 CustomerDetailSheet 内部下钻复用。
 */
import { toast } from 'vue-sonner'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import {
  Ban,
  Briefcase,
  Building2,
  Calendar,
  CalendarCheck,
  CalendarClock,
  CreditCard,
  Download,
  Eye,
  FileText,
  Handshake,
  Hash,
  KeyRound,
  MoreHorizontal,
  Pencil,
  ReceiptText,
  RefreshCw,
  Sparkles,
  User,
  Users,
  Wallet
} from 'lucide-vue-next'
import {
  DetailColumns,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRowList,
  DetailSheetAddMenu,
  DetailSheetField,
  DetailSheetFieldGrid,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  EventRow,
  FileRow,
  InfoRow,
  MobileDetailBar,
  SpecTable,
  TitleCard,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem
} from '@/components/ui/detail-sheet'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import FilePreviewDialog from '@/components/crmwolf/FilePreviewDialog.vue'
import {
  formatFileSize,
  getFileIcon,
  getFilePreviewKind,
  getFileTypeLabel
} from '@/components/crmwolf/filePreview'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator
} from '@/components/ui/breadcrumb'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  Empty,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription
} from '@/components/ui/empty'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ContractPaymentPlans from '@/components/ContractPaymentPlans.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import { AmountText, DataViewStatePanel, FieldHelpTip, FileAttachment, InputField, PersonAvatar, RefreshProgressBar, TextareaField } from '@/components/crmwolf'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { askAssistantRoute, stashContextRecord } from '@/components/agent/askAssistantRoute'
import contractApi, {
  type ContractChangeResponse,
  type ContractResponse,
  type ContractRevokeResponse,
  type ContractStatus,
  type LicenseType
} from '@/api/contract'
import invoiceApi, { type InvoiceTitleResponse } from '@/api/invoice'
import {
  createContractFileObjectUrl,
  downloadContractFile as downloadContractFileApi
} from '@/api/fileUpload'
import approvalGenericApi from '@/api/approvalGeneric'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'
import { handleApiError } from '@/utils/errorHandler'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import { formatCurrency as formatCurrencyValue } from '@/utils/format'
import { buildInvoiceTitleBillingFields, formatInvoiceTitleCopy } from '@/utils/approvalInvoiceBilling'
import { copyToClipboard } from '@/utils/clipboard'
import { getStatusPresentation } from '@/utils/statusPresentation'
import type { PaymentPlanResponse } from '@/api/payment'

// ==================== Props & Emits ====================
interface Props {
  elevated?: boolean
  contractId: number
  embedded?: boolean
  showBreadcrumb?: boolean
  canApprove?: boolean
  /** 只读查看（审批下钻）：隐藏全部变更/导航动作与审批组件 */
  readonly?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  showBreadcrumb: true,
  canApprove: false,
  readonly: false
})

const emit = defineEmits<{
  'back': []
  'close': []
  'approve': [contractId: number]
  'reject': [contractId: number]
  'view-payment-plan': [plan: PaymentPlanResponse]
  'refresh': []
}>()

interface PaymentContractInfo {
  contract_name: string
  contract_number: string
  total_amount: number
  customer_info?: { account_name: string }
  effective_date?: string
  signing_date?: string
  trade_party_name?: string
}

// ==================== State ====================
const userStore = useUserStore()
const permissionStore = usePermissionStore()
const { userInfo } = storeToRefs(userStore)
const router = useRouter()

const loading = ref(false)
const contractInfo = ref<ContractResponse | null>(null)
const errorMessage = ref('')
/** 只读模式下 403/404 的内联错误，替代通用 toast 与通用错误文案 */
const loadError = ref<FeedbackError | null>(null)
const activeRequestId = ref(0)
const editDialogOpen = ref<boolean>(false)
const contractFilePreviewUrl = ref<string>('')
const contractFilePreviewLoading = ref<boolean>(false)
const contractPreviewOpen = ref<boolean>(false)
const contractPreviewFile = ref<FileAttachmentItem | null>(null)
const changeDialogOpen = ref<boolean>(false)
const changeSubmitting = ref<boolean>(false)
const changeAmount = ref<string>('')
const changeReason = ref<string>('')
const changeFile = ref<File | undefined>(undefined)
const changeFormError = ref<string>('')
const revokeDialogOpen = ref<boolean>(false)
const revokeSubmitting = ref<boolean>(false)
const revokeReason = ref<string>('')
const revokeFile = ref<File | undefined>(undefined)
const revokeFormError = ref<string>('')
const revokeRequestId = ref<number>(0)

// 开票信息：抬头按交易主体（未指定即客户）拉取，受发票查看权限约束
const invoiceTitles = ref<InvoiceTitleResponse[]>([])
const invoiceTitlesSourceId = ref<string | null>(null)
const invoiceTitlesLoading = ref<boolean>(false)
const invoiceTitlesError = ref<FeedbackError | null>(null)
let invoiceTitlesRequestId = 0

/** 带着当前合同进助手；合同只有数字 id，地址栏里转成字符串。 */
const askAssistant = (): void => {
  const contract = contractInfo.value
  if (contract === null) return
  stashContextRecord({ kind: 'contract', id: String(contract.id), name: contract.contract_name })
  void router.push(askAssistantRoute({ kind: 'contract', id: String(contract.id) }))
}

const statusesWithPaymentPlans: readonly ContractStatus[] = [
  'SIGNED',
  'EXPIRED',
  'REVOKED'
]

const closedContractStatuses: readonly ContractStatus[] = [
  'EXPIRED',
  'TERMINATED',
  'REVOKED'
]

const currentUserId = computed<string>(() => {
  const id = userInfo.value?.id
  return id === undefined || id === null ? '' : String(id)
})

const canEditContract = computed<boolean>(() => {
  const contract = contractInfo.value
  if (contract?.status !== 'DRAFT') return false
  if (permissionStore.canEditAll('contract')) return true
  return permissionStore.canEditOwn('contract') && contract.creator_id === currentUserId.value
})

const contractEntityType = 'CONTRACT' as const

const isSubmitterGeneric = computed<boolean>(() => {
  return contractInfo.value?.creator_id === currentUserId.value
})

const canApproveGeneric = computed<boolean>(() => {
  return contractInfo.value?.status === 'PENDING_REVIEW' && props.canApprove
})

const isRevoked = computed<boolean>(() => contractInfo.value?.status === 'REVOKED')
const canShowPaymentPlans = computed<boolean>(() => {
  const status = contractInfo.value?.status
  return status !== undefined && statusesWithPaymentPlans.includes(status)
})

const pendingContractChange = computed<ContractChangeResponse | null>(() => contractInfo.value?.pending_change ?? null)
const changeHistory = computed<ContractChangeResponse[]>(() => {
  const history = contractInfo.value?.change_history ?? []
  return [...history].sort((left, right) => {
    const timeDifference = Date.parse(right.created_time) - Date.parse(left.created_time)
    return timeDifference !== 0 ? timeDifference : right.id - left.id
  })
})
const changeFloorAmount = computed<string>(() => contractInfo.value?.financial_snapshot?.floor_amount ?? '0')
const pendingNewAmount = computed<string>(() => pendingContractChange.value?.change_items.find(item => item.key === 'contract_amount')?.new_value ?? '')
const contractChangeEntityType = 'CONTRACT_CHANGE' as const
const contractRevokeEntityType = 'CONTRACT_REVOKE' as const
const pendingContractRevoke = computed<ContractRevokeResponse | null>(() => contractInfo.value?.pending_revoke ?? null)
const revokeHistory = computed<ContractRevokeResponse[]>(() => {
  const history = contractInfo.value?.revoke_history ?? []
  return [...history].sort((left, right) => {
    const timeDifference = Date.parse(right.created_time) - Date.parse(left.created_time)
    return timeDifference !== 0 ? timeDifference : right.id - left.id
  })
})

const showContractChangeEntry = computed<boolean>(() => {
  const contract = contractInfo.value
  return !props.readonly && contract !== null && contract.approval_phase === 'approved' &&
    contract.status !== 'TERMINATED' && contract.status !== 'REVOKED' && contract.creator_id === currentUserId.value
})
const canRequestContractChange = computed<boolean>(() => {
  return showContractChangeEntry.value &&
    pendingContractChange.value === null &&
    pendingContractRevoke.value === null &&
    contractInfo.value?.can_request_change === true
})

const showContractRevokeEntry = computed<boolean>(() => {
  const contract = contractInfo.value
  return !props.readonly && contract !== null && contract.approval_phase === 'approved' &&
    contract.status !== 'TERMINATED' && contract.status !== 'REVOKED' &&
    (contract.creator_id === currentUserId.value || contract.owner_id === currentUserId.value)
})
const canRequestContractRevoke = computed<boolean>(() => {
  return showContractRevokeEntry.value &&
    pendingContractRevoke.value === null &&
    contractInfo.value?.can_request_revoke === true
})
// 移动端顶栏 `+`：仅已签署且无撤销（含撤销审批中）时可新建回款计划
const paymentPlansRef = ref<{ openCreate: () => void } | null>(null)
const mobileAddItems = computed<DetailSheetAddMenuItem[]>(() => [{
  id: 'payment-plan',
  label: '回款计划',
  icon: Wallet,
  visible: contractInfo.value?.status === 'SIGNED' && pendingContractRevoke.value === null && paymentContractInfo.value !== undefined,
}])
const handleMobileAddSelect = (): void => {
  paymentPlansRef.value?.openCreate()
}

const revokeDisabledMessage = computed<string>(() => {
  if (pendingContractRevoke.value !== null) {
    return '已有一条撤销申请在审批中，审批结束前不能再次发起'
  }
  return contractInfo.value?.revoke_disabled_reason ?? ''
})

const changeDisabledMessage = computed<string>(() => {
  if (pendingContractChange.value !== null) return '已有一条变更在审批中，审批结束前不能再次发起'
  if (pendingContractRevoke.value !== null) return '合同撤销审批中，暂不可发起变更'
  return contractInfo.value?.change_disabled_reason ?? ''
})

const hasContractFooterActions = computed<boolean>(() => showContractChangeEntry.value || showContractRevokeEntry.value || canEditContract.value)

const changeRequestId = ref<number>(0)

const amountInCents = (amount: string): bigint => {
  const [whole = '0', fractional = ''] = amount.split('.')
  return BigInt(whole) * 100n + BigInt(fractional.padEnd(2, '0'))
}

const openContractChangeDialog = (): void => {
  if (!canRequestContractChange.value) return
  changeAmount.value = contractInfo.value?.total_amount ?? ''
  changeReason.value = ''
  changeFile.value = undefined
  changeFormError.value = ''
  changeDialogOpen.value = true
}

const submitContractChange = async (): Promise<void> => {
  const contract = contractInfo.value
  if (changeSubmitting.value || !canRequestContractChange.value || contract === null) return
  const amount = changeAmount.value.trim()
  const reason = changeReason.value.trim()
  if (!/^\d+(?:\.\d{1,2})?$/.test(amount) || amountInCents(amount) <= 0n) {
    changeFormError.value = '请输入有效的新合同金额，最多保留两位小数'
    return
  }
  if (amountInCents(amount) < amountInCents(changeFloorAmount.value)) {
    changeFormError.value = `新金额不能低于 ${formatCurrencyValue(changeFloorAmount.value)}`
    return
  }
  if (amountInCents(amount) === amountInCents(contract.total_amount)) {
    changeFormError.value = '新金额必须与当前合同金额不同'
    return
  }
  if (reason.length === 0) {
    changeFormError.value = '请输入变更原因'
    return
  }
  const requestId = ++changeRequestId.value
  const contractId = contract.id
  changeSubmitting.value = true
  changeFormError.value = ''
  try {
    await contractApi.createContractChange(contractId, { new_amount: amount, reason }, changeFile.value)
    if (requestId !== changeRequestId.value || props.contractId !== contractId) return
    changeDialogOpen.value = false
    const refreshed = await refreshCurrentContractState()
    if (requestId !== changeRequestId.value || props.contractId !== contractId) return
    if (!refreshed) toast.warning('变更已提交，但详情刷新失败，请稍后重试。')
    emit('refresh')
  } catch (error) {
    if (requestId !== changeRequestId.value || props.contractId !== contractId) return
    changeFormError.value = '提交失败，请稍后重试'
    handleApiError(error, '提交合同变更审批')
  } finally {
    if (requestId === changeRequestId.value) changeSubmitting.value = false
  }
}

const downloadContractChangeAttachment = async (change: ContractChangeResponse): Promise<void> => {
  if (change.attachment_name === null) return
  try {
    await approvalGenericApi.downloadApprovalAttachment(contractChangeEntityType, change.id, change.attachment_name)
  } catch (error) {
    handleApiError(error, '下载合同变更附件')
  }
}

const openContractRevokeDialog = (): void => {
  if (!canRequestContractRevoke.value) return
  revokeReason.value = ''
  revokeFile.value = undefined
  revokeFormError.value = ''
  revokeDialogOpen.value = true
}

const submitContractRevoke = async (): Promise<void> => {
  const contract = contractInfo.value
  if (revokeSubmitting.value || !canRequestContractRevoke.value || contract === null) return
  const reason = revokeReason.value.trim()
  if (reason.length === 0) {
    revokeFormError.value = '请输入撤销原因'
    return
  }
  const requestId = ++revokeRequestId.value
  const contractId = contract.id
  revokeSubmitting.value = true
  revokeFormError.value = ''
  try {
    await contractApi.createContractRevoke(contractId, { reason }, revokeFile.value)
    if (requestId !== revokeRequestId.value || props.contractId !== contractId) return
    revokeDialogOpen.value = false
    toast.success('合同撤销申请已提交审批')
    const refreshed = await refreshCurrentContractState()
    if (requestId !== revokeRequestId.value || props.contractId !== contractId) return
    if (!refreshed) toast.warning('撤销申请已提交，但详情刷新失败，请稍后重试。')
    emit('refresh')
  } catch (error) {
    if (requestId !== revokeRequestId.value || props.contractId !== contractId) return
    revokeFormError.value = '提交失败，请稍后重试'
    handleApiError(error, '提交合同撤销审批')
  } finally {
    if (requestId === revokeRequestId.value) revokeSubmitting.value = false
  }
}

const downloadContractRevokeAttachment = async (revoke: ContractRevokeResponse): Promise<void> => {
  if (revoke.attachment_name === null) return
  try {
    await approvalGenericApi.downloadApprovalAttachment(contractRevokeEntityType, revoke.id, revoke.attachment_name)
  } catch (error) {
    handleApiError(error, '下载合同撤销凭证附件')
  }
}

/** 交易主体：未指定即客户自己；指定了但无权查看时只说明看不到，不显示名称。 */
const displayTradePartyName = computed<string>(() => {
  const contract = contractInfo.value
  if (contract === null) return '-'
  if (contract.trade_party_hidden === true) return '无权查看'
  const customerName = contract.customer_info?.account_name
  return contract.trade_party_info?.account_name ?? (customerName !== undefined && customerName !== '' ? customerName : '-')
})

const BILLING_HELP = '开票与付款信息取自交易主体档案，修改请到该客户的发票抬头。'

const paymentContractInfo = computed<PaymentContractInfo | undefined>(() => {
  const contract = contractInfo.value
  if (contract === null) return undefined

  const totalAmount = Number.parseFloat(contract.total_amount)

  const info: PaymentContractInfo = {
    contract_name: contract.contract_name,
    contract_number: contract.contract_number,
    total_amount: Number.isFinite(totalAmount) ? totalAmount : 0
  }

  if (contract.customer_info !== undefined && contract.customer_info !== null) {
    info.customer_info = contract.customer_info
  }
  const tradePartyName = contract.trade_party_info?.account_name
  if (tradePartyName !== undefined && tradePartyName !== '') {
    info.trade_party_name = tradePartyName
  }

  if (contract.effective_date !== null) {
    info.effective_date = contract.effective_date
  }

  if (contract.signing_date !== null) {
    info.signing_date = contract.signing_date
  }

  return info
})

const hasContractFile = computed<boolean>(() => {
  const filePath = contractInfo.value?.contract_file_path
  return filePath !== undefined && filePath !== null && filePath.trim().length > 0
})

const contractFiles = computed<FileAttachmentItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null || !hasContractFile.value) return []

  const filePath = contract.contract_file_path ?? ''
  const configuredName = contract.contract_file_name?.trim()
  const fileName = configuredName !== undefined && configuredName.length > 0
    ? configuredName
    : getContractFileName(filePath)
  const file: FileAttachmentItem = {
    id: contract.id,
    name: fileName,
    extension: getFileExtension(fileName.length > 0 ? fileName : filePath),
    status: contractFilePreviewLoading.value ? 'processing' : 'done'
  }

  if (contract.contract_file_size !== undefined && contract.contract_file_size !== null) {
    file.size = contract.contract_file_size
  }
  if (contract.contract_file_mime_type !== undefined && contract.contract_file_mime_type !== null) {
    file.mimeType = contract.contract_file_mime_type
  }
  if (contractFilePreviewUrl.value.length > 0) {
    file.url = contractFilePreviewUrl.value
  }

  return [file]
})

const isContractFilePreviewable = (file: FileAttachmentItem): boolean => getFilePreviewKind(file) !== 'unsupported'

/** 附件行元信息：类型 · 大小 · 预览准备中 */
const contractFileMeta = (file: FileAttachmentItem): string => {
  return [
    getFileTypeLabel(file),
    formatFileSize(file.size),
    file.status === 'processing' ? '处理中' : ''
  ].filter(Boolean).join(' · ')
}

const openContractFilePreview = (file: FileAttachmentItem): void => {
  contractPreviewFile.value = file
  contractPreviewOpen.value = true
}

const revokeContractFilePreviewUrl = (): void => {
  if (contractFilePreviewUrl.value.length === 0) return
  window.URL.revokeObjectURL(contractFilePreviewUrl.value)
  contractFilePreviewUrl.value = ''
}

const loadContractFilePreviewUrl = async (
  contract: ContractResponse,
  requestId: number
): Promise<void> => {
  revokeContractFilePreviewUrl()
  if (contract.contract_file_path === undefined || contract.contract_file_path === null || contract.contract_file_path.trim() === '') return

  contractFilePreviewLoading.value = true
  try {
    const objectUrl = await createContractFileObjectUrl(contract.id)
    if (requestId === activeRequestId.value && contractInfo.value?.id === contract.id) {
      contractFilePreviewUrl.value = objectUrl
    } else {
      window.URL.revokeObjectURL(objectUrl)
    }
  } catch {
    // 附件预览失败不影响合同详情；用户仍可通过下载入口获取文件。
  } finally {
    if (requestId === activeRequestId.value && contractInfo.value?.id === contract.id) {
      contractFilePreviewLoading.value = false
    }
  }
}

// ==================== Data Loading ====================
const fetchContractDetail = async (contractId: number): Promise<boolean> => {
  const requestId = activeRequestId.value + 1
  activeRequestId.value = requestId

  loading.value = true
  errorMessage.value = ''
  loadError.value = null
  contractInfo.value = null

  try {
    const data = await contractApi.getContract(contractId)
    if (requestId !== activeRequestId.value) return false

    contractInfo.value = data
    void loadContractFilePreviewUrl(data, requestId)
    return true
  } catch (error) {
    if (requestId !== activeRequestId.value) return false

    contractInfo.value = null
    if (props.readonly) {
      const feedback = toFeedbackError(error, '合同')
      if (feedback.status === 403 || feedback.status === 404) {
        loadError.value = feedback
        return false
      }
    }
    errorMessage.value = '合同信息加载失败，请稍后重试'
    handleApiError(error, '获取合同详情')
    return false
  } finally {
    if (requestId === activeRequestId.value) {
      loading.value = false
    }
  }
}

const resetState = (): void => {
  activeRequestId.value += 1
  revokeContractFilePreviewUrl()
  contractFilePreviewLoading.value = false
  contractPreviewOpen.value = false
  contractPreviewFile.value = null
  invoiceTitlesRequestId += 1
  loading.value = false
  contractInfo.value = null
  errorMessage.value = ''
  loadError.value = null
  changeRequestId.value += 1
  changeDialogOpen.value = false
  changeSubmitting.value = false
  changeAmount.value = ''
  changeReason.value = ''
  changeFile.value = undefined
  changeFormError.value = ''
  revokeRequestId.value += 1
  revokeDialogOpen.value = false
  revokeSubmitting.value = false
  revokeReason.value = ''
  revokeFile.value = undefined
  revokeFormError.value = ''
}

// ==================== Event Seams ====================
const closeSheet = (): void => {
  emit('close')
}

const handleRetry = (): void => {
  void fetchContractDetail(props.contractId)
}

const refreshCurrentContractState = async (): Promise<boolean> => {
  const contractId = contractInfo.value?.id
  if (contractId === undefined) return false
  return fetchContractDetail(contractId)
}

const refreshCurrentContract = (): Promise<boolean> => {
  return refreshCurrentContractState()
}

defineExpose({
  refresh: refreshCurrentContract
})

const handleEditContract = (): void => {
  if (!canEditContract.value) return
  editDialogOpen.value = true
}

const handleEditSuccess = async (): Promise<void> => {
  editDialogOpen.value = false
  const refreshed = await refreshCurrentContractState()
  if (!refreshed) {
    toast.warning('合同已保存，但详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

const handleViewPaymentPlan = (plan: import('@/api/payment').PaymentPlanResponse): void => {
  emit('view-payment-plan', plan)
}

const handlePaymentPlanUpdated = async (): Promise<void> => {
  const refreshed = await refreshCurrentContractState()
  if (!refreshed) {
    toast.warning('回款计划操作已完成，但合同详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

const handleApprovalActionDone = async (): Promise<void> => {
  const refreshed = await refreshCurrentContractState()
  if (!refreshed) {
    toast.warning('审批操作已完成，但合同详情刷新失败，请稍后重试。')
  }
  emit('refresh')
}

const handleApprovalApproved = async (): Promise<void> => {
  if (contractInfo.value === null) return
  emit('approve', contractInfo.value.id)
  await handleApprovalActionDone()
}

const handleApprovalRejected = async (): Promise<void> => {
  if (contractInfo.value === null) return
  emit('reject', contractInfo.value.id)
  await handleApprovalActionDone()
}

const handleApprovalResubmit = (): void => {
  if (!isSubmitterGeneric.value) return
  editDialogOpen.value = true
}

const handleDownloadContractFile = async (_file?: FileAttachmentItem): Promise<void> => {
  const contract = contractInfo.value
  if (contract === null) return

  try {
    await downloadContractFileApi(contract.id, contract.contract_file_name ?? undefined)
  } catch (error) {
    handleApiError(error, '下载合同附件')
  }
}

// ==================== Format Helpers ====================
const formatText = (value: string | number | null | undefined): string => {
  if (value === null || value === undefined || value === '') return '-'
  return String(value)
}

const formatUserCount = (value: number | null | undefined): string => {
  if (value === null || value === undefined) return '-'
  return `${value} 人`
}

const formatDate = (dateStr: string | null | undefined): string => {
  if (dateStr === null || dateStr === undefined || dateStr === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'

  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const formatDateTime = (dateStr: string | null | undefined): string => {
  if (dateStr === null || dateStr === undefined || dateStr === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'

  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

/** 事件行时间列分两行（日期 / 时分），避免 88px 列放不下完整时间 */
const formatDateTimeLines = (dateStr: string | null | undefined): string[] => {
  const [date = '-', time = ''] = formatDateTime(dateStr).split(' ')
  return time === '' ? [date] : [date, time]
}

/** 距本地零点的整天数；今天为 0 */
const daysUntil = (dateStr: string): number => {
  const target = new Date(`${dateStr.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(target.getTime())) return Number.NaN
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  return Math.round((target.getTime() - today.getTime()) / 86_400_000)
}

const getLicenseTypeText = (type: LicenseType | undefined): string => {
  if (type === undefined) return '-'
  const map: Record<LicenseType, string> = {
    SUBSCRIPTION: '订阅制',
    PERPETUAL: '买断制'
  }
  return map[type]
}

const getFileExtension = (filePath: string): string => {
  return filePath.toLowerCase().split('?')[0]?.split('.').pop() ?? ''
}

const getContractFileName = (filePath: string): string => {
  const extension = getFileExtension(filePath)
  return extension.length > 0 ? `合同附件.${extension}` : '合同附件'
}

const isMobile = useMobileViewport()

const contractMobileTiles = computed<MobileAttributeTile[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  return [
    {
      key: 'signing_date',
      label: '签署日期',
      value: formatDate(contract.signing_date),
      icon: Calendar,
      emphasis: true,
      numeric: true
    },
    {
      key: 'user_count',
      label: '采购用户数',
      value: formatUserCount(contract.user_count),
      icon: Users,
      emphasis: true,
      numeric: true
    },
    {
      key: 'contact',
      label: '签约人',
      value: formatText(contract.contact_info?.name),
      icon: User
    },
    {
      key: 'license_type',
      label: '授权类型',
      value: getLicenseTypeText(contract.license_type),
      icon: KeyRound
    }
  ]
})

const contractMobileItems = computed<MobileAttributeItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  return [
    {
      key: 'contract_number',
      label: '合同编号',
      value: formatText(contract.contract_number),
      icon: FileText,
      mono: true
    },
    {
      key: 'customer_name',
      label: '客户名称',
      value: formatText(contract.customer_info?.account_name),
      icon: Building2,
      wide: true
    },
    {
      key: 'trade_party',
      label: '交易主体',
      value: displayTradePartyName.value,
      icon: Handshake,
      wide: true
    },
    {
      key: 'opportunity_name',
      label: '商机名称',
      value: formatText(contract.opportunity_info?.opportunity_name),
      icon: Briefcase,
      wide: true
    },
    {
      key: 'effective_date',
      label: '生效日期',
      value: formatDate(contract.effective_date),
      icon: CalendarCheck,
      numeric: true
    },
    {
      key: 'expiry_date',
      label: '到期日期',
      value: formatDate(contract.expiry_date),
      icon: CalendarClock,
      numeric: true
    }
  ]
})

const contractMobileAudit = computed<MobileAttributeAudit | null>(() => {
  const contract = contractInfo.value
  if (contract === null) return null
  return {
    createdLabel: '创建',
    creator: contract.creator_info?.name ?? null,
    createdAt: formatDateTime(contract.created_time)
  }
})

// ==================== 纸面抽屉（桌面）====================
/** 顶栏事实行：客户 · 交易主体（仅指定了主体时）· 签署日期 */
const contractFacts = computed<string[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  const facts: string[] = []
  const customerName = contract.customer_info?.account_name?.trim()
  if (customerName !== undefined && customerName !== '') facts.push(customerName)
  if (contract.trade_party_hidden === true) {
    facts.push('交易主体 无权查看')
  } else {
    const infoName = contract.trade_party_info?.account_name?.trim() ?? ''
    const tradePartyName = infoName !== '' ? infoName : (contract.trade_party_name?.trim() ?? '')
    if (tradePartyName !== '') facts.push(`交易主体 ${tradePartyName}`)
  }
  if (contract.signing_date !== null && contract.signing_date !== undefined && contract.signing_date !== '') {
    facts.push(`签署 ${formatDate(contract.signing_date)}`)
  }
  return facts
})

const contractValidityItem = (contract: ContractResponse): DetailInfoItem | null => {
  const expiryDate = contract.expiry_date
  if (expiryDate === null || expiryDate === undefined || expiryDate === '') return null
  const expiryText = formatDate(expiryDate)
  const days = daysUntil(expiryDate)
  const closed = closedContractStatuses.includes(contract.status)
  const value = closed || !Number.isFinite(days)
    ? getStatusPresentation('contract', contract.status.toLowerCase()).label
    : days > 0 ? `剩 ${days} 天` : days === 0 ? '今天到期' : '已到期'
  return { key: 'validity', label: '有效期', value, sub: Number.isFinite(days) ? `${expiryText} 到期` : undefined }
}

/** 信息条：合同金额 / 已回款 / 已开票 / 有效期；财务快照缺失时不留空格 */
const contractInfoItems = computed<DetailInfoItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  const items: DetailInfoItem[] = [
    { key: 'total_amount', label: '合同金额', value: formatCurrencyValue(contract.total_amount) }
  ]
  const snapshot = contract.financial_snapshot
  if (snapshot !== undefined) {
    const total = Number.parseFloat(contract.total_amount)
    const paid = Number.parseFloat(snapshot.paid_amount)
    const paidRatio = Number.isFinite(total) && total > 0 && Number.isFinite(paid)
      ? Math.min(100, Math.round((paid / total) * 100))
      : 0
    items.push(
      { key: 'paid_amount', label: '已回款', value: formatCurrencyValue(snapshot.paid_amount), progress: paidRatio, sub: `${paidRatio}%` },
      { key: 'invoiced_amount', label: '已开票', value: formatCurrencyValue(snapshot.invoiced_amount) }
    )
  }
  const validity = contractValidityItem(contract)
  if (validity !== null) items.push(validity)
  return items
})

const contractArchiveItems = computed<SpecTableItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  return [
    { key: 'opportunity_name', label: '商机名称', value: formatText(contract.opportunity_info?.opportunity_name) },
    { key: 'contact_name', label: '签约人', value: formatText(contract.contact_info?.name) },
    { key: 'user_count', label: '采购用户数', value: formatUserCount(contract.user_count) },
    { key: 'license_type', label: '授权类型', value: getLicenseTypeText(contract.license_type) },
    { key: 'signing_date', label: '签署日期', value: formatDate(contract.signing_date) },
    { key: 'effective_date', label: '生效日期', value: formatDate(contract.effective_date) },
    { key: 'expiry_date', label: '到期日期', value: formatDate(contract.expiry_date) },
    { key: 'creator', label: '创建人' },
    { key: 'created_time', label: '创建时间', value: formatDateTime(contract.created_time) }
  ]
})

const showChangeApproval = computed<boolean>(() => !props.readonly && pendingContractChange.value !== null)
const showRevokeApproval = computed<boolean>(() => !props.readonly && pendingContractRevoke.value !== null)

const canViewInvoices = computed<boolean>(() => permissionStore.hasAnyPermission(['invoice:view:all', 'invoice:view:own']))

/** 开票抬头归属：交易主体；未指定即客户自己；主体不可见时为 null（不拉取） */
const invoiceTitleSourceId = computed<string | null>(() => {
  const contract = contractInfo.value
  if (contract === null || !canViewInvoices.value || contract.trade_party_hidden === true) return null
  return contract.trade_party_customer_id ?? contract.customer_id ?? null
})

const primaryInvoiceTitle = computed<InvoiceTitleResponse | null>(() =>
  invoiceTitles.value.find(invoiceTitle => invoiceTitle.is_default) ?? invoiceTitles.value[0] ?? null
)

const additionalInvoiceTitles = computed<InvoiceTitleResponse[]>(() =>
  invoiceTitles.value.filter(invoiceTitle => invoiceTitle.id !== primaryInvoiceTitle.value?.id)
)

const invoiceTitleTypeLabel = (invoiceTitle: InvoiceTitleResponse): string =>
  invoiceTitle.title_type === 'PERSONAL' ? '个人' : '企业'

const primaryInvoiceTitleFlag = computed<string>(() => {
  const invoiceTitle = primaryInvoiceTitle.value
  if (invoiceTitle === null) return ''
  return invoiceTitle.is_default ? `${invoiceTitleTypeLabel(invoiceTitle)} · 默认` : invoiceTitleTypeLabel(invoiceTitle)
})

/** 抬头卡字段：地址 / 电话 / 开户银行 / 银行账号（税号单独走可复制行） */
const primaryInvoiceTitleRows = computed(() => {
  const invoiceTitle = primaryInvoiceTitle.value
  if (invoiceTitle === null) return []
  return buildInvoiceTitleBillingFields(invoiceTitle)
    .filter(field => field.key !== 'invoice_title_type' && field.key !== 'invoice_title_text' && field.key !== 'invoice_taxpayer_id')
})

const copyInvoiceTitle = async (): Promise<void> => {
  const invoiceTitle = primaryInvoiceTitle.value
  if (invoiceTitle === null) return
  await copyToClipboard(formatInvoiceTitleCopy(invoiceTitle), '全部开票信息')
}

const loadInvoiceTitles = async (sourceId: string | null): Promise<void> => {
  const requestId = ++invoiceTitlesRequestId
  if (sourceId === null) {
    invoiceTitles.value = []
    invoiceTitlesSourceId.value = null
    invoiceTitlesLoading.value = false
    invoiceTitlesError.value = null
    return
  }
  // 同一主体的刷新保留旧行（避免闪空），换主体才清空
  if (invoiceTitlesSourceId.value !== sourceId) invoiceTitles.value = []
  invoiceTitlesSourceId.value = sourceId
  invoiceTitlesLoading.value = true
  invoiceTitlesError.value = null
  try {
    const response = await invoiceApi.getInvoiceTitles(sourceId)
    if (requestId !== invoiceTitlesRequestId) return
    invoiceTitles.value = response.invoice_titles
  } catch (error) {
    if (requestId !== invoiceTitlesRequestId) return
    invoiceTitlesError.value = toFeedbackError(error, '开票抬头')
    handleApiError(error, '获取开票抬头')
  } finally {
    if (requestId === invoiceTitlesRequestId) invoiceTitlesLoading.value = false
  }
}

// ==================== Watch ====================
watch(
  (): number => props.contractId,
  (contractId): void => {
    resetState()
    void fetchContractDetail(contractId)
  },
  { immediate: true }
)

watch(invoiceTitleSourceId, (sourceId): void => {
  void loadInvoiceTitles(sourceId)
})

onBeforeUnmount((): void => {
  activeRequestId.value += 1
  changeRequestId.value += 1
  revokeRequestId.value += 1
  invoiceTitlesRequestId += 1
  revokeContractFilePreviewUrl()
})
</script>

<template>
  <div class="contract-detail-content" :class="{ 'flex-1 min-h-0': readonly }">
    <MobileDetailBar
      v-if="!readonly && !embedded"
      title="合同详情"
      @back="embedded ? emit('back') : closeSheet()"
    >
      <template v-if="contractInfo" #right>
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
        <DropdownMenu v-if="showContractRevokeEntry">
          <DropdownMenuTrigger as-child>
            <Button type="button" variant="ghost" size="icon" class="mobile-detail-bar-action" aria-label="更多操作">
              <MoreHorizontal aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" class="max-w-72">
            <DropdownMenuItem
              class="min-h-touch-target flex-wrap text-danger"
              :disabled="!canRequestContractRevoke"
              @select="openContractRevokeDialog"
            >
              <Ban aria-hidden="true" />
              申请撤销合同
              <span v-if="!canRequestContractRevoke && revokeDisabledMessage" class="basis-full text-caption font-normal text-muted-foreground">
                {{ revokeDisabledMessage }}
              </span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </template>
    </MobileDetailBar>

    <!-- 桌面顶栏：抽屉本体即唯一白卡（< 768px 由移动顶栏与移动摘要卡承担） -->
    <DetailSheetHead>
      <Breadcrumb v-if="embedded && showBreadcrumb" class="detail-breadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink as-child>
              <button
                type="button"
                class="detail-breadcrumb-link"
                aria-label="返回客户详情"
                data-testid="contract-detail-back"
                @click="emit('back')"
              >
                客户详情
              </button>
            </BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>合同详情</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>

      <DetailHero
        :title="contractInfo?.contract_name || '合同详情'"
        :initial="contractInfo?.contract_name?.charAt(0) || '合'"
        :facts="contractFacts"
      >
        <template v-if="contractInfo" #badge>
          <StatusBadge type="contract" :status="contractInfo.status.toLowerCase()" />
          <span
            v-if="pendingContractRevoke !== null"
            class="inline-flex items-center rounded-full border border-warning/30 bg-warning/10 px-2.5 py-0.5 text-xs font-medium text-tone-warning"
            data-testid="contract-revoke-pending-badge"
          >
            撤销审批中
          </span>
          <span
            v-if="isRevoked && contractInfo.revoked_at"
            class="text-caption text-muted-foreground tabular-nums"
            data-testid="contract-revoked-at"
          >
            已于 {{ formatDateTime(contractInfo.revoked_at) }} 审批撤销
          </span>
        </template>
        <template v-if="contractInfo?.contract_number" #number>
          <CopyableText :value="contractInfo.contract_number" label="合同编号" />
        </template>
        <template v-if="contractInfo" #kpi>
          <div class="amount-summary flex shrink-0 flex-col items-end gap-space-2">
            <Button
              v-if="!readonly"
              type="button"
              variant="outline"
              size="sm"
              data-ask-assistant
              @click="askAssistant"
            >
              <Sparkles aria-hidden="true" />
              问助手
            </Button>
            <DetailSheetKpiBox label="合同总金额" :tone="isRevoked ? 'default' : 'brand'">
              <AmountText
                :value="contractInfo.total_amount"
                size="lg"
                class="tabular-nums"
                :class="{ 'line-through text-muted-foreground': isRevoked }"
              />
            </DetailSheetKpiBox>
            <div
              v-if="pendingContractChange !== null"
              class="max-w-sm rounded-md border border-warning/30 bg-warning/10 px-space-3 py-space-2 text-caption text-tone-warning tabular-nums"
            >
              合同变更审批中：金额拟改为 {{ formatCurrencyValue(pendingNewAmount) }}
            </div>
          </div>
        </template>
      </DetailHero>
    </DetailSheetHead>

    <!-- Content -->
    <ScrollArea class="flex-1">
      <div class="contract-detail-content__body relative flex h-full flex-col gap-space-4 p-space-6">
        <RefreshProgressBar :active="loading && Boolean(contractInfo)" label="正在刷新合同详情…" />
        <template v-if="loading && !contractInfo">
          <DetailSheetSkeleton :cards="3" />
        </template>

        <div v-else-if="loadError" class="contract-state-card" data-testid="contract-detail-load-error">
          <ErrorState
            :variant="loadError.variant ?? 'error'"
            :title="loadError.title"
            :description="loadError.description"
          />
        </div>

        <div v-else-if="errorMessage" class="contract-state-card">
          <ErrorState
            variant="error"
            :title="errorMessage"
            description="请检查网络连接后重试。"
          >
            <template #action>
              <Button variant="outline" @click="handleRetry">
                <RefreshCw class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
                重新加载
              </Button>
            </template>
          </ErrorState>
        </div>

        <template v-else-if="contractInfo">
          <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
          <section class="contract-mobile-hero mobile-detail-hero" aria-label="合同摘要">
            <div class="mobile-detail-hero__head">
              <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                <AvatarFallback>{{ contractInfo.contract_name?.charAt(0) || '合' }}</AvatarFallback>
              </Avatar>
              <div class="mobile-detail-hero__heading">
                <h2 class="mobile-detail-hero__title">
                  {{ contractInfo.contract_name || '合同详情' }}
                </h2>
                <div class="mobile-detail-hero__meta">
                  <StatusBadge type="contract" :status="contractInfo.status.toLowerCase()" />
                  <span v-if="contractInfo.contract_number">{{ contractInfo.contract_number }}</span>
                </div>
              </div>
            </div>
            <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">合同总金额</span>
                <span class="mobile-detail-hero__kpi-value">
                  <AmountText :value="contractInfo.total_amount" size="sm" />
                </span>
              </div>
              <div class="mobile-detail-hero__kpi">
                <span class="mobile-detail-hero__kpi-label">客户名称</span>
                <span class="mobile-detail-hero__kpi-value">
                  {{ formatText(contractInfo.customer_info?.account_name) }}
                </span>
              </div>
            </div>
            <div v-if="pendingContractChange !== null" class="rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-tone-warning">
              合同变更审批中：金额拟改为 {{ formatCurrencyValue(pendingNewAmount) }}
            </div>
          </section>

          <div
            v-if="pendingContractRevoke !== null"
            class="rounded-lg border border-warning/40 bg-warning/10 px-4 py-3 text-sm text-tone-warning"
            data-testid="contract-revoke-pending-banner"
          >
            当前合同正在撤销审批中，审批期间不可发起变更、回款、开票或 License 申请；审批通过后合同将变为「已撤销」且未回款计划将自动作废。
          </div>
          <div
            v-else-if="isRevoked"
            class="rounded-lg border border-border bg-muted/50 px-4 py-3 text-sm text-muted-foreground"
            data-testid="contract-revoked-banner"
          >
            该合同已审批撤销，当前为只读归档记录，不计入有效合同统计，原未回款计划已失效。关联商机已解锁，可标记输单或重签新合同。
          </div>

          <!-- 移动端属性卡（桌面由顶栏、信息条与档案分组承担） -->
          <MobileAttributeCard
            v-if="isMobile"
            title="基本信息"
            :tiles="contractMobileTiles"
            :items="contractMobileItems"
            :audit="contractMobileAudit"
          />

          <!-- 桌面纸面骨架：信息条 + 两等栏分组 -->
          <template v-if="!isMobile">
            <DetailInfoStrip :items="contractInfoItems" />

            <DetailColumns>
              <template #main>
                <!-- 回款计划 -->
                <ContractPaymentPlans
                  v-if="!readonly && canShowPaymentPlans && paymentContractInfo !== undefined"
                  ref="paymentPlansRef"
                  :contract-id="contractInfo.id"
                  :contract-status="contractInfo.status"
                  :contract-info="paymentContractInfo"
                  :has-pending-revoke="pendingContractRevoke !== null"
                  @plan-updated="handlePaymentPlanUpdated"
                  @view-plan="handleViewPaymentPlan"
                />
                <DetailGroup v-else-if="readonly && canShowPaymentPlans" title="回款计划" data-testid="contract-payment-plans-readonly">
                  <Empty density="compact" role="status">
                    <EmptyHeader>
                      <EmptyTitle>此处不展示回款计划</EmptyTitle>
                      <EmptyDescription>如需查看或登记回款计划，请前往合同管理。</EmptyDescription>
                    </EmptyHeader>
                  </Empty>
                </DetailGroup>
                <DetailGroup v-else title="回款计划">
                  <Empty density="compact" role="status">
                    <EmptyHeader>
                      <EmptyTitle>回款计划暂不可用</EmptyTitle>
                      <EmptyDescription>合同签署后可创建和登记回款计划。</EmptyDescription>
                    </EmptyHeader>
                  </Empty>
                </DetailGroup>

                <!-- 审批进度：复用审批中心同款通用审批组件；只读下钻不挂载，避免覆盖审批中心详情状态 -->
                <DetailGroup v-if="!readonly" title="审批进度">
                  <ApprovalProcessGeneric
                    :compact="!isMobile"
                    :entity-type="contractEntityType"
                    :entity-id="contractInfo.id"
                    :can-approve="canApproveGeneric"
                    :is-submitter="isSubmitterGeneric"
                    @submitted="handleApprovalActionDone"
                    @approved="handleApprovalApproved"
                    @rejected="handleApprovalRejected"
                    @withdrawn="handleApprovalActionDone"
                    @resubmit="handleApprovalResubmit"
                  />
                </DetailGroup>

                <!-- 合同变更审批：进行中的审批 + 历史记录 -->
                <DetailGroup
                  v-if="showChangeApproval || changeHistory.length > 0"
                  :title="showChangeApproval ? '合同变更审批' : '合同变更记录'"
                  :count="changeHistory.length > 0 ? changeHistory.length : undefined"
                >
                  <template v-if="showChangeApproval && pendingContractChange !== null">
                    <p class="text-body text-muted-foreground tabular-nums">当前合同保持 {{ formatCurrencyValue(contractInfo.total_amount) }}，审批通过前不会生效。</p>
                    <ApprovalProcessGeneric
                      :compact="!isMobile"
                      :entity-type="contractChangeEntityType"
                      :entity-id="pendingContractChange.id"
                      title="合同变更审批"
                      :is-submitter="pendingContractChange.creator_id === currentUserId"
                      :can-approve="props.canApprove"
                      :allow-resubmit="false"
                      @approved="handleApprovalActionDone"
                      @rejected="handleApprovalActionDone"
                    />
                  </template>
                  <DetailRowList v-if="changeHistory.length > 0" :items="changeHistory" plain-rows>
                    <template #itemMain="{ item }">
                      <EventRow data-testid="contract-change-history-row" :content="item.reason">
                        <template #time>
                          <span class="contract-history-time">
                            <span v-for="line in formatDateTimeLines(item.created_time)" :key="line">{{ line }}</span>
                          </span>
                        </template>
                        <template #title>
                          <span class="min-w-0 font-medium tabular-nums">合同金额：{{ formatCurrencyValue(item.change_items[0]?.old_value) }} → {{ formatCurrencyValue(item.change_items[0]?.new_value) }}</span>
                        </template>
                        <template #badges>
                          <StatusBadge type="approvalPhase" :status="item.approval_phase" />
                        </template>
                        <template v-if="item.attachment_name !== null" #actions>
                          <Tooltip>
                            <TooltipTrigger as-child>
                              <Button type="button" variant="ghost" size="icon" class="h-7 w-7" :aria-label="`下载${item.attachment_name}`" @click="downloadContractChangeAttachment(item)">
                                <Download class="h-3.5 w-3.5" aria-hidden="true" />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent>下载{{ item.attachment_name }}</TooltipContent>
                          </Tooltip>
                        </template>
                      </EventRow>
                    </template>
                  </DetailRowList>
                </DetailGroup>

                <!-- 合同撤销审批：进行中的审批 + 撤销记录 -->
                <DetailGroup
                  v-if="showRevokeApproval || revokeHistory.length > 0"
                  :title="showRevokeApproval ? '合同撤销审批' : '合同撤销记录'"
                  :count="revokeHistory.length > 0 ? revokeHistory.length : undefined"
                  :data-testid="showRevokeApproval ? 'contract-revoke-approval-card' : undefined"
                >
                  <template v-if="showRevokeApproval && pendingContractRevoke !== null">
                    <div class="rounded-md bg-muted/40 p-space-3 text-body space-y-1.5">
                      <div><span class="text-muted-foreground">撤销原因：</span><span>{{ pendingContractRevoke.reason }}</span></div>
                      <div v-if="pendingContractRevoke.attachment_name !== null" class="flex items-center gap-space-2">
                        <span class="text-muted-foreground">凭证附件：</span>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          :aria-label="`下载${pendingContractRevoke.attachment_name}`"
                          @click="downloadContractRevokeAttachment(pendingContractRevoke)"
                        >
                          <Download class="h-3.5 w-3.5 mr-1" aria-hidden="true" />
                          {{ pendingContractRevoke.attachment_name }}
                        </Button>
                      </div>
                    </div>
                    <ApprovalProcessGeneric
                      :compact="!isMobile"
                      :entity-type="contractRevokeEntityType"
                      :entity-id="pendingContractRevoke.id"
                      title="合同撤销审批"
                      :is-submitter="pendingContractRevoke.creator_id === currentUserId"
                      :can-approve="props.canApprove"
                      :allow-resubmit="false"
                      @approved="handleApprovalActionDone"
                      @rejected="handleApprovalActionDone"
                      @withdrawn="handleApprovalActionDone"
                    />
                  </template>
                  <DetailRowList v-if="revokeHistory.length > 0" :items="revokeHistory" plain-rows data-testid="contract-revoke-history-card">
                    <template #itemMain="{ item }">
                      <EventRow data-testid="contract-revoke-history-row" :content="item.applied_at ? `生效时间：${formatDateTime(item.applied_at)}` : null">
                        <template #time>
                          <span class="contract-history-time">
                            <span v-for="line in formatDateTimeLines(item.created_time)" :key="line">{{ line }}</span>
                          </span>
                        </template>
                        <template #title>
                          <span class="min-w-0 font-medium">撤销原因：{{ item.reason }}</span>
                        </template>
                        <template #badges>
                          <StatusBadge type="approvalPhase" :status="item.approval_phase" />
                        </template>
                        <template v-if="item.attachment_name !== null" #actions>
                          <Tooltip>
                            <TooltipTrigger as-child>
                              <Button type="button" variant="ghost" size="icon" class="h-7 w-7" :aria-label="`下载${item.attachment_name}`" @click="downloadContractRevokeAttachment(item)">
                                <Download class="h-3.5 w-3.5" aria-hidden="true" />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent>下载{{ item.attachment_name }}</TooltipContent>
                          </Tooltip>
                        </template>
                      </EventRow>
                    </template>
                  </DetailRowList>
                </DetailGroup>

                <!-- 附件：合同文件（blob 预览 / 下载） -->
                <DetailGroup v-if="hasContractFile" title="附件" :count="contractFiles.length">
                  <FileRow
                    v-for="file in contractFiles"
                    :key="file.id"
                    :name="file.name"
                    :meta="contractFileMeta(file)"
                  >
                    <template #icon>
                      <component :is="getFileIcon(file)" />
                    </template>
                    <template #actions>
                      <Button
                        v-if="file.url && isContractFilePreviewable(file)"
                        type="button"
                        variant="ghost"
                        size="icon"
                        class="h-7 w-7"
                        :aria-label="`预览${file.name}`"
                        @click="openContractFilePreview(file)"
                      >
                        <Eye class="h-3.5 w-3.5" aria-hidden="true" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        class="h-7 w-7"
                        :aria-label="`下载${file.name}`"
                        @click="handleDownloadContractFile(file)"
                      >
                        <Download class="h-3.5 w-3.5" aria-hidden="true" />
                      </Button>
                    </template>
                  </FileRow>
                  <FilePreviewDialog
                    v-model:open="contractPreviewOpen"
                    :file="contractPreviewFile"
                    :loading="contractPreviewFile?.status === 'processing'"
                    @download="handleDownloadContractFile"
                  />
                </DetailGroup>
              </template>

              <template #aside>
                <!-- 开票信息：抬头取自交易主体档案；无发票查看权限时整组不展示 -->
                <DetailGroup
                  v-if="canViewInvoices"
                  title="开票信息"
                  :help="BILLING_HELP"
                  :action-label="primaryInvoiceTitle ? '复制全部开票信息' : undefined"
                  data-testid="contract-billing-card"
                  @action="copyInvoiceTitle"
                >
                  <p v-if="invoiceTitleSourceId === null" class="text-caption text-muted-foreground">无权查看交易主体的开票抬头</p>
                  <div v-else-if="invoiceTitlesLoading && invoiceTitles.length === 0" aria-busy="true" aria-live="polite">
                    <Skeleton class="mb-2 h-5 w-2/3 rounded-sm" />
                    <Skeleton class="h-4 w-1/2 rounded-sm" />
                  </div>
                  <ErrorState
                    v-else-if="invoiceTitlesError"
                    :variant="invoiceTitlesError.variant ?? 'error'"
                    :title="invoiceTitlesError.title"
                    :description="invoiceTitlesError.description"
                  >
                    <template #action>
                      <Button v-if="invoiceTitlesError.retryable !== false" variant="outline" type="button" @click="loadInvoiceTitles(invoiceTitleSourceId)">
                        <RefreshCw class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
                        重试加载发票抬头
                      </Button>
                    </template>
                  </ErrorState>
                  <Empty v-else-if="primaryInvoiceTitle === null" density="compact" role="status">
                    <EmptyHeader>
                      <EmptyTitle>暂无发票抬头</EmptyTitle>
                    </EmptyHeader>
                  </Empty>
                  <TitleCard v-else :name="primaryInvoiceTitle.title" :flag="primaryInvoiceTitleFlag">
                    <InfoRow tax label="纳税人识别号">
                      <CopyableText
                        v-if="primaryInvoiceTitle.taxpayer_id"
                        :value="primaryInvoiceTitle.taxpayer_id"
                        label="税号"
                      />
                      <template v-else>-</template>
                    </InfoRow>
                    <InfoRow v-for="field in primaryInvoiceTitleRows" :key="field.key" :label="field.label">
                      {{ field.displayValue }}
                    </InfoRow>
                    <template v-if="additionalInvoiceTitles.length > 0" #footer>
                      <InfoRow v-for="invoiceTitle in additionalInvoiceTitles" :key="invoiceTitle.id" mini :label="invoiceTitle.title">
                        {{ invoiceTitleTypeLabel(invoiceTitle) }} · 纳税人识别号 {{ invoiceTitle.taxpayer_id || '未填写' }}
                      </InfoRow>
                    </template>
                  </TitleCard>
                </DetailGroup>

                <!-- 档案 -->
                <DetailGroup title="档案">
                  <SpecTable :items="contractArchiveItems">
                    <template #value-creator>
                      <PersonAvatar
                        :name="contractInfo.creator_info?.name"
                        :avatar-url="contractInfo.creator_info?.avatar_url"
                        :seed="contractInfo.creator_info?.id"
                      />
                    </template>
                  </SpecTable>
                </DetailGroup>
              </template>
            </DetailColumns>
          </template>

          <!-- 移动端：分组卡皮肤与交互保持不变 -->
          <template v-else>
            <!-- 开票与回款：信息取自交易主体档案；没有抬头读取权限时后端不返回，卡片不展示 -->
            <section v-if="contractInfo.trade_party_billing" class="contract-mobile-card" data-testid="contract-billing-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 flex items-center gap-space-2 text-body font-semibold text-foreground">
                  开票与回款
                  <FieldHelpTip label="开票与回款说明">{{ BILLING_HELP }}</FieldHelpTip>
                </h3>
              </header>
              <div class="flex flex-col gap-space-4 p-space-4">
                <DetailSheetFieldGrid>
                  <DetailSheetField
                    label="默认发票抬头"
                    :icon="ReceiptText"
                    :value="contractInfo.trade_party_billing.default_invoice_title"
                    :muted="!contractInfo.trade_party_billing.default_invoice_title"
                  />
                  <DetailSheetField
                    label="纳税人识别号"
                    :icon="Hash"
                    :value="contractInfo.trade_party_billing.taxpayer_id"
                    mono
                    :muted="!contractInfo.trade_party_billing.taxpayer_id"
                  />
                  <DetailSheetField
                    label="开户行"
                    :icon="Building2"
                    :value="contractInfo.trade_party_billing.bank_name"
                    :muted="!contractInfo.trade_party_billing.bank_name"
                  />
                  <DetailSheetField
                    label="开户账号"
                    :icon="CreditCard"
                    :value="contractInfo.trade_party_billing.bank_account"
                    mono
                    :muted="!contractInfo.trade_party_billing.bank_account"
                  />
                  <DetailSheetField
                    label="默认付款方"
                    :icon="Wallet"
                    :value="contractInfo.trade_party_billing.default_payer_name"
                    :muted="!contractInfo.trade_party_billing.default_payer_name"
                  />
                </DetailSheetFieldGrid>
              </div>
            </section>

            <section v-if="hasContractFile" class="contract-mobile-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">合同附件</h3>
              </header>
              <div class="flex flex-col gap-space-4 p-space-4">
                <FileAttachment
                  :show-header="false"
                  mode="readonly"
                  :files="contractFiles"
                  empty-text="暂无合同附件"
                  @download="handleDownloadContractFile"
                />
              </div>
            </section>

            <section v-if="!readonly" class="contract-mobile-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">审批进度</h3>
              </header>
              <div class="flex flex-col gap-space-4 p-space-4">
                <ApprovalProcessGeneric
                  :entity-type="contractEntityType"
                  :entity-id="contractInfo.id"
                  :can-approve="canApproveGeneric"
                  :is-submitter="isSubmitterGeneric"
                  @submitted="handleApprovalActionDone"
                  @approved="handleApprovalApproved"
                  @rejected="handleApprovalRejected"
                  @withdrawn="handleApprovalActionDone"
                  @resubmit="handleApprovalResubmit"
                />
              </div>
            </section>

            <section v-if="!readonly && pendingContractChange !== null" class="contract-mobile-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">合同变更审批</h3>
              </header>
              <div class="flex flex-col gap-space-3 p-space-4">
                <p class="text-body text-muted-foreground tabular-nums">当前合同保持 {{ formatCurrencyValue(contractInfo.total_amount) }}，审批通过前不会生效。</p>
                <ApprovalProcessGeneric
                  :entity-type="contractChangeEntityType"
                  :entity-id="pendingContractChange.id"
                  title="合同变更审批"
                  :is-submitter="pendingContractChange.creator_id === currentUserId"
                  :can-approve="props.canApprove"
                  :allow-resubmit="false"
                  @approved="handleApprovalActionDone"
                  @rejected="handleApprovalActionDone"
                />
              </div>
            </section>

            <section v-if="changeHistory.length > 0" class="contract-mobile-card contract-change-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">合同变更记录</h3>
              </header>
              <div class="flex flex-col gap-0 divide-y divide-border p-space-4">
                <article v-for="item in changeHistory" :key="item.id" data-testid="contract-change-history-row" class="flex flex-wrap justify-between gap-space-3 py-space-3 first:pt-0 last:pb-0">
                  <div class="min-w-0 grid gap-space-1 text-body">
                    <strong class="tabular-nums">{{ formatDateTime(item.created_time) }}</strong>
                    <span class="tabular-nums">合同金额：{{ formatCurrencyValue(item.change_items[0]?.old_value) }} → {{ formatCurrencyValue(item.change_items[0]?.new_value) }}</span>
                    <span>{{ item.reason }}</span>
                  </div>
                  <div class="flex items-start gap-space-2">
                    <StatusBadge type="approvalPhase" :status="item.approval_phase" />
                    <Tooltip v-if="item.attachment_name !== null">
                      <TooltipTrigger as-child>
                        <Button type="button" variant="ghost" size="icon-sm" :aria-label="`下载${item.attachment_name}`" @click="downloadContractChangeAttachment(item)">
                          <Download class="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>下载{{ item.attachment_name }}</TooltipContent>
                    </Tooltip>
                  </div>
                </article>
              </div>
            </section>

            <section v-if="!readonly && pendingContractRevoke !== null" class="contract-mobile-card" data-testid="contract-revoke-approval-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">合同撤销审批</h3>
              </header>
              <div class="flex flex-col gap-space-3 p-space-4">
                <div class="rounded-md bg-muted/40 p-space-3 text-body space-y-1.5">
                  <div><span class="text-muted-foreground">撤销原因：</span><span>{{ pendingContractRevoke.reason }}</span></div>
                  <div v-if="pendingContractRevoke.attachment_name !== null" class="flex items-center gap-space-2">
                    <span class="text-muted-foreground">凭证附件：</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      :aria-label="`下载${pendingContractRevoke.attachment_name}`"
                      @click="downloadContractRevokeAttachment(pendingContractRevoke)"
                    >
                      <Download class="h-3.5 w-3.5 mr-1" aria-hidden="true" />
                      {{ pendingContractRevoke.attachment_name }}
                    </Button>
                  </div>
                </div>
                <ApprovalProcessGeneric
                  :entity-type="contractRevokeEntityType"
                  :entity-id="pendingContractRevoke.id"
                  title="合同撤销审批"
                  :is-submitter="pendingContractRevoke.creator_id === currentUserId"
                  :can-approve="props.canApprove"
                  :allow-resubmit="false"
                  @approved="handleApprovalActionDone"
                  @rejected="handleApprovalActionDone"
                  @withdrawn="handleApprovalActionDone"
                />
              </div>
            </section>

            <section v-if="revokeHistory.length > 0" class="contract-mobile-card contract-revoke-history-card" data-testid="contract-revoke-history-card">
              <header class="flex items-center justify-between gap-space-3 border-b border-hairline px-space-4 py-space-3">
                <h3 class="m-0 text-body font-semibold text-foreground">合同撤销记录</h3>
              </header>
              <div class="flex flex-col gap-0 divide-y divide-border p-space-4">
                <article v-for="item in revokeHistory" :key="item.id" data-testid="contract-revoke-history-row" class="flex flex-wrap justify-between gap-space-3 py-space-3 first:pt-0 last:pb-0">
                  <div class="min-w-0 grid gap-space-1 text-body">
                    <strong class="tabular-nums">{{ formatDateTime(item.created_time) }}</strong>
                    <span>撤销原因：{{ item.reason }}</span>
                    <span v-if="item.applied_at" class="text-caption text-muted-foreground tabular-nums">生效时间：{{ formatDateTime(item.applied_at) }}</span>
                  </div>
                  <div class="flex items-start gap-space-2">
                    <StatusBadge type="approvalPhase" :status="item.approval_phase" />
                    <Tooltip v-if="item.attachment_name !== null">
                      <TooltipTrigger as-child>
                        <Button type="button" variant="ghost" size="icon-sm" :aria-label="`下载${item.attachment_name}`" @click="downloadContractRevokeAttachment(item)">
                          <Download class="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>下载{{ item.attachment_name }}</TooltipContent>
                    </Tooltip>
                  </div>
                </article>
              </div>
            </section>

            <!-- 回款计划 -->
            <ContractPaymentPlans
              v-if="!readonly && canShowPaymentPlans && paymentContractInfo !== undefined"
              ref="paymentPlansRef"
              :contract-id="contractInfo.id"
              :contract-status="contractInfo.status"
              :contract-info="paymentContractInfo"
              :has-pending-revoke="pendingContractRevoke !== null"
              @plan-updated="handlePaymentPlanUpdated"
              @view-plan="handleViewPaymentPlan"
            />
            <section v-else-if="readonly && canShowPaymentPlans" class="contract-mobile-card contract-mobile-card--state" data-testid="contract-payment-plans-readonly">
              <Empty role="status">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <ReceiptText aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle>此处不展示回款计划</EmptyTitle>
                  <EmptyDescription>如需查看或登记回款计划，请前往合同管理。</EmptyDescription>
                </EmptyHeader>
              </Empty>
            </section>
            <section v-else class="contract-mobile-card contract-mobile-card--state">
              <Empty role="status">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <ReceiptText aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle>回款计划暂不可用</EmptyTitle>
                  <EmptyDescription>合同签署后可创建和登记回款计划。</EmptyDescription>
                </EmptyHeader>
              </Empty>
            </section>
          </template>
        </template>

        <div v-else class="contract-state-card">
          <DataViewStatePanel
            state="empty"
            empty-title="暂无合同信息"
            empty-description="请选择一个合同查看详情。"
          />
        </div>
      </div>
    </ScrollArea>

    <!-- Footer -->
    <DetailSheetFooter
      v-if="!readonly && hasContractFooterActions"
      class="p-space-4 border-t border-hairline footer-actions mobile-detail-sheet-footer"
      :class="{ 'mobile-detail-sheet-footer--empty': !showContractChangeEntry && !canEditContract }"
    >
      <div v-if="showContractChangeEntry || showContractRevokeEntry" class="mr-auto flex flex-col items-start gap-1.5">
        <div class="flex flex-wrap items-center gap-space-2">
          <Tooltip v-if="showContractChangeEntry" :disabled="canRequestContractChange || !changeDisabledMessage">
            <TooltipTrigger as-child>
              <span class="inline-flex" :tabindex="canRequestContractChange ? undefined : 0">
                <Button
                  type="button"
                  :disabled="!canRequestContractChange"
                  @click="openContractChangeDialog"
                >
                  <Pencil class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
                  申请变更
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>{{ changeDisabledMessage }}</TooltipContent>
          </Tooltip>
          <Tooltip v-if="showContractRevokeEntry" :disabled="canRequestContractRevoke || !revokeDisabledMessage">
            <TooltipTrigger as-child>
              <span class="inline-flex max-sm:hidden" :tabindex="canRequestContractRevoke ? undefined : 0">
                <Button
                  type="button"
                  variant="outline"
                  class="border-destructive/50 text-tone-danger hover:bg-destructive/10 hover:text-tone-danger"
                  data-testid="request-contract-revoke-btn"
                  :disabled="!canRequestContractRevoke"
                  @click="openContractRevokeDialog"
                >
                  <Ban class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
                  申请撤销
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>{{ revokeDisabledMessage }}</TooltipContent>
          </Tooltip>
        </div>
        <p v-if="showContractChangeEntry && !canRequestContractChange" class="text-caption text-muted-foreground sm:hidden">
          {{ changeDisabledMessage }}
        </p>
      </div>
      <Button
        v-if="canEditContract"
        variant="outline"
        @click="handleEditContract"
      >
        <Pencil class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
        编辑
      </Button>
    </DetailSheetFooter>
  </div>

  <Dialog v-if="!readonly && contractInfo" :open="changeDialogOpen" @update:open="value => { if (!changeSubmitting) changeDialogOpen = value }">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}">
      <DialogHeader>
        <DialogTitle>申请变更合同</DialogTitle>
        <DialogDescription>审批通过前合同保持原样，审批通过后才会更新合同金额。</DialogDescription>
      </DialogHeader>
      <form id="contract-change-form" class="grid gap-4" @submit.prevent="submitContractChange">
        <div class="rounded-md bg-muted/40 p-3 text-sm">
          <div class="flex justify-between"><span>当前合同金额</span><strong>{{ formatCurrencyValue(contractInfo?.total_amount) }}</strong></div>
          <div class="mt-1 flex justify-between"><span>金额下限</span><strong>{{ formatCurrencyValue(changeFloorAmount) }}</strong></div>
          <div class="mt-2 grid grid-cols-2 gap-2 text-muted-foreground">
            <span>已回款 {{ formatCurrencyValue(contractInfo.financial_snapshot?.paid_amount) }}</span>
            <span>已开票 {{ formatCurrencyValue(contractInfo.financial_snapshot?.invoiced_amount) }}</span>
            <span>回款计划合计 {{ formatCurrencyValue(contractInfo.financial_snapshot?.planned_amount) }}</span>
            <span>用户数 {{ contractInfo.user_count }}</span>
          </div>
          <p class="mt-2 text-muted-foreground">新金额不能低于已回款、已开票和回款计划合计。标准单价按新金额重新计算。</p>
        </div>
        <InputField
          id="contract-change-new-amount"
          :model-value="changeAmount"
          @update:model-value="changeAmount = String($event)"
          label="新合同金额"
          type="number"
          min="0.01"
          step="0.01"
          required
          :disabled="changeSubmitting"
        />
        <TextareaField
          id="contract-change-reason"
          :model-value="changeReason"
          label="变更原因"
          required
          :disabled="changeSubmitting"
          @update:model-value="changeReason = String($event ?? '')"
        />
        <FileAttachment
          :files="changeFile === undefined ? [] : [{ id: changeFile.name, name: changeFile.name, size: changeFile.size, mimeType: changeFile.type }]"
          mode="manage"
          title="补充附件（可选）"
          accept=".pdf,.docx"
          :max-size-mb="10"
          :disabled="changeSubmitting"
          :allow-preview="false"
          :allow-download="false"
          @upload="files => { changeFile = files[0] }"
          @remove="changeFile = undefined"
          @error="changeFormError = $event"
        />
        <p v-if="changeFormError" class="text-sm text-tone-danger" role="alert">{{ changeFormError }}</p>
      </form>
      <DialogFooter>
        <Button type="button" variant="outline" :disabled="changeSubmitting" @click="changeDialogOpen = false">取消</Button>
        <Button type="submit" form="contract-change-form" :loading="changeSubmitting">提交审批</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <Dialog v-if="!readonly && contractInfo" :open="revokeDialogOpen" @update:open="value => { if (!revokeSubmitting) revokeDialogOpen = value }">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}">
      <DialogHeader>
        <DialogTitle>申请撤销合同</DialogTitle>
        <DialogDescription>审批通过后合同状态将变更为「已撤销」，未回款计划自动失效，关联商机将解锁输单或重签。</DialogDescription>
      </DialogHeader>
      <form id="contract-revoke-form" class="grid gap-4" @submit.prevent="submitContractRevoke">
        <div class="rounded-md bg-muted/40 p-3 text-sm space-y-1.5">
          <div class="flex justify-between"><span>合同编号</span><strong>{{ contractInfo.contract_number }}</strong></div>
          <div class="flex justify-between"><span>关联商机</span><strong>{{ formatText(contractInfo.opportunity_info?.opportunity_name) }}</strong></div>
          <div class="flex justify-between"><span>合同金额</span><strong>{{ formatCurrencyValue(contractInfo.total_amount) }}</strong></div>
          <div class="pt-1.5 mt-1.5 border-t border-border grid grid-cols-2 gap-2 text-muted-foreground">
            <span>已回款记录：{{ contractInfo.revoke_fulfillment_snapshot?.payment_record_count ?? 0 }} 笔</span>
            <span>开票申请：{{ contractInfo.revoke_fulfillment_snapshot?.invoice_count ?? 0 }} 条</span>
            <span>License 申请：{{ contractInfo.revoke_fulfillment_snapshot?.license_count ?? 0 }} 条</span>
            <span>未回款计划：{{ contractInfo.revoke_fulfillment_snapshot?.pending_payment_plan_count ?? 0 }} 期（通过后失效）</span>
          </div>
        </div>
        <TextareaField
          id="contract-revoke-reason"
          :model-value="revokeReason"
          label="撤销原因"
          placeholder="请填写撤销合同的具体原因，例如客户取消采购或需重新签约..."
          required
          :disabled="revokeSubmitting"
          @update:model-value="revokeReason = String($event ?? '')"
        />
        <FileAttachment
          :files="revokeFile === undefined ? [] : [{ id: revokeFile.name, name: revokeFile.name, size: revokeFile.size, mimeType: revokeFile.type }]"
          mode="manage"
          title="凭证附件（可选，支持 PDF / DOCX）"
          accept=".pdf,.docx"
          :max-size-mb="10"
          :disabled="revokeSubmitting"
          :allow-preview="false"
          :allow-download="false"
          @upload="files => { revokeFile = files[0] }"
          @remove="revokeFile = undefined"
          @error="revokeFormError = $event"
        />
        <p v-if="revokeFormError" class="text-sm text-tone-danger" role="alert">{{ revokeFormError }}</p>
      </form>
      <DialogFooter>
        <Button type="button" variant="outline" :disabled="revokeSubmitting" @click="revokeDialogOpen = false">取消</Button>
        <Button type="submit" form="contract-revoke-form" variant="destructive" :loading="revokeSubmitting" data-testid="submit-contract-revoke-btn">提交审批</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <ContractFormDialog v-bind="elevated ? { elevated: true } : {}"
    v-if="contractInfo && !readonly"
    v-model:open="editDialogOpen"
    :customer-id="contractInfo.customer_id"
    :contract="contractInfo"
    @success="handleEditSuccess"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.contract-detail-content {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: hsl(var(--card));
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

// 错误 / 空态：普通 div 承载，桌面沿用白卡外观
.contract-state-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: $space-3;
  min-height: 280px;
  padding: $space-6;
  overflow: hidden;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
}

.contract-history-time {
  display: flex;
  flex-direction: column;
}

.footer-actions {
  display: flex;
  flex-direction: row;
  justify-content: flex-end;
  gap: $space-2;
  flex-wrap: wrap;
}

.contract-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .contract-detail-content {
    background: hsl(var(--background));
  }

  .contract-mobile-hero {
    display: flex;
  }

  .contract-detail-content__body {
    padding: var(--mobile-body-top) var(--mobile-page-x) calc(var(--mobile-body-bottom) + var(--safe-bottom));
    gap: var(--mobile-section-gap);
    min-height: auto;
    background: hsl(var(--background));
    max-width: 100%;
    overflow-x: hidden;

    > * + * {
      margin-top: 0;
    }
  }

  .contract-state-card,
  .contract-mobile-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .contract-mobile-card--state {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: $space-3;
    min-height: 280px;
    padding: $space-6;
  }

  .footer-actions {
    position: sticky;
    bottom: 0;
    z-index: 10;
    padding: 10px 16px calc(10px + var(--safe-bottom));
    background: hsl(var(--card));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: wrap;
    justify-content: stretch;
    gap: 10px;

    > div {
      width: 100%;
      margin-right: 0;
      align-items: stretch;
    }

    :deep(button) {
      flex: 1 1 0;
      min-height: var(--touch-target);
    }
  }
}
</style>
