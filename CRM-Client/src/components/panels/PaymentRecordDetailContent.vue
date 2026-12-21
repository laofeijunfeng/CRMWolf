<script setup lang="ts">
/**
 * PaymentRecordDetailContent - 回款记录详情正文（抽屉 / 内嵌 / 只读下钻共用）
 *
 * 桌面为纸面抽屉：顶栏 DetailSheetHead + DetailHero（阶段名 / 可复制编号 / 确认与审批状态 /
 * 客户 · 合同 · 回款日期 / 所属旅程链接 / 回款金额）→ 信息条 → 单栏分组（基本信息 · 审批进度 · 凭证 · 档案）。
 * 移动端（< 768px）沿用 MobileDetailBar + 移动 Hero + MobileAttributeCard，皮肤与交互不变。
 *
 * Design: shadcn-vue + base.css 设计令牌.
 * Accessibility: focus-visible states, aria labels, touch targets >= 44px, semantic status display.
 */
import { computed, ref, watch } from 'vue'
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  Eye,
  FileText,
  Hash,
  Layers,
  RefreshCw,
  ShieldCheck,
  User,
  UserPlus,
  Users,
  Wallet
} from 'lucide-vue-next'
import {
  DetailGroup,
  DetailHero,
  DetailInfoStrip,
  DetailSheetFooter,
  DetailSheetHead,
  DetailSheetKpiBox,
  DetailSheetSkeleton,
  FileRow,
  MobileDetailBar,
  SpecTable,
  type DetailInfoItem,
  type SpecTableItem
} from '@/components/ui/detail-sheet'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { ScrollArea } from '@/components/ui/scroll-area'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import ApprovalStatusBadge from '@/components/crmwolf/ApprovalStatusBadge.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { AmountText, DataViewStatePanel, FilePreviewDialog, PersonAvatar, RefreshProgressBar } from '@/components/crmwolf'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getFileIcon, getFilePreviewKind, getFileTypeLabel } from '@/components/crmwolf/filePreview'
import type { FileAttachmentItem } from '@/types/fileAttachment'
import paymentApi, {
  type ApprovalInfo,
  type ApprovalInfoLite,
  type PaymentComposition,
  type PaymentPlanStatusSummary,
  type PaymentRecordDetailResponse,
  type PaymentRecordInfo
} from '@/api/payment'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { formatCurrency, formatLocalDate } from '@/utils/format'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { toDealJourneyLink, type DealJourneyLink } from '@/components/panels/journeyLink'

/**
 * Local type extending PaymentRecordInfo for detail sheet display.
 * Includes record_number from PaymentRecordResponse/PaymentRecordWithDetails
 * which is not present in the base PaymentRecordInfo type.
 */
type PaymentRecordDetailInfo = PaymentRecordInfo & {
  record_number?: string
  creator_id?: string
  payment_plan_id?: number
  contract_name?: string
  stage_name?: string
  customer_name?: string
  updated_time?: string | null
  payment_plan?: PaymentPlanStatusSummary
  /** 所属业务旅程（v2 抬头链接）；详情接口返回，未归属旅程或不可见时为空 */
  deal_journey_public_id?: string | null
  deal_journey_name?: string | null
  deal_journey_customer_public_id?: string | null
  deal_journey_customer_name?: string | null
}

/**
 * Union type for approval prop supporting both full ApprovalInfo (from latest_approval)
 * and ApprovalInfoLite (from record.approval). The component renders full node details
 * only when the approval has nodes array populated.
 */
type ApprovalInfoInput = ApprovalInfo | ApprovalInfoLite

interface Props {
  recordId: number | null
  visible?: boolean
  embedded?: boolean
  record?: PaymentRecordDetailInfo | null
  stageName?: string
  approval?: ApprovalInfoInput | null
  /** 只读查看（如从审批详情下钻）：隐藏编辑、审批流程与关闭等操作，403/404 以内联错误呈现。 */
  readonly?: boolean
  /** 从业务旅程打开时传 true：抬头右侧不再放「所属旅程 ›」（路径里已有旅程） */
  hideJourneyLink?: boolean
  /** 并排右栏开着时传 true：目录（这条记录）不带底栏 */
  hideFooter?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  visible: true,
  embedded: false,
  record: null,
  stageName: '',
  approval: null,
  readonly: false,
  hideJourneyLink: false,
  hideFooter: false,
})

const emit = defineEmits<{
  'update:visible': [value: boolean]
  close: []
  refresh: []
  edit: []
  resubmit: []
  'view-journey': [link: DealJourneyLink]
}>()

const permissionStore = usePermissionStore()
const userStore = useUserStore()
const isMobile = useMobileViewport()

const HERO_FALLBACK_TITLE = '回款记录详情'

// Keep the parent-provided record visible while the authoritative detail request runs.
// This avoids adding a confirmation page or a manual refresh step to the normal path.
const detailRecord = ref<PaymentRecordDetailInfo | null>(props.record)
const detailApproval = ref<ApprovalInfoInput | null>(props.approval)
const loading = ref<boolean>(false)
const errorMessage = ref<string>('')
// Readonly-only terminal load failure (403/404): replaces the record entirely, never shows stale data.
const readonlyLoadError = ref<FeedbackError | null>(null)
let detailRequestSequence = 0

const hasRecord = computed<boolean>(() => detailRecord.value !== null)
const hasProofAttachment = computed<boolean>(() => {
  const attachment = detailRecord.value?.proof_attachment
  return typeof attachment === 'string' && attachment.trim().length > 0
})

const proofAttachmentUrl = computed<string>(() => {
  return detailRecord.value?.proof_attachment?.trim() ?? ''
})

/** The voucher is an external URL; its last path segment is the best available file name. */
const proofFile = computed<FileAttachmentItem | null>(() => {
  const url = proofAttachmentUrl.value
  if (url === '') return null
  const segment = url.split(/[?#]/)[0]?.split('/').pop() ?? ''
  let name = segment
  try {
    name = decodeURIComponent(segment)
  } catch {
    // Keep the raw segment when it is not valid percent-encoding.
  }
  return { id: 'proof', name: name !== '' ? name : '凭证附件', url }
})

const isImageAttachment = computed<boolean>(() =>
  proofFile.value !== null && getFilePreviewKind(proofFile.value) === 'image'
)

const proofPreviewOpen = ref<boolean>(false)

const recordEntityId = computed<number | null>(() => detailRecord.value?.id ?? props.recordId)

const currentUserId = computed<string>(() => {
  const id = userStore.userInfo?.id
  return id === undefined || id === null ? '' : String(id)
})

const isSubmitterGeneric = computed<boolean>(() => {
  const approval = detailApproval.value
  if (approval !== null && 'submitter_id' in approval && approval.submitter_id !== undefined) {
    return approval.submitter_id === currentUserId.value
  }
  return detailRecord.value?.creator_id === currentUserId.value
})

const canEditRecord = computed<boolean>(() => {
  const record = detailRecord.value
  if (record === null) return false
  if (
    record.approval_phase !== 'draft' &&
    record.approval_phase !== 'rejected'
  ) {
    return false
  }
  const approvalStatus = detailApproval.value?.status ?? record.approval?.status
  if (approvalStatus === 'PENDING') return false
  if (record.confirmation_status === 'CONFIRMED') return false
  if (permissionStore.hasPermission('payment:record:edit')) return true
  return record.creator_id === currentUserId.value
})

const approvalStatus = computed<string | undefined>(() => {
  const approval = detailApproval.value
  if (approval?.status !== undefined) return approval.status

  const phase = detailRecord.value?.approval_phase
  if (phase === 'pending_review') return 'PENDING'
  if (phase === 'approved') return 'APPROVED'
  if (phase === 'rejected') return 'REJECTED'
  return phase
})

// A record awaiting submission is not a generic approval instance.
const isDraftApprovalPhase = computed<boolean>(() =>
  detailApproval.value?.status === undefined && detailRecord.value?.approval_phase === 'draft'
)

const rejectionReason = computed<string>(() => {
  const approval = detailApproval.value
  if (approval !== null && 'reject_reason' in approval && approval.reject_reason?.trim()) {
    return approval.reject_reason.trim()
  }

  const rejectedNode = approval?.nodes.find((node) =>
    node.status === 'REJECT' || node.status === 'REJECTED'
  )
  return rejectedNode?.comment?.trim() ?? ''
})

// Helper functions
function formatDate(dateStr: string | null | undefined): string {
  if (dateStr === undefined || dateStr === null || dateStr.trim() === '') return '-'
  const date = new Date(dateStr)
  return Number.isNaN(date.getTime()) ? '-' : formatLocalDate(date)
}

function formatDateTime(dateStr: string | null | undefined): string {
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

/** 金额为空（后端未回填）时显示 -，不补 0 */
function formatAmount(value: number | string | null | undefined): string {
  return value === undefined || value === null || value === '' ? '-' : formatCurrency(value)
}

function formatCreator(record: PaymentRecordDetailInfo | null | undefined): string {
  if (record === null || record === undefined) return '-'
  const creatorName = record.creator_name?.trim()
  return creatorName === undefined || creatorName === '' ? '未知登记人' : creatorName
}

const basicInfoMobileItems = computed<MobileAttributeItem[]>(() => {
  const record = detailRecord.value
  const stageName = record?.stage_name ?? props.stageName
  return [
    ...(stageName !== undefined && stageName !== null && stageName !== ''
      ? [{
          key: 'stage_name',
          label: '回款阶段',
          value: stageName,
          icon: Layers,
        }]
      : []),
    {
      key: 'payment_date',
      label: '回款日期',
      value: formatDate(record?.payment_date),
      icon: Calendar,
      mono: true,
    },
    {
      key: 'actual_payer_name',
      label: '实际付款方',
      value: record?.actual_payer_name,
      icon: User,
    },
  ]
})

const basicInfoMobileAudit = computed<MobileAttributeAudit | null>(() => {
  const record = detailRecord.value
  if (!record) return null
  return {
    createdLabel: '登记',
    creator: formatCreator(record),
    createdAt: formatDateTime(record.created_time),
    updatedLabel: '更新',
    updatedAt: formatDateTime(record.updated_time),
  }
})

const compositionMobileItems = computed<MobileAttributeItem[]>(() => {
  const comp = detailRecord.value?.composition
  if (!comp) return []
  return [
    {
      key: 'renewal_headcount',
      label: '续购人数',
      value: comp.renewal.headcount,
      icon: Users,
      numeric: true,
    },
    {
      key: 'renewal_amount',
      label: '续购金额',
      icon: Wallet,
      numeric: true,
      empty: comp.renewal.amount === null || comp.renewal.amount === undefined,
    },
    {
      key: 'expansion_headcount',
      label: '增购人数',
      value: comp.expansion.headcount,
      icon: UserPlus,
      numeric: true,
    },
    {
      key: 'expansion_amount',
      label: '增购金额',
      icon: Wallet,
      numeric: true,
      empty: comp.expansion.amount === null || comp.expansion.amount === undefined,
    },
  ]
})

const paymentPlanMobileItems = computed<MobileAttributeItem[]>(() => {
  const plan = detailRecord.value?.payment_plan
  if (!plan) return []
  return [
    {
      key: 'plan_number',
      label: '计划编号',
      value: plan.plan_number,
      icon: Hash,
      mono: true,
    },
    {
      key: 'planned_amount',
      label: '计划金额',
      icon: Wallet,
      numeric: true,
      empty: plan.planned_amount === null || plan.planned_amount === undefined,
    },
    {
      key: 'paid_amount',
      label: '已回款',
      icon: CheckCircle2,
      numeric: true,
      empty: plan.paid_amount === null || plan.paid_amount === undefined,
    },
    {
      key: 'remaining_amount',
      label: '剩余金额',
      icon: Wallet,
      numeric: true,
      empty: plan.remaining_amount === null || plan.remaining_amount === undefined,
    },
    {
      key: 'due_date',
      label: '计划到期日',
      value: formatDate(plan.due_date),
      icon: Calendar,
      mono: true,
    },
    {
      key: 'status',
      label: '计划状态',
      value: plan.status,
      icon: ShieldCheck,
    },
  ]
})

// ==================== 纸面抽屉（桌面）====================
/** 回款阶段：优先详情自带的 stage_name，其次父级传入的 stageName */
const recordStageName = computed<string>(() => {
  const own = detailRecord.value?.stage_name?.trim() ?? ''
  return own !== '' ? own : props.stageName.trim()
})

const recordNumber = computed<string>(() => detailRecord.value?.record_number?.trim() ?? '')

const heroTitle = computed<string>(() => recordStageName.value || HERO_FALLBACK_TITLE)

/** 事实行（v2 图 79）只放客户；编号走 #facts（等宽、可复制），合同与日期在「回款信息」 */
const heroFacts = computed<string[]>(() => {
  const record = detailRecord.value
  if (record === null) return []
  return [record.customer_name?.trim() ?? ''].filter((fact) => fact !== '')
})

const APPROVAL_STATUS_LABELS: Record<string, string> = {
  PENDING: '审批中',
  APPROVED: '已通过',
  REJECTED: '已驳回',
  CANCELLED: '已撤回',
}

/** 信息条（v2 图 79）：实付方 / 回款日期 / 所属计划 / 审批；回款金额已是抬头关键数字 */
const recordInfoItems = computed<DetailInfoItem[]>(() => {
  const record = detailRecord.value
  if (record === null) return []
  const plan = record.payment_plan
  const approvalInfo = detailApproval.value
  const approvedTime = approvalInfo !== null && 'approved_time' in approvalInfo
    ? String((approvalInfo as { approved_time?: string }).approved_time ?? '')
    : undefined
  const confirmed = record.confirmation_status === 'CONFIRMED'
  return [
    { key: 'payer', label: '实付方', value: record.actual_payer_name?.trim() ?? '-' },
    { key: 'payment_date', label: '回款日期', value: formatDate(record.payment_date) },
    {
      key: 'plan',
      label: '所属计划',
      value: plan !== undefined && plan !== null ? (plan.stage_name?.trim() || '-') : '-',
      sub: plan !== undefined && plan !== null ? `计划 ${formatAmount(plan.planned_amount)}` : undefined,
    },
    {
      key: 'approval',
      label: '审批',
      value: confirmed ? '已确认' : approvalStatus.value === undefined ? '-' : (APPROVAL_STATUS_LABELS[approvalStatus.value] ?? approvalStatus.value),
      sub: approvedTime !== undefined && approvedTime !== null && approvedTime !== '' ? formatDate(approvedTime) : undefined,
    },
  ]
})

// 抬头「所属旅程」：宿主拿到客户 + 旅程两把钥匙决定怎么打开（独立抽屉 / 旅程右栏）
const journeyLink = computed<DealJourneyLink | null>(() =>
  detailRecord.value === null ? null : toDealJourneyLink(detailRecord.value)
)
const journeyLinkLabel = computed<string>(() =>
  journeyLink.value === null ? '' : `所属旅程 ${journeyLink.value.journeyName}`
)
const handleViewJourney = (): void => {
  const link = journeyLink.value
  if (link === null) return
  emit('view-journey', link)
}

/** 构成一行：续购 / 增购各写「人数 金额」，与回款记录列表同口径，人数与金额都为 0 的段不显示 */
const formatComposition = (composition: PaymentComposition): string => {
  const segments = [
    { label: '续购', ...composition.renewal },
    { label: '增购', ...composition.expansion },
  ].filter((segment) => segment.headcount !== 0 || segment.amount !== 0)
  if (segments.length === 0) return '-'
  return segments
    .map((segment) => `${segment.label} ${segment.headcount} 人 ${formatAmount(segment.amount)}`)
    .join(' · ')
}

// 自己的信息：v2 字段网格（构成、实付方、备注是长值，独占一行）
const recordFieldItems = computed<SpecTableItem[]>(() => {
  const record = detailRecord.value
  if (record === null) return []
  const planNumber = record.payment_plan?.plan_number?.trim() ?? ''
  const planStageName = record.payment_plan?.stage_name?.trim() ?? ''
  const stageName = record.stage_name?.trim() ?? ''
  const planStage = planStageName !== '' ? planStageName : stageName
  const composition = record.composition
  const notes = record.notes?.trim() ?? ''
  const contractName = record.contract_name?.trim() ?? ''
  return [
    { key: 'amount', label: '金额', value: formatCurrency(record.actual_amount) },
    // 付款方式暂无数据源，按约定退化为 -
    { key: 'payment_method', label: '付款方式' },
    { key: 'payment_date', label: '日期', value: formatDate(record.payment_date), mono: true },
    {
      key: 'plan',
      label: '所属计划',
      value: planNumber !== '' ? planNumber : planStage,
      mono: planNumber !== ''
    },
    ...(composition !== null && composition !== undefined
      ? [{ key: 'composition', label: '构成', value: formatComposition(composition), wide: true }]
      : []),
    { key: 'payer', label: '实付方', value: record.actual_payer_name?.trim(), wide: true },
    // 抬头事实行不再放合同名，这笔回款属于哪份合同在字段网格里看
    ...(contractName !== '' ? [{ key: 'contract_name', label: '合同', value: contractName, wide: true }] : []),
    ...(notes !== '' ? [{ key: 'notes', label: '备注', value: notes, wide: true }] : [])
  ]
})

// 档案
const archiveItems = computed<SpecTableItem[]>(() => {
  const record = detailRecord.value
  if (record === null) return []
  return [
    { key: 'creator', label: '登记人' },
    { key: 'created_time', label: '登记时间', value: formatDateTime(record.created_time), mono: true },
    { key: 'updated_time', label: '最后更新', value: formatDateTime(record.updated_time), mono: true }
  ]
})

function openProofPreview(): void {
  if (proofFile.value !== null) proofPreviewOpen.value = true
}

function handleApprovalChanged(): void {
  emit('refresh')
}

function handleApprovalResubmit(): void {
  emit('resubmit')
}

function handleEditRecord(): void {
  emit('edit')
}

interface ApiErrorLike {
  response?: {
    status?: number
    data?: {
      detail?: unknown
    }
  }
}

function getDetailErrorMessage(error: unknown): string {
  const apiError = error as ApiErrorLike
  const detail = apiError.response?.data?.detail
  if (apiError.response?.status === 404) return '回款记录不存在或已被删除'
  if (typeof detail === 'string' && detail.trim() !== '') return detail
  return '回款记录最终状态暂时无法确认'
}

async function loadDetail(): Promise<void> {
  const recordId = props.recordId
  if (!props.visible || recordId === null) return

  const requestSequence = ++detailRequestSequence
  loading.value = detailRecord.value === null
  errorMessage.value = ''
  readonlyLoadError.value = null

  try {
    const detail: PaymentRecordDetailResponse = await paymentApi.getPaymentRecordDetail(recordId)
    if (
      requestSequence !== detailRequestSequence ||
      !props.visible ||
      props.recordId !== recordId
    ) return

    detailRecord.value = detail
    detailApproval.value = detail.approval ?? null
  } catch (error: unknown) {
    if (requestSequence !== detailRequestSequence) return
    const status = (error as ApiErrorLike).response?.status
    if (props.readonly && (status === 403 || status === 404)) {
      detailRecord.value = null
      detailApproval.value = null
      readonlyLoadError.value = toFeedbackError(error, '回款记录')
      return
    }
    errorMessage.value = getDetailErrorMessage(error)
  } finally {
    if (requestSequence === detailRequestSequence) {
      loading.value = false
    }
  }
}

// Load the server-authoritative state whenever the sheet opens for a record.
// A stale response cannot overwrite a newly selected record.
watch(
  [(): PaymentRecordDetailInfo | null => props.record, (): ApprovalInfoInput | null => props.approval],
  ([record, approval]): void => {
    // Refreshes from the parent may keep the same record ID while replacing its
    // status/approval snapshot. Reflect that update without adding another step.
    // A readonly 403/404 is terminal for this record: never fall back to the parent snapshot.
    if (readonlyLoadError.value !== null) return
    if (record !== null) detailRecord.value = record
    detailApproval.value = approval
  }
)

watch(
  () => [props.visible, props.recordId] as const,
  ([visible, recordId]) => {
    if (!visible || recordId === null) {
      detailRequestSequence += 1
      loading.value = false
      errorMessage.value = ''
      readonlyLoadError.value = null
      if (!visible) {
        detailRecord.value = props.record
        detailApproval.value = props.approval
      }
      return
    }

    detailRecord.value = props.record
    detailApproval.value = props.approval
    void loadDetail()
  },
  { immediate: true }
)

defineExpose({
  refresh: loadDetail,
  title: heroTitle
})
</script>

<template>

  <div class="detail-embedded-content">
      <MobileDetailBar
        v-if="!readonly && !embedded"
        title="回款记录详情"
        @back="emit('close')"
      />

      <!-- 桌面顶栏：抽屉本体即唯一白卡，顶栏不再叠卡（< 768px 由移动顶栏与移动摘要卡承担） -->
      <DetailSheetHead>
        <DetailHero :title="heroTitle" :initial="recordStageName.charAt(0) || '款'">
          <template v-if="hasRecord" #badge>
            <StatusBadge
              type="paymentConfirmation"
              :status="detailRecord?.confirmation_status ?? 'PENDING'"
            />
            <StatusBadge
              v-if="isDraftApprovalPhase"
              type="approvalPhase"
              status="draft"
              size="small"
              aria-label="审批状态：待提交"
            />
            <ApprovalStatusBadge
              v-else-if="approvalStatus"
              :status="approvalStatus ?? ''"
              size="small"
            />
          </template>
          <template v-if="hasRecord" #facts>
            <span v-if="recordNumber !== ''" class="contents">
              <CopyableText :value="recordNumber" label="回款记录编号" />
            </span>
            <span v-for="fact in heroFacts" :key="fact">{{ fact }}</span>
          </template>
          <template v-if="journeyLink && !readonly && !hideJourneyLink" #journey>
            <Button
              variant="link"
              type="button"
              data-testid="payment-record-journey-link"
              :aria-label="journeyLinkLabel"
              @click="handleViewJourney"
            >
              所属旅程 <span aria-hidden="true">›</span>
            </Button>
          </template>
          <template v-if="hasRecord" #kpi>
            <DetailSheetKpiBox
              label="回款金额"
              :value="formatCurrency(detailRecord?.actual_amount ?? 0)"
            />
          </template>
        </DetailHero>
      </DetailSheetHead>

      <ScrollArea class="flex-1">
        <!-- 刷新条挂在滚动区最外层：高 0 的锚点不进主体的 flex gap，抬头与信息条之间不留空 -->
        <RefreshProgressBar :active="loading && hasRecord" label="正在刷新回款详情…" />
        <div class="sheet-body relative flex h-full flex-col gap-space-4 p-space-6">
          <template v-if="loading && !hasRecord">
            <DetailSheetSkeleton :cards="2" aria-live="polite" aria-busy="true" />
          </template>

          <div v-else-if="readonlyLoadError" class="state-card readonly-error-state">
            <div class="state-card-content">
              <ErrorState
                :variant="readonlyLoadError.variant ?? 'error'"
                :title="readonlyLoadError.title"
                :description="readonlyLoadError.description"
              />
            </div>
          </div>

          <div v-else-if="errorMessage && !hasRecord" class="state-card">
            <div class="state-card-content">
              <ErrorState
                variant="error"
                :title="errorMessage"
                description="请检查网络连接后重试。"
              >
                <template #action>
                  <Button variant="outline" type="button" @click="loadDetail">
                    <RefreshCw data-icon="inline-start" class="h-3.5 w-3.5" aria-hidden="true" />
                    重新加载
                  </Button>
                </template>
              </ErrorState>
            </div>
          </div>

          <template v-else-if="hasRecord">
            <div v-if="errorMessage" class="state-card" role="alert">
              <div class="state-card-content state-card-content-inline">
                <div class="space-y-1">
                  <p class="text-sm font-medium text-foreground">{{ errorMessage }}</p>
                  <p class="text-xs text-muted-foreground">当前显示的是最近一次已知状态，可重新加载确认最终结果。</p>
                </div>
                <Button variant="outline" type="button" @click="loadDetail">
                  <RefreshCw data-icon="inline-start" class="h-3.5 w-3.5" aria-hidden="true" />
                  重新加载
                </Button>
              </div>
            </div>

            <!-- 移动端 v2 统一 Hero 摘要卡（仅 < 768px 展示） -->
            <section class="payment-record-mobile-hero mobile-detail-hero" aria-label="回款记录摘要">
              <div class="mobile-detail-hero__head">
                <Avatar class="mobile-detail-hero__avatar" aria-hidden="true">
                  <AvatarFallback>{{ (detailRecord?.record_number ?? '款').charAt(0) }}</AvatarFallback>
                </Avatar>
                <div class="mobile-detail-hero__heading">
                  <h2 class="mobile-detail-hero__title">
                    {{ detailRecord?.record_number ?? '回款记录详情' }}
                  </h2>
                  <div class="mobile-detail-hero__meta">
                    <StatusBadge
                      type="paymentConfirmation"
                      :status="detailRecord?.confirmation_status ?? 'PENDING'"
                    />
                    <ApprovalStatusBadge
                      v-if="!isDraftApprovalPhase && approvalStatus"
                      :status="approvalStatus ?? ''"
                      size="small"
                    />
                  </div>
                </div>
              </div>
              <div class="mobile-detail-hero__kpis mobile-detail-hero__kpis--two">
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">回款金额</span>
                  <span class="mobile-detail-hero__kpi-value">
                    <AmountText :value="detailRecord?.actual_amount ?? 0" size="sm" />
                  </span>
                </div>
                <div class="mobile-detail-hero__kpi">
                  <span class="mobile-detail-hero__kpi-label">回款阶段</span>
                  <span class="mobile-detail-hero__kpi-value">
                    {{ detailRecord?.stage_name ?? props.stageName ?? '-' }}
                  </span>
                </div>
              </div>
            </section>

            <!-- 移动端属性卡（桌面由信息条与分组承担） -->
            <MobileAttributeCard
              v-if="isMobile"
              title="基本信息"
              :items="basicInfoMobileItems"
              :audit="basicInfoMobileAudit"
            >
              <template v-if="hasProofAttachment" #after>
                <div class="voucher-section voucher-section--mobile">
                  <span class="attribute-label">
                    <FileText aria-hidden="true" class="attribute-icon" />
                    凭证附件
                  </span>

                  <div v-if="isImageAttachment" class="voucher-preview">
                    <button
                      type="button"
                      class="voucher-thumb"
                      aria-label="放大预览凭证附件"
                      @click="openProofPreview"
                    >
                      <img
                        :src="proofAttachmentUrl"
                        alt="凭证附件预览"
                        loading="lazy"
                        class="voucher-image"
                      />
                    </button>
                  </div>

                  <Button
                    variant="outline"
                    size="sm"
                    type="button"
                    class="voucher-link"
                    aria-label="预览凭证附件"
                    @click="openProofPreview"
                  >
                    <Eye aria-hidden="true" />
                    预览凭证
                  </Button>
                  <p v-if="!isImageAttachment" class="voucher-hint">支持在线预览图片、PDF 和 DOCX，其他格式可在新标签页打开</p>
                </div>
              </template>
            </MobileAttributeCard>

            <template v-if="detailRecord?.composition">
              <MobileAttributeCard
                v-if="isMobile"
                title="构成"
                :items="compositionMobileItems"
              >
                <template #item-renewal_amount>
                  <AmountText :value="detailRecord.composition.renewal.amount" />
                </template>
                <template #item-expansion_amount>
                  <AmountText :value="detailRecord.composition.expansion.amount" />
                </template>
              </MobileAttributeCard>
            </template>

            <!-- Payment Plan Status Card: useful when confirming a timed-out submission. -->
            <template v-if="detailRecord?.payment_plan">
              <MobileAttributeCard
                v-if="isMobile"
                title="所属回款计划"
                :items="paymentPlanMobileItems"
              >
                <template #item-planned_amount>
                  <AmountText :value="detailRecord.payment_plan.planned_amount" />
                </template>
                <template #item-paid_amount>
                  <AmountText :value="detailRecord.payment_plan.paid_amount" />
                </template>
                <template #item-remaining_amount>
                  <AmountText :value="detailRecord.payment_plan.remaining_amount" />
                </template>
              </MobileAttributeCard>
            </template>

            <!-- 桌面纸面骨架：信息条 + 单栏分组（基本信息 · 审批进度 · 凭证 · 档案） -->
            <template v-if="!isMobile">
              <DetailInfoStrip :items="recordInfoItems">
                <template #value-creator>
                  <PersonAvatar
                    :name="detailRecord?.creator_name"
                    :seed="detailRecord?.creator_id ?? detailRecord?.creator_name"
                    empty-text="未知登记人"
                  />
                </template>
              </DetailInfoStrip>

              <Alert v-if="approvalStatus === 'REJECTED' && rejectionReason" variant="destructive">
                <AlertCircle aria-hidden="true" />
                <AlertTitle>审批被驳回</AlertTitle>
                <AlertDescription>{{ rejectionReason }}</AlertDescription>
              </Alert>

              <div class="payment-detail-columns flex min-w-0 flex-col">
                <DetailGroup title="回款信息">
                  <SpecTable :items="recordFieldItems" :columns="4">
                    <!-- 备注是自由文本：字段网格的值默认单行截断，这里放行换行 -->
                    <template #value-notes>
                      <span class="whitespace-normal">{{ detailRecord?.notes?.trim() }}</span>
                    </template>
                  </SpecTable>
                </DetailGroup>

                <!-- 审批进度：紧凑形态只读进度点，提交 / 撤回 / 同意 / 驳回等操作不变 -->
                <DetailGroup v-if="!readonly && recordEntityId !== null" title="审批进度">
                  <ApprovalProcessGeneric
                    entity-type="PAYMENT"
                    :entity-id="recordEntityId"
                    :is-submitter="isSubmitterGeneric"
                    compact
                    @submitted="handleApprovalChanged"
                    @approved="handleApprovalChanged"
                    @rejected="handleApprovalChanged"
                    @withdrawn="handleApprovalChanged"
                    @resubmit="handleApprovalResubmit"
                  />
                </DetailGroup>

                <!-- 凭证：图片保留 240px 缩略图块，其余文件走 FileRow -->
                <DetailGroup
                  v-if="hasProofAttachment && proofFile !== null"
                  title="凭证"
                  action-label="预览凭证"
                  action-aria-label="预览凭证附件"
                  @action="openProofPreview"
                >
                  <div v-if="isImageAttachment" class="voucher-preview">
                    <button
                      type="button"
                      class="voucher-thumb"
                      aria-label="放大预览凭证附件"
                      @click="openProofPreview"
                    >
                      <img
                        :src="proofAttachmentUrl"
                        alt="凭证附件预览"
                        loading="lazy"
                        class="voucher-image"
                      />
                    </button>
                  </div>
                  <FileRow v-else :name="proofFile.name" :meta="getFileTypeLabel(proofFile)">
                    <template #icon>
                      <component :is="getFileIcon(proofFile)" aria-hidden="true" />
                    </template>
                  </FileRow>
                </DetailGroup>

                <DetailGroup title="档案">
                  <SpecTable :items="archiveItems" :columns="4">
                    <template #value-creator>
                      <PersonAvatar
                        :name="detailRecord?.creator_name"
                        :seed="detailRecord?.creator_id ?? detailRecord?.creator_name"
                        empty-text="未知登记人"
                      />
                    </template>
                  </SpecTable>
                </DetailGroup>
              </div>
            </template>

            <!-- 移动端卡片（桌面由「档案」「审批进度」分组承担） -->
            <template v-else>
              <!-- Notes Card -->
              <Card v-if="detailRecord?.notes" class="notes-card">
                <CardHeader class="section-heading">
                  <CardTitle class="section-title">备注</CardTitle>
                </CardHeader>
                <CardContent class="section-content">
                  <p class="notes-text">{{ detailRecord.notes }}</p>
                </CardContent>
              </Card>

              <Card v-if="approvalStatus === 'REJECTED' && rejectionReason" class="rejection-card" role="alert">
                <CardHeader class="section-heading">
                  <CardTitle class="section-title">审批被驳回</CardTitle>
                  <CardDescription class="sm:hidden">请根据驳回理由修改后重新提交。</CardDescription>
                </CardHeader>
                <CardContent class="section-content">
                  <p class="rejection-reason">{{ rejectionReason }}</p>
                </CardContent>
              </Card>

              <!-- Approval Process Card -->
              <Card v-if="!readonly && recordEntityId !== null" class="approval-card">
                <CardHeader class="section-heading">
                  <CardTitle class="section-title">审批流程</CardTitle>
                  <CardDescription class="sm:hidden">回款记录的审批历史与当前处理状态。</CardDescription>
                </CardHeader>
                <CardContent class="section-content">
                  <ApprovalProcessGeneric
                    entity-type="PAYMENT"
                    :entity-id="recordEntityId"
                    :is-submitter="isSubmitterGeneric"
                    @submitted="handleApprovalChanged"
                    @approved="handleApprovalChanged"
                    @rejected="handleApprovalChanged"
                    @withdrawn="handleApprovalChanged"
                    @resubmit="handleApprovalResubmit"
                  />
                </CardContent>
              </Card>
            </template>
          </template>

          <div v-else class="state-card">
            <div class="state-card-content">
              <DataViewStatePanel
                state="empty"
                empty-title="暂无回款记录信息"
                empty-description="请选择一个回款记录查看详情。"
              />
            </div>
          </div>
        </div>
      </ScrollArea>

      <DetailSheetFooter
        v-if="!readonly && canEditRecord && !hideFooter"
        class="record-sheet-footer mobile-detail-sheet-footer"
      >
        <Button
          variant="outline"
          type="button"
          @click="handleEditRecord"
        >
          编辑回款记录
        </Button>
      </DetailSheetFooter>

      <FilePreviewDialog
        v-model:open="proofPreviewOpen"
        :file="proofFile"
        :allow-download="false"
        allow-open-in-new-tab
      />
  </div>

</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

$record-border-width: 1px;
$record-sheet-min-height: calc(#{var(--touch-target)} * 8 + #{$space-8});
$record-empty-min-height: calc(#{var(--touch-target)} * 6 + #{$space-4});

.detail-embedded-content {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: hsl(var(--card));
}

// 字段网格的 @container 断点要就近的尺寸容器；内嵌面（审批中心下钻没有 DetailSheetContent）由这一层承担
.payment-detail-columns {
  container-type: inline-size;
}

.readonly-error-state {
  padding: $space-4 0;
}

.sheet-body {
  min-height: $record-sheet-min-height;
}

.state-card {
  background: hsl(var(--card));
  border: $record-border-width solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-1);
}

.attribute-label {
  display: flex;
  align-items: center;
  gap: $space-1;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.attribute-icon {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}

.voucher-section {
  margin-top: $space-4;
  padding-top: $space-4;
  border-top: $record-border-width solid var(--hairline);
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.voucher-preview {
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.voucher-thumb {
  align-self: flex-start;
  max-width: 100%;
  padding: 0;
  border: 0;
  border-radius: var(--radius-md);
  background: none;
  cursor: zoom-in;

  &:focus-visible {
    outline: 2px solid hsl(var(--brand));
    outline-offset: 2px;
  }
}

.voucher-image {
  display: block;
  max-width: 100%;
  max-height: 240px;
  border-radius: var(--radius-md);
  border: $record-border-width solid var(--hairline);
  transition: transform var(--duration-base) var(--ease-standard);

  .voucher-thumb:hover & {
    transform: scale(1.02);
  }
}

.voucher-link {
  min-height: var(--touch-target);
  align-self: flex-start;
}

.voucher-hint {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-body);
}

.notes-card,
.rejection-card,
.approval-card {
  background: hsl(var(--card));
  border: $record-border-width solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-1);
}

.section-heading {
  padding: $space-3 $space-4;
  border-bottom: $record-border-width solid var(--hairline);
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

.notes-text {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  line-height: 20px;
  white-space: pre-wrap;
  word-break: break-word;
}

.rejection-card {
  border-color: hsl(var(--status-danger));
  background: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
}

.rejection-reason {
  margin: 0;
  color: hsl(var(--foreground));
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.state-card-content {
  min-height: $record-empty-min-height;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: $space-3;
  padding: $space-6;
}

.state-card-content-inline {
  min-height: 0;
  align-items: flex-start;
  flex-direction: row;
  justify-content: space-between;
}

.record-sheet-footer {
  padding: $space-4 $space-6;
  border-top: $record-border-width solid var(--hairline);
  display: flex;
  flex: 0 0 auto;
  flex-direction: row;
  justify-content: flex-end;
  gap: $space-2;
  flex-wrap: wrap;

}

.payment-record-mobile-hero {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .detail-embedded-content {
    background: hsl(var(--background));
  }

  .payment-record-mobile-hero {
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

  .voucher-section--mobile {
    margin-top: 0;
    padding: 4px var(--mobile-card-pad) 14px;
  }

  .notes-card,
  .rejection-card,
  .approval-card,
  .state-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .rejection-card {
    background: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), hsl(var(--card)));
  }

  .section-heading {
    padding: 12px var(--mobile-card-pad) 4px;
    border-bottom: none;
  }

  .section-content {
    padding: 4px var(--mobile-card-pad) 14px;
  }

  .state-card-content-inline {
    flex-direction: column;
    align-items: stretch;
  }

  .record-sheet-footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    padding: 10px 16px calc(10px + var(--safe-bottom));
    background: hsl(var(--card));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: nowrap;
    justify-content: stretch;
    gap: 10px;

    :deep(button) {
      flex: 1 1 0;
      min-height: var(--touch-target);
    }
  }
}

</style>
