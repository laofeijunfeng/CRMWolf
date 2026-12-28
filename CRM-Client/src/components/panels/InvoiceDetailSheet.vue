<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { useRouter } from 'vue-router'
import {
  Building2,
  Calendar,
  CreditCard,
  Download,
  Eye,
  FileText,
  FolderOpen,
  Hash,
  Key,
  Layers,
  ListChecks,
  Loader2,
  MapPin,
  MoreHorizontal,
  Package,
  Phone,
  RefreshCw,
  RotateCcw,
  ReceiptText,
  Stamp,
  StickyNote,
  Trash2,
  User,
  UserCheck,
  Wallet,
} from 'lucide-vue-next'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRowList,
  DetailRecordMeta,
  DetailSheetAddMenu,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  DetailSheetSurface,
  DetailSplitSheet,
  FileRow,
  MobileDetailBar,
  PlanRow,
  SpecTable,
  type DetailInfoItem,
  type DetailSheetAddMenuItem,
  type SpecTableItem,
} from '@/components/ui/detail-sheet'
import EntityCollaborationTodosGroup from '@/components/todo/EntityCollaborationTodosGroup.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ScrollArea } from '@/components/ui/scroll-area'
import { AmountText, DataViewStatePanel, FileAttachment, PersonAvatar, RefreshProgressBar } from '@/components/crmwolf'
import FilePreviewDialog from '@/components/crmwolf/FilePreviewDialog.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ApprovalSourceFooter from '@/components/ApprovalSourceFooter.vue'
import ApprovalSourceHeader from '@/components/ApprovalSourceHeader.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useDetailSplitFocus, stackSplitShape, type SplitFocusHost } from '@/composables/useDetailSplitFocus'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import InvoiceMarkIssuedDialog from '@/components/dialogs/InvoiceMarkIssuedDialog.vue'
import InvoiceTypeSegmentedControl from '@/components/invoice/InvoiceTypeSegmentedControl.vue'
import { toDealJourneyLink, type DealJourneyLink } from '@/components/panels/journeyLink'
import { dealJourneyRoute } from '@/utils/customerRoutes'
import invoiceApi, {
  type InvoiceApplicationResponse,
  type InvoiceRedOffsetResponse,
  type InvoiceReissueApplicationCreate,
  type InvoiceReissueApplicationResponse,
  type InvoiceType,
  type TitleType,
} from '@/api/invoice'
import approvalGenericApi from '@/api/approvalGeneric'
import {
  createInvoiceFileObjectUrl,
  createInvoiceRedOffsetFileObjectUrl,
  createInvoiceReissueFileObjectUrl,
  downloadInvoiceFile as downloadInvoiceFileApi,
  downloadInvoiceRedOffsetFile,
  downloadInvoiceReissueFile,
} from '@/api/fileUpload'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import { getFileIcon, getFilePreviewKind } from '@/components/crmwolf/filePreview'
import type { ApprovalSourceContext } from '@/types/approvalSource'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { reportRecentViewSilently } from '@/stores/globalSearch'
import { confirmDialog, confirmDiscardChanges } from '@/utils/confirmDialog'
import { handleApiError } from '@/utils/errorHandler'
import { buildInvoiceDownloadFileName } from '@/utils/invoiceFileName'
import { formatCurrency } from '@/utils/format'
import { copyToClipboard } from '@/utils/clipboard'
import { getStatusPresentation } from '@/utils/statusPresentation'
import {
  buildInvoiceTitleBillingFields,
  formatInvoiceTitleCopy,
  type ApprovalInvoiceBillingField,
  type InvoiceTitleLike,
} from '@/utils/approvalInvoiceBilling'
import {
  buildReissueTimeline,
  canCreateAnotherReissue,
  canReviseReissue,
  isOriginalBlueInvoiceBlocked,
  latestCompletedReissue,
  originalBlueFileName,
  reissuePrefill,
  type ReissueTimelineCard,
} from '@/utils/invoiceReissueTimeline'
import { logger } from '@/utils/logger'

interface Props {
  invoiceId: number | null
  visible: boolean
  autoEditReissueId?: number | null
  elevated?: boolean
  embedded?: boolean
  /** 从审批详情下钻时传入：只读查看，隐藏所有操作与审批组件 */
  sourceApproval?: ApprovalSourceContext | null
  /** 从业务旅程打开时传 true：抬头右侧不再放「所属旅程 ›」（路径里已有旅程） */
  hideJourneyLink?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  autoEditReissueId: null,
  embedded: false,
  sourceApproval: null,
})

const emit = defineEmits<{
  'update:visible': [value: boolean]
  refresh: []
  back: []
}>()

const isSourceMode = computed<boolean>(() => props.sourceApproval !== null)

const permissionStore = usePermissionStore()
const userStore = useUserStore()
const isMobile = useMobileViewport()
const MAX_INVOICE_FILE_SIZE_MB = 10

const loading = ref<boolean>(false)
const errorMessage = ref<string>('')
const loadError = ref<FeedbackError | null>(null)
const invoiceInfo = ref<InvoiceApplicationResponse | null>(null)
const activeRequestId = ref<number>(0)
const editDialogOpen = ref<boolean>(false)
const markIssuedDialogOpen = ref<boolean>(false)
const reissueDialogOpen = ref<boolean>(false)
const completeReissueDialogOpen = ref<boolean>(false)
const redOffsetDialogOpen = ref<boolean>(false)
const creatingReissue = ref<boolean>(false)
const completingReissue = ref<boolean>(false)
const redOffsetting = ref<boolean>(false)
const deleting = ref<boolean>(false)
const invoiceFilePreviewUrl = ref<string>('')
const invoiceFilePreviewLoading = ref<boolean>(false)
const persistedFilePreviewUrls = ref<Record<string, string>>({})
const persistedFilePreviewStates = ref<Record<string, 'processing' | 'done' | 'error'>>({})
const completeReissueRedFileUrl = ref<string>('')
const completeReissueNewFileUrl = ref<string>('')
const redOffsetFileUrl = ref<string>('')
const completeReissueRedFileError = ref<string>('')
const completeReissueNewFileError = ref<string>('')
const redOffsetFileError = ref<string>('')
const redOffsetReasonError = ref<string>('')
const redOffsetNumberError = ref<string>('')
const redOffsetCloseGuardPending = ref<boolean>(false)
type ReissueFormState = Omit<
  InvoiceReissueApplicationCreate,
  'invoice_bank_name' | 'invoice_bank_account' | 'invoice_address' | 'invoice_phone'
> & {
  invoice_bank_name: string
  invoice_bank_account: string
  invoice_address: string
  invoice_phone: string
}
type ReissueFileKind = 'red' | 'new'

const reissueForm = ref<ReissueFormState>({
  reason: '',
  invoice_title_type: 'COMPANY',
  invoice_title_text: '',
  invoice_taxpayer_id: '',
  invoice_bank_name: '',
  invoice_bank_account: '',
  invoice_address: '',
  invoice_phone: '',
  invoice_amount: 0,
  invoice_type: 'VAT_NORMAL',
})
const editingReissueApplication = ref<InvoiceReissueApplicationResponse | null>(null)
const completingReissueApplication = ref<InvoiceReissueApplicationResponse | null>(null)
const handledAutoEditReissueId = ref<number | null>(null)
const completeReissueForm = ref<{
  red_invoice_number: string
  new_invoice_number: string
  red_file: File | null
  new_file: File | null
}>({
  red_invoice_number: '',
  new_invoice_number: '',
  red_file: null,
  new_file: null,
})
const redOffsetForm = ref<{
  red_invoice_number: string
  reason: string
  file: File | null
}>({
  red_invoice_number: '',
  reason: '',
  file: null,
})

const buildUploadFileItem = (file: File, url: string): FileAttachmentItem => ({
  id: file.name,
  name: file.name,
  size: file.size,
  mimeType: file.type,
  extension: getFileExtension(file.name),
  status: 'idle',
  ...(url.length > 0 ? { url } : {})
})

const completeReissueRedFileItems = computed<FileAttachmentItem[]>(() =>
  completeReissueForm.value.red_file === null
    ? []
    : [buildUploadFileItem(completeReissueForm.value.red_file, completeReissueRedFileUrl.value)]
)

const completeReissueNewFileItems = computed<FileAttachmentItem[]>(() =>
  completeReissueForm.value.new_file === null
    ? []
    : [buildUploadFileItem(completeReissueForm.value.new_file, completeReissueNewFileUrl.value)]
)

const redOffsetFileItems = computed<FileAttachmentItem[]>(() =>
  redOffsetForm.value.file === null
    ? []
    : [buildUploadFileItem(redOffsetForm.value.file, redOffsetFileUrl.value)]
)

const currentUserId = computed<string>(() => {
  const id = userStore.userInfo?.id
  return id === undefined || id === null ? '' : String(id)
})

const canEdit = computed<boolean>(() => {
  const invoice = invoiceInfo.value
  if (invoice === null) return false
  return (invoice.status === 'DRAFT' || invoice.status === 'REJECTED') &&
    invoice.applicant_id === currentUserId.value
})

const canDelete = computed<boolean>(() => {
  const invoice = invoiceInfo.value
  if (invoice === null) return false
  if (invoice.approval_phase === 'pending_review' || invoice.approval_phase === 'approved') return false
  return (invoice.status === 'DRAFT' || invoice.status === 'REJECTED') &&
    invoice.applicant_id === currentUserId.value
})

const canMarkIssued = computed<boolean>(() => {
  return invoiceInfo.value?.status === 'APPROVED' &&
    permissionStore.hasPermission('invoice:mark_issued')
})

const reissueTimeline = computed<ReissueTimelineCard[]>(() => {
  return buildReissueTimeline(invoiceInfo.value?.reissue_applications ?? [])
})

const canCreateReissue = computed<boolean>(() => {
  const invoice = invoiceInfo.value
  if (invoice === null) return false
  return canCreateAnotherReissue(invoice) && permissionStore.hasPermission('invoice_reissue:create')
})

const manualRedOffsets = computed<InvoiceRedOffsetResponse[]>(() => {
  return (invoiceInfo.value?.red_offsets ?? []).filter((item) => item.source_type === 'MANUAL' || item.reissue_application_id === null)
})

const canRedOffset = computed<boolean>(() => {
  const invoice = invoiceInfo.value
  if (invoice === null) return false
  return invoice.status === 'ISSUED' &&
    latestCompletedReissue(invoice.reissue_applications) === null &&
    manualRedOffsets.value.length === 0 &&
    invoice.invoice_effective_status !== 'RED_OFFSET' &&
    invoice.invoice_effective_status !== 'REISSUE_PENDING' &&
    invoice.invoice_effective_status !== 'REISSUED' &&
    permissionStore.hasPermission('invoice:mark_issued')
})

const reissueDialogTitle = computed<string>(() => {
  return editingReissueApplication.value === null ? '申请重开发票' : '修改并重新提交重开发票'
})

const reissueDialogDescription = computed<string>(() => {
  return editingReissueApplication.value === null
    ? '重开不会覆盖原发票，审批通过后由财务上传红字发票和新发票。'
    : '修改后会直接重新提交到审批流程。'
})

const isSubmitterGeneric = computed<boolean>(() => {
  return invoiceInfo.value?.applicant_id === currentUserId.value
})

const originalInvoiceBlocked = computed<boolean>(() => {
  const invoice = invoiceInfo.value
  return invoice !== null && isOriginalBlueInvoiceBlocked(invoice)
})

const invoiceFiles = computed<FileAttachmentItem[]>(() => {
  const invoice = invoiceInfo.value
  if (invoice?.invoice_file_path === undefined || invoice.invoice_file_path === null) return []

  const blocked = isOriginalBlueInvoiceBlocked(invoice)
  const file: FileAttachmentItem = {
    id: invoice.id,
    name: blocked ? originalBlueFileName(invoice.invoice_file_path) : getInvoiceFileName(invoice),
    extension: getFileExtension(invoice.invoice_file_path),
    status: invoiceFilePreviewLoading.value ? 'processing' : 'done',
  }

  if (!blocked && invoiceFilePreviewUrl.value.length > 0) {
    file.url = invoiceFilePreviewUrl.value
  }

  if (blocked) {
    file.description = '原蓝字发票已红冲，不能下载'
  } else if (invoice.invoice_number !== null && invoice.invoice_number.trim() !== '') {
    file.description = `发票号码：${invoice.invoice_number}`
  }

  return [file]
})

const invoiceFile = computed<FileAttachmentItem | null>(() => invoiceFiles.value[0] ?? null)

const invoiceFileDownloadable = computed<boolean>(() => {
  return invoiceFile.value !== null && !originalInvoiceBlocked.value
})

// 桌面端文件行（FileRow）共用一个预览弹窗；移动端仍由 FileAttachment 自带的预览弹窗承担
const desktopPreviewFile = ref<FileAttachmentItem | null>(null)
const desktopPreviewOpen = ref<boolean>(false)
let desktopPreviewDownload: ((file: FileAttachmentItem) => void) | null = null

const canPreviewFile = (file: FileAttachmentItem): boolean => {
  return (file.url ?? '') !== '' && getFilePreviewKind(file) !== 'unsupported'
}

const openDesktopPreview = (file: FileAttachmentItem, download: (file: FileAttachmentItem) => void): void => {
  desktopPreviewDownload = download
  desktopPreviewFile.value = file
  desktopPreviewOpen.value = true
}

const handleDesktopPreviewDownload = (file: FileAttachmentItem): void => {
  desktopPreviewDownload?.(file)
}

const getReissueInvoiceFiles = (card: ReissueTimelineCard): FileAttachmentItem[] => {
  const reissue = card.reissue
  const files: FileAttachmentItem[] = []

  if (reissue.red_invoice_file_path !== null && reissue.red_invoice_file_path.trim() !== '') {
    files.push({
      id: `reissue-${reissue.id}-red`,
      name: card.redFileName,
      extension: getFileExtension(reissue.red_invoice_file_path),
      status: persistedFilePreviewStates.value[`reissue-${reissue.id}-red`] ?? 'done',
      url: persistedFilePreviewUrls.value[`reissue-${reissue.id}-red`] ?? '',
      errorMessage: '预览加载失败，仍可下载文件',
      description: card.redCaption,
    })
  }

  if (reissue.new_invoice_file_path !== null && reissue.new_invoice_file_path.trim() !== '') {
    const newFile: FileAttachmentItem = {
      id: `reissue-${reissue.id}-new`,
      name: card.newFileName,
      extension: getFileExtension(reissue.new_invoice_file_path),
      status: persistedFilePreviewStates.value[`reissue-${reissue.id}-new`] ?? 'done',
      url: persistedFilePreviewUrls.value[`reissue-${reissue.id}-new`] ?? '',
      errorMessage: '预览加载失败，仍可下载文件',
      description: card.newCaption,
    }
    if (card.isCurrent) newFile.descriptionTone = 'success'
    files.push(newFile)
  }

  return files
}

const buildRedOffsetFileName = (redOffset: InvoiceRedOffsetResponse): string => {
  const extension = getFileExtension(redOffset.red_invoice_file_path)
  const suffix = extension === '' ? '' : `.${extension}`
  return `冲红记录-${redOffset.id}-红字发票${suffix}`
}

const getRedOffsetFiles = (redOffset: InvoiceRedOffsetResponse): FileAttachmentItem[] => {
  const file: FileAttachmentItem = {
    id: `red-offset-${redOffset.id}`,
    name: buildRedOffsetFileName(redOffset),
    extension: getFileExtension(redOffset.red_invoice_file_path),
    status: persistedFilePreviewStates.value[`red-offset-${redOffset.id}`] ?? 'done',
    url: persistedFilePreviewUrls.value[`red-offset-${redOffset.id}`] ?? '',
    errorMessage: '预览加载失败，仍可下载文件',
  }
  if (redOffset.red_invoice_number !== null && redOffset.red_invoice_number.trim() !== '') {
    file.description = `发票号码：${redOffset.red_invoice_number}`
  }
  return [file]
}

const revokeInvoiceFilePreviewUrl = (): void => {
  if (invoiceFilePreviewUrl.value.length === 0) return
  window.URL.revokeObjectURL(invoiceFilePreviewUrl.value)
  invoiceFilePreviewUrl.value = ''
}

const revokePersistedFilePreviewUrls = (): void => {
  for (const url of Object.values(persistedFilePreviewUrls.value)) {
    window.URL.revokeObjectURL(url)
  }
  persistedFilePreviewUrls.value = {}
  persistedFilePreviewStates.value = {}
}

const loadPersistedFilePreviewUrls = (
  invoice: InvoiceApplicationResponse,
  requestId: number,
): void => {
  const load = async (file: FileAttachmentItem, createUrl: () => Promise<string>): Promise<void> => {
    if (getFilePreviewKind(file) === 'unsupported') return
    const key = String(file.id)
    persistedFilePreviewStates.value[key] = 'processing'
    try {
      const url = await createUrl()
      if (requestId !== activeRequestId.value || invoiceInfo.value?.id !== invoice.id) {
        window.URL.revokeObjectURL(url)
        return
      }
      persistedFilePreviewUrls.value[String(file.id)] = url
      persistedFilePreviewStates.value[key] = 'done'
    } catch (error: unknown) {
      if (requestId !== activeRequestId.value || invoiceInfo.value?.id !== invoice.id) return
      persistedFilePreviewStates.value[key] = 'error'
      logger.error('[InvoiceDetailSheet]', '加载发票文件预览失败', { fileId: file.id, error })
    }
  }

  for (const card of buildReissueTimeline(invoice.reissue_applications)) {
    for (const file of getReissueInvoiceFiles(card)) {
      const kind: ReissueFileKind = String(file.id).endsWith('-red') ? 'red' : 'new'
      void load(file, () => createInvoiceReissueFileObjectUrl(card.reissue.id, kind))
    }
  }
  for (const redOffset of manualRedOffsets.value) {
    const file = getRedOffsetFiles(redOffset)[0]
    if (file !== undefined) void load(file, () => createInvoiceRedOffsetFileObjectUrl(redOffset.id))
  }
}

const revokeLocalFileUrl = (kind: 'complete-red' | 'complete-new' | 'red-offset'): void => {
  const urlMap = {
    'complete-red': completeReissueRedFileUrl,
    'complete-new': completeReissueNewFileUrl,
    'red-offset': redOffsetFileUrl,
  }
  const target = urlMap[kind]
  if (target.value.length === 0) return
  window.URL.revokeObjectURL(target.value)
  target.value = ''
}

const resetCompleteReissueUploadForm = (): void => {
  revokeLocalFileUrl('complete-red')
  revokeLocalFileUrl('complete-new')
  completeReissueForm.value = {
    red_invoice_number: '',
    new_invoice_number: '',
    red_file: null,
    new_file: null,
  }
  completeReissueRedFileError.value = ''
  completeReissueNewFileError.value = ''
}

const resetRedOffsetUploadForm = (): void => {
  revokeLocalFileUrl('red-offset')
  redOffsetForm.value = {
    red_invoice_number: '',
    reason: '',
    file: null,
  }
  redOffsetFileError.value = ''
  redOffsetReasonError.value = ''
  redOffsetNumberError.value = ''
}

const loadInvoiceFilePreviewUrl = async (
  invoice: InvoiceApplicationResponse,
  requestId: number,
): Promise<void> => {
  revokeInvoiceFilePreviewUrl()
  if (invoice.invoice_file_path === null || invoice.invoice_file_path.trim() === '') return
  if (isOriginalBlueInvoiceBlocked(invoice)) return

  invoiceFilePreviewLoading.value = true
  try {
    const objectUrl = await createInvoiceFileObjectUrl(invoice.id)
    if (requestId === activeRequestId.value && invoiceInfo.value?.id === invoice.id) {
      invoiceFilePreviewUrl.value = objectUrl
    } else {
      window.URL.revokeObjectURL(objectUrl)
    }
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '加载发票文件预览失败', { error })
  } finally {
    if (requestId === activeRequestId.value && invoiceInfo.value?.id === invoice.id) {
      invoiceFilePreviewLoading.value = false
    }
  }
}

const fetchInvoiceDetail = async (invoiceId: number): Promise<void> => {
  const requestId = activeRequestId.value + 1
  activeRequestId.value = requestId
  revokeInvoiceFilePreviewUrl()
  revokePersistedFilePreviewUrls()
  loading.value = true
  errorMessage.value = ''
  loadError.value = null
  invoiceInfo.value = null

  try {
    const data = await invoiceApi.getInvoiceApplication(invoiceId)
    if (requestId !== activeRequestId.value) return
    invoiceInfo.value = data
    openAutoEditReissueIfNeeded(data)
    void loadInvoiceFilePreviewUrl(data, requestId)
    loadPersistedFilePreviewUrls(data, requestId)
  } catch (error: unknown) {
    if (requestId !== activeRequestId.value) return
    logger.error('[InvoiceDetailSheet]', '获取发票申请详情失败', { error })
    if (isSourceMode.value) {
      const feedback = toFeedbackError(error, '发票申请')
      if (feedback.status === 403 || feedback.status === 404) {
        loadError.value = feedback
        return
      }
    }
    errorMessage.value = '发票申请加载失败，请稍后重试'
    handleApiError(error, '获取发票申请详情')
  } finally {
    if (requestId === activeRequestId.value) {
      loading.value = false
    }
  }
}

const resetState = (): void => {
  activeRequestId.value += 1
  revokeInvoiceFilePreviewUrl()
  revokePersistedFilePreviewUrls()
  invoiceFilePreviewLoading.value = false
  loading.value = false
  errorMessage.value = ''
  loadError.value = null
  invoiceInfo.value = null
  editDialogOpen.value = false
  markIssuedDialogOpen.value = false
  reissueDialogOpen.value = false
  completeReissueDialogOpen.value = false
  redOffsetDialogOpen.value = false
  creatingReissue.value = false
  completingReissue.value = false
  redOffsetting.value = false
  editingReissueApplication.value = null
  completingReissueApplication.value = null
  handledAutoEditReissueId.value = null
  deleting.value = false
  resetCompleteReissueUploadForm()
  resetRedOffsetUploadForm()
  desktopPreviewOpen.value = false
  desktopPreviewFile.value = null
  desktopPreviewDownload = null
}

const fillReissueFormFromInvoice = (invoice: InvoiceApplicationResponse): void => {
  reissueForm.value = {
    reason: '',
    ...reissuePrefill(invoice),
  }
}

const fillReissueFormFromReissue = (reissue: InvoiceReissueApplicationResponse): void => {
  reissueForm.value = {
    reason: reissue.reason,
    invoice_title_type: (reissue.invoice_title_type === 'PERSONAL' ? 'PERSONAL' : 'COMPANY') as TitleType,
    invoice_title_text: reissue.invoice_title_text,
    invoice_taxpayer_id: reissue.invoice_taxpayer_id,
    invoice_bank_name: reissue.invoice_bank_name ?? '',
    invoice_bank_account: reissue.invoice_bank_account ?? '',
    invoice_address: reissue.invoice_address ?? '',
    invoice_phone: reissue.invoice_phone ?? '',
    invoice_amount: Number(reissue.invoice_amount),
    invoice_type: reissue.invoice_type,
  }
}

const normalizeOptionalText = (value: string): string | null => {
  const trimmed = value.trim()
  return trimmed.length === 0 ? null : trimmed
}

const handleCreateReissue = (): void => {
  const invoice = invoiceInfo.value
  if (invoice === null) return
  editingReissueApplication.value = null
  fillReissueFormFromInvoice(invoice)
  reissueDialogOpen.value = true
}

const buildReissuePayload = (): InvoiceReissueApplicationCreate => ({
  ...reissueForm.value,
  reason: reissueForm.value.reason.trim(),
  invoice_title_text: reissueForm.value.invoice_title_text.trim(),
  invoice_taxpayer_id: reissueForm.value.invoice_taxpayer_id.trim(),
  invoice_bank_name: normalizeOptionalText(reissueForm.value.invoice_bank_name),
  invoice_bank_account: normalizeOptionalText(reissueForm.value.invoice_bank_account),
  invoice_address: normalizeOptionalText(reissueForm.value.invoice_address),
  invoice_phone: normalizeOptionalText(reissueForm.value.invoice_phone),
  invoice_amount: Number(reissueForm.value.invoice_amount),
})

const submitReissueApproval = async (
  reissue: InvoiceReissueApplicationResponse,
  actionText: string,
): Promise<void> => {
  try {
    const result = await approvalGenericApi.submitApproval('INVOICE_REISSUE', reissue.id)
    if (result.approval_id === 0 && result.status === 'APPROVED') {
      toast.success(`发票重开申请已${actionText}并自动批准`)
    } else {
      toast.success(`发票重开申请已${actionText}并提交审批`)
    }
  } catch (error: unknown) {
    handleApiError(error, '提交发票重开审批')
    toast.warning(`发票重开申请已${actionText}，但提交审批失败，请在发票详情页手动提交`)
  }
}

const handleEditReissue = (reissue: InvoiceReissueApplicationResponse): void => {
  if (reissue.applicant_id !== currentUserId.value) return
  if (!canReviseReissue(reissue, invoiceInfo.value?.reissue_applications ?? [])) return
  editingReissueApplication.value = reissue
  fillReissueFormFromReissue(reissue)
  reissueDialogOpen.value = true
}

const openAutoEditReissueIfNeeded = (invoice: InvoiceApplicationResponse): void => {
  if (isSourceMode.value) return
  const reissueId = props.autoEditReissueId
  if (reissueId === null || handledAutoEditReissueId.value === reissueId) return

  const reissue = invoice.reissue_applications.find((item) => item.id === reissueId)
  if (reissue === undefined) return

  handledAutoEditReissueId.value = reissueId
  handleEditReissue(reissue)
}

const handleSubmitReissue = async (): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice === null) return
  if (reissueForm.value.reason.trim().length === 0) {
    toast.warning('请输入重开原因')
    return
  }
  if (reissueForm.value.invoice_title_text.trim().length === 0) {
    toast.warning('请输入新开票抬头')
    return
  }
  if (reissueForm.value.invoice_taxpayer_id.trim().length === 0) {
    toast.warning('请输入新纳税人识别号')
    return
  }
  if (!Number.isFinite(Number(reissueForm.value.invoice_amount)) || Number(reissueForm.value.invoice_amount) <= 0) {
    toast.warning('请输入有效的新开票金额')
    return
  }
  if (reissueForm.value.invoice_type !== 'VAT_SPECIAL' && reissueForm.value.invoice_type !== 'VAT_NORMAL') {
    toast.warning('请选择新发票类型')
    return
  }

  creatingReissue.value = true
  try {
    const editingReissue = editingReissueApplication.value
    if (editingReissue === null) {
      const created = await invoiceApi.createInvoiceReissueApplication(invoice.id, buildReissuePayload())
      await submitReissueApproval(created, '创建')
      logger.info('[InvoiceDetailSheet]', '发票重开申请已创建', { reissue_id: created.id })
    } else {
      const updated = await invoiceApi.updateInvoiceReissueApplication(editingReissue.id, buildReissuePayload())
      await submitReissueApproval(updated, '更新')
      logger.info('[InvoiceDetailSheet]', '发票重开申请已更新并重新提交', { reissue_id: updated.id })
    }
    reissueDialogOpen.value = false
    editingReissueApplication.value = null
    await fetchInvoiceDetail(invoice.id)
    emit('refresh')
  } catch (error: unknown) {
    const actionText = editingReissueApplication.value === null ? '创建发票重开申请' : '更新发票重开申请'
    logger.error('[InvoiceDetailSheet]', `${actionText}失败`, { error })
    handleApiError(error, actionText)
  } finally {
    creatingReissue.value = false
  }
}

const handleOpenCompleteReissue = (reissue: InvoiceReissueApplicationResponse): void => {
  completingReissueApplication.value = reissue
  resetCompleteReissueUploadForm()
  completeReissueForm.value = {
    red_invoice_number: reissue.red_invoice_number ?? '',
    new_invoice_number: reissue.new_invoice_number ?? '',
    red_file: null,
    new_file: null,
  }
  completeReissueDialogOpen.value = true
}

const handleCompleteReissueDialogOpenChange = (open: boolean): void => {
  completeReissueDialogOpen.value = open
  if (!open) {
    completingReissueApplication.value = null
    resetCompleteReissueUploadForm()
  }
}

const setCompleteReissueFile = (fileKind: 'red' | 'new', file: File | null): void => {
  const urlKind = fileKind === 'red' ? 'complete-red' : 'complete-new'
  revokeLocalFileUrl(urlKind)
  if (fileKind === 'red') {
    completeReissueForm.value.red_file = file
    completeReissueRedFileError.value = ''
    completeReissueRedFileUrl.value = file === null ? '' : window.URL.createObjectURL(file)
  } else {
    completeReissueForm.value.new_file = file
    completeReissueNewFileError.value = ''
    completeReissueNewFileUrl.value = file === null ? '' : window.URL.createObjectURL(file)
  }
}

const handleCompleteReissueFileUpload = (fileKind: 'red' | 'new', files: File[]): void => {
  setCompleteReissueFile(fileKind, files[0] ?? null)
}

/** An invalid pick only reports the problem; the file already chosen stays until the user replaces or removes it. */
const handleCompleteReissueFileError = (fileKind: 'red' | 'new', message: string): void => {
  if (fileKind === 'red') {
    completeReissueRedFileError.value = message
  } else {
    completeReissueNewFileError.value = message
  }
}

const handleCompleteReissue = async (): Promise<void> => {
  const reissue = completingReissueApplication.value
  const invoice = invoiceInfo.value
  if (reissue === null || invoice === null) return

  const redNumber = completeReissueForm.value.red_invoice_number.trim()
  const newNumber = completeReissueForm.value.new_invoice_number.trim()
  if (completeReissueForm.value.red_file === null || completeReissueForm.value.new_file === null) {
    toast.warning('请上传红字发票和新发票文件')
    return
  }

  completingReissue.value = true
  try {
    await invoiceApi.completeInvoiceReissue(reissue.id, {
      red_file: completeReissueForm.value.red_file,
      new_file: completeReissueForm.value.new_file,
      red_invoice_number: redNumber,
      new_invoice_number: newNumber,
    })
    toast.success('发票重开已完成')
    handleCompleteReissueDialogOpenChange(false)
    await fetchInvoiceDetail(invoice.id)
    emit('refresh')
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '完成发票重开失败', { error })
    handleApiError(error, '完成发票重开')
  } finally {
    completingReissue.value = false
  }
}

const handleOpenRedOffset = (): void => {
  resetRedOffsetUploadForm()
  redOffsetDialogOpen.value = true
}

const hasRedOffsetFormChanges = computed<boolean>(() => {
  const form = redOffsetForm.value
  return form.reason.trim() !== '' || form.red_invoice_number.trim() !== '' || form.file !== null
})

const handleRedOffsetDialogOpenChange = async (open: boolean): Promise<void> => {
  if (open) {
    redOffsetDialogOpen.value = true
    return
  }

  if (redOffsetting.value || redOffsetCloseGuardPending.value) return

  if (!hasRedOffsetFormChanges.value) {
    redOffsetDialogOpen.value = false
    resetRedOffsetUploadForm()
    return
  }

  redOffsetCloseGuardPending.value = true
  try {
    const confirmed = await confirmDiscardChanges('close')
    if (confirmed) {
      redOffsetDialogOpen.value = false
      resetRedOffsetUploadForm()
    }
  } finally {
    redOffsetCloseGuardPending.value = false
  }
}

const setRedOffsetFile = (file: File | null): void => {
  revokeLocalFileUrl('red-offset')
  redOffsetForm.value.file = file
  redOffsetFileError.value = ''
  redOffsetFileUrl.value = file === null ? '' : window.URL.createObjectURL(file)
}

const handleRedOffsetFileUpload = (files: File[]): void => {
  setRedOffsetFile(files[0] ?? null)
}

const handleRedOffsetFileError = (message: string): void => {
  redOffsetFileError.value = message
}

const handleRedOffsetInvoice = async (): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice === null) return

  redOffsetReasonError.value = ''
  redOffsetNumberError.value = ''
  redOffsetFileError.value = ''
  const reason = redOffsetForm.value.reason.trim()
  const redInvoiceNumber = redOffsetForm.value.red_invoice_number.trim()
  if (reason.length > 500) redOffsetReasonError.value = '冲红原因不能超过 500 字'
  if (redInvoiceNumber.length > 50) redOffsetNumberError.value = '红字发票号码不能超过 50 个字符'
  if (redOffsetForm.value.file === null) redOffsetFileError.value = '请上传红字发票文件'

  if (redOffsetReasonError.value || redOffsetNumberError.value || redOffsetFileError.value) {
    await nextTick()
    const firstInvalid = document.querySelector<HTMLElement>(
      '#red-offset-reason[aria-invalid="true"], #red-offset-number[aria-invalid="true"], [data-red-offset-file-error="true"]',
    )
    firstInvalid?.focus()
    return
  }

  redOffsetting.value = true
  try {
    const file = redOffsetForm.value.file
    if (file === null) return
    await invoiceApi.redOffsetInvoice(invoice.id, {
      file,
      red_invoice_number: redInvoiceNumber,
      reason,
    })
    toast.success('发票已冲红')
    redOffsetDialogOpen.value = false
    resetRedOffsetUploadForm()
    await fetchInvoiceDetail(invoice.id)
    emit('refresh')
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '冲红发票失败', { error })
    handleApiError(error, '冲红发票')
  } finally {
    redOffsetting.value = false
  }
}

const handleDownloadReissueFile = async (
  reissue: InvoiceReissueApplicationResponse,
  fileKind: ReissueFileKind,
): Promise<void> => {
  const invoiceNumber = fileKind === 'red' ? reissue.red_invoice_number : reissue.new_invoice_number
  try {
    await downloadInvoiceReissueFile(reissue.id, fileKind, invoiceNumber ?? undefined)
    toast.success('发票文件下载成功')
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '下载重开发票文件失败', { error })
    handleApiError(error, '下载重开发票文件')
  }
}

const handleDownloadReissueAttachment = async (
  reissue: InvoiceReissueApplicationResponse,
  file: FileAttachmentItem,
): Promise<void> => {
  const id = String(file.id)
  if (id.endsWith('-red')) {
    await handleDownloadReissueFile(reissue, 'red')
    return
  }
  if (id.endsWith('-new')) {
    await handleDownloadReissueFile(reissue, 'new')
    return
  }
  toast.warning('无法识别重开发票文件类型')
}

const handleDownloadRedOffsetAttachment = async (
  redOffset: InvoiceRedOffsetResponse,
  _file: FileAttachmentItem,
): Promise<void> => {
  try {
    await downloadInvoiceRedOffsetFile(redOffset.id, buildRedOffsetFileName(redOffset))
    toast.success('发票文件下载成功')
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '下载冲红发票文件失败', { error })
    handleApiError(error, '下载冲红发票文件')
  }
}

const handleOpenChange = (open: boolean): void => {
  emit('update:visible', open)
}

const closeSheet = (): void => {
  emit('update:visible', false)
}

const handleRetry = (): void => {
  if (props.invoiceId !== null) {
    void fetchInvoiceDetail(props.invoiceId)
  }
}

const handleEdit = (): void => {
  editDialogOpen.value = true
}

const handleEditDialogOpenChange = (open: boolean): void => {
  editDialogOpen.value = open
}

const handleEditSuccess = async (): Promise<void> => {
  editDialogOpen.value = false
  if (props.invoiceId !== null) {
    await fetchInvoiceDetail(props.invoiceId)
  }
  emit('refresh')
}

const handleDelete = async (): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice === null) return

  if (deleting.value) return

  const confirmed = await confirmDialog(
    `确定删除发票申请“${invoice.application_number}”吗？仅草稿或已驳回的申请可以删除，删除后无法恢复。`,
    '删除发票申请',
    { variant: 'destructive', confirmText: '删除' },
  )
  if (!confirmed) return

  deleting.value = true
  try {
    await invoiceApi.deleteInvoiceApplication(invoice.id)
    toast.success(`发票申请“${invoice.application_number}”已删除`)
    emit('refresh')
    closeSheet()
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '删除发票申请失败', { error })
    handleApiError(error, '删除发票申请')
  } finally {
    deleting.value = false
  }
}

const handleMarkIssued = (): void => {
  markIssuedDialogOpen.value = true
}

const handleInvoiceIssued = async (): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice === null) return
  markIssuedDialogOpen.value = false
  await fetchInvoiceDetail(invoice.id)
  emit('refresh')
}

const handleDownloadWithFeedback = async (_file?: FileAttachmentItem): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice === null) return
  if (isOriginalBlueInvoiceBlocked(invoice)) {
    toast.warning('原蓝字发票已红冲，不能下载')
    return
  }

  try {
    await downloadInvoiceFileApi(
      invoice.id,
      buildInvoiceDownloadFileName(invoice.customer_name, invoice.invoice_file_path)
    )
    toast.success('发票文件下载成功')
  } catch (error: unknown) {
    logger.error('[InvoiceDetailSheet]', '下载发票文件失败', { error })
    handleApiError(error, '下载发票文件')
  }
}

const handlePreviewInvoiceFile = (_file: FileAttachmentItem): void => {
  if (invoiceInfo.value !== null && isOriginalBlueInvoiceBlocked(invoiceInfo.value)) {
    toast.warning('原蓝字发票已红冲，不能预览')
    return
  }
  if (invoiceFilePreviewUrl.value.length === 0) {
    toast.warning('发票文件预览加载中，请稍后再试')
  }
}

const handleApprovalChanged = async (): Promise<void> => {
  if (props.invoiceId !== null) {
    await fetchInvoiceDetail(props.invoiceId)
  }
  emit('refresh')
}

const getFileExtension = (filePath: string | null): string => {
  if (filePath === null || filePath.trim() === '') return ''
  return filePath.toLowerCase().split('?')[0]?.split('.').pop() ?? ''
}

const getInvoiceFileName = (invoice: InvoiceApplicationResponse): string => {
  const extension = getFileExtension(invoice.invoice_file_path)
  const suffix = extension === '' ? '' : `.${extension}`
  return `${invoice.application_number || `invoice-${invoice.id}`}${suffix}`
}


const getInvoiceTypeText = (type: InvoiceType | string | undefined): string => {
  const typeMap: Record<string, string> = {
    VAT_SPECIAL: '增值税专用发票',
    VAT_NORMAL: '增值税普通发票',
    VAT_GENERAL: '增值税普通发票',
    COMMON: '普通发票',
  }
  return type === undefined ? '-' : typeMap[type] ?? type
}

const getTitleTypeText = (type: string | undefined): string => {
  if (type === 'COMPANY') return '单位'
  if (type === 'PERSONAL') return '个人'
  return '-'
}

const canCompleteReissue = (reissue: InvoiceReissueApplicationResponse): boolean => {
  return reissue.status === 'APPROVED' && permissionStore.hasPermission('invoice:mark_issued')
}

const formatDateTime = (dateStr: string | null | undefined): string => {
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

const formatText = (value: string | number | null | undefined): string => {
  if (value === undefined || value === null || value === '') return '-'
  return String(value)
}

// ==================== 纸面抽屉（桌面）====================
/** 信息条与档案共用的发票号码：原发票号优先，退回当前有效发票号 */
const invoiceNumberText = computed<string>(() => {
  const info = invoiceInfo.value
  if (info === null) return ''
  const originalNumber = info.invoice_number?.trim() ?? ''
  if (originalNumber !== '') return originalNumber
  return info.current_invoice_number?.trim() ?? ''
})

const invoiceKpiValue = computed<string>(() => {
  const info = invoiceInfo.value
  if (info === null || info.invoice_amount === '') return '-'
  return formatCurrency(Number(info.invoice_amount))
})

/** 抬头标题（v2 图 80）：「{回款期次}发票」；没有期次就叫「发票申请」 */
const invoiceHeroTitle = computed<string>(() => {
  const stage = invoiceInfo.value?.payment_plan_stage_name?.trim()
  return stage !== undefined && stage !== '' ? `${stage}发票` : '发票申请'
})

/** 事实行（v2 图 80）：编号（等宽、可复制）· 客户；类型在信息条，合同与期次在「开票信息」 */
const invoiceHeroFacts = computed<string[]>(() => {
  const info = invoiceInfo.value
  if (info === null) return []
  return [info.customer_name ?? ''].filter((fact) => fact !== '')
})

/** 抬头「所属旅程」：申请归属的旅程及其客户对当前用户可见时才有链接 */
const journeyLink = computed(() => (invoiceInfo.value === null ? null : toDealJourneyLink(invoiceInfo.value)))

/** 右栏只有一种：所属旅程（旅程 › 记录的下钻栈）；抬头第一段就是这张发票的抬头标题 */
interface InvoiceFocus {
  kind: 'journey'
  link: DealJourneyLink
}

const router = useRouter()
const hostRef = ref<SplitFocusHost | null>(null)

const { focus, splitMode, splitPath, splitDrilled, openFocus, closeFocus, handleBack, handleNavigate, handleEscape } =
  useDetailSplitFocus<InvoiceFocus>({
    disabled: () => props.embedded || props.sourceApproval !== null,
    shape: () => stackSplitShape(invoiceHeroTitle.value, hostRef.value),
  })

/** 抬头「所属旅程」：审批只读来源不跳；手机关掉发票去客户页的旅程页签；电脑端开在右栏 */
const handleViewJourney = (): void => {
  const link = journeyLink.value
  if (link === null || props.sourceApproval !== null) return
  if (isMobile.value) {
    void router.push(dealJourneyRoute(link))
    closeSheet()
    return
  }
  openFocus({ kind: 'journey', link })
}

/** 右栏里动了发票 / 回款之后：左栏这张发票与外层列表一起刷新 */
const handleFocusRefresh = async (): Promise<void> => {
  const invoice = invoiceInfo.value
  if (invoice !== null) await fetchInvoiceDetail(invoice.id)
  emit('refresh')
}

const invoiceInfoItems = computed<DetailInfoItem[]>(() => {
  const info = invoiceInfo.value
  if (info === null) return []
  const invoiceNumber = invoiceNumberText.value
  const reviewerName = info.reviewer_name?.trim() ?? ''
  const stageName = info.payment_plan_stage_name?.trim() ?? ''
  return [
    { key: 'invoice_type', label: '发票类型', value: getInvoiceTypeText(info.invoice_type) },
    {
      key: 'status',
      label: '状态',
      value: getStatusPresentation('invoiceApplication', info.status).label,
      sub: reviewerName === '' ? undefined : `审批人 ${reviewerName}`,
    },
    // 申请上没有「关联金额」字段（开票金额已在顶栏 KPI），该格按契约退化为 `-`，次行给回款阶段
    {
      key: 'related_amount',
      label: '关联金额',
      value: '-',
      sub: stageName === '' ? undefined : stageName,
    },
    {
      key: 'invoice_number',
      label: '发票号码',
      value: invoiceNumber === '' ? '-' : invoiceNumber,
      sub: invoiceNumber === '' ? '开票后生成' : undefined,
    },
  ]
})

/** 开票信息按申请快照抬头渲染（不回填现行抬头档案） */
const invoiceBillingTitle = computed<InvoiceTitleLike | null>(() => {
  const info = invoiceInfo.value
  if (info === null) return null
  return {
    title_type: info.invoice_title_type,
    title: info.invoice_title_text,
    taxpayer_id: info.invoice_taxpayer_id,
    address: info.invoice_address,
    phone: info.invoice_phone,
    bank_name: info.invoice_bank_name,
    bank_account: info.invoice_bank_account,
  }
})

const invoiceBillingFields = computed<ApprovalInvoiceBillingField[]>(() => {
  const title = invoiceBillingTitle.value
  return title === null ? [] : buildInvoiceTitleBillingFields(title)
})

/** 抬头卡字段行：抬头类型进右上角标记、发票抬头进卡头，其余与审批中心同标签同顺序 */
const invoiceBillingRows = computed<ApprovalInvoiceBillingField[]>(() => {
  return invoiceBillingFields.value.filter((field) => field.key !== 'invoice_title_type' && field.key !== 'invoice_title_text')
})

// 开票信息字段表的行：抬头、抬头类型在前，其余按展示顺序（值由 #value-<key> 插槽画，这里只给标签与空值）
const invoiceBillingItems = computed<SpecTableItem[]>(() => {
  const titleText = invoiceInfo.value?.invoice_title_text?.trim() ?? ''
  return [
    { key: 'invoice_title_text', label: '抬头', value: titleText === '' ? undefined : titleText },
    { key: 'invoice_title_type', label: '抬头类型', value: invoiceBillingFields.value.find((field) => field.key === 'invoice_title_type')?.displayValue },
    ...invoiceBillingRows.value.map((field) => ({ key: field.key, label: field.label, value: field.displayValue !== '' ? field.displayValue : undefined })),
  ]
})

/** 开票信息字段表里点击即复制的字段；税号固定 Toast「已复制税号」，其余沿用字段标签 */
const invoiceBillingCopyableKeys: ReadonlySet<string> = new Set(['invoice_phone', 'invoice_bank_account'])

const handleCopyBillingInfo = (): void => {
  const title = invoiceBillingTitle.value
  if (title === null) return
  void copyToClipboard(formatInvoiceTitleCopy(title), '全部开票信息')
}

/** 商品明细：一张申请只对应一个合同的一个回款区段，没有数量字段 */
const invoiceItemRows = computed<SpecTableItem[]>(() => {
  const info = invoiceInfo.value
  if (info === null) return []
  return [
    { key: 'name', label: '名称', value: formatText(info.contract_name), wide: true },
    { key: 'quantity', label: '数量', value: '-' },
    { key: 'stage', label: '区段', value: formatText(info.payment_plan_stage_name) },
    { key: 'amount', label: '金额', value: invoiceKpiValue.value, mono: true },
  ]
})

/** 档案 = 申请单自己的属性；申请人 / 审批人 / 时间收成字段表底下的记录信息行 */
const invoiceArchiveItems = computed<SpecTableItem[]>(() => {
  const info = invoiceInfo.value
  if (info === null) return []
  const remark = info.remark?.trim() ?? ''
  return [
    { key: 'customer_name', label: '客户名称', value: formatText(info.customer_name) },
    { key: 'contract_name', label: '合同名称', value: formatText(info.contract_name) },
    { key: 'payment_plan_stage_name', label: '回款阶段', value: formatText(info.payment_plan_stage_name) },
    { key: 'invoice_number', label: '发票号码' },
    { key: 'remark', label: '备注', value: remark === '' ? '无' : remark, wide: true },
  ]
})

interface ReissueRecordRow {
  id: number
  card: ReissueTimelineCard
}

const reissueRows = computed<ReissueRecordRow[]>(() => {
  return reissueTimeline.value.map((card) => ({ id: card.reissue.id, card }))
})

const formatDateOnly = (dateStr: string | null | undefined): string => {
  const dateTime = formatDateTime(dateStr)
  return dateTime === '-' ? '-' : dateTime.slice(0, 10)
}

const buildReissueDetailItems = (card: ReissueTimelineCard): SpecTableItem[] => [
  { key: 'reason', label: '重开原因', value: formatText(card.reissue.reason) },
  { key: 'invoice_title_text', label: '新开票抬头', value: formatText(card.reissue.invoice_title_text) },
  { key: 'invoice_taxpayer_id', label: '新纳税人识别号' },
  { key: 'invoice_type', label: '新发票类型', value: getInvoiceTypeText(card.reissue.invoice_type) },
  { key: 'red_invoice_number', label: '红字发票号码', value: formatText(card.reissue.red_invoice_number), mono: true },
  { key: 'new_invoice_number', label: '新发票号码' },
  { key: 'completed_time', label: '完成时间', value: formatDateTime(card.reissue.completed_time), mono: true },
]

const buildRedOffsetDetailItems = (redOffset: InvoiceRedOffsetResponse): SpecTableItem[] => [
  { key: 'reason', label: '冲红原因', value: formatText(redOffset.reason) },
  { key: 'red_invoice_number', label: '红字发票号码', value: formatText(redOffset.red_invoice_number), mono: true },
  { key: 'created_by_name', label: '操作人', value: formatText(redOffset.created_by_name) },
]

const basicInfoMobileTiles = computed<MobileAttributeTile[]>(() => {
  const info = invoiceInfo.value
  return [
    {
      key: 'payment_plan_stage_name',
      label: '回款阶段',
      value: info?.payment_plan_stage_name,
      icon: Layers,
      emphasis: true,
    },
    {
      key: 'applicant_name',
      label: '申请人',
      value: info?.applicant_name,
      icon: User,
      emphasis: true,
    },
    {
      key: 'reviewer_name',
      label: '审批人',
      value: info?.reviewer_name,
      icon: UserCheck,
    },
    {
      key: 'issued_time',
      label: '开票时间',
      value: formatDateTime(info?.issued_time),
      icon: Calendar,
      numeric: true,
    },
  ]
})

const basicInfoMobileItems = computed<MobileAttributeItem[]>(() => {
  const info = invoiceInfo.value
  return [
    {
      key: 'customer_name',
      label: '客户名称',
      value: info?.customer_name,
      icon: Building2,
    },
    {
      key: 'contract_name',
      label: '关联合同',
      value: info?.contract_name,
      icon: FileText,
    },
    {
      key: 'invoice_number',
      label: '发票号码',
      value: info?.invoice_number,
      icon: Hash,
      mono: true,
    },
    {
      key: 'remark',
      label: '备注',
      value: (info?.remark?.trim() ?? '') !== '' ? info?.remark?.trim() : null,
      icon: StickyNote,
      wide: true,
    },
  ]
})

const basicInfoMobileAudit = computed<MobileAttributeAudit | null>(() => {
  const info = invoiceInfo.value
  if (!info) return null
  return {
    createdLabel: '申请',
    createdAt: formatDateTime(info.created_time),
  }
})

const buildReissueMobileItems = (card: ReissueTimelineCard): MobileAttributeItem[] => [
  {
    key: 'reason',
    label: '重开原因',
    value: card.reissue.reason,
    wide: true,
  },
  {
    key: 'invoice_title_text',
    label: '新开票抬头',
    value: card.reissue.invoice_title_text,
    wide: true,
  },
  {
    key: 'invoice_taxpayer_id',
    label: '新税号',
    value: card.reissue.invoice_taxpayer_id,
    mono: true,
  },
  {
    key: 'invoice_amount',
    label: '新开票金额',
    numeric: true,
    empty: card.reissue.invoice_amount === null || card.reissue.invoice_amount === undefined,
  },
  {
    key: 'invoice_type',
    label: '新发票类型',
    value: getInvoiceTypeText(card.reissue.invoice_type),
  },
  {
    key: 'red_invoice_number',
    label: '红字发票号码',
    value: card.reissue.red_invoice_number,
    mono: true,
  },
  {
    key: 'new_invoice_number',
    label: '新发票号码',
    value: card.reissue.new_invoice_number,
    mono: true,
  },
  {
    key: 'completed_time',
    label: '完成时间',
    value: formatDateTime(card.reissue.completed_time),
    mono: true,
  },
]

const buildRedOffsetMobileItems = (redOffset: InvoiceRedOffsetResponse): MobileAttributeItem[] => [
  {
    key: 'reason',
    label: '冲红原因',
    value: redOffset.reason,
    wide: true,
  },
  {
    key: 'red_invoice_number',
    label: '红字发票号码',
    value: redOffset.red_invoice_number,
    mono: true,
  },
]

const buildRedOffsetMobileAudit = (redOffset: InvoiceRedOffsetResponse): MobileAttributeAudit => ({
  createdLabel: '操作',
  creator: redOffset.created_by_name,
})

const originalInvoiceMobileItems = computed<MobileAttributeItem[]>(() => {
  const info = invoiceInfo.value
  return [
    {
      key: 'title_type',
      label: '抬头类型',
      icon: Building2,
      empty: (info?.invoice_title_type ?? '') === '',
    },
    {
      key: 'invoice_title_text',
      label: '开票抬头',
      value: info?.invoice_title_text,
      icon: FileText,
      wide: true,
    },
    {
      key: 'invoice_taxpayer_id',
      label: '纳税人识别号',
      value: info?.invoice_taxpayer_id,
      icon: Key,
      mono: true,
    },
    {
      key: 'invoice_bank_name',
      label: '开户行',
      value: info?.invoice_bank_name,
      icon: CreditCard,
    },
    {
      key: 'invoice_bank_account',
      label: '开户账号',
      value: info?.invoice_bank_account,
      icon: Wallet,
      mono: true,
    },
    {
      key: 'invoice_address',
      label: '开票地址',
      value: info?.invoice_address,
      icon: MapPin,
      wide: true,
    },
    {
      key: 'invoice_phone',
      label: '电话',
      value: info?.invoice_phone,
      icon: Phone,
      mono: true,
    },
  ]
})

watch(
  [(): boolean => props.visible, (): number | null => props.invoiceId],
  ([visible, invoiceId]): void => {
    if (!visible) {
      resetState()
    } else if (invoiceId !== null) {
      // 再从列表打开（或换了发票）时是一级单抽屉：上次的右栏不还原
      focus.value = null
      void fetchInvoiceDetail(invoiceId)
      if (!props.embedded && props.sourceApproval === null) {
        reportRecentViewSilently('invoice', invoiceId)
      }
    } else {
      resetState()
    }
  },
  { immediate: true }
)

onBeforeUnmount((): void => {
  activeRequestId.value += 1
  revokeInvoiceFilePreviewUrl()
  revokePersistedFilePreviewUrls()
  revokeLocalFileUrl('complete-red')
  revokeLocalFileUrl('complete-new')
  revokeLocalFileUrl('red-offset')
})
const invoiceTodosGroupRef = ref<{ refresh: () => Promise<void>; openMobileCreate: () => void } | null>(null)
const invoiceMobileAddItems = computed<DetailSheetAddMenuItem[]>(() => [
  { id: 'collaboration-todo', label: '协作待办', icon: ListChecks, featured: true, tone: 'info', visible: !isSourceMode.value && Boolean(invoiceInfo.value) },
])
function handleInvoiceMobileAddSelect(id: string): void {
  if (id === 'collaboration-todo') invoiceTodosGroupRef.value?.openMobileCreate()
}
</script>

<template>
  <DetailSheetSurface
    :open="visible"
    :embedded="embedded"
    :elevated="elevated"
    :split="splitMode === 'split'"
    @update:open="handleOpenChange"
    @escape-key-down="handleEscape"
  >
    <DetailSplitSheet
      :mode="splitMode"
      :path="splitPath"
      :drilled="splitDrilled"
      close-label="关闭发票详情"
      @back="handleBack"
      @navigate="handleNavigate"
      @close="closeSheet"
    >
      <template #directory>
      <ApprovalSourceHeader
        v-if="sourceApproval"
        :source="sourceApproval"
        subject-label="发票详情"
        @back="emit('back')"
      />
      <MobileDetailBar
        v-if="!isSourceMode"
        title="发票详情"
        @back="handleOpenChange(false)"
      >
        <template v-if="invoiceInfo" #right>
          <DetailSheetAddMenu
            :items="invoiceMobileAddItems"
            @select="handleInvoiceMobileAddSelect"
          />
          <DropdownMenu v-if="canRedOffset || canDelete">
            <DropdownMenuTrigger as-child>
              <Button type="button" variant="ghost" size="icon" class="mobile-detail-bar-action" aria-label="更多操作">
                <MoreHorizontal aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem
                v-if="canRedOffset"
                class="min-h-touch-target text-tone-danger"
                :disabled="redOffsetting"
                @select="handleOpenRedOffset"
              >
                <Stamp aria-hidden="true" />
                冲红
              </DropdownMenuItem>
              <DropdownMenuItem
                v-if="canDelete"
                class="min-h-touch-target text-tone-danger"
                :disabled="deleting"
                @select="handleDelete"
              >
                <Trash2 aria-hidden="true" />
                删除
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </template>
      </MobileDetailBar>
      <!-- 桌面顶栏：抽屉本体即唯一白卡，申请编号等宽即标题（< 768px 由移动顶栏与移动摘要卡承担） -->
      <DetailSheetHead>
        <DetailHero :title="invoiceHeroTitle" :initial="invoiceHeroTitle.charAt(0)">
          <template v-if="invoiceInfo?.application_number" #facts>
            <span class="contents">
              <CopyableText :value="invoiceInfo.application_number" label="申请单号" />
            </span>
            <span v-for="fact in invoiceHeroFacts" :key="fact">{{ fact }}</span>
          </template>
          <template v-if="invoiceInfo" #badge>
            <StatusBadge
              :status="invoiceInfo.status"
              type="invoiceApplication"
            />
            <StatusBadge
              v-if="invoiceInfo.invoice_effective_status === 'RED_OFFSET'"
              type="invoiceEffectiveStatus"
              status="RED_OFFSET"
            />
            <StatusBadge
              v-if="invoiceInfo.reissue_status === 'REISSUE_PENDING' || invoiceInfo.reissue_status === 'REISSUED'"
              type="invoiceEffectiveStatus"
              :status="invoiceInfo.reissue_status"
            />
          </template>
          <template v-if="journeyLink !== null && !isSourceMode && !hideJourneyLink" #journey>
            <Button
              variant="link"
              type="button"
              data-testid="invoice-journey-link"
              :aria-label="`所属旅程 ${journeyLink.journeyName}`"
              @click="handleViewJourney"
            >
              所属旅程 ›
            </Button>
          </template>
          <template v-if="invoiceInfo" #kpi>
            <DetailSheetKpiBox label="开票金额" :value="invoiceKpiValue" />
          </template>
        </DetailHero>
      </DetailSheetHead>

      <ScrollArea class="flex-1" :class="{ 'min-h-0': isSourceMode }">
        <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，抬头与信息条之间不留空 -->
        <RefreshProgressBar :active="loading && Boolean(invoiceInfo)" label="正在刷新发票详情…" />
        <div class="invoice-detail-sheet__body relative flex h-full flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
          <template v-if="loading && !invoiceInfo">
            <DetailSheetSkeleton :cards="2" />
          </template>

          <template v-else-if="loadError">
            <div class="state-card">
              <ErrorState
                data-testid="invoice-source-load-error"
                :variant="loadError.variant ?? 'error'"
                :title="loadError.title"
                :description="loadError.description"
              />
            </div>
          </template>

          <template v-else-if="errorMessage">
            <div class="state-card">
              <ErrorState
                variant="error"
                :title="errorMessage"
                description="请检查网络连接后重试。"
              >
                <template #action>
                  <Button variant="outline" type="button" @click="handleRetry">
                    <RefreshCw class="h-3.5 w-3.5" data-icon="inline-start" aria-hidden="true" />
                    重新加载
                  </Button>
                </template>
              </ErrorState>
            </div>
          </template>

          <template v-else-if="invoiceInfo">
            <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
            <section class="invoice-mobile-hero mobile-detail-hero" aria-label="发票摘要">
              <div class="mobile-detail-hero__head">
                <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                  <AvatarFallback>{{ invoiceInfo.application_number.charAt(0) || '票' }}</AvatarFallback>
                </Avatar>
                <div class="mobile-detail-hero__heading">
                  <h2 class="mobile-detail-hero__title">
                    {{ invoiceInfo.application_number }}
                  </h2>
                  <div class="mobile-detail-hero__meta">
                    <StatusBadge :status="invoiceInfo.status" type="invoiceApplication" />
                    <span class="type-badge">{{ getInvoiceTypeText(invoiceInfo.invoice_type) }}</span>
                  </div>
                </div>
              </div>
              <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">开票金额</span>
                  <span class="mobile-detail-hero__kpi-value">
                    <AmountText :value="Number(invoiceInfo.invoice_amount)" size="sm" />
                  </span>
                </div>
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">客户名称</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ formatText(invoiceInfo.customer_name) }}
                  </span>
                </div>
              </div>
            </section>

            <MobileAttributeCard
              v-if="isMobile"
              title="基础信息"
              :tiles="basicInfoMobileTiles"
              :items="basicInfoMobileItems"
              :audit="basicInfoMobileAudit"
            />

            <EntityCollaborationTodosGroup
              v-if="isMobile && invoiceInfo"
              ref="invoiceTodosGroupRef"
              entity-type="INVOICE"
              :entity-id="invoiceInfo.id"
              :entity-label="invoiceInfo.application_number || invoiceInfo.invoice_title_text"
              :readonly="isSourceMode"
              @changed="emit('refresh')"
            />
            <template v-for="card in reissueTimeline" :key="card.reissue.id">
              <MobileAttributeCard
                v-if="isMobile"
                title="重开记录"
                :items="buildReissueMobileItems(card)"
              >
                <template v-if="(!isSourceMode && canCompleteReissue(card.reissue)) || card.heading" #header-extra>
                  <Button
                    v-if="!isSourceMode && canCompleteReissue(card.reissue)"
                    type="button"
                    size="sm"
                    @click="handleOpenCompleteReissue(card.reissue)"
                  >
                    <Stamp data-icon="inline-start" aria-hidden="true" />
                    完成重开
                  </Button>
                  <span v-else-if="card.heading" class="reissue-card-meta">{{ card.heading }}</span>
                </template>
                <template #item-invoice_amount>
                  <AmountText
                    class="attribute-amount"
                    :value="card.reissue.invoice_amount"
                    size="sm"
                    tone="warning"
                  />
                </template>
                <template v-if="card.isCurrent && card.reissue.new_invoice_number" #item-new_invoice_number>
                  <span class="reissue-number--current">{{ card.reissue.new_invoice_number }}</span>
                </template>
                <template
                  v-if="card.reissue.red_invoice_file_path || card.reissue.new_invoice_file_path || !isSourceMode"
                  #after
                >
                  <div class="mobile-card-after">
                    <div
                      v-if="card.reissue.red_invoice_file_path || card.reissue.new_invoice_file_path"
                      class="invoice-detail-group"
                    >
                      <h4 class="invoice-detail-group-title">重开发票文件</h4>
                      <FileAttachment
                        mode="readonly"
                        :files="getReissueInvoiceFiles(card)"
                        :show-header="false"
                        empty-text="还没有重开发票文件"
                        @download="handleDownloadReissueAttachment(card.reissue, $event)"
                      />
                    </div>

                    <div v-if="!isSourceMode" class="invoice-detail-group">
                      <ApprovalProcessGeneric
                        entity-type="INVOICE_REISSUE"
                        :entity-id="card.reissue.id"
                        title="发票重开审批进度"
                        :is-submitter="card.reissue.applicant_id === currentUserId"
                        :allow-resubmit="canReviseReissue(card.reissue, invoiceInfo.reissue_applications)"
                        @submitted="handleApprovalChanged"
                        @approved="handleApprovalChanged"
                        @rejected="handleApprovalChanged"
                        @withdrawn="handleApprovalChanged"
                        @resubmit="handleEditReissue(card.reissue)"
                      />
                    </div>
                  </div>
                </template>
              </MobileAttributeCard>
            </template>

            <template v-for="redOffset in manualRedOffsets" :key="`red-offset-${redOffset.id}`">
              <MobileAttributeCard
                v-if="isMobile"
                title="冲红记录"
                :items="buildRedOffsetMobileItems(redOffset)"
                :audit="buildRedOffsetMobileAudit(redOffset)"
              >
                <template #after>
                  <div class="mobile-card-after">
                    <div class="invoice-detail-group">
                      <h4 class="invoice-detail-group-title">红字发票</h4>
                      <FileAttachment
                        mode="readonly"
                        :files="getRedOffsetFiles(redOffset)"
                        :show-header="false"
                        empty-text="还没有红字发票文件"
                        @download="handleDownloadRedOffsetAttachment(redOffset, $event)"
                      />
                    </div>
                  </div>
                </template>
              </MobileAttributeCard>
            </template>

            <MobileAttributeCard
              v-if="isMobile"
              title="原发票"
              :items="originalInvoiceMobileItems"
            >
              <template #item-title_type>
                <Badge variant="secondary" class="title-type-badge">
                  {{ getTitleTypeText(invoiceInfo.invoice_title_type) }}
                </Badge>
              </template>
              <template v-if="invoiceInfo.invoice_file_path || !isSourceMode" #after>
                <div class="mobile-card-after">
                  <div v-if="invoiceInfo.invoice_file_path" class="invoice-detail-group">
                    <h4 class="invoice-detail-group-title">原蓝字发票</h4>
                    <FileAttachment
                      mode="readonly"
                      :files="invoiceFiles"
                      :allow-download="!originalInvoiceBlocked"
                      :allow-preview="!originalInvoiceBlocked"
                      :download-disabled-label="originalInvoiceBlocked ? '不能下载' : ''"
                      :show-header="false"
                      empty-text="暂无发票文件"
                      @download="handleDownloadWithFeedback"
                      @preview="handlePreviewInvoiceFile"
                    />
                  </div>

                  <div v-if="!isSourceMode" class="invoice-detail-group">
                    <ApprovalProcessGeneric
                      entity-type="INVOICE"
                      :entity-id="invoiceInfo.id"
                      title="原发票审批进度"
                      :is-submitter="isSubmitterGeneric"
                      @submitted="handleApprovalChanged"
                      @approved="handleApprovalChanged"
                      @rejected="handleApprovalChanged"
                      @withdrawn="handleApprovalChanged"
                    />
                  </div>
                </div>
              </template>
            </MobileAttributeCard>

            <!-- 桌面纸面骨架（v2 单栏）：信息条 + 分组纵向排布——开票信息 → 商品明细 → 审批进度 → 记录（发票文件 / 重开记录 / 冲红记录，有才出现）→ 档案（移动端由上方属性卡承担） -->
            <template v-if="!isMobile">
              <DetailInfoStrip :items="invoiceInfoItems" />

              <div class="flex min-w-0 flex-col">
                <DetailGroup title="开票信息" :icon="ReceiptText" tone="warning" action-label="复制全部开票信息" @action="handleCopyBillingInfo">
                  <!-- 开票信息是字段表：抬头 / 抬头类型两行在前，其余逐行点击复制；「已改」的字段值前标出、原值写在下一行 -->
                  <DetailFieldTable :items="invoiceBillingItems">
                    <template v-for="field in invoiceBillingFields" :key="field.key" #[`value-${field.key}`]>
                      <Badge v-if="field.changed" variant="outline" class="border-warning/30 bg-warning/10 text-tone-warning">已改</Badge>
                      <CopyableText
                        v-if="field.key === 'invoice_taxpayer_id' && field.copyValue !== ''"
                        :value="field.copyValue"
                        label="税号"
                      />
                      <CopyableText
                        v-else-if="invoiceBillingCopyableKeys.has(field.key) && field.copyValue !== ''"
                        :value="field.copyValue"
                        :label="field.label"
                      />
                      <AmountText v-else-if="field.isAmount && field.copyValue !== ''" :value="field.copyValue" tone="primary" />
                      <template v-else>{{ field.displayValue !== '' ? field.displayValue : '-' }}</template>
                      <span v-if="field.changed" class="block text-caption text-muted-foreground">
                        原：<span class="line-through">{{ field.originalValue ?? '-' }}</span>
                      </span>
                    </template>
                  </DetailFieldTable>
                </DetailGroup>

                <EntityCollaborationTodosGroup
                  ref="invoiceTodosGroupRef"
                  entity-type="INVOICE"
                  :entity-id="invoiceInfo.id"
                  :entity-label="invoiceInfo.application_number || invoiceInfo.invoice_title_text"
                  :readonly="isSourceMode"
                  @changed="emit('refresh')"
                />

                <DetailGroup title="商品明细" :icon="Package" tone="warning">
                  <SpecTable :items="invoiceItemRows" :columns="3" />
                </DetailGroup>

                <DetailGroup v-if="!isSourceMode" title="审批进度" :icon="ListChecks" tone="info">
                  <ApprovalProcessGeneric
                    entity-type="INVOICE"
                    :entity-id="invoiceInfo.id"
                    title="原发票审批进度"
                    :is-submitter="isSubmitterGeneric"
                    @submitted="handleApprovalChanged"
                    @approved="handleApprovalChanged"
                    @rejected="handleApprovalChanged"
                    @withdrawn="handleApprovalChanged"
                  />
                </DetailGroup>

                <DetailGroup
                  v-if="invoiceFile !== null"
                  title="发票文件"
                  :icon="FileText"
                  tone="neutral"
                  :action-label="invoiceFileDownloadable ? '下载' : undefined"
                  @action="handleDownloadWithFeedback()"
                >
                  <FileRow>
                    <template #icon>
                      <component :is="getFileIcon(invoiceFile)" aria-hidden="true" />
                    </template>
                    <template #name>
                      <span class="flex min-w-0 flex-col">
                        <span class="truncate text-body font-medium text-foreground">{{ invoiceFile.name }}</span>
                        <span
                          v-if="invoiceFile.description"
                          class="truncate text-caption text-muted-foreground"
                        >{{ invoiceFile.description }}</span>
                      </span>
                    </template>
                    <template #actions>
                      <Button
                        v-if="canPreviewFile(invoiceFile)"
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        :aria-label="`预览${invoiceFile.name}`"
                        @click="openDesktopPreview(invoiceFile, handleDownloadWithFeedback)"
                      >
                        <Eye class="size-icon-sm" aria-hidden="true" />
                      </Button>
                      <Button v-if="originalInvoiceBlocked" type="button" variant="ghost" size="icon-sm" disabled aria-label="不能下载">
                        <Download class="size-icon-sm" aria-hidden="true" />
                      </Button>
                      <Button
                        v-else
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        :aria-label="`下载${invoiceFile.name}`"
                        @click="handleDownloadWithFeedback(invoiceFile)"
                      >
                        <Download class="size-icon-sm" aria-hidden="true" />
                      </Button>
                    </template>
                  </FileRow>
                </DetailGroup>

                <DetailGroup v-if="reissueRows.length > 0" title="重开记录" :icon="RotateCcw" tone="neutral" :count="reissueRows.length">
                  <DetailRowList :items="reissueRows" plain-rows>
                    <template #itemMain="{ item }">
                      <div class="flex flex-col gap-space-1 py-space-1">
                        <PlanRow :date="formatDateOnly(item.card.reissue.completed_time ?? item.card.reissue.created_time)">
                          <template #no>
                            <span class="flex w-space-6 items-center justify-center text-muted-foreground">
                              <RotateCcw class="size-icon-xs" aria-hidden="true" />
                            </span>
                          </template>
                          <template #name>
                            <div class="reissue-card-actions">
                              <span class="reissue-card-meta reissue-card-meta--title">{{ item.card.heading }}</span>
                            </div>
                          </template>
                          <template #amount>
                            <AmountText class="w-full" :value="item.card.reissue.invoice_amount" size="sm" tone="warning" />
                          </template>
                          <template #status><span /></template>
                          <template v-if="!isSourceMode && canCompleteReissue(item.card.reissue)" #actions>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              aria-label="完成重开"
                              @click="handleOpenCompleteReissue(item.card.reissue)"
                            >
                              <Stamp class="size-icon-sm" aria-hidden="true" />
                            </Button>
                          </template>
                        </PlanRow>
                        <SpecTable :items="buildReissueDetailItems(item.card)" class="px-space-2">
                          <template #value-invoice_taxpayer_id>
                            <CopyableText
                              v-if="item.card.reissue.invoice_taxpayer_id"
                              :value="item.card.reissue.invoice_taxpayer_id"
                              label="税号"
                            />
                            <template v-else>-</template>
                          </template>
                          <template #value-new_invoice_number>
                            <span :class="{ 'reissue-number--current': item.card.isCurrent }">
                              {{ formatText(item.card.reissue.new_invoice_number) }}
                            </span>
                          </template>
                        </SpecTable>
                        <FileRow
                          v-for="file in getReissueInvoiceFiles(item.card)"
                          :key="file.id"
                        >
                          <template #icon>
                            <component :is="getFileIcon(file)" aria-hidden="true" />
                          </template>
                          <template #name>
                            <span class="flex min-w-0 flex-col">
                              <span class="truncate text-body font-medium text-foreground">{{ file.name }}</span>
                              <span
                                v-if="file.description"
                                class="truncate text-caption"
                                :class="file.descriptionTone === 'success' ? 'text-tone-success' : 'text-muted-foreground'"
                              >{{ file.description }}</span>
                            </span>
                          </template>
                          <template #actions>
                            <Button
                              v-if="canPreviewFile(file)"
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              :aria-label="`预览${file.name}`"
                              @click="openDesktopPreview(file, (target) => handleDownloadReissueAttachment(item.card.reissue, target))"
                            >
                              <Eye class="size-icon-sm" aria-hidden="true" />
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              :aria-label="`下载${file.name}`"
                              @click="handleDownloadReissueAttachment(item.card.reissue, file)"
                            >
                              <Download class="size-icon-sm" aria-hidden="true" />
                            </Button>
                          </template>
                        </FileRow>
                        <ApprovalProcessGeneric
                          v-if="!isSourceMode"
                          class="px-space-2"
                          entity-type="INVOICE_REISSUE"
                          :entity-id="item.card.reissue.id"
                          title="发票重开审批进度"
                          :is-submitter="item.card.reissue.applicant_id === currentUserId"
                          :allow-resubmit="canReviseReissue(item.card.reissue, invoiceInfo.reissue_applications)"
                          @submitted="handleApprovalChanged"
                          @approved="handleApprovalChanged"
                          @rejected="handleApprovalChanged"
                          @withdrawn="handleApprovalChanged"
                          @resubmit="handleEditReissue(item.card.reissue)"
                        />
                      </div>
                    </template>
                  </DetailRowList>
                </DetailGroup>

                <DetailGroup v-if="manualRedOffsets.length > 0" title="冲红记录" :icon="RotateCcw" tone="neutral" :count="manualRedOffsets.length">
                  <DetailRowList :items="manualRedOffsets" plain-rows>
                    <template #itemMain="{ item: redOffset }">
                      <div class="flex flex-col gap-space-1 py-space-1">
                        <PlanRow name="红字发票" :date="formatDateOnly(redOffset.red_offset_time)" amount="">
                          <template #no>
                            <span class="flex w-space-6 items-center justify-center text-muted-foreground">
                              <Stamp class="size-icon-xs" aria-hidden="true" />
                            </span>
                          </template>
                          <template #status>
                            <StatusBadge type="invoiceEffectiveStatus" status="RED_OFFSET" size="small" />
                          </template>
                        </PlanRow>
                        <SpecTable :items="buildRedOffsetDetailItems(redOffset)" class="px-space-2" />
                        <FileRow
                          v-for="file in getRedOffsetFiles(redOffset)"
                          :key="file.id"
                        >
                          <template #icon>
                            <component :is="getFileIcon(file)" aria-hidden="true" />
                          </template>
                          <template #name>
                            <span class="flex min-w-0 flex-col">
                              <span class="truncate text-body font-medium text-foreground">{{ file.name }}</span>
                              <span
                                v-if="file.description"
                                class="truncate text-caption text-muted-foreground"
                              >{{ file.description }}</span>
                            </span>
                          </template>
                          <template #actions>
                            <Button
                              v-if="canPreviewFile(file)"
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              :aria-label="`预览${file.name}`"
                              @click="openDesktopPreview(file, (target) => handleDownloadRedOffsetAttachment(redOffset, target))"
                            >
                              <Eye class="size-icon-sm" aria-hidden="true" />
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              :aria-label="`下载${file.name}`"
                              @click="handleDownloadRedOffsetAttachment(redOffset, file)"
                            >
                              <Download class="size-icon-sm" aria-hidden="true" />
                            </Button>
                          </template>
                        </FileRow>
                      </div>
                    </template>
                  </DetailRowList>
                </DetailGroup>

                <DetailGroup title="档案" :icon="FolderOpen" tone="neutral">
                  <DetailFieldTable :items="invoiceArchiveItems">
                    <template #value-invoice_number>
                      <CopyableText
                        v-if="invoiceNumberText !== ''"
                        :value="invoiceNumberText"
                        label="发票号码"
                      />
                      <template v-else>-</template>
                    </template>
                  </DetailFieldTable>
                  <!-- 记录信息：谁申请、谁审、什么时候 -->
                  <DetailRecordMeta v-if="invoiceInfo" offset>
                    <span class="record-meta__who">
                      <PersonAvatar
                        :name="invoiceInfo.applicant_name"
                        :seed="invoiceInfo.applicant_id ?? invoiceInfo.applicant_name"
                      />
                    </span>
                    <span>申请 · {{ formatDateTime(invoiceInfo.created_time) }}</span>
                    <span class="record-meta__sep" aria-hidden="true">·</span>
                    <span>审批人 {{ invoiceInfo.reviewer_name?.trim() || '-' }}</span>
                    <span class="record-meta__sep" aria-hidden="true">·</span>
                    <span>开票 {{ formatDateTime(invoiceInfo.issued_time) }}</span>
                  </DetailRecordMeta>
                </DetailGroup>
              </div>
            </template>

          </template>

          <template v-else>
            <div class="state-card">
              <DataViewStatePanel
                state="empty"
                empty-title="暂无发票申请信息"
                empty-description="请选择一条发票申请查看详情。"
              />
            </div>
          </template>
        </div>
      </ScrollArea>

      <DetailSheetFooter
        v-if="splitMode === 'single' && !isSourceMode && (canEdit || canDelete || canMarkIssued || canRedOffset || canCreateReissue)"
        class="invoice-sheet-footer mobile-detail-sheet-footer"
        :class="{ 'mobile-detail-sheet-footer--empty': !canEdit && !canMarkIssued && !canCreateReissue }"
      >
        <Button
          v-if="canMarkIssued"
          variant="default"
          type="button"
          @click="handleMarkIssued"
        >
          开票
        </Button>
        <Button
          v-if="canCreateReissue"
          variant="default"
          type="button"
          @click="handleCreateReissue"
        >
          申请重开
        </Button>
        <div v-if="canRedOffset || canDelete" class="invoice-sheet-footer__secondary">
          <Button
            v-if="canRedOffset"
            variant="outline-danger"
            type="button"
            :disabled="redOffsetting"
            @click="handleOpenRedOffset"
          >
            冲红
          </Button>
          <Button
            v-if="canDelete"
            variant="outline-danger"
            type="button"
            :disabled="deleting"
            @click="handleDelete"
          >
            {{ deleting ? '删除中...' : '删除' }}
          </Button>
        </div>
        <Button v-if="canEdit" variant="outline" type="button" class="sm:ml-auto" @click="handleEdit">
          编辑
        </Button>
      </DetailSheetFooter>
      <ApprovalSourceFooter v-if="isSourceMode" @back="emit('back')" />
      <FilePreviewDialog
        v-if="!isMobile"
        v-model:open="desktopPreviewOpen"
        :file="desktopPreviewFile"
        :loading="(desktopPreviewFile?.status ?? 'done') === 'processing'"
        @download="handleDesktopPreviewDownload"
      />
      </template>

      <template #focus>
        <DealJourneyDetailHost
          v-if="focus?.kind === 'journey'"
          ref="hostRef"
          v-bind="elevated ? { elevated: true } : {}"
          hide-header
          embedded
          :max-depth="2"
          :customer-id="focus.link.customerId"
          :customer-name="focus.link.customerName"
          :journey-id="focus.link.journeyPublicId"
          :journey-name="focus.link.journeyName"
          @close="closeFocus"
          @refresh="handleFocusRefresh"
        />
      </template>
    </DetailSplitSheet>
  </DetailSheetSurface>

  <InvoiceMarkIssuedDialog
    v-if="!isSourceMode && invoiceInfo"
    v-bind="elevated ? { elevated: true } : {}"
    v-model:open="markIssuedDialogOpen"
    :application-id="invoiceInfo.id"
    @issued="handleInvoiceIssued"
  />

  <Dialog v-if="!isSourceMode" :open="redOffsetDialogOpen" @update:open="handleRedOffsetDialogOpenChange">
    <DialogContent v-bind="elevated ? { elevated: true } : {}">
      <DialogHeader>
        <DialogTitle>冲红发票</DialogTitle>
        <DialogDescription>核对原发票信息并上传红字发票。提交成功后，原蓝字发票将标记为已冲红。</DialogDescription>
      </DialogHeader>

      <div v-if="invoiceInfo" class="red-offset-context" aria-label="原发票信息">
        <div class="red-offset-context__heading">原发票</div>
        <div class="red-offset-context__grid">
          <div class="red-offset-context__item">
            <span>发票申请</span>
            <strong>{{ invoiceInfo.application_number }}</strong>
          </div>
          <div class="red-offset-context__item">
            <span>蓝字发票号码</span>
            <strong>{{ formatText(invoiceInfo.invoice_number) }}</strong>
          </div>
          <div class="red-offset-context__item">
            <span>客户</span>
            <strong>{{ formatText(invoiceInfo.customer_name) }}</strong>
          </div>
          <div class="red-offset-context__item">
            <span>开票金额</span>
            <AmountText :value="Number(invoiceInfo.invoice_amount)" size="sm" tone="warning" />
          </div>
          <div class="red-offset-context__item">
            <span>当前状态</span>
            <StatusBadge :status="invoiceInfo.status" type="invoiceApplication" size="small" />
          </div>
        </div>
        <p class="red-offset-context__impact">提交后原发票状态将变更为“已冲红”，后续不可再次发起手工冲红。</p>
      </div>

      <div class="dialog-form">
        <div class="form-field">
          <Label for="red-offset-reason">
            冲红原因
            <span class="field-optional">（可选）</span>
          </Label>
          <Textarea
            id="red-offset-reason"
            v-model="redOffsetForm.reason"
            rows="3"
            maxlength="500"
            placeholder="请填写冲红原因"
            :aria-invalid="redOffsetReasonError !== ''"
            :aria-describedby="redOffsetReasonError !== '' ? 'red-offset-reason-error' : undefined"
            :disabled="redOffsetting"
            @update:model-value="redOffsetForm.reason = String($event); redOffsetReasonError = ''"
          />
          <p v-if="redOffsetReasonError" id="red-offset-reason-error" class="form-error" role="alert">
            {{ redOffsetReasonError }}
          </p>
        </div>
        <div class="form-field">
          <Label for="red-offset-number">
            红字发票号码
            <span class="field-optional">（可选）</span>
          </Label>
          <Input
            id="red-offset-number"
            v-model="redOffsetForm.red_invoice_number"
            maxlength="50"
            placeholder="请输入红字发票号码"
            :aria-invalid="redOffsetNumberError !== ''"
            :aria-describedby="redOffsetNumberError !== '' ? 'red-offset-number-error' : undefined"
            :disabled="redOffsetting"
            @update:model-value="redOffsetForm.red_invoice_number = String($event); redOffsetNumberError = ''"
          />
          <p v-if="redOffsetNumberError" id="red-offset-number-error" class="form-error" role="alert">
            {{ redOffsetNumberError }}
          </p>
        </div>
        <FileAttachment
          title="红字发票文件"
          description="支持 PDF、JPG、PNG、OFD，最大 10MB"
          mode="manage"
          accept=".pdf,.jpg,.jpeg,.png,.ofd"
          :max-size-mb="MAX_INVOICE_FILE_SIZE_MB"
          :files="redOffsetFileItems"
          :multiple="false"
          :required="true"
          :disabled="redOffsetting"
          :allow-download="false"
          empty-text="点击上传红字发票文件"
          :data-red-offset-file-error="redOffsetFileError !== '' ? 'true' : undefined"
          @upload="handleRedOffsetFileUpload"
          @remove="setRedOffsetFile(null)"
          @error="handleRedOffsetFileError"
        />
        <p v-if="redOffsetFileError" data-red-offset-file-error="true" class="form-error" role="alert" tabindex="-1">
          {{ redOffsetFileError }}
        </p>
      </div>
      <DialogFooter>
        <Button variant="outline" type="button" :disabled="redOffsetting || redOffsetCloseGuardPending" @click="handleRedOffsetDialogOpenChange(false)">
          取消
        </Button>
        <Button type="button" :disabled="redOffsetting" @click="handleRedOffsetInvoice">
          <Loader2 v-if="redOffsetting" data-icon="inline-start" aria-hidden="true" class="animate-spin" />
          {{ redOffsetting ? '提交中...' : '确认冲红' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <Dialog v-if="!isSourceMode" :open="reissueDialogOpen" @update:open="reissueDialogOpen = $event">
    <DialogContent size="lg" v-bind="elevated ? { elevated: true } : {}">
      <DialogHeader>
        <DialogTitle>{{ reissueDialogTitle }}</DialogTitle>
        <DialogDescription>{{ reissueDialogDescription }}</DialogDescription>
      </DialogHeader>
      <div class="dialog-form dialog-form-grid">
        <div class="form-field form-field--full">
          <Label for="reissue-reason">
            重开原因
            <span class="required-mark" aria-hidden="true">*</span>
          </Label>
          <Textarea
            id="reissue-reason"
            v-model="reissueForm.reason"
            placeholder="请填写重开原因"
            required
            aria-required="true"
            :disabled="creatingReissue"
          />
        </div>
        <div class="form-field">
          <Label for="reissue-title">
            新开票抬头
            <span class="required-mark" aria-hidden="true">*</span>
          </Label>
          <Input
            id="reissue-title"
            v-model="reissueForm.invoice_title_text"
            required
            aria-required="true"
            :disabled="creatingReissue"
          />
        </div>
        <div class="form-field">
          <Label for="reissue-taxpayer">
            新纳税人识别号
            <span class="required-mark" aria-hidden="true">*</span>
          </Label>
          <Input
            id="reissue-taxpayer"
            v-model="reissueForm.invoice_taxpayer_id"
            required
            aria-required="true"
            :disabled="creatingReissue"
          />
        </div>
        <div class="form-field">
          <Label for="reissue-amount">
            新开票金额
            <span class="required-mark" aria-hidden="true">*</span>
          </Label>
          <Input
            id="reissue-amount"
            v-model.number="reissueForm.invoice_amount"
            type="number"
            min="0"
            step="0.01"
            required
            aria-required="true"
            :disabled="creatingReissue"
          />
        </div>
        <div class="form-field">
          <Label id="reissue-invoice-type-label">
            新发票类型
            <span class="required-mark" aria-hidden="true">*</span>
          </Label>
          <InvoiceTypeSegmentedControl
            v-model="reissueForm.invoice_type"
            class="reissue-type-control"
            :disabled="creatingReissue"
            labelled-by="reissue-invoice-type-label"
          />
        </div>
        <div class="form-field">
          <Label for="reissue-bank">开户行</Label>
          <Input id="reissue-bank" v-model="reissueForm.invoice_bank_name" :disabled="creatingReissue" />
        </div>
        <div class="form-field">
          <Label for="reissue-account">开户账号</Label>
          <Input id="reissue-account" v-model="reissueForm.invoice_bank_account" :disabled="creatingReissue" />
        </div>
        <div class="form-field">
          <Label for="reissue-phone">电话</Label>
          <Input id="reissue-phone" v-model="reissueForm.invoice_phone" :disabled="creatingReissue" />
        </div>
        <div class="form-field form-field--full">
          <Label for="reissue-address">开票地址</Label>
          <Input id="reissue-address" v-model="reissueForm.invoice_address" :disabled="creatingReissue" />
        </div>
      </div>
      <DialogFooter>
        <Button variant="outline" type="button" :disabled="creatingReissue" @click="reissueDialogOpen = false">
          取消
        </Button>
        <Button type="button" :disabled="creatingReissue" @click="handleSubmitReissue">
          <Loader2 v-if="creatingReissue" data-icon="inline-start" aria-hidden="true" class="animate-spin" />
          {{ creatingReissue ? '提交中...' : '提交审批' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <Dialog v-if="!isSourceMode" :open="completeReissueDialogOpen" @update:open="handleCompleteReissueDialogOpenChange">
    <DialogContent v-bind="elevated ? { elevated: true } : {}">
      <DialogHeader>
        <DialogTitle>完成发票重开</DialogTitle>
        <DialogDescription>需要同时上传红字发票和新蓝字发票，发票号码可选。</DialogDescription>
      </DialogHeader>
      <div class="dialog-form">
        <div class="form-field">
          <Label for="red-invoice-number">红字发票号码</Label>
          <Input id="red-invoice-number" v-model="completeReissueForm.red_invoice_number" :disabled="completingReissue" />
        </div>
        <FileAttachment
          title="红字发票文件"
          description="支持 PDF、JPG、PNG、OFD，最大 10MB"
          mode="manage"
          accept=".pdf,.jpg,.jpeg,.png,.ofd"
          :max-size-mb="MAX_INVOICE_FILE_SIZE_MB"
          :files="completeReissueRedFileItems"
          :multiple="false"
          :required="true"
          :disabled="completingReissue"
          :allow-download="false"
          empty-text="点击上传红字发票文件"
          @upload="handleCompleteReissueFileUpload('red', $event)"
          @remove="setCompleteReissueFile('red', null)"
          @error="handleCompleteReissueFileError('red', $event)"
        />
        <p v-if="completeReissueRedFileError" class="text-sm text-tone-danger" role="alert">
          {{ completeReissueRedFileError }}
        </p>
        <div class="form-field">
          <Label for="new-invoice-number">新发票号码</Label>
          <Input id="new-invoice-number" v-model="completeReissueForm.new_invoice_number" :disabled="completingReissue" />
        </div>
        <FileAttachment
          title="新发票文件"
          description="支持 PDF、JPG、PNG、OFD，最大 10MB"
          mode="manage"
          accept=".pdf,.jpg,.jpeg,.png,.ofd"
          :max-size-mb="MAX_INVOICE_FILE_SIZE_MB"
          :files="completeReissueNewFileItems"
          :multiple="false"
          :required="true"
          :disabled="completingReissue"
          :allow-download="false"
          empty-text="点击上传新发票文件"
          @upload="handleCompleteReissueFileUpload('new', $event)"
          @remove="setCompleteReissueFile('new', null)"
          @error="handleCompleteReissueFileError('new', $event)"
        />
        <p v-if="completeReissueNewFileError" class="text-sm text-tone-danger" role="alert">
          {{ completeReissueNewFileError }}
        </p>
      </div>
      <DialogFooter>
        <Button variant="outline" type="button" :disabled="completingReissue" @click="handleCompleteReissueDialogOpenChange(false)">
          取消
        </Button>
        <Button type="button" :disabled="completingReissue" @click="handleCompleteReissue">
          <Loader2 v-if="completingReissue" data-icon="inline-start" aria-hidden="true" class="animate-spin" />
          {{ completingReissue ? '提交中...' : '完成重开' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <InvoiceApplicationFormDialog
    v-if="!isSourceMode"
    v-bind="elevated ? { elevated: true } : {}"
    :open="editDialogOpen"
    mode="edit"
    :application="invoiceInfo"
    @update:open="handleEditDialogOpenChange"
    @success="handleEditSuccess"
  />
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

$invoice-border-width: 1px;
$invoice-empty-min-height: calc(#{var(--touch-target)} * 6 + #{$space-4});

// 申请编号即抽屉标题：等宽、可断行
.type-badge,
.title-type-badge {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 0 $space-2;
  border-radius: var(--radius-sm);
  background: var(--wash-hover);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 20px;
}

.invoice-mobile-hero {
  display: none;
}

// 错误 / 空态由普通 div 承载（抽屉内不再叠 Card）
.state-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: $space-3;
  min-height: $invoice-empty-min-height;
  padding: $space-6;
  background: hsl(var(--card));
  border: $invoice-border-width solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-1);
}

.invoice-detail-group {
  display: flex;
  flex-direction: column;
  gap: $space-3;
  padding-top: $space-4;
  border-top: $invoice-border-width solid var(--hairline);

  &:first-child {
    padding-top: 0;
    border-top: 0;
  }
}

.invoice-detail-group + .invoice-detail-group {
  margin-top: $space-4;
}

.invoice-detail-group-title {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 20px;
}

// 重开记录行：`.reissue-card-meta`（第 N 次 · 状态）是行名称，完成重开在行尾悬停显现
.reissue-card-actions {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
}

.reissue-card-meta {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 20px;
  white-space: nowrap;
}

.reissue-card-meta--title {
  min-width: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 500;
  line-height: var(--line-height-body);
  // 窄栏下「第 N 次 · 已被下一次红冲」放不下时换行，不截断
  white-space: normal;
  overflow-wrap: anywhere;
}

.reissue-number--current {
  color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
  font-weight: 500;
}

// v2 底栏配方：左区（黑色下一步 → 描边红字危险操作）靠左，「编辑」靠 `sm:ml-auto` 贴右
.invoice-sheet-footer {
  padding: $space-4 $space-6;
  border-top: $invoice-border-width solid var(--hairline);
  display: flex;
  flex-direction: row;
  justify-content: flex-start;
  gap: $space-2;
  flex-wrap: wrap;
}

// 冲红 / 删除同属左区；< 768px 收口到顶栏 `···`（见文末媒体查询）
.invoice-sheet-footer__secondary {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: $space-2;
}

.dialog-form {
  display: flex;
  flex-direction: column;
  gap: $space-3;
}

.red-offset-context {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding: $space-3;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-md);
  background: hsl(var(--muted));
}

.red-offset-context__heading {
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 500;
}

.red-offset-context__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-2 $space-4;
}

.red-offset-context__item {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.red-offset-context__item > span {
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.red-offset-context__item > strong {
  overflow: hidden;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.red-offset-context__impact {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 20px;
}

.form-error {
  margin: 0;
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 20px;
}

.dialog-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));

  @media (max-width: $bp-sm - 1) {
    grid-template-columns: 1fr;
  }
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: $space-1;
}

.required-mark {
  margin-left: 2px;
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.field-optional {
  margin-left: 2px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 400;
}

.form-field--full {
  grid-column: 1 / -1;
}

@media (max-width: $bp-sm - 1) {
  .invoice-mobile-hero {
    display: flex;
  }

  .invoice-detail-sheet__body {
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

  .invoice-detail-group + .invoice-detail-group {
    margin-top: 0;
  }

  .mobile-card-after {
    display: flex;
    flex-direction: column;
    gap: var(--mobile-section-gap);
    padding: 4px var(--mobile-card-pad) 14px;
  }

  .state-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .reissue-card-meta {
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .invoice-sheet-footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    padding: 10px 16px calc(10px + var(--safe-bottom));
    background: hsl(var(--card));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: wrap;
    justify-content: stretch;
    gap: 10px;

    :deep(button) {
      flex: 1 1 0;
      min-height: var(--touch-target);
    }
  }

  // 冲红 / 删除 收口至顶栏 `···`
  .invoice-sheet-footer__secondary {
    display: none;
  }

  .red-offset-context__grid {
    grid-template-columns: 1fr;
  }
}
</style>
