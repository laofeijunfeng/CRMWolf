<script setup lang="ts">
/**
 * PaymentsPanel.vue - 业务旅程里的「回款计划」卡片
 *
 * 桌面：卡头写「已回 · 待回」；一行一期——期次名称 + 状态，第二行计划日期，行尾金额；没结清的排前面，
 * 行尾直接登记回款 / 编辑 / 删除，最先该收的那一期「登记回款」用品牌浅底。点行在右栏打开回款计划详情。
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 */
import { computed } from 'vue'
import { CreditCard, Pencil, Plus, Trash2, Wallet } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { formatCurrency, formatLocalDate } from '@/utils/format'
import { DetailGroup, DetailIconButton, DetailRecordRow, DetailRowList, type DetailGroupState, type DetailTone } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { PaymentPlanResponse } from '@/api/payment'
import { getStatusPresentation } from '@/utils/statusPresentation'

type PaymentPlanActionPredicate = (plan: PaymentPlanResponse) => boolean

interface Props {
  customerId: string
  payments: PaymentPlanResponse[]
  loading?: boolean
  /** 卡头的一句概况，如「已回 ¥360,000.00 · 待回 ¥760,000.00」（只在桌面显示） */
  summary?: string | undefined
  /** 右栏正打开的那期计划（桌面行高亮） */
  activePlanId?: number | null
  showAdd?: boolean
  canRecord?: PaymentPlanActionPredicate | null
  canEdit?: PaymentPlanActionPredicate | null
  canDelete?: PaymentPlanActionPredicate | null
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  summary: undefined,
  activePlanId: null,
  showAdd: false,
  canRecord: null,
  canEdit: null,
  canDelete: null
})

const emit = defineEmits<{
  'add': []
  'record': [plan: PaymentPlanResponse]
  'view': [planId: number, plan: PaymentPlanResponse]
  'edit': [plan: PaymentPlanResponse]
  'delete': [plan: PaymentPlanResponse]
}>()

const isMobile = useMobileViewport()

/** 首次加载压成卡头一行；已有数据时的刷新由列表自己的细条表示 */
const state = computed<DetailGroupState>(() => (props.loading && props.payments.length === 0 ? 'loading' : 'ready'))

const handleAdd = (): void => {
  emit('add')
}

const handleRecord = (plan: PaymentPlanResponse): void => {
  emit('record', plan)
}

const handleView = (plan: PaymentPlanResponse): void => {
  emit('view', plan.id, plan)
}

const handleEdit = (plan: PaymentPlanResponse): void => {
  emit('edit', plan)
}

const handleDelete = (plan: PaymentPlanResponse): void => {
  emit('delete', plan)
}

const formatDate = (dateStr: string): string => {
  if (!dateStr) return '-'
  const date = new Date(dateStr)
  return date.toLocaleDateString('zh-CN')
}

type PaymentProgressKey = 'pending' | 'registered' | 'reviewing' | 'partial' | 'completed' | 'overdue' | 'invalidated'

const resolvePaymentProgress = (plan: PaymentPlanResponse): PaymentProgressKey => {
  if (plan.status === 'INVALIDATED') return 'invalidated'
  const paidAmount = Number(plan.paid_amount ?? 0)
  const plannedAmount = Number(plan.planned_amount ?? 0)
  if (plan.status === 'COMPLETED' || (plannedAmount > 0 && paidAmount >= plannedAmount)) {
    return 'completed'
  }
  if (paidAmount > 0) {
    return 'partial'
  }
  if (plan.latest_approval?.status === 'PENDING' || plan.payment_records.some(record => record.approval?.status === 'PENDING')) {
    return 'reviewing'
  }
  if (plan.payment_records.length > 0) {
    return 'registered'
  }
  if (plan.status === 'OVERDUE') {
    return 'overdue'
  }
  return 'pending'
}

const calculateProgress = (plan: PaymentPlanResponse): number => {
  if (plan.paid_amount === null || plan.paid_amount === undefined || plan.paid_amount === 0) {
    return 0
  }
  return Math.round((plan.paid_amount / plan.planned_amount) * 100)
}

const getPaymentProgressTone = (plan: PaymentPlanResponse): 'success' | 'danger' | 'warning' | 'info' | 'brand' | 'neutral' => {
  const state = resolvePaymentProgress(plan)
  if (state === 'completed') return 'success'
  if (state === 'overdue') return 'danger'
  if (state === 'reviewing') return 'warning'
  if (state === 'registered') return 'info'
  if (state === 'partial') return 'brand'
  return 'neutral'
}

/** 还要收钱的计划：没结清、也没作废 */
const isOutstanding = (plan: PaymentPlanResponse): boolean => {
  const progress = resolvePaymentProgress(plan)
  return progress !== 'completed' && progress !== 'invalidated'
}

// 桌面先列还要收钱的几期（各自保持接口给的先后），已结清的排后面，默认只露两行时先看到该催的；手机顺序不变
const orderedPayments = computed<PaymentPlanResponse[]>(() => (isMobile.value
  ? props.payments
  : [...props.payments.filter(isOutstanding), ...props.payments.filter(plan => !isOutstanding(plan))]))

/** 最先该收的一期：图标片用提醒色，「登记回款」用品牌浅底，其余几期不抢眼 */
const nextPlanId = computed<number | null>(() => orderedPayments.value.find(isOutstanding)?.id ?? null)

const planTone = (plan: PaymentPlanResponse): DetailTone => {
  const { tone } = getStatusPresentation('paymentState', resolvePaymentProgress(plan))
  return tone === 'neutral' && plan.id === nextPlanId.value ? 'warning' : tone
}

/** 第二行：计划日期；部分回款的再写已回多少 */
const planMeta = (plan: PaymentPlanResponse): string => {
  const date = plan.due_date ? new Date(plan.due_date) : null
  const dateText = date === null || Number.isNaN(date.getTime()) ? '-' : formatLocalDate(date)
  return resolvePaymentProgress(plan) === 'partial'
    ? `${dateText} · 已回 ${formatCurrency(plan.paid_amount ?? 0)}`
    : dateText
}

const planName = (plan: PaymentPlanResponse): string =>
  [plan.stage_name, plan.plan_number].map(name => name?.trim() ?? '').find(name => name !== '') ?? '回款计划'

const shouldShowAction = (
  predicate: PaymentPlanActionPredicate | null | undefined,
  plan: PaymentPlanResponse
): boolean => predicate?.(plan) === true

const hasActions = (plan: PaymentPlanResponse): boolean =>
  shouldShowAction(props.canRecord, plan)
  || shouldShowAction(props.canEdit, plan)
  || shouldShowAction(props.canDelete, plan)

const paymentPlanRowActions = (plan: PaymentPlanResponse): ActionConfig[] => [
  {
    id: 'confirm-payment',
    label: '登记回款',
    icon: CreditCard,
    visible: shouldShowAction(props.canRecord, plan),
    handler: () => handleRecord(plan)
  },
  { id: 'edit', label: '编辑', icon: Pencil, visible: shouldShowAction(props.canEdit, plan), handler: () => handleEdit(plan) },
  {
    id: 'delete',
    label: '删除',
    icon: Trash2,
    destructive: true,
    separator: true,
    visible: shouldShowAction(props.canDelete, plan),
    handler: () => handleDelete(plan)
  }
]
</script>

<template>
  <DetailGroup
    title="回款计划"
    :count="payments.length"
    :icon="Wallet"
    tone="info"
    :summary="isMobile ? undefined : summary"
    :state="state"
    mobile-card
    empty-text="还没有回款计划"
    :action-label="showAdd ? '添加回款计划' : undefined"
    :action-icon="Plus"
    @action="handleAdd"
  >
    <DetailRowList
      :items="orderedPayments"
      empty-text="还没有回款计划"
      unit="期回款计划"
      :loading="loading"
      row-interactive
      :highlighted-item-id="activePlanId"
      :row-actions="paymentPlanRowActions"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <DetailRecordRow
          v-if="!isMobile"
          :name="planName(item)"
          :sub="planMeta(item)"
          :icon="Wallet"
          :tone="planTone(item)"
          :amount="formatCurrency(item.planned_amount)"
          chevron
        >
          <template #badges>
            <StatusBadge type="paymentState" :status="resolvePaymentProgress(item)" size="small" />
          </template>
          <template v-if="hasActions(item)" #actions>
            <Button
              v-if="shouldShowAction(canRecord, item)"
              type="button"
              :variant="item.id === nextPlanId ? 'soft' : 'outline'"
              size="sm"
              :class="item.id === nextPlanId ? undefined : 'bg-card'"
              :aria-label="`为 ${planName(item)} 登记回款`"
              @click="handleRecord(item)"
            >
              <Wallet aria-hidden="true" />
              登记回款
            </Button>
            <DetailIconButton
              v-if="shouldShowAction(canEdit, item)"
              :icon="Pencil"
              :label="`编辑回款计划 ${planName(item)}`"
              tip="编辑"
              @click="handleEdit(item)"
            />
            <DetailIconButton
              v-if="shouldShowAction(canDelete, item)"
              :icon="Trash2"
              :label="`删除回款计划 ${planName(item)}`"
              tip="删除"
              @click="handleDelete(item)"
            />
          </template>
        </DetailRecordRow>
        <div v-else class="payment-plan-main">
          <span class="font-medium text-foreground truncate">
            {{ item.stage_name }}
          </span>

          <Progress
            v-if="item.status !== 'PENDING'"
            :model-value="calculateProgress(item)"
            :tone="getPaymentProgressTone(item)"
            class="payment-plan-progress"
            :aria-label="`${item.stage_name} 回款进度 ${calculateProgress(item)}%`"
          />
        </div>
      </template>

      <!-- 移动端沿用分行皮肤 -->
      <template v-if="isMobile" #itemMeta="{ item }">
        <span>{{ item.contract_name ?? '未关联合同' }}</span>
        <span> · 到期: {{ formatDate(item.due_date) }}</span>
        <span> · 计划: </span>
        <AmountText :value="item.planned_amount" size="sm" tone="warning" />
        <template v-if="item.status !== 'PENDING'">
          <span> · 已回款: </span>
          <AmountText :value="item.paid_amount ?? 0" size="sm" />
        </template>
      </template>

      <template v-if="isMobile" #itemBadges="{ item }">
        <StatusBadge type="paymentState" :status="resolvePaymentProgress(item)" size="small" />
      </template>
    </DetailRowList>
  </DetailGroup>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.payment-plan-main {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: $space-1;
}

.payment-plan-progress {
  width: min(160px, 100%);
  height: 6px;
}
</style>
