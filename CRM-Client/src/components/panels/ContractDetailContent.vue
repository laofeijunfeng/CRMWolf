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
  FileDiff,
  FileText,
  Handshake,
  Hash,
  KeyRound,
  ListChecks,
  MoreHorizontal,
  Paperclip,
  ReceiptText,
  RefreshCw,
  Sparkles,
  User,
  Users,
  Wallet
} from 'lucide-vue-next'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRowList,
  DetailSheetAddMenu,
  DetailSheetField,
  DetailSheetFieldGrid,
  DetailRecordMeta,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  EventRow,
  FileRow,
  MobileDetailBar,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem
} from '@/components/ui/detail-sheet'
import EntityCollaborationTodosGroup from '@/components/todo/EntityCollaborationTodosGroup.vue'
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
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ContractFormDialog from '@/components/dialogs/ContractFormDialog.vue'
import EntityDiscussionSection from '@/components/discussions/EntityDiscussionSection.vue'
import DiscussionInboxTrigger from '@/components/discussions/DiscussionInboxTrigger.vue'
import CollaborationNoteCard from '@/components/notes/CollaborationNoteCard.vue'
import { collaborationNoteApi, type CollaborationNoteResponse } from '@/api/collaborationNote'
import { DataViewStatePanel, FieldHelpTip, FileAttachment, InputField, PersonAvatar, RefreshProgressBar, TextareaField } from '@/components/crmwolf'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { toDealJourneyLink, type DealJourneyLink } from '@/components/panels/journeyLink'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { askAssistantRoute, stashContextRecord } from '@/components/agent/askAssistantRoute'
import contractApi, {
  type ContractChangeResponse,
  type ContractResponse,
  type ContractRevokeResponse,
  type ContractStatus,
  type LicenseType
} from '@/api/contract'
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
import { daysUntil, formatCurrency as formatCurrencyValue } from '@/utils/format'
import { getStatusPresentation } from '@/utils/statusPresentation'

// ==================== Props & Emits ====================
interface Props {
  elevated?: boolean
  contractId: number
  embedded?: boolean
  showBreadcrumb?: boolean
  canApprove?: boolean
  /** 只读查看（审批下钻）：隐藏全部变更/导航动作与审批组件 */
  readonly?: boolean
  /** 从业务旅程打开时传 true：抬头右侧不再放「所属旅程 ›」（路径里已有旅程） */
  hideJourneyLink?: boolean
  /** 并排右栏开着时传 true：目录（这份合同）不带底栏 */
  hideFooter?: boolean
  /** 深链定位的内部讨论 ID */
  targetDiscussionId?: string | null | undefined
  /** 右栏正在查看所属旅程的大单协作笔记时高亮左栏卡片 */
  noteActiveInSplit?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  showBreadcrumb: true,
  canApprove: false,
  readonly: false,
  hideJourneyLink: false,
  hideFooter: false,
  targetDiscussionId: null,
  noteActiveInSplit: false,
})

const emit = defineEmits<{
  'back': []
  'close': []
  'approve': [contractId: number]
  'reject': [contractId: number]
  'view-journey': [link: DealJourneyLink]
  'refresh': []
  'open-note': [note: CollaborationNoteResponse | null]
}>()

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
const dealNote = ref<CollaborationNoteResponse | null>(null)
const dealNoteLoading = ref(false)
const dealNoteError = ref<string | null>(null)
let dealNoteRequestId = 0

const loadDealNote = async (contractId: number): Promise<void> => {
  const reqId = ++dealNoteRequestId
  dealNoteLoading.value = true
  dealNoteError.value = null
  try {
    const resp = await collaborationNoteApi.get({
      entityType: 'CONTRACT',
      entityId: String(contractId),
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

/** 带着当前合同进助手；合同只有数字 id，地址栏里转成字符串。 */
const askAssistant = (): void => {
  const contract = contractInfo.value
  if (contract === null) return
  stashContextRecord({ kind: 'contract', id: String(contract.id), name: contract.contract_name })
  void router.push(askAssistantRoute({ kind: 'contract', id: String(contract.id) }))
}

const closedContractStatuses: readonly ContractStatus[] = [
  'EXPIRED',
  'TERMINATED',
  'REVOKED'
]

const currentUserId = computed<string>(() => {
  const id = userInfo.value?.id
  return id === undefined || id === null ? '' : String(id)
})

/**
 * 协作成员只读 (CRM-302)：能打开这份合同、没有「查看所有合同」、也不是负责人，
 * 那就只能是合同所属客户的协作成员：不出现编辑 / 提交 / 撤回 / 申请变更 / 申请撤销，也不带合同进助手。
 */
const contractReadOnlyByMembership = computed<boolean>(() => {
  const contract = contractInfo.value
  return contract !== null && !permissionStore.hasAnyPermission(['contract:view:all']) && contract.owner_id !== currentUserId.value
})

const canEditContract = computed<boolean>(() => {
  const contract = contractInfo.value
  if (contractReadOnlyByMembership.value) return false
  if (contract?.status !== 'DRAFT') return false
  if (permissionStore.canEditAll('contract')) return true
  return permissionStore.canEditOwn('contract') && contract.creator_id === currentUserId.value
})

const contractEntityType = 'CONTRACT' as const

const isSubmitterGeneric = computed<boolean>(() => {
  return !contractReadOnlyByMembership.value && contractInfo.value?.creator_id === currentUserId.value
})

const canApproveGeneric = computed<boolean>(() => {
  return contractInfo.value?.status === 'PENDING_REVIEW' && props.canApprove
})

const isRevoked = computed<boolean>(() => contractInfo.value?.status === 'REVOKED')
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
/** 协作成员只读时不认提交人身份：变更 / 撤销审批卡不给「撤回审批」 */
const isContractChangeSubmitter = computed<boolean>(() =>
  !contractReadOnlyByMembership.value && pendingContractChange.value?.creator_id === currentUserId.value
)
const isContractRevokeSubmitter = computed<boolean>(() =>
  !contractReadOnlyByMembership.value && pendingContractRevoke.value?.creator_id === currentUserId.value
)
const revokeHistory = computed<ContractRevokeResponse[]>(() => {
  const history = contractInfo.value?.revoke_history ?? []
  return [...history].sort((left, right) => {
    const timeDifference = Date.parse(right.created_time) - Date.parse(left.created_time)
    return timeDifference !== 0 ? timeDifference : right.id - left.id
  })
})

const showContractChangeEntry = computed<boolean>(() => {
  const contract = contractInfo.value
  return !props.readonly && !contractReadOnlyByMembership.value && contract !== null &&
    contract.approval_phase === 'approved' &&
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
  return !props.readonly && !contractReadOnlyByMembership.value && contract !== null &&
    contract.approval_phase === 'approved' &&
    contract.status !== 'TERMINATED' && contract.status !== 'REVOKED' &&
    (contract.creator_id === currentUserId.value || contract.owner_id === currentUserId.value)
})
const canRequestContractRevoke = computed<boolean>(() => {
  return showContractRevokeEntry.value &&
    pendingContractRevoke.value === null &&
    contractInfo.value?.can_request_revoke === true
})
const revokeDisabledMessage = computed<string>(() => {
  if (pendingContractRevoke.value !== null) {
    return '已有一条撤销申请在审批中，审批结束前不能再次发起'
  }
  return contractInfo.value?.revoke_disabled_reason ?? ''
})

const hasContractFooterActions = computed<boolean>(() => canRequestContractChange.value || canRequestContractRevoke.value || canEditContract.value)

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
    void loadDealNote(data.id)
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
  loading.value = false
  contractInfo.value = null
  dealNote.value = null
  dealNoteError.value = null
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

/** 路径第一段用的合同名；宿主在它为空时回落到类型名 */
const title = computed<string>(() => contractInfo.value?.contract_name?.trim() ?? '')

/** 抽屉级动作由宿主放在关闭行行尾（手机仍在移动顶栏）：带着当前合同进助手 */
const canAskAssistant = computed<boolean>(() =>
  !props.readonly && contractInfo.value !== null && !contractReadOnlyByMembership.value
)

defineExpose({
  refresh: refreshCurrentContract,
  title,
  askAssistant,
  canAskAssistant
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

/** 有效期：生效日期 至 到期日期；只有一端有值时写明是哪一端 */
const formatValidityRange = (start: string | null, end: string | null): string => {
  const startText = formatDate(start)
  const endText = formatDate(end)
  if (startText === '-') return endText === '-' ? '-' : `至 ${endText}`
  return endText === '-' ? `${startText} 起` : `${startText} 至 ${endText}`
}

/** 距本地零点的整天数；今天为 0 */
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
/** 顶栏事实行（v2）：编号（等宽，可复制）· 客户；交易主体与签订日期在「合同信息」 */
const contractFacts = computed<string[]>(() => {
  const customerName = contractInfo.value?.customer_info?.account_name?.trim()
  return customerName !== undefined && customerName !== '' ? [customerName] : []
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

/** 信息条（v2 图 76）：回款 / 开票 / 审批 / 有效期；合同金额已是抬头关键数字，不重复 */
const contractInfoItems = computed<DetailInfoItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  const items: DetailInfoItem[] = []
  const snapshot = contract.financial_snapshot
  if (snapshot !== undefined && snapshot !== null) {
    const total = Number.parseFloat(contract.total_amount)
    const ratio = (amount: string): number => {
      const value = Number.parseFloat(amount)
      return Number.isFinite(total) && total > 0 && Number.isFinite(value) ? Math.min(100, Math.round((value / total) * 100)) : 0
    }
    const paidRatio = ratio(snapshot.paid_amount)
    items.push(
      { key: 'paid_amount', label: '回款', value: formatCurrencyValue(snapshot.paid_amount), progress: paidRatio, sub: `已回 ${paidRatio}%` },
      { key: 'invoiced_amount', label: '开票', value: formatCurrencyValue(snapshot.invoiced_amount), sub: `已开 ${ratio(snapshot.invoiced_amount)}%` }
    )
  }
  const phase = contract.approval_phase ?? null
  items.push({
    key: 'approval',
    label: '审批',
    value: phase === null ? '-' : getStatusPresentation('approvalPhase', phase).label,
    sub: phase === 'approved' && contract.signing_date !== null && contract.signing_date !== '' ? `签约 ${formatDate(contract.signing_date)}` : undefined
  })
  const validity = contractValidityItem(contract)
  if (validity !== null) items.push(validity)
  return items
})

/** 合同信息字段网格（v2）：短字段在前排满 4 列，长值（日期区间 / 名称）独占一行 */
const contractFieldItems = computed<SpecTableItem[]>(() => {
  const contract = contractInfo.value
  if (contract === null) return []
  return [
    { key: 'contract_type', label: '合同类型', value: getLicenseTypeText(contract.license_type) },
    { key: 'total_amount', label: '金额', value: formatCurrencyValue(contract.total_amount) },
    { key: 'signing_date', label: '签订日期', value: formatDate(contract.signing_date) },
    { key: 'owner', label: '负责销售' },
    // 合同没有付款方式字段：按设计保留这一格，值为 -
    { key: 'payment_method', label: '付款方式' },
    { key: 'user_count', label: '采购用户数', value: formatUserCount(contract.user_count) },
    { key: 'contact_name', label: '签约人', value: formatText(contract.contact_info?.name) },
    { key: 'validity', label: '有效期', value: formatValidityRange(contract.effective_date, contract.expiry_date), wide: true },
    { key: 'trade_party', label: '交易主体', value: displayTradePartyName.value, wide: true },
    { key: 'opportunity_name', label: '商机名称', value: formatText(contract.opportunity_info?.opportunity_name), wide: true }
  ]
})

/** 抬头「所属旅程」：没有旅程、或旅程的客户不可见时为 null，不渲染链接 */
const journeyLink = computed(() => (contractInfo.value === null ? null : toDealJourneyLink(contractInfo.value)))

const showChangeApproval = computed<boolean>(() => !props.readonly && pendingContractChange.value !== null)
const showRevokeApproval = computed<boolean>(() => !props.readonly && pendingContractRevoke.value !== null)

// ==================== Watch ====================
watch(
  (): number => props.contractId,
  (contractId): void => {
    resetState()
    void fetchContractDetail(contractId)
  },
  { immediate: true }
)

onBeforeUnmount((): void => {
  activeRequestId.value += 1
  changeRequestId.value += 1
  revokeRequestId.value += 1
  revokeContractFilePreviewUrl()
})
const contractTodosGroupRef = ref<{ refresh: () => Promise<void>; openMobileCreate: () => void } | null>(null)
const contractMobileAddItems = computed<DetailSheetAddMenuItem[]>(() => [
  { id: 'collaboration-todo', label: '协作待办', icon: ListChecks, featured: true, tone: 'info', visible: !props.readonly },
])
function handleContractMobileAddSelect(id: string): void {
  if (id === 'collaboration-todo') contractTodosGroupRef.value?.openMobileCreate()
}
</script>

<template>
  <div class="contract-detail-content" :class="{ 'flex-1 min-h-0': readonly }">
    <MobileDetailBar
      v-if="!readonly && !embedded"
      title="合同详情"
      @back="embedded ? emit('back') : closeSheet()"
    >
      <template #right>
        <DiscussionInboxTrigger variant="mobile-bar" />
        <Button
          v-if="contractInfo && !contractReadOnlyByMembership"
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
        <DetailSheetAddMenu
          v-if="!readonly"
          :items="contractMobileAddItems"
          @select="handleContractMobileAddSelect"
        />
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
        <template v-if="contractInfo" #facts>
          <span v-if="contractInfo.contract_number" class="contents">
            <CopyableText :value="contractInfo.contract_number" label="合同编号" />
          </span>
          <span v-for="fact in contractFacts" :key="fact">{{ fact }}</span>
        </template>
        <template v-if="journeyLink !== null && !readonly && !hideJourneyLink" #journey>
          <Button
            type="button"
            variant="link"
            class="px-0"
            :aria-label="`所属旅程 ${journeyLink.journeyName}`.trim()"
            data-testid="contract-journey-link"
            @click="emit('view-journey', journeyLink)"
          >
            所属旅程 ›
          </Button>
        </template>
        <template v-if="contractInfo" #kpi>
          <div class="amount-summary flex shrink-0 flex-col items-end gap-space-2">
            <!-- 关键数字：32/650 前景色（图 76）；已撤销时划线置灰 -->
            <DetailSheetKpiBox
              label="合同总金额"
              :value="formatCurrencyValue(contractInfo.total_amount)"
              :class="isRevoked ? 'line-through text-muted-foreground' : undefined"
            />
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
      <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，抬头与信息条之间不留空 -->
      <RefreshProgressBar :active="loading && Boolean(contractInfo)" label="正在刷新合同详情…" />
      <div class="contract-detail-content__body relative flex h-full flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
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
                <RefreshCw class="size-icon-sm" aria-hidden="true" />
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
                  {{ formatCurrencyValue(contractInfo.total_amount) }}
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

          <EntityCollaborationTodosGroup
            v-if="isMobile && contractInfo"
            ref="contractTodosGroupRef"
            entity-type="CONTRACT"
            :entity-id="contractInfo.id"
            :entity-label="contractInfo.contract_number || contractInfo.contract_name"
            :readonly="readonly"
            @changed="emit('refresh')"
          />
          <!-- 移动端属性卡（桌面由顶栏、信息条与档案分组承担） -->
          <MobileAttributeCard
            v-if="isMobile"
            title="基本信息"
            :tiles="contractMobileTiles"
            :items="contractMobileItems"
            :audit="contractMobileAudit"
          />

          <!-- 桌面纸面骨架：信息条 + 单栏分组 -->
          <template v-if="!isMobile">
            <DetailInfoStrip :items="contractInfoItems" />

            <div class="flex min-w-0 flex-col">
              <!-- 合同信息：字段网格，长值（交易主体 / 商机名称）独占一行 -->
              <DetailGroup title="合同信息" :icon="FileText" tone="neutral" data-testid="contract-info-fields">
                <DetailFieldTable :items="contractFieldItems">
                  <template #value-owner>
                    <PersonAvatar
                      :name="contractInfo.owner_info?.name"
                      :avatar-url="contractInfo.owner_info?.avatar_url"
                      :seed="contractInfo.owner_info?.id"
                    />
                  </template>
                </DetailFieldTable>
              </DetailGroup>

              <!-- 大单协作笔记（CRM-325：来自所属旅程，合同抽屉严格只读） -->
              <CollaborationNoteCard
                :note="dealNote"
                :loading="dealNoteLoading"
                :error="dealNoteError"
                :active-in-split="noteActiveInSplit"
                force-readonly
                scope-hint="contract"
                @open="emit('open-note', dealNote)"
                @retry="contractInfo && loadDealNote(contractInfo.id)"
              />

              <!-- 协作待办（CRM-319：原地新建/勾选，跨角色防死链，不绕过审批改合同状态） -->
              <EntityCollaborationTodosGroup
                ref="contractTodosGroupRef"
                entity-type="CONTRACT"
                :entity-id="contractInfo.id"
                :entity-label="contractInfo.contract_number || contractInfo.contract_name"
                :readonly="readonly"
                @changed="emit('refresh')"
              />

              <!-- 合同内部讨论：客户协作成员仍可阅读并参与讨论；仅审批下钻 readonly 时只读 -->
              <EntityDiscussionSection
                entity-type="CONTRACT"
                :entity-id="String(contractInfo.id)"
                :target-discussion-id="targetDiscussionId"
                :readonly="readonly"
              />

              <!-- 审批进度：复用审批中心同款通用审批组件；只读下钻不挂载，避免覆盖审批中心详情状态 -->
              <DetailGroup v-if="!readonly" title="审批进度" :icon="ListChecks" tone="info">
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
              </DetailGroup>

              <!-- 合同变更审批：进行中的审批 + 历史记录 -->
              <DetailGroup
                v-if="showChangeApproval || changeHistory.length > 0"
                :title="showChangeApproval ? '合同变更审批' : '合同变更记录'"
                :icon="FileDiff"
                tone="info"
                :count="changeHistory.length > 0 ? changeHistory.length : undefined"
              >
                <template v-if="showChangeApproval && pendingContractChange !== null">
                  <p class="text-body text-muted-foreground tabular-nums">当前合同保持 {{ formatCurrencyValue(contractInfo.total_amount) }}，审批通过前不会生效。</p>
                  <ApprovalProcessGeneric
                    :entity-type="contractChangeEntityType"
                    :entity-id="pendingContractChange.id"
                    title="合同变更审批"
                    :is-submitter="isContractChangeSubmitter"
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
                            <Button type="button" variant="ghost" size="icon-sm" :aria-label="`下载${item.attachment_name}`" @click="downloadContractChangeAttachment(item)">
                              <Download class="size-icon-sm" aria-hidden="true" />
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
                :icon="Ban"
                tone="info"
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
                        <Download class="size-icon-sm" aria-hidden="true" />
                        {{ pendingContractRevoke.attachment_name }}
                      </Button>
                    </div>
                  </div>
                  <ApprovalProcessGeneric
                    :entity-type="contractRevokeEntityType"
                    :entity-id="pendingContractRevoke.id"
                    title="合同撤销审批"
                    :is-submitter="isContractRevokeSubmitter"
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
                            <Button type="button" variant="ghost" size="icon-sm" :aria-label="`下载${item.attachment_name}`" @click="downloadContractRevokeAttachment(item)">
                              <Download class="size-icon-sm" aria-hidden="true" />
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
              <DetailGroup v-if="hasContractFile" title="附件" :icon="Paperclip" tone="neutral" :count="contractFiles.length">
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
                      size="icon-sm"
                      :aria-label="`预览${file.name}`"
                      @click="openContractFilePreview(file)"
                    >
                      <Eye class="size-icon-sm" aria-hidden="true" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      :aria-label="`下载${file.name}`"
                      @click="handleDownloadContractFile(file)"
                    >
                      <Download class="size-icon-sm" aria-hidden="true" />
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

              <!-- 档案：谁创建、什么时候——字段表底下一行，不再单独成组 -->
              <DetailRecordMeta v-if="contractInfo">
                <span class="record-meta__who">
                  <PersonAvatar
                    :name="contractInfo.creator_info?.name"
                    :avatar-url="contractInfo.creator_info?.avatar_url"
                    :seed="contractInfo.creator_info?.id"
                  />
                </span>
                <span>创建 · {{ formatDateTime(contractInfo.created_time) }}</span>
                <span class="record-meta__sep" aria-hidden="true">·</span>
                <span>最后修改 {{ formatDateTime(contractInfo.last_modified_time) }}</span>
              </DetailRecordMeta>
            </div>
          </template>

          <!-- 移动端：分组卡皮肤与交互保持不变 -->
          <template v-else>
            <CollaborationNoteCard
              compact-mobile
              :note="dealNote"
              :loading="dealNoteLoading"
              :error="dealNoteError"
              force-readonly
              scope-hint="contract"
              @open="emit('open-note', dealNote)"
              @retry="contractInfo && loadDealNote(contractInfo.id)"
            />
            <section class="contract-mobile-card px-space-4 pb-space-4">
              <EntityDiscussionSection
                entity-type="CONTRACT"
                :entity-id="String(contractInfo.id)"
                :target-discussion-id="targetDiscussionId"
                :readonly="readonly"
              />
            </section>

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
                  empty-text="还没有合同附件"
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
                  :is-submitter="isContractChangeSubmitter"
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
                      <Download class="size-icon-sm" aria-hidden="true" />
                      {{ pendingContractRevoke.attachment_name }}
                    </Button>
                  </div>
                </div>
                <ApprovalProcessGeneric
                  :entity-type="contractRevokeEntityType"
                  :entity-id="pendingContractRevoke.id"
                  title="合同撤销审批"
                  :is-submitter="isContractRevokeSubmitter"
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
      v-if="!readonly && !hideFooter && hasContractFooterActions"
      class="px-space-6 py-space-4 border-t border-hairline footer-actions mobile-detail-sheet-footer"
    >
      <div v-if="canRequestContractChange || canRequestContractRevoke" class="mr-auto flex flex-wrap items-center gap-space-2">
        <Button
          v-if="canRequestContractChange"
          type="button"
          @click="openContractChangeDialog"
        >
          申请变更
        </Button>
        <Button
          v-if="canRequestContractRevoke"
          type="button"
          class="max-sm:hidden"
          variant="outline-danger"
          data-testid="request-contract-revoke-btn"
          @click="openContractRevokeDialog"
        >
          申请撤销
        </Button>
      </div>
      <Button
        v-if="canEditContract"
        type="button"
        variant="outline"
        @click="handleEditContract"
      >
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
          empty-text="点击上传补充附件"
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
          empty-text="点击上传凭证附件"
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
