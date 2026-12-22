<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import {
  AlertCircle,
  Building2,
  Calendar,
  Clock,
  FileText,
  Hash,
  Percent,
  Receipt,
  RefreshCw,
  UserCheck,
  Wallet
} from 'lucide-vue-next'
import {
  DetailFieldTable,
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailRecordMeta,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  MobileDetailBar,
  ProgressDots,
  SpecTable,
  type DetailInfoItem,
  type SpecTableItem
} from '@/components/ui/detail-sheet'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle
} from '@/components/ui/card'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import ApprovalStatusBadge from '@/components/crmwolf/ApprovalStatusBadge.vue'
import ApprovalProcessStepper from '@/components/ApprovalProcessStepper.vue'
import { approvalRecordSteps, latestRejectComment } from '@/components/approvalRecordPresent'
import PaymentRecordList from '@/components/PaymentRecordList.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import PaymentRecordDialog from '@/components/dialogs/PaymentRecordDialog.vue'
import EditRecordDialog from '@/components/dialogs/EditRecordDialog.vue'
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
  type ApprovalInfo,
  type PaymentPlanResponse,
  type PaymentPlanStatus,
  type PaymentRecordInfo,
  type PaymentRecordResponse,
  type PaymentRecordCreate,
  type PaymentRecordUpdate
} from '@/api/payment'
import type { ApprovalRecord } from '@/schemas/approvalGeneric'
import { useApprovalStore } from '@/stores/approval'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { handleApiError, handleOutcomeUnknown, isOutcomeUnknown } from '@/utils/errorHandler'
import { formatCurrency, formatLocalDate } from '@/utils/format'
import { AmountText, DataViewStatePanel, PersonAvatar } from '@/components/crmwolf'
import MobileAttributeCard, {
  type MobileAttributeItem,
  type MobileAttributeTile
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { toDealJourneyLink, type DealJourneyLink } from '@/components/panels/journeyLink'
import { getStatusPresentation } from '@/utils/statusPresentation'

interface Props {
  elevated?: boolean
  planId: number | null
  visible?: boolean
  embedded?: boolean
  /** 回款记录行能否点开详情；并排右栏（路径最多三级）里传 false，行只留行内操作 */
  recordsInteractive?: boolean
  /** 从业务旅程打开时传 true：抬头右侧不再放「所属旅程 ›」（路径里已有旅程） */
  hideJourneyLink?: boolean
  /** 并排右栏开着时传 true：目录（这份计划）不带底栏 */
  hideFooter?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  visible: true,
  embedded: false,
  recordsInteractive: true,
  hideJourneyLink: false,
  hideFooter: false,
})

const emit = defineEmits<{
  'update:visible': [value: boolean]
  close: []
  refresh: []
  'record-click': [record: PaymentRecordInfo]
  'view-approval': [record: PaymentRecordInfo]
  'view-customer': [customerId: string, plan: PaymentPlanResponse]
  'view-contract': [contractId: number, plan: PaymentPlanResponse]
  'view-journey': [link: DealJourneyLink]
}>()

const approvalStore = useApprovalStore()
const permissionStore = usePermissionStore()
const userStore = useUserStore()
const isMobile = useMobileViewport()

const loading = ref<boolean>(false)
const errorMessage = ref<string>('')
const refreshErrorMessage = ref<string>('')
const paymentPlan = ref<PaymentPlanResponse | null>(null)
const activeRequestId = ref<number>(0)

// Dialog state
const registerDialogOpen = ref<boolean>(false)
const paymentRecordIdempotencyKey = ref<string | null>(null)
const paymentRecordCommandOptions = ref<CommandRequestOptions | null>(null)
const editDialogOpen = ref<boolean>(false)
const selectedRecord = ref<PaymentRecordInfo | null>(null)
const registerSubmitting = ref<boolean>(false)
const editSubmitting = ref<boolean>(false)
const approvalSubmitting = ref<boolean>(false)
const isResubmitMode = ref<boolean>(false)

// Default amount for register dialog
const registerDefaultAmount = computed<number | null>(() => {
  if (paymentPlan.value === null) return null
  return paymentPlan.value.remaining_amount ?? paymentPlan.value.planned_amount ?? 0
})
const registerDefaultPayerName = computed<string>(() =>
  // 实际付款方默认取交易主体；未指定或看不到主体时回落客户名
  paymentPlan.value?.trade_party_name?.trim() ?? paymentPlan.value?.customer_name?.trim() ?? ''
)

const latestRecord = computed<PaymentRecordInfo | null>(() => {
  const records = paymentPlan.value?.payment_records ?? []
  return records.length === 0 ? null : records[records.length - 1] ?? null
})

const hasPendingRecord = computed<boolean>(() => latestRecord.value?.confirmation_status === 'PENDING')
const latestApproval = computed<ApprovalInfo | null>(() => paymentPlan.value?.latest_approval ?? null)
const hasRejectedApproval = computed<boolean>(() => latestApproval.value?.status === 'REJECTED')
const hasPendingApproval = computed<boolean>(() => latestApproval.value?.status === 'PENDING')
const canRegisterPayment = computed<boolean>(() => paymentPlan.value !== null && paymentPlan.value.status !== 'COMPLETED')
const canEditAnyRecord = computed<boolean>(() => permissionStore.hasPermission('payment:record:edit'))
const canSubmitApproval = computed<boolean>(() => {
  return paymentPlan.value !== null && canRegisterPayment.value && hasPendingRecord.value && latestApproval.value === null
})
const canResubmitApproval = computed<boolean>(() => {
  return paymentPlan.value !== null && canRegisterPayment.value && hasRejectedApproval.value
})
const hasDesktopFooterAction = computed<boolean>(() => {
  return canRegisterPayment.value || canSubmitApproval.value || canResubmitApproval.value
})

const rejectionReason = computed<string | null>(() => {
  const approval = latestApproval.value
  if (approval === null || approval.status !== 'REJECTED') return null
  if (approval.reject_reason !== undefined && approval.reject_reason.trim() !== '') return approval.reject_reason

  const rejectedNode = approval.nodes.find((node) => node.status === 'REJECT' || node.status === 'REJECTED')
  return rejectedNode?.comment ?? '审批被驳回，请查看详情'
})

const canEditRecord = (record: PaymentRecordInfo): boolean => {
  if (latestRecord.value?.id === record.id && latestApproval.value?.status === 'PENDING') return false
  if (record.approval?.status === 'PENDING') return false
  if (record.approval_phase !== 'draft' && record.approval_phase !== 'rejected') return false
  if (record.confirmation_status === 'CONFIRMED') return false
  if (canEditAnyRecord.value) return true
  return record.creator_id === String(userStore.userInfo?.id ?? '')
}

const currentApproverName = computed<string>(() => {
  const approval = latestApproval.value
  if (approval === null || approval.status !== 'PENDING') return '-'

  const pendingNode = approval.nodes.find((node) => node.status === 'PENDING')
  return pendingNode?.approver_name ?? '待分配'
})

const approvalStepperRecords = computed<ApprovalRecord[]>(() => {
  const approval = latestApproval.value
  if (approval === null) return []

  const records: ApprovalRecord[] = [
    {
      id: approval.id,
      approval_id: approval.id,
      node_id: null,
      node_name: '提交申请',
      approver_id: approval.submitter_id,
      approver_name: approval.submitter_name,
      approver_status: null,
      approver_status_display: null,
      action: 'SUBMIT',
      comment: null,
      created_time: approval.created_time,
    },
  ]

  approval.nodes.forEach((node) => {
    const isApproved = node.status === 'APPROVE' || node.status === 'APPROVED'
    const isRejected = node.status === 'REJECT' || node.status === 'REJECTED'
    if (!isApproved && !isRejected) return

    records.push({
      id: node.id,
      approval_id: approval.id,
      node_id: node.id,
      node_name: node.node_name,
      approver_id: node.approver_id ?? null,
      approver_name: node.approver_name ?? null,
      approver_status: null,
      approver_status_display: null,
      action: isRejected ? 'REJECT' : 'APPROVE',
      comment: node.comment ?? null,
      created_time: node.approved_time ?? approval.created_time,
    })
  })

  return records
})

const paymentProgress = computed<number>(() => {
  const plan = paymentPlan.value
  if (plan === null || plan.planned_amount <= 0) return 0
  const paidAmount = plan.paid_amount ?? 0
  return Math.min(100, Math.round((paidAmount / plan.planned_amount) * 100))
})

const fetchPaymentPlanDetail = async (
  planId: number,
  options: { preserveExisting?: boolean } = {},
): Promise<boolean> => {
  const requestId = activeRequestId.value + 1
  activeRequestId.value = requestId
  const preserveExisting = options.preserveExisting === true && paymentPlan.value !== null
  loading.value = true
  errorMessage.value = ''
  refreshErrorMessage.value = ''
  if (!preserveExisting) {
    paymentPlan.value = null
  }

  try {
    const data = await paymentApi.getPaymentPlanDetail(planId)
    if (requestId !== activeRequestId.value) return false
    paymentPlan.value = data
    return true
  } catch (error: unknown) {
    if (requestId !== activeRequestId.value) return false
    if (preserveExisting) {
      refreshErrorMessage.value = '回款计划已完成操作，但详情刷新失败，请重新加载。'
    } else {
      errorMessage.value = '回款计划加载失败，请稍后重试'
    }
    handleApiError(error, '获取回款计划详情')
    return false
  } finally {
    if (requestId === activeRequestId.value) {
      loading.value = false
    }
  }
}

const resetState = (): void => {
  activeRequestId.value += 1
  loading.value = false
  errorMessage.value = ''
  refreshErrorMessage.value = ''
  paymentPlan.value = null
}

const handleRetry = (): void => {
  if (props.planId !== null) {
    void fetchPaymentPlanDetail(props.planId, { preserveExisting: paymentPlan.value !== null })
  }
}

const handleRegisterPayment = (): void => {
  if (paymentPlan.value === null || !canRegisterPayment.value) return
  registerDialogOpen.value = true
  const commandOptions = createCommandRequestOptions()
  paymentRecordCommandOptions.value = commandOptions
  paymentRecordIdempotencyKey.value = commandOptions.idempotencyKey ?? null
}

const handleRegisterDialogOpenChange = (open: boolean): void => {
  registerDialogOpen.value = open
  if (!open && !registerSubmitting.value) {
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

const handleRegisterSubmit = async (payload: PaymentRecordCreate): Promise<void> => {
  const plan = paymentPlan.value
  if (plan === null) return

  registerSubmitting.value = true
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
    registerDialogOpen.value = false
    paymentRecordIdempotencyKey.value = null
    paymentRecordCommandOptions.value = null
    const refreshed = await fetchPaymentPlanDetail(plan.id, { preserveExisting: true })
    const updatedPlan = paymentPlan.value
    const statusLabel = updatedPlan?.status === 'COMPLETED'
      ? '已登记'
      : updatedPlan?.status === 'PARTIAL'
        ? '部分回款'
        : updatedPlan?.status === 'OVERDUE'
          ? '已逾期'
          : '待登记'
    toast.success(
      `回款登记成功，本次登记 ¥${payload.actual_amount.toFixed(2)}，剩余 ¥${(updatedPlan?.remaining_amount ?? 0).toFixed(2)}，计划状态：${statusLabel}`,
      {
        description: refreshed
          ? '回款计划详情已同步。'
          : '回款已登记，但计划详情刷新失败，请稍后重试。',
      },
    )
    emit('refresh')
  } catch (error: unknown) {
    handleApiError(error, '登记回款')
  } finally {
    registerSubmitting.value = false
  }
}

const handleRecordClick = (record: PaymentRecordInfo): void => {
  emit('record-click', record)
}

const handleEditRecord = (record: PaymentRecordInfo): void => {
  editRecord(record, false)
}

/** 右栏里的回款记录要修改 / 重新提交：复用这里的编辑弹窗 */
const editRecord = (record: PaymentRecordInfo, resubmit: boolean): void => {
  selectedRecord.value = record
  isResubmitMode.value = resubmit
  editDialogOpen.value = true
}

const handleEditSubmit = async (recordId: number, payload: PaymentRecordUpdate): Promise<void> => {
  const plan = paymentPlan.value
  if (plan === null) return

  editSubmitting.value = true
  try {
    await paymentApi.updatePaymentRecord(recordId, payload)

    // If resubmit mode, also submit approval
    let actionMessage: string
    if (isResubmitMode.value) {
      const res = await approvalStore.submitEntity('PAYMENT', recordId)
      actionMessage = res.approval_id === 0 ? '未配置审批流，已转为财务确认' : '已重新提交审批'
    } else {
      actionMessage = '回款记录已更新'
    }

    editDialogOpen.value = false
    selectedRecord.value = null
    isResubmitMode.value = false
    const refreshed = await fetchPaymentPlanDetail(plan.id, { preserveExisting: true })
    toast.success(actionMessage, {
      description: refreshed
        ? '回款计划详情已同步。'
        : '操作已完成，但计划详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error: unknown) {
    handleApiError(error, isResubmitMode.value ? '重新提交审批' : '修改回款记录')
  } finally {
    editSubmitting.value = false
  }
}

const handleViewApproval = (record: PaymentRecordInfo): void => {
  emit('view-approval', record)
}

const handleViewCustomer = (): void => {
  const plan = paymentPlan.value
  const customerId = plan?.customer_id
  if (plan === null || typeof customerId !== 'string' || customerId.trim() === '') return
  emit('view-customer', customerId, plan)
}

const handleViewContract = (): void => {
  const plan = paymentPlan.value
  if (plan === null) return
  emit('view-contract', plan.contract_id, plan)
}

// 抬头「所属旅程」：完整的链接交给宿主（独立抽屉开在右栏 / 旅程内退回旅程栈 / 手机跳客户页）
const journeyLink = computed<DealJourneyLink | null>(() =>
  paymentPlan.value === null ? null : toDealJourneyLink(paymentPlan.value)
)
const journeyLinkLabel = computed<string>(() =>
  journeyLink.value === null ? '' : `所属旅程 ${journeyLink.value.journeyName}`
)
const handleViewJourney = (): void => {
  const link = journeyLink.value
  if (link === null) return
  emit('view-journey', link)
}

/** 路径第一段用的计划名：期次 › 计划编号 › 类型名 */
const title = computed<string>(() => {
  const plan = paymentPlan.value
  if (plan === null) return '回款计划'
  const stage = plan.stage_name.trim()
  if (stage !== '') return stage
  const number = plan.plan_number?.trim()
  return number === undefined || number === '' ? '回款计划' : number
})

const handleSubmitApproval = async (): Promise<void> => {
  const plan = paymentPlan.value
  const record = latestRecord.value
  if (plan === null || record === null || !canSubmitApproval.value) return

  approvalSubmitting.value = true
  try {
    const res = await approvalStore.submitEntity('PAYMENT', record.id)
    const actionMessage = res.approval_id === 0
      ? '未配置审批流，已转为财务确认'
      : '已提交审批，等待审批人处理'
    const refreshed = await fetchPaymentPlanDetail(plan.id, { preserveExisting: true })
    toast.success(actionMessage, {
      description: refreshed
        ? '回款计划详情已同步。'
        : '操作已完成，但计划详情刷新失败，请稍后重试。',
    })
    emit('refresh')
  } catch (error: unknown) {
    handleApiError(error, '提交审批')
  } finally {
    approvalSubmitting.value = false
  }
}

const handleResubmitApproval = (): void => {
  const record = latestRecord.value
  if (record === null || !canResubmitApproval.value) return
  editRecord(record, true)
}

/** 宿主（并排抽屉）刷新左栏这份计划：没加载到就什么都不做 */
const refresh = async (): Promise<boolean> => {
  const plan = paymentPlan.value
  if (plan === null || props.planId === null) return false
  return fetchPaymentPlanDetail(plan.id, { preserveExisting: true })
}

defineExpose({
  refresh,
  title,
  editRecord
})

const mapPaymentPlanStatus = (status: string): string => {
  const statusMap: Record<PaymentPlanStatus, string> = {
    PENDING: 'pending',
    OVERDUE: 'overdue',
    PARTIAL: 'partial',
    COMPLETED: 'completed',
    INVALIDATED: 'invalidated'
  }
  return Object.prototype.hasOwnProperty.call(statusMap, status) ? statusMap[status as PaymentPlanStatus] : status
}

const formatDate = (dateStr: string | undefined): string => {
  if (dateStr === undefined || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  return Number.isNaN(date.getTime()) ? '-' : formatLocalDate(date)
}

const formatDateTime = (dateStr: string | undefined): string => {
  if (dateStr === undefined || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  if (Number.isNaN(date.getTime())) return '-'
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

const formatText = (value: string | number | boolean | undefined | null): string => {
  if (value === undefined || value === null || value === '') return '-'
  return String(value)
}

// The server nulls invoice aggregates when the viewer lacks invoice:view:*.
const canViewInvoices = computed<boolean>(() => paymentPlan.value?.invoice_count !== null)

const formatInvoiceCount = (count: number | null | undefined): string => {
  return `${count ?? 0} 张`
}

// ---------- 桌面纸面骨架（顶栏事实行 / 信息条 / 档案） ----------

/** 事实行（v2 图 78）只放客户；编号走 #facts（等宽、可复制），合同与日期在「计划信息」 */
const planHeroFacts = computed<string[]>(() => {
  const plan = paymentPlan.value
  if (plan === null) return []
  return [plan.customer_name?.trim() ?? ''].filter((fact) => fact !== '')
})

const planInfoItems = computed<DetailInfoItem[]>(() => {
  const plan = paymentPlan.value
  if (plan === null) return []
  const invoiceCount = plan.invoice_count ?? 0
  return [
    // 期数（第 N 期 / 共 M 期）暂无数据源，按约定退化为 -
    { key: 'planned', label: '计划', value: formatCurrency(plan.planned_amount), sub: '-' },
    { key: 'paid', label: '已回款', value: formatCurrency(plan.paid_amount ?? 0), sub: '—' },
    { key: 'progress', label: '完成度', value: `${paymentProgress.value}%`, progress: paymentProgress.value },
    {
      key: 'invoice',
      label: '发票',
      value: canViewInvoices.value ? formatInvoiceCount(plan.invoice_count) : undefined,
      sub: canViewInvoices.value ? (invoiceCount > 0 ? '已开票' : '未开票') : undefined
    }
  ]
})

// 自己的信息：v2 字段网格
const planFieldItems = computed<SpecTableItem[]>(() => {
  const plan = paymentPlan.value
  if (plan === null) return []
  return [
    { key: 'plan_number', label: '计划编号', value: formatText(plan.plan_number), mono: true },
    // 期次（第 N 期 / 共 M 期）暂无数据源，按约定退化为 -
    { key: 'installment', label: '期次' },
    { key: 'planned_amount', label: '金额', value: formatCurrency(plan.planned_amount) },
    { key: 'due_date', label: '日期', value: formatDate(plan.due_date), mono: true },
    {
      key: 'status',
      label: '状态',
      value: getStatusPresentation('paymentPlan', mapPaymentPlanStatus(plan.status)).label
    },
    // 发票汇总受发票查看权限约束：服务端无权限时置空，整格不出现
    ...(canViewInvoices.value
      ? [{ key: 'invoiced_amount', label: '已开票金额', value: formatCurrency(plan.invoiced_amount ?? 0) }]
      : []),
    // 主体名称是长值：各占一行，免得在 4 列 / 3 列的格子里被截断
    { key: 'trade_party_name', label: '交易主体', value: formatText(plan.trade_party_name), wide: true },
    { key: 'customer_name', label: '客户', value: formatText(plan.customer_name), wide: true },
    // 抬头事实行不再放合同名，这份计划属于哪份合同在字段网格里看
    { key: 'contract_name', label: '合同', value: formatText(plan.contract_name), wide: true }
  ]
})

const approvalArchiveItems = computed<SpecTableItem[]>(() => {
  const approval = latestApproval.value
  if (approval === null) return []
  return [
    { key: 'approver', label: '审批人' },
    { key: 'created_time', label: '提交时间', value: formatDateTime(approval.created_time) }
  ]
})

const paymentPlanMobileTiles = computed<MobileAttributeTile[]>(() => {
  const plan = paymentPlan.value
  if (plan === null) return []
  return [
    {
      key: 'remaining_amount',
      label: '待回款金额',
      icon: Wallet,
      emphasis: true,
      numeric: true,
      empty: false
    },
    ...(canViewInvoices.value
      ? [{
          key: 'invoiced_amount',
          label: '已开票金额',
          icon: Receipt,
          emphasis: true,
          numeric: true,
          empty: false
        }]
      : []),
    {
      key: 'due_date',
      label: '计划日期',
      value: formatDate(plan.due_date),
      icon: Calendar,
      numeric: true
    },
    {
      key: 'progress',
      label: '完成度',
      value: `${paymentProgress.value}%`,
      icon: Percent,
      numeric: true
    }
  ]
})

const paymentPlanMobileItems = computed<MobileAttributeItem[]>(() => {
  const plan = paymentPlan.value
  if (plan === null) return []
  return [
    {
      key: 'customer_name',
      label: '客户名称',
      value: formatText(plan.customer_name),
      icon: Building2
    },
    {
      key: 'contract_name',
      label: '合同名称',
      value: formatText(plan.contract_name),
      icon: FileText
    },
    {
      key: 'plan_number',
      label: '计划编号',
      value: formatText(plan.plan_number),
      icon: Hash,
      mono: true
    },
    ...(canViewInvoices.value
      ? [{
          key: 'invoice_count',
          label: '发票数量',
          value: formatInvoiceCount(plan.invoice_count),
          icon: Receipt,
          mono: true
        }]
      : [])
  ]
})

const approvalSummaryMobileItems = computed<MobileAttributeItem[]>(() => {
  const approval = latestApproval.value
  if (approval === null) return []
  return [
    {
      key: 'approver',
      label: '审批人',
      value: currentApproverName.value,
      icon: UserCheck
    },
    {
      key: 'created_time',
      label: '提交时间',
      value: formatDateTime(approval.created_time),
      icon: Clock,
      mono: true
    }
  ]
})

watch(
  [(): boolean => props.visible, (): number | null => props.planId],
  ([visible, planId]): void => {
    if (!visible) {
      resetState()
    } else if (planId !== null) {
      void fetchPaymentPlanDetail(planId)
    } else {
      resetState()
    }
  },
  { immediate: true }
)
</script>

<template>

  <div class="detail-embedded-content">
      <MobileDetailBar
        v-if="!embedded"
        title="回款计划详情"
        @back="emit('close')"
      />

      <!-- 桌面顶栏：抽屉本体即唯一白卡（< 768px 由移动顶栏与移动摘要卡承担） -->
      <DetailSheetHead>
        <DetailHero
          :title="paymentPlan?.stage_name || '回款计划详情'"
          :initial="paymentPlan?.stage_name?.charAt(0) || '款'"
        >
          <template v-if="paymentPlan" #facts>
            <span v-if="paymentPlan.plan_number" class="contents">
              <CopyableText :value="paymentPlan.plan_number" label="计划编号" />
            </span>
            <span v-for="fact in planHeroFacts" :key="fact">{{ fact }}</span>
          </template>
          <template v-if="journeyLink && !hideJourneyLink" #journey>
            <Button
              variant="link"
              type="button"
              data-testid="payment-plan-journey-link"
              :aria-label="journeyLinkLabel"
              @click="handleViewJourney"
            >
              所属旅程 <span aria-hidden="true">›</span>
            </Button>
          </template>
          <template v-if="paymentPlan" #badge>
            <StatusBadge
              :status="mapPaymentPlanStatus(paymentPlan.status)"
              type="paymentPlan"
            />
            <ApprovalStatusBadge v-if="latestApproval" :status="latestApproval.status" />
          </template>
          <template v-if="paymentPlan" #kpi>
            <DetailSheetKpiBox
              label="待回款"
              :value="formatCurrency(paymentPlan.remaining_amount ?? 0)"
            />
          </template>
        </DetailHero>
      </DetailSheetHead>

      <ScrollArea class="payment-sheet-scroll">
        <div class="sheet-body relative flex h-full flex-col gap-space-6 max-sm:gap-space-4 p-space-6">
          <div v-if="!loading && errorMessage && !paymentPlan" class="state-card">
            <div class="state-card-content">
              <DataViewStatePanel
                state="error"
                :error-title="errorMessage || '回款计划加载失败'"
                error-description="请检查网络连接后重试。"
                @retry="handleRetry"
              >
                <template #error-action>
                  <Button variant="outline" type="button" @click="handleRetry">
                    <RefreshCw data-icon="inline-start" class="h-3.5 w-3.5" aria-hidden="true" />
                    重新加载
                  </Button>
                </template>
              </DataViewStatePanel>
            </div>
          </div>

          <DataViewStatePanel
            v-else
            class="payment-plan-sections"
            :state="loading && !paymentPlan ? 'loading' : loading && paymentPlan ? 'refreshing' : paymentPlan ? 'ready' : 'empty'"
            empty-title="暂无回款计划信息"
            empty-description="请选择一个回款计划查看详情。"
            @retry="handleRetry"
          >
            <template #loading>
              <DetailSheetSkeleton :cards="3" />
            </template>
            <template #default>
              <Alert v-if="refreshErrorMessage" class="mb-4" role="status" aria-live="polite">
                <AlertCircle aria-hidden="true" />
                <AlertTitle>详情刷新失败</AlertTitle>
                <AlertDescription class="flex flex-wrap items-center gap-2">
                  <span>{{ refreshErrorMessage }}</span>
                  <Button variant="outline" size="sm" type="button" @click="handleRetry">
                    <RefreshCw data-icon="inline-start" class="h-3.5 w-3.5" aria-hidden="true" />
                    重新加载
                  </Button>
                </AlertDescription>
              </Alert>
              <template v-if="paymentPlan">
                <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
                <section class="payment-plan-mobile-hero mobile-detail-hero" aria-label="回款计划摘要">
                  <div class="mobile-detail-hero__head">
                    <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                      <AvatarFallback>{{ paymentPlan.stage_name.charAt(0) || '款' }}</AvatarFallback>
                    </Avatar>
                    <div class="mobile-detail-hero__heading">
                      <h2 class="mobile-detail-hero__title">
                        {{ paymentPlan.stage_name || '回款计划详情' }}
                      </h2>
                      <div class="mobile-detail-hero__meta">
                        <StatusBadge
                          :status="mapPaymentPlanStatus(paymentPlan.status)"
                          type="paymentPlan"
                        />
                        <span v-if="paymentPlan.customer_name">{{ paymentPlan.customer_name }}</span>
                      </div>
                    </div>
                  </div>
                  <div class="mobile-detail-hero__kpis">
                    <div class="mobile-detail-hero__kpi">
                      <span class="mobile-detail-hero__kpi-label">计划</span>
                      <span class="mobile-detail-hero__kpi-value">
                        <AmountText :value="paymentPlan.planned_amount" size="sm" tone="warning" />
                      </span>
                    </div>
                    <div class="mobile-detail-hero__kpi">
                      <span class="mobile-detail-hero__kpi-label">已回款</span>
                      <span class="mobile-detail-hero__kpi-value">
                        <AmountText :value="paymentPlan.paid_amount ?? 0" size="sm" />
                      </span>
                    </div>
                    <div class="mobile-detail-hero__kpi">
                      <span class="mobile-detail-hero__kpi-label">待回款</span>
                      <span class="mobile-detail-hero__kpi-value">
                        <AmountText :value="paymentPlan.remaining_amount ?? 0" size="sm" tone="primary" />
                      </span>
                    </div>
                  </div>
                </section>

                <!-- 桌面纸面骨架：信息条 + 单栏分组（< 768px 由属性卡与卡片列表承担） -->
                <template v-if="!isMobile">
                  <DetailInfoStrip :items="planInfoItems" />

                  <div class="payment-detail-columns flex min-w-0 flex-col">
                    <DetailGroup title="计划信息">
                      <DetailFieldTable :items="planFieldItems">
                        <template #value-plan_number>
                          <CopyableText
                            v-if="paymentPlan.plan_number"
                            :value="paymentPlan.plan_number"
                            label="计划编号"
                          />
                          <span v-else>-</span>
                        </template>
                      </DetailFieldTable>
                    </DetailGroup>

                    <DetailGroup title="审批进度">
                      <div
                        v-if="latestApproval === null"
                        class="flex min-h-10 items-center px-2 text-body text-muted-foreground"
                        role="status"
                      >
                        尚未提交审批
                      </div>
                      <template v-else>
                        <Alert v-if="hasRejectedApproval" variant="destructive">
                          <AlertCircle aria-hidden="true" />
                          <AlertTitle>审批被驳回</AlertTitle>
                          <AlertDescription>{{ rejectionReason ?? '请查看驳回原因并修正后重新提交' }}</AlertDescription>
                        </Alert>

                        <SpecTable :items="approvalArchiveItems">
                          <template #value-approver>
                            <PersonAvatar
                              :name="currentApproverName"
                              :seed="currentApproverName"
                              :empty-text="currentApproverName === '待分配' ? '待分配' : '-'"
                            />
                          </template>
                        </SpecTable>

                        <!-- 和其他抽屉同一套：只读进度点；最近一次驳回的理由单独露出 -->
                        <ProgressDots :steps="approvalRecordSteps(approvalStepperRecords, '', hasPendingApproval)" />
                        <p v-if="latestRejectComment(approvalStepperRecords) !== ''" class="payment-plan-approval__reject">
                          {{ latestRejectComment(approvalStepperRecords) }}
                        </p>
                      </template>
                    </DetailGroup>

                    <PaymentRecordList
                      variant="rows"
                      :records="paymentPlan.payment_records"
                      :interactive="recordsInteractive"
                      :can-register="false"
                      :can-edit-record="canEditRecord"
                      @register="handleRegisterPayment"
                      @record-click="handleRecordClick"
                      @edit-record="handleEditRecord"
                      @view-approval="handleViewApproval"
                    />

                    <!-- 档案：什么时候建、什么时候改——字段表底下一行（详情接口不带创建人姓名，不写泛称） -->
                    <DetailRecordMeta v-if="paymentPlan">
                      <span>创建 · {{ formatDateTime(paymentPlan.created_time) }}</span>
                      <span class="record-meta__sep" aria-hidden="true">·</span>
                      <span>最后修改 {{ formatDateTime(paymentPlan.last_modified_time) }}</span>
                    </DetailRecordMeta>
                  </div>
                </template>

                <!-- 移动端：属性卡 + 卡片列表 + 审批卡（皮肤不变） -->
                <template v-else>
                  <MobileAttributeCard
                    title="基本信息"
                    :tiles="paymentPlanMobileTiles"
                    :items="paymentPlanMobileItems"
                  >
                    <template #tile-remaining_amount>
                      <AmountText :value="paymentPlan.remaining_amount ?? 0" tone="primary" />
                    </template>
                    <template #tile-invoiced_amount>
                      <AmountText :value="paymentPlan.invoiced_amount ?? 0" tone="warning" />
                    </template>
                    <template #item-customer_name>
                      <button
                        v-if="paymentPlan.customer_id !== null && paymentPlan.customer_id !== undefined && paymentPlan.customer_id !== ''"
                        type="button"
                        class="mobile-kv-row__link mobile-kv-action-link"
                        :aria-label="`查看客户 ${paymentPlan.customer_name ?? '未知客户'}`"
                        @click="handleViewCustomer"
                      >
                        {{ formatText(paymentPlan.customer_name) }}
                      </button>
                      <span v-else>{{ formatText(paymentPlan.customer_name) }}</span>
                    </template>
                    <template #item-contract_name>
                      <button
                        type="button"
                        class="mobile-kv-row__link mobile-kv-action-link"
                        :aria-label="`查看合同 ${paymentPlan.contract_name ?? '未知合同'}`"
                        @click="handleViewContract"
                      >
                        {{ formatText(paymentPlan.contract_name) }}
                      </button>
                    </template>
                  </MobileAttributeCard>

                  <PaymentRecordList
                    :records="paymentPlan.payment_records"
                    :can-register="canRegisterPayment"
                    :can-edit-record="canEditRecord"
                    @register="handleRegisterPayment"
                    @record-click="handleRecordClick"
                    @edit-record="handleEditRecord"
                    @view-approval="handleViewApproval"
                  />

                  <Card v-if="latestApproval" class="approval-card">
                    <CardHeader class="section-heading approval-heading">
                      <div>
                        <CardTitle class="section-title">审批进度</CardTitle>
                        <CardDescription class="sm:hidden">最新回款记录的审批状态。</CardDescription>
                      </div>
                      <ApprovalStatusBadge :status="latestApproval.status" />
                    </CardHeader>
                    <CardContent class="section-content approval-content">
                      <Alert v-if="hasRejectedApproval" variant="destructive">
                        <AlertCircle aria-hidden="true" />
                        <AlertTitle>审批被驳回</AlertTitle>
                        <AlertDescription>{{ rejectionReason ?? '请查看驳回原因并修正后重新提交' }}</AlertDescription>
                      </Alert>

                      <MobileAttributeCard
                        class="approval-summary-mobile-card"
                        :items="approvalSummaryMobileItems"
                        :hide-progress="true"
                        :disable-collapse="true"
                      />

                      <ApprovalProcessStepper
                        :records="approvalStepperRecords"
                        :is-pending="hasPendingApproval"
                      />
                    </CardContent>
                  </Card>
                </template>
              </template>
            </template>
          </DataViewStatePanel>
        </div>
      </ScrollArea>

      <!-- 底栏配方：左 登记回款（当前下一步）+ 提交 / 重新提交审批（描边）；本抽屉没有整单编辑，无右侧按钮 -->
      <DetailSheetFooter
        v-if="hasDesktopFooterAction && !hideFooter"
        class="payment-sheet-footer mobile-detail-sheet-footer"
        :class="{ 'mobile-detail-sheet-footer--empty': !hasDesktopFooterAction }"
      >
        <Button
          v-if="canRegisterPayment"
          variant="default"
          type="button"
          :disabled="registerSubmitting"
          @click="handleRegisterPayment"
        >
          登记回款
        </Button>
        <Button
          v-if="canResubmitApproval"
          variant="outline"
          type="button"
          :disabled="editSubmitting"
          @click="handleResubmitApproval"
        >
          {{ editSubmitting ? '提交中...' : '重新提交审批' }}
        </Button>
        <Button
          v-if="canSubmitApproval"
          variant="outline"
          type="button"
          :disabled="approvalSubmitting"
          @click="handleSubmitApproval"
        >
          {{ approvalSubmitting ? '提交中...' : '提交审批' }}
        </Button>
      </DetailSheetFooter>
  </div>

  <!-- Register payment dialog -->
  <PaymentRecordDialog v-bind="elevated ? { elevated: true } : {}"
    :open="registerDialogOpen"
    :payment-plan-id="paymentPlan?.id ?? null"
    :default-amount="registerDefaultAmount"
    :default-payer-name="registerDefaultPayerName"
    :submitting="registerSubmitting"
    @update:open="handleRegisterDialogOpenChange"
    @submit="handleRegisterSubmit"
  />

  <!-- Edit record dialog (also used for resubmit) -->
  <EditRecordDialog v-bind="elevated ? { elevated: true } : {}"
    :open="editDialogOpen"
    :record="selectedRecord"
    :submitting="editSubmitting"
    @update:open="(value) => { editDialogOpen = value; if (!value) { isResubmitMode = false; selectedRecord = null; } }"
    @submit="handleEditSubmit"
  />

</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

$payment-border-width: 1px;
$payment-empty-min-height: calc(#{var(--touch-target)} * 6 + #{$space-4});

.detail-embedded-content {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: hsl(var(--card));
}

// 字段网格的 @container 断点要就近的尺寸容器；内嵌面（旅程右栏等没有 DetailSheetContent 的宿主）由这一层承担
.payment-detail-columns {
  container-type: inline-size;
}

.payment-sheet-scroll {
  flex: 1 1 auto;
  min-height: 0;
}

.payment-plan-sections {
  display: flex;
  flex-direction: column;
  // 桌面正文段落间距统一 24；手机在下面的媒体查询里回到 --mobile-section-gap
  gap: $space-6;
}

// 错误态 / 空态容器（普通 div）与移动端审批卡
.approval-card,
.state-card {
  background: hsl(var(--card));
  border: $payment-border-width solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-1);
}

.section-heading {
  padding: $space-3 $space-4;
  border-bottom: $payment-border-width solid var(--hairline);
  display: flex;
  flex-direction: column;
  gap: $space-1;
}

.section-title {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  font-weight: 600;
}

.section-content {
  padding: $space-4;
}

.approval-heading {
  flex-direction: row;
  align-items: flex-start;
  justify-content: space-between;
  gap: $space-3;
}

.approval-content {
  display: flex;
  flex-direction: column;
  gap: $space-4;
}

.state-card-content {
  min-height: $payment-empty-min-height;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: $space-3;
  padding: $space-6;
}

.payment-sheet-footer {
  padding: $space-4 $space-6;
  border-top: $payment-border-width solid var(--hairline);
  display: flex;
  flex: 0 0 auto;
  flex-direction: row;
  // 底栏配方的左侧动作组靠左；<768px 的移动底栏在下方媒体查询里改为拉伸铺满
  justify-content: flex-start;
  gap: $space-2;
  flex-wrap: wrap;

}

.payment-plan-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .detail-embedded-content {
    background: hsl(var(--background));
  }

  .payment-plan-mobile-hero {
    display: flex;
  }

  .sheet-body {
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

  .payment-plan-sections {
    gap: var(--mobile-section-gap);
  }

  .approval-card,
  .state-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .mobile-kv-action-link {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    min-height: 40px;
    margin: -9px 0;
    padding: 0;
    border: none;
    background: transparent;
    text-align: right;
    cursor: pointer;
    overflow-wrap: anywhere;

    &:focus-visible {
      outline: 2px solid hsl(var(--ring) / 0.5);
      outline-offset: 2px;
      border-radius: 4px;
    }
  }

  .approval-summary-mobile-card {
    background: hsl(var(--muted) / 0.4);
    box-shadow: none;
    border-radius: 12px;
  }

  .section-heading {
    padding: 12px var(--mobile-card-pad) 4px;
    border-bottom: none;
  }

  .section-content {
    padding: 4px var(--mobile-card-pad) 14px;
  }

  .approval-heading {
    flex-wrap: wrap;
  }

  .attribute-value {
    overflow-wrap: anywhere;
  }

  .payment-sheet-footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    padding: 10px 16px calc(10px + var(--safe-bottom));
    background: hsl(var(--card));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: nowrap;
    // 手机端保持原有左右次序（审批动作在左、登记回款在右）；桌面按底栏配方把登记回款排在最前
    flex-direction: row-reverse;
    justify-content: stretch;
    gap: 10px;

    :deep(button) {
      flex: 1 1 0;
      min-height: var(--touch-target);
    }
  }
}


.payment-plan-approval__reject {
  margin: $space-1 0 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  overflow-wrap: anywhere;
}
</style>
