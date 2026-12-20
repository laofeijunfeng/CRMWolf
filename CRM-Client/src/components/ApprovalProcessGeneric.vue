/**
 * ApprovalProcessGeneric — 通用审批操作组件
 *
 * 嵌入业务详情页的审批区。Props：
 *   entityType : 'CONTRACT' | 'CONTRACT_CHANGE' | 'PAYMENT' | 'INVOICE' | 'INVOICE_REISSUE' | 'LICENSE' | 'OPPORTUNITY'
 *   entityId   : number | string（OPPORTUNITY 使用 opp_ public_id）
 *   canApprove : 是否对当前节点具备审批权（控制同意/驳回按钮显隐）
 *   isSubmitter: 是否为提交人（控制撤回；CONTRACT_CHANGE 不支持撤回或重新提交）
 *
 * 只承载审批状态、审批记录和审批动作。业务附件、开票、重开发票完成、
 * License 发放等动作由对应业务页面或审批中心 footer 承载。
 */
<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { PropType } from 'vue'
import { toast } from 'vue-sonner'
import {
  AlertTriangle,
  FileText,
  Lock,
  MessageSquare
} from 'lucide-vue-next'
import { useApprovalStore } from '@/stores/approval'
import { usePermissionStore } from '@/stores/permissions'
import { handleApiError } from '@/utils/errorHandler'
import { confirmDialog } from '@/utils/confirmDialog'
import type {
  EntityType,
  ApprovalDetail,
  ApprovalRecord
} from '@/schemas/approvalGeneric'
import type { ApprovalEntityId } from '@/api/approvalGeneric'
import ApprovalStatusBadge from '@/components/crmwolf/ApprovalStatusBadge.vue'
import ApprovalProcessStepper from './ApprovalProcessStepper.vue'
import { ProgressDots } from '@/components/ui/detail-sheet'
import type { ProgressDotStep } from '@/components/ui/detail-sheet/progressDots'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import { Button } from '@/components/ui/button'
import { toFeedbackError, type FeedbackError } from '@/types/feedback'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { getStatusPresentation } from '@/utils/statusPresentation'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle
} from '@/components/ui/empty'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter
} from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { Skeleton } from '@/components/ui/skeleton'

// 未列出的类型（LICENSE）后端不校验提交权限，前端同样不拦截。
const SUBMIT_PERMISSIONS: Partial<Record<EntityType, string[]>> = {
  CONTRACT: ['contract:submit'],
  CONTRACT_CHANGE: ['contract:submit'],
  CONTRACT_REVOKE: ['contract:submit'],
  PAYMENT: ['payment:submit'],
  INVOICE: ['invoice:submit'],
  INVOICE_REISSUE: ['invoice:submit'],
  OPPORTUNITY: ['opportunity:create', 'opportunity:edit:own', 'opportunity:edit:all']
}

const props = defineProps({
  entityType: {
    type: String as PropType<EntityType>,
    required: true
  },
  entityId: {
    type: [Number, String] as PropType<ApprovalEntityId>,
    required: true
  },
  canApprove: {
    type: Boolean,
    default: false
  },
  isSubmitter: {
    type: Boolean,
    default: false
  },
  title: {
    type: String,
    default: ''
  },
  allowResubmit: {
    type: Boolean,
    default: true
  },
  mobileFooterTarget: {
    type: Object as PropType<HTMLElement | null>,
    default: null
  },
  compact: {
    type: Boolean,
    default: false
  }
})

const emit = defineEmits<{
  submitted: []
  approved: []
  rejected: []
  withdrawn: []
  resubmit: []
}>()

const store = useApprovalStore()
const permissionStore = usePermissionStore()
const isMobile = useMobileViewport()

// ===== 本地 UI 状态（必须 ref<Type>(...) 显式类型）=====
const detail = ref<ApprovalDetail | null>(null)
const loadError = ref<FeedbackError | null>(null)
const actionError = ref<FeedbackError | null>(null)
const notFound = ref<boolean>(false)
const forbidden = ref<boolean>(false)
const actionPending = ref<boolean>(false)
const rejectDialogVisible = ref<boolean>(false)
const rejectForm = ref<{ reason: string }>({ reason: '' })
const rejectReasonError = ref<string>('')
const rejectReasonInput = ref<{ focus?: () => void } | null>(null)
const conflictNotice = ref<string>('')
const detailRequestId = ref<number>(0)

// ===== 计算属性（必须返回类型）=====
const status = computed<ApprovalDetail['status'] | undefined>(() => detail.value?.status)
const isPending = computed<boolean>(() => status.value === 'PENDING')
// C-DSG-7 条4：REJECTED/CANCELLED 态提交人可见重新提交 CTA（抽屉侧入口）
const isRejected = computed<boolean>(() => status.value === 'REJECTED')
const isCancelled = computed<boolean>(() => status.value === 'CANCELLED')
const isContractChange = computed<boolean>(() => props.entityType === 'CONTRACT_CHANGE')
const canResubmit = computed<boolean>(() => !isContractChange.value && props.entityType !== 'CONTRACT_REVOKE' && (isRejected.value || isCancelled.value))
// 冲突重载后启用提交
const isLocked = computed<boolean>(() => conflictNotice.value.length > 0)
const showWithdrawBtn = computed<boolean>(() => props.isSubmitter && isPending.value && !isContractChange.value)
const showResubmitBtn = computed<boolean>(() => props.isSubmitter && canResubmit.value && props.allowResubmit)
const showApproveBtns = computed<boolean>(() => props.canApprove && isPending.value)
const hasAnyAction = computed<boolean>(() => showWithdrawBtn.value || showResubmitBtn.value || showApproveBtns.value)
const shouldTeleportToMobileFooter = computed<boolean>(() => isMobile.value && props.mobileFooterTarget !== null)

const records = computed<ApprovalRecord[]>(() => detail.value?.records ?? [])
// 抽屉紧凑形态：审批记录压成只读进度点
const compactRecordTitle = (record: ApprovalRecord): string => {
  switch (record.action) {
    case 'SUBMIT':
      return '提交申请'
    case 'APPROVE':
      return record.node_name != null && record.node_name.trim() !== '' ? `${record.node_name} · 通过` : '审批通过'
    case 'REJECT':
      return record.node_name != null && record.node_name.trim() !== '' ? `${record.node_name} · 驳回` : '审批驳回'
    default:
      return '撤回审批'
  }
}
const compactSteps = computed<ProgressDotStep[]>(() => {
  const steps: ProgressDotStep[] = records.value.map((record) => ({
    key: `record-${record.id}`,
    label: compactRecordTitle(record),
    state: record.action === 'REJECT' ? 'rejected' : 'done'
  }))
  const currentNodeName = detail.value?.current_node_name?.trim() ?? ''
  if (isPending.value && currentNodeName.length > 0) {
    steps.push({ key: 'current-node', label: currentNodeName, state: 'current' })
  }
  return steps
})

// 紧凑形态只有进度点，最近一次驳回的理由必须单独露出（提交人要据此修改）
const compactRejectComment = computed<string>(() => {
  const rejected = [...records.value].reverse().find((record) => record.action === 'REJECT' && (record.comment ?? '').trim() !== '')
  return rejected?.comment?.trim() ?? ''
})

const canSubmit = computed<boolean>(() => {
  const codes = SUBMIT_PERMISSIONS[props.entityType]
  return codes === undefined || permissionStore.hasAnyPermission(codes)
})
const approvalTitle = computed<string>(() =>
  props.title.trim().length > 0 ? props.title.trim() : detail.value?.flow_name ?? '审批进度'
)
const approvalObjectLabel = computed<string>(() => {
  const name = detail.value?.entity_name?.trim()
  const number = detail.value?.application_number?.trim()
  if (name !== undefined && name.length > 0 && number !== undefined && number.length > 0) {
    return `${name}（${number}）`
  }
  return name !== undefined && name.length > 0
    ? name
    : number !== undefined && number.length > 0
      ? number
      : approvalTitle.value
})
const approvalStatusLabel = computed<string>(() => getStatusPresentation('approval', status.value).label)

// ===== 错误识别：仅匹配 axios 风格 error.response.status，不用 any =====
const isAxiosStatus = (err: unknown, code: number): boolean => {
  const r = (err as { response?: { status?: number } } | null)?.response
  return typeof r?.status === 'number' && r.status === code
}

const focusRejectReason = (): void => {
  const input = rejectReasonInput.value
  if (input && typeof input.focus === 'function') {
    input.focus()
    return
  }
  document.querySelector<HTMLElement>('#reject-reason')?.focus()
}

// ===== 方法（必须参数和返回类型）=====
const loadDetail = async (): Promise<void> => {
  const requestId = detailRequestId.value + 1
  detailRequestId.value = requestId

  loadError.value = null
  notFound.value = false
  forbidden.value = false
  conflictNotice.value = ''
  detail.value = null
  try {
    const loadedDetail = await store.fetchDetail(props.entityType, props.entityId)
    if (requestId === detailRequestId.value) {
      detail.value = loadedDetail
    }
  } catch (err) {
    if (requestId !== detailRequestId.value) return
    if (isAxiosStatus(err, 404)) {
      notFound.value = true
    } else if (isAxiosStatus(err, 403)) {
      forbidden.value = true
    } else {
      loadError.value = toFeedbackError(err, '审批信息')
    }
  }
}

const handleSubmit = async (): Promise<void> => {
  if (isContractChange.value || actionPending.value || isLocked.value) return
  actionError.value = null
  actionPending.value = true
  try {
    await store.submitEntity(props.entityType, props.entityId)
    toast.success('已提交审批，等待审批人处理')
    emit('submitted')
    await loadDetail()
  } catch (error: unknown) {
    actionError.value = toFeedbackError(error, '提交审批', { operation: 'write' })
    handleApiError(error, '提交审批')
  } finally {
    actionPending.value = false
  }
}

const handleApprove = async (): Promise<void> => {
  if (actionPending.value || isLocked.value || !isPending.value) return
  if (detail.value == null) return
  actionError.value = null
  actionPending.value = true
  try {
    const updatedDetail = await store.approveEntity(
      props.entityType, props.entityId, 'APPROVE', '', detail.value.updated_time
    )
    detail.value = updatedDetail
    toast.success('已同意')
    emit('approved')
  } catch (err) {
    if (isAxiosStatus(err, 409)) {
      toast.warning('该审批已被其他人处理，已为你刷新最新状态')
      await loadDetail()
      if (!isPending.value) {
        conflictNotice.value = '该审批已由他人处理，无需重复操作'
      }
    } else {
      actionError.value = toFeedbackError(err, '审批操作', { operation: 'write' })
      handleApiError(err, '审批操作')
    }
  } finally {
    actionPending.value = false
  }
}

const openRejectDialog = (): void => {
  // 不在此处重置 reason：C-DSG-7 条8 冲突后保留已输入
  rejectReasonError.value = ''
  rejectDialogVisible.value = true
  void nextTick(focusRejectReason)
}

const handleRejectDialogOpenChange = (open: boolean): void => {
  if (!open && actionPending.value) return
  rejectDialogVisible.value = open
  if (open) void nextTick(focusRejectReason)
}

const confirmReject = async (): Promise<void> => {
  if (actionPending.value || isLocked.value) return
  // 同步必填守卫（条2）：action 入口必须先校验
  if (!rejectForm.value.reason.trim()) {
    rejectReasonError.value = '请填写驳回理由'
    toast.warning('请填写驳回理由，提交人将据此修改')
    void nextTick(focusRejectReason)
    return
  }
  rejectReasonError.value = ''
  if (detail.value == null) return
  actionError.value = null
  actionPending.value = true
  try {
    const updatedDetail = await store.approveEntity(
      props.entityType, props.entityId, 'REJECT',
      rejectForm.value.reason, detail.value.updated_time
    )
    detail.value = updatedDetail
    toast.success('已驳回，申请人可修改后重新提交')
    rejectDialogVisible.value = false
    rejectForm.value.reason = ''
    emit('rejected')
  } catch (err) {
    if (isAxiosStatus(err, 409)) {
      // C-DSG-7 条8：不清空 reason、不关弹窗、提示并重载
      toast.warning('该审批已被他人处理，你的填写已保留')
      await loadDetail()
      if (!isPending.value) {
        conflictNotice.value = '该审批已由他人处理，无需重复操作'
      }
    } else {
      actionError.value = toFeedbackError(err, '驳回审批', { operation: 'write' })
      handleApiError(err, '驳回审批')
      void nextTick(focusRejectReason)
    }
  } finally {
    actionPending.value = false
  }
}

const openWithdrawDialog = async (): Promise<void> => {
  if (isContractChange.value) return
  const confirmed = await confirmDialog(
    `确定撤回“${approvalObjectLabel.value}”的审批吗？当前状态：${approvalStatusLabel.value}。撤回后审批将终止，需要修改后重新提交。`,
    '撤回审批',
    { variant: 'destructive', confirmText: '确定撤回' },
  )
  if (confirmed) await confirmWithdraw()
}

const confirmWithdraw = async (): Promise<void> => {
  if (isContractChange.value || actionPending.value || isLocked.value || !isPending.value) return
  actionError.value = null
  actionPending.value = true
  try {
    await store.cancelEntity(props.entityType, props.entityId)
    detail.value = null
    toast.success('已撤回')
    emit('withdrawn')
    await loadDetail()
  } catch (error: unknown) {
    if (isAxiosStatus(error, 409)) {
      toast.warning('该审批已被他人处理，已为你刷新最新状态')
      await loadDetail()
      if (!isPending.value) {
        conflictNotice.value = '该审批已由他人处理，无需重复操作'
      }
    } else {
      actionError.value = toFeedbackError(error, '撤回审批', { operation: 'write' })
      handleApiError(error, '撤回审批')
    }
  } finally {
    actionPending.value = false
  }
}

// C-DSG-7 条4：REJECTED/CANCELLED 态提交人重新提交 CTA（抽屉侧入口）
// 组件本身不导航（COMPONENTS.md「组件禁直接调 API/禁导航」），仅 emit resubmit
// 由父视图（FinanceApprovalCenter）据 currentRow 走 router.push 跳对应编辑页。
const handleResubmit = (): void => {
  if (isContractChange.value || actionPending.value || isLocked.value || !isRejected.value) return
  if (!props.isSubmitter) return
  emit('resubmit')
}

const handleResubmitAction = (): void => {
  if (isContractChange.value || !props.isSubmitter || actionPending.value || isLocked.value || !canResubmit.value) return
  if (isCancelled.value) {
    void handleSubmit()
    return
  }
  handleResubmit()
}

// ===== 生命周期 =====
watch(
  [(): EntityType => props.entityType, (): ApprovalEntityId => props.entityId],
  (): void => {
    void loadDetail()
  },
  { immediate: true }
)
</script>

<template>
  <div class="approval-process-generic">
    <!-- 加载骨架（C-DSG-4 Loading） -->
    <div v-if="loadError === null && notFound === false && forbidden === false && detail === null" class="space-y-2">
      <Skeleton class="h-8 w-full" />
      <Skeleton class="h-20 w-full" />
    </div>

    <!-- 错误态（C-DSG-4 Error） -->
    <ErrorState
      v-else-if="loadError && !notFound && !forbidden"
      :variant="loadError.variant ?? 'error'"
      :title="loadError.title"
      :description="loadError.description"
    >
      <template #action>
        <Button v-if="loadError.retryable !== false" data-testid="reload-detail-btn" :loading="store.detailLoading" @click="loadDetail">
          重新加载
        </Button>
      </template>
    </ErrorState>

    <Empty
      v-else-if="detail === null && forbidden"
      role="status"
    >
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Lock aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>没有权限查看该审批</EmptyTitle>
        <EmptyDescription>你可以查看客户树上的单据，但不能查看无权访问的审批详情</EmptyDescription>
      </EmptyHeader>
    </Empty>

    <!-- 紧凑形态（抽屉内，v2）：未提交是一行左对齐的「尚未提交审批 + 提交审批（描边）」，不居中、不带图标 -->
    <div
      v-else-if="compact && detail === null && notFound"
      class="approval-process-generic__empty-row"
      role="status"
    >
      <span class="approval-process-generic__empty-title">尚未提交审批</span>
      <Button
        v-if="isSubmitter && !isContractChange && canSubmit"
        variant="outline"
        data-testid="submit-approval-btn"
        :disabled="actionPending"
        :loading="actionPending"
        @click="handleSubmit"
      >
        提交审批
      </Button>
    </div>

    <!-- 草稿空态（detail===null 且 404）：提交 CTA -->
    <Empty
      v-else-if="detail === null && notFound"
      role="status"
    >
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <FileText aria-hidden="true" />
        </EmptyMedia>
        <!-- v2：标题回到字阶 14/600，不写说明句 -->
        <EmptyTitle class="text-body-strong font-semibold">尚未提交审批</EmptyTitle>
      </EmptyHeader>
      <EmptyContent v-if="isSubmitter && !isContractChange">
        <Button
          v-if="canSubmit"
          data-testid="submit-approval-btn"
          :disabled="actionPending"
          :loading="actionPending"
          @click="handleSubmit"
        >
          提交审批
        </Button>
      </EmptyContent>
    </Empty>

    <!-- 详情态：PENDING / APPROVED / REJECTED / CANCELLED -->
    <div v-else-if="detail" class="approval-process-generic__body" :class="{ 'approval-process-generic__body--compact': compact }">
      <!-- 标题 + 状态徽章 -->
      <div class="approval-process-generic__header">
        <span v-if="!compact" class="approval-process-generic__title">{{ approvalTitle }}</span>
        <ApprovalStatusBadge v-if="status" :status="status" size="small" />
      </div>

      <!-- 冲突锁定提示（C-DSG-7 条8：重载后已由他人终结） -->
      <div v-if="isLocked" class="approval-process-generic__conflict" role="alert">
        <AlertTriangle class="h-4 w-4" />
        <span>{{ conflictNotice }}</span>
      </div>

      <ErrorState
        v-if="actionError"
        :variant="actionError.variant ?? 'error'"
        :title="actionError.title"
        :description="actionError.description"
      />

      <!-- 当前节点意见 -->
      <div v-if="!compact && detail?.current_node_name && records.length === 0" class="approval-process-generic__current-node">
        <span class="approval-process-generic__current-node-label">当前节点：</span>
        <span class="approval-process-generic__current-node-value">{{ detail.current_node_name }}</span>
      </div>

      <!-- 审批流程 Stepper（紧凑形态用只读进度点） -->
      <ProgressDots v-if="compact && compactSteps.length > 0" :steps="compactSteps" />
      <div v-if="compact && compactRejectComment !== ''" class="approval-process-generic__compact-reject">
        <MessageSquare class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>{{ compactRejectComment }}</span>
      </div>
      <ApprovalProcessStepper
        v-else-if="!compact && records.length > 0"
        :records="records"
        :is-pending="isPending"
        :current-node-name="detail.current_node_name ?? ''"
      />
      <!-- 操作区 -->
      <Teleport :to="mobileFooterTarget || 'body'" :disabled="!shouldTeleportToMobileFooter">
        <div
          v-if="hasAnyAction"
          class="approval-process-generic__actions"
          :class="{ 'approval-process-generic__actions--teleported': shouldTeleportToMobileFooter }"
        >
          <Button
            v-if="showWithdrawBtn"
            variant="outline"
                        data-testid="withdraw-btn"
            :disabled="actionPending || isLocked"
            :loading="actionPending"
            @click="openWithdrawDialog"
          >
            撤回审批
          </Button>
          <Button
            v-if="showResubmitBtn"
                        data-testid="resubmit-btn"
            :disabled="actionPending || isLocked"
            :loading="actionPending"
            @click="handleResubmitAction"
          >
            {{ isCancelled ? '重新提交审批' : '修改并重新提交' }}
          </Button>
          <Button
            v-if="showApproveBtns"
                        data-testid="approve-btn"
            :disabled="actionPending || isLocked"
            :loading="actionPending"
            @click="handleApprove"
          >
            同意
          </Button>
          <Button
            v-if="showApproveBtns"
            variant="destructive"
                        data-testid="reject-btn"
            :disabled="actionPending || isLocked"
            @click="openRejectDialog"
          >
            驳回
          </Button>
        </div>
      </Teleport>

      <!-- 驳回弹窗：reason 必填，C-DSG-7 条2 -->
      <Dialog :open="rejectDialogVisible" @update:open="handleRejectDialogOpenChange">
        <DialogContent>
          <DialogHeader>
            <DialogTitle>驳回审批</DialogTitle>
            <DialogDescription>
              请填写驳回理由，提交人将据此修改。
            </DialogDescription>
          </DialogHeader>

          <div class="space-y-4">
            <Textarea
              v-model="rejectForm.reason"
              ref="rejectReasonInput"
              id="reject-reason"
              data-testid="reject-reason"
              placeholder="请填写驳回理由，提交人将据此修改"
              :rows="4"
              :maxlength="500"
              :aria-invalid="rejectReasonError.length > 0 ? 'true' : undefined"
              :aria-describedby="rejectReasonError.length > 0 ? 'reject-reason-error' : undefined"
              @update:model-value="rejectReasonError = ''"
            />
            <p
              v-if="rejectReasonError"
              id="reject-reason-error"
              class="text-sm text-tone-danger"
              role="alert"
            >
              {{ rejectReasonError }}
            </p>
            <p class="text-sm text-muted-foreground text-right">
              {{ rejectForm.reason.length }} / 500
            </p>
          </div>

          <DialogFooter>
            <Button variant="ghost" :disabled="actionPending" @click="handleRejectDialogOpenChange(false)">
              取消
            </Button>
            <Button
              variant="destructive"
              data-testid="reject-confirm-btn"
              :disabled="!rejectForm.reason.trim() || actionPending || isLocked"
              :loading="actionPending"
              @click="confirmReject"
            >
              确定
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.approval-process-generic {
  width: 100%;
  background: transparent;
  border-radius: var(--radius-md);
  padding: 0;
}

.approval-process-generic__body {
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.approval-process-generic__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  margin-bottom: 0;
}

.approval-process-generic__title {
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--foreground));
  line-height: 20px;
}

.approval-process-generic__conflict {
  display: flex;
  align-items: center;
  gap: $space-2;
  padding: $space-2 $space-3;
  background: color-mix(in srgb, hsl(var(--status-danger)) var(--status-bg-mix), transparent);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  border-radius: var(--radius-sm);
  font-size: var(--font-size-body);
}

.approval-process-generic__current-node {
  display: flex;
  align-items: center;
  gap: $space-1;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));

  .approval-process-generic__current-node-value {
    color: hsl(var(--muted-foreground));
    font-weight: 500;
  }
}

.approval-process-generic__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: $space-2;
  margin-top: $space-1;
  padding-top: $space-2;
  border-top: 1px solid hsl(var(--border));
}

.approval-process-generic__empty-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  min-height: 32px;
}

.approval-process-generic__empty-title {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

.approval-process-generic__body--compact .approval-process-generic__header {
  min-height: 24px;
}

.approval-process-generic__compact-reject {
  display: flex;
  align-items: flex-start;
  gap: $space-1;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  overflow-wrap: anywhere;
}

@media (max-width: $bp-sm - 1) {
  .approval-process-generic__actions {
    justify-content: stretch;
    gap: 10px;
    margin-top: $space-2;
    padding-top: $space-2;
    border-top-color: hsl(var(--border) / 0.6);

    :deep(button) {
      flex: 1 1 0;
      min-height: var(--touch-target);
    }
  }

  .approval-process-generic__actions--teleported {
    width: 100%;
    margin-top: 0;
    padding-top: 0;
    border-top: none;
  }
}

</style>
