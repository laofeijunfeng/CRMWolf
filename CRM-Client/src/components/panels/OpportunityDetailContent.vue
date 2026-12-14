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
  ArrowUpRight,
  Box,
  Building2,
  Calendar,
  CalendarCheck,
  CalendarClock,
  Clock,
  Copy,
  FileText,
  Handshake,
  KeyRound,
  Layers,
  Pencil,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
  Trophy,
  User,
  Users,
  Wallet,
  XCircle
} from 'lucide-vue-next'
import { toast } from 'vue-sonner'
import { handleApiError } from '@/utils/errorHandler'
import { formatLocalDate } from '@/utils/format'
import { formatOpportunityProductSummary } from '@/utils/opportunityProduct'
import { AmountText, PersonAvatar } from '@/components/crmwolf'
import {
  DetailSheetField,
  DetailSheetFieldGrid,
  DetailSheetKpiBox,
  DetailSheetSectionCard,
  DetailSheetSkeleton,
  MobileDetailBar
} from '@/components/ui/detail-sheet'
import { Card, CardContent } from '@/components/ui/card'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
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
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import RefreshProgressBar from '@/components/crmwolf/RefreshProgressBar.vue'
import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import OpportunityWinDialog from '@/components/dialogs/OpportunityWinDialog.vue'
import OpportunityLoseDialog from '@/components/dialogs/OpportunityLoseDialog.vue'
import ApprovalProcessGeneric from '@/components/ApprovalProcessGeneric.vue'
import { opportunityApi, type Opportunity } from '@/api/opportunity'
import approvalGenericApi from '@/api/approvalGeneric'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import { customerDetailRoute } from '@/utils/customerRoutes'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import MobileAttributeCard, {
  type MobileAttributeAudit,
  type MobileAttributeItem,
  type MobileAttributeTile,
} from '@/components/crmwolf/MobileAttributeCard.vue'
import { useMobileViewport } from '@/composables/useMobileViewport'

interface CustomerContext {
  customerId: string
  customerName?: string | undefined
}

interface Props {
  elevated?: boolean
  opportunityId: string
  embedded?: boolean
  showBreadcrumb?: boolean
  customerContext?: CustomerContext | null
  /** 只读查看（审批下钻）：隐藏所有变更、审批与跳转入口 */
  readonly?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  embedded: false,
  showBreadcrumb: true,
  customerContext: null,
  readonly: false
})

const emit = defineEmits<{
  'back': []
  'close': []
  'refresh': []
  'edit': [opportunityId: string]
  'view-journey': [{ customerId: string, journeyPublicId: string }]
}>()

const permissionStore = usePermissionStore()
const userStore = useUserStore()

const loading = ref(false)
const loadError = ref(false)
/** 只读模式下 403/404 的内联错误；其它错误仍走原有提示 */
const loadFeedbackError = ref<FeedbackError | null>(null)
const contentRootRef = ref<HTMLElement | null>(null)
const opportunity = ref<Opportunity | null>(null)
const approvalAccordionValue = ref('approval')
const stageAccordionValue = ref('')
const isStageComplete = ref(false)
const stageWinProbability = ref(0)

const winDialogOpen = ref(false)
const loseDialogOpen = ref(false)

const editDialogOpen = ref(false)
const copyDialogOpen = ref(false)
const editMode = ref<'normal' | 'resubmit'>('normal')
const pendingResubmitAfterEdit = ref(false)
const approvalProcessReloadKey = ref(0)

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
const hasOpportunityFooterActions = computed<boolean>(() => {
  const canShowWin = isActive.value && canWin.value && isApprovalApproved.value
  const canShowLose = (opportunity.value?.status === 0 || opportunity.value?.status === 1) && canLose.value && isApprovalApproved.value
  return canShowWin || canShowLose || canShowFooterEdit.value || canShowFooterCopy.value
})
const canViewDealJourney = computed(() => {
  const journeyId = opportunity.value?.deal_journey_id
  return typeof journeyId === 'string' && journeyId.length > 0
})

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
  stageAccordionValue.value = isComplete ? '' : 'stage'
}

async function fetchOpportunityDetail(): Promise<boolean> {
  loading.value = true
  loadError.value = false
  loadFeedbackError.value = null
  try {
    const data = await opportunityApi.getOpportunity(props.opportunityId)
    opportunity.value = data
    syncStageStateFromOpportunity(data)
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

function handleViewJourney(): void {
  const current = opportunity.value
  const journeyPublicId = current?.deal_journey_id
  if (current === null || typeof journeyPublicId !== 'string' || journeyPublicId.length === 0) return
  emit('view-journey', {
    customerId: current.customer_id,
    journeyPublicId,
  })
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
  if (!props.embedded || !props.showBreadcrumb) return
  await nextTick()
  const button = contentRootRef.value?.querySelector<HTMLElement>('[data-testid="opportunity-detail-back"]')
  button?.focus()
}

function retryFetchOpportunityDetail(): void {
  fetchOpportunityDetail()
}

defineExpose({
  refresh: fetchOpportunityDetail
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
  stageWinProbability.value = 0
  isStageComplete.value = false
  fetchOpportunityDetail()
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
    />

    <div class="opportunity-detail-header bg-card p-space-6 pb-space-4 border-b border-hairline">
      <Breadcrumb v-if="embedded && showBreadcrumb" class="detail-breadcrumb">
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

      <div class="flex items-start justify-between gap-space-4">
        <Avatar v-if="opportunity" class="h-12 w-12 shrink-0 bg-wash-hover text-xl font-semibold text-brand" aria-hidden="true">
          <AvatarFallback>{{ opportunity.opportunity_name?.charAt(0) || '商' }}</AvatarFallback>
        </Avatar>
        <div class="flex-1 min-w-0">
          <h2 class="text-title font-semibold text-foreground break-words">
            {{ opportunity?.opportunity_name || '商机详情' }}
          </h2>
          <div class="flex flex-wrap items-center gap-space-2 mt-space-1">
            <StatusBadge v-if="opportunity" type="opportunity" :status="mapOpportunityStatus(opportunity.status)" />
            <StatusBadge v-if="opportunity" type="approvalPhase" :status="opportunity.approval_phase" />
            <StatusBadge v-if="opportunity" type="procurementType" :status="opportunity.purchase_type" />
            <span v-if="embedded" class="text-body text-muted-foreground">
              客户：{{ displayCustomerName }}
            </span>
          </div>
        </div>
        <div v-if="opportunity" class="opportunity-detail-header-aside flex shrink-0 items-center gap-space-3">
          <Button
            v-if="canViewDealJourney && !readonly"
            type="button"
            variant="outline"
            size="sm"
            data-testid="view-deal-journey"
            @click="handleViewJourney"
          >
            <ArrowUpRight class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
            查看业务旅程
          </Button>
          <DetailSheetKpiBox label="预计金额" :icon="Wallet" tone="brand">
            <AmountText :value="opportunity.total_amount" size="lg" tone="primary" class="tabular-nums" />
          </DetailSheetKpiBox>
        </div>
      </div>
    </div>

    <ScrollArea class="flex-1 bg-background">
      <div class="opportunity-detail-body relative p-space-6 flex flex-col gap-space-6">
        <RefreshProgressBar :active="loading && Boolean(opportunity)" label="正在刷新商机详情…" />
        <div v-if="loading && !opportunity" role="status" aria-live="polite" aria-busy="true">
          <span class="sr-only">正在加载商机详情，加载中...</span>
          <DetailSheetSkeleton :cards="2" />
        </div>

        <Card v-else-if="loadError && loadFeedbackError" class="state-card">
          <CardContent class="state-card-content">
            <ErrorState
              :variant="loadFeedbackError.variant ?? 'error'"
              :title="loadFeedbackError.title"
              :description="loadFeedbackError.description"
            />
          </CardContent>
        </Card>

        <Card v-else-if="loadError" class="state-card" role="alert">
          <CardContent class="state-card-content">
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
          </CardContent>
        </Card>

        <template v-else-if="opportunity">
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
                data-tone="info"
              >
                {{ opportunity.current_stage_snapshot.procurement_method.name }}
              </Badge>
              <template v-else>未填写</template>
            </template>
          </MobileAttributeCard>
          <DetailSheetSectionCard v-else title="基本信息" class="info-card">
            <DetailSheetFieldGrid>
              <DetailSheetField label="客户名称" :icon="Building2">
                <RouterLink
                  v-if="opportunity.customer_info && !embedded && !readonly"
                  :to="customerDetailRoute(opportunity.customer_id)"
                  class="link-text"
                  @click="emit('close')"
                >
                  {{ opportunity.customer_info?.account_name || '-' }}
                </RouterLink>
                <template v-else>{{ displayCustomerName }}</template>
              </DetailSheetField>

              <DetailSheetField label="交易主体" :icon="Handshake">
                <RouterLink
                  v-if="opportunity.trade_party_customer_id && !embedded && !readonly"
                  :to="customerDetailRoute(opportunity.trade_party_customer_id)"
                  class="link-text"
                  @click="emit('close')"
                >
                  {{ opportunity.trade_party_name || '-' }}
                </RouterLink>
                <template v-else>{{ displayTradePartyName }}</template>
              </DetailSheetField>

              <DetailSheetField
                label="产品"
                :icon="Box"
                :value="formatOpportunityProductSummary(opportunity)"
                :muted="formatOpportunityProductSummary(opportunity) === '-'"
              />

              <DetailSheetField
                label="产品模块"
                :icon="Layers"
                :value="opportunity.product_modules?.length ? opportunity.product_modules.map(module => module.name).join('、') : '-'"
                :muted="!opportunity.product_modules?.length"
              />

              <DetailSheetField label="审批状态" :icon="ShieldCheck">
                <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
              </DetailSheetField>

              <DetailSheetField label="负责人" :icon="User" :muted="!opportunity.owner_info?.name">
                <PersonAvatar
                  :name="opportunity.owner_info?.name"
                  :avatar-url="opportunity.owner_info?.avatar_url"
                  :seed="opportunity.owner_info?.id ?? opportunity.owner_id"
                  empty-text="待分配"
                />
              </DetailSheetField>

              <DetailSheetField
                label="采购用户数"
                :icon="Users"
                :value="`${opportunity.user_count || '-'} 人`"
                tabular
              />

              <DetailSheetField label="标准单价" :icon="Wallet" tabular>
                <AmountText :value="opportunity.unit_price" tone="primary" class="tabular-nums" />
              </DetailSheetField>

              <DetailSheetField label="采购方式" :icon="ShoppingBag">
                <Badge
                  v-if="opportunity.current_stage_snapshot?.procurement_method?.name"
                  variant="status"
                  class="status-badge"
                  data-tone="info"
                >
                  {{ opportunity.current_stage_snapshot.procurement_method.name }}
                </Badge>
                <span v-else class="font-normal text-muted-foreground">-</span>
              </DetailSheetField>

              <DetailSheetField
                label="预计成交日期"
                :icon="Calendar"
                :value="formatDate(opportunity.expected_closing_date)"
                tabular
                :muted="!opportunity.expected_closing_date"
              />

              <DetailSheetField
                label="授权模式"
                :icon="KeyRound"
                :value="getLicenseTypeText(opportunity.license_type)"
              />

              <DetailSheetField
                label="订阅年限"
                :icon="CalendarClock"
                :value="opportunity.subscription_years ? `${opportunity.subscription_years} 年` : '-'"
                tabular
                :muted="!opportunity.subscription_years"
              />

              <DetailSheetField
                label="实际成交日期"
                :icon="CalendarCheck"
                :value="formatDate(opportunity.actual_closing_date)"
                tabular
                :muted="!opportunity.actual_closing_date"
              />

              <DetailSheetField
                label="创建时间"
                :icon="Clock"
                :value="formatDateTime(opportunity.created_time)"
                tabular
              />

              <DetailSheetField
                v-if="opportunity.status === 2"
                label="输单原因"
                :icon="AlertCircle"
                :value="opportunity.loss_reason || '-'"
                :muted="!opportunity.loss_reason"
                wide
              />

              <DetailSheetField
                v-if="opportunity.revoked_contract_number"
                label="关联合同"
                :icon="FileText"
                :value="`${opportunity.revoked_contract_number}（已撤销）`"
                mono
                data-testid="opportunity-revoked-contract"
              />
            </DetailSheetFieldGrid>
          </DetailSheetSectionCard>

          <Accordion
            v-if="!readonly"
            :model-value="approvalAccordionValue"
            type="single"
            collapsible
            class="approval-accordion"
            @update:model-value="handleApprovalAccordionUpdate"
          >
            <AccordionItem value="approval">
              <AccordionTrigger class="px-space-4 py-space-3 hover:no-underline border-b border-border data-[state=closed]:border-b-0">
                <div class="flex items-center gap-space-2 w-full">
                  <span class="text-body font-semibold text-foreground">审批进度</span>
                  <StatusBadge type="approvalPhase" :status="opportunity.approval_phase" />
                </div>
              </AccordionTrigger>
              <AccordionContent class="p-space-4">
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
              </AccordionContent>
            </AccordionItem>
          </Accordion>

          <Accordion
            v-if="isApprovalApproved"
            :model-value="stageAccordionValue"
            type="single"
            collapsible
            class="stage-accordion"
            @update:model-value="handleStageAccordionUpdate"
          >
            <AccordionItem value="stage">
              <AccordionTrigger class="px-space-4 py-space-3 hover:no-underline border-b border-border data-[state=closed]:border-b-0">
                <div class="flex items-center gap-space-2 w-full">
                  <span class="text-body font-semibold text-foreground">商机进度</span>
                  <Badge variant="status" class="status-badge tabular-nums" :data-tone="isStageComplete ? 'success' : 'info'">
                    {{ stageProgressText }}
                  </Badge>
                </div>
              </AccordionTrigger>
              <AccordionContent class="p-space-4">
                <OpportunityStageStepper
                  :opportunity-id="opportunity.id"
                  embedded
                  :can-advance="canAdvanceOpportunityStage && !readonly"
                  @advanced="handleStageAdvanced"
                  @stage-status-change="handleStageStatusChange"
                />
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        </template>
      </div>
    </ScrollArea>

    <div
      v-if="!readonly && hasOpportunityFooterActions"
      class="opportunity-detail-footer p-space-4 border-t border-hairline flex flex-row items-center justify-end gap-space-2 mobile-detail-sheet-footer"
    >
      <Tooltip v-if="(opportunity?.status === 0 || opportunity?.status === 1) && canLose && isApprovalApproved && lossUnavailableReason">
        <TooltipTrigger as-child>
          <span
            class="inline-flex items-center md:mr-auto"
            tabindex="0"
            role="group"
            :aria-label="`输单不可用：${lossUnavailableReason}`"
          >
            <Button
              variant="outline"
              disabled
              :aria-label="`输单（${lossUnavailableReason}）`"
            >
              <XCircle class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
              输单
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent>{{ lossUnavailableReason }}</TooltipContent>
      </Tooltip>
      <Button
        v-else-if="(opportunity?.status === 0 || opportunity?.status === 1) && canLose && isApprovalApproved"
        variant="outline"
        class="md:mr-auto max-sm:border-destructive/50 max-sm:text-tone-danger"
        aria-label="输单"
        @click="loseDialogOpen = true"
      >
        <XCircle class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
        输单
      </Button>
      <Button
        v-if="canShowFooterCopy"
        type="button"
        variant="outline"
        data-testid="copy-opportunity-button"
        @click="copyDialogOpen = true"
      >
        <Copy class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
        复制
      </Button>
      <Button
        v-if="canShowFooterEdit"
        variant="outline"
        @click="handleEdit"
      >
        <Pencil class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
        编辑
      </Button>
      <Button
        v-if="isActive && canWin && isApprovalApproved"
        variant="default"
        @click="winDialogOpen = true"
      >
        <Trophy class="h-3.5 w-3.5 mr-1.5" aria-hidden="true" />
        赢单
      </Button>
    </div>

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
.stage-accordion,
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

  .opportunity-detail-header {
    display: none;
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

  .info-card,
  .approval-accordion,
  .stage-accordion {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
    overflow: hidden;
  }

  .opportunity-detail-footer {
    position: sticky;
    bottom: 0;
    z-index: 10;
    background: hsl(var(--card));
    padding: 10px 16px calc(10px + var(--safe-bottom));
    border-top-color: hsl(var(--border) / 0.6);
    flex-wrap: wrap;
    justify-content: stretch;
    gap: 10px;

    &:empty {
      display: none;
    }

    > span {
      flex: 1 1 0;
      display: flex;
    }

    :deep(button) {
      min-height: var(--touch-target);
      flex: 1 1 0;
    }
  }
}

</style>
