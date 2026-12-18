<script setup lang="ts">
/**
 * PaymentsPanel.vue - 回款计划面板组件
 *
 * 纸面抽屉骨架：DetailGroup（标题 · 计数 + 新建入口）+ DetailRowList + EntityRow；
 * 移动端（< 768px）沿用分行皮肤与「···」行菜单。
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：所有图标按钮均有 aria-label
 *
 * Task 6: 添加 'view' 事件用于查看回款计划详情
 */
import { CreditCard, Pencil, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import AmountText from '@/components/crmwolf/AmountText.vue'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { DetailGroup, DetailRowList, EntityRow } from '@/components/ui/detail-sheet'
import { useMobileViewport } from '@/composables/useMobileViewport'
import type { ActionConfig } from '@/components/crmwolf/tableRowActionTypes'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { PaymentPlanResponse } from '@/api/payment'

type PaymentPlanActionPredicate = (plan: PaymentPlanResponse) => boolean

interface Props {
  customerId: string
  payments: PaymentPlanResponse[]
  loading?: boolean
  showAdd?: boolean
  canRecord?: PaymentPlanActionPredicate | null
  canEdit?: PaymentPlanActionPredicate | null
  canDelete?: PaymentPlanActionPredicate | null
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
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

type PaymentProgressKey = 'pending' | 'registered' | 'reviewing' | 'partial' | 'completed' | 'overdue'

const resolvePaymentProgress = (plan: PaymentPlanResponse): PaymentProgressKey => {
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
    mobile-card
    :action-label="showAdd ? '新建计划' : undefined"
    @action="handleAdd"
  >
    <DetailRowList
      :items="payments"
      empty-text="暂无回款计划"
      :loading="loading === true"
      row-interactive
      plain-rows
      :row-actions="paymentPlanRowActions"
      @row-click="handleView"
    >
      <template #itemMain="{ item }">
        <EntityRow v-if="!isMobile" :name="item.stage_name">
          <!-- 名称 + 回款进度 / 合同 · 到期 · 计划 · 已回款 -->
          <template #name>
            <div class="flex min-w-0 flex-col">
              <div class="payment-plan-main">
                <span class="truncate text-body font-medium text-foreground">{{ item.stage_name }}</span>
                <Progress
                  v-if="item.status !== 'PENDING'"
                  :model-value="calculateProgress(item)"
                  :tone="getPaymentProgressTone(item)"
                  class="payment-plan-progress"
                  :aria-label="`${item.stage_name} 回款进度 ${calculateProgress(item)}%`"
                />
              </div>
              <span class="block min-w-0 truncate text-caption text-muted-foreground">
                <span>{{ item.contract_name ?? '未关联合同' }}</span>
                <span> · 到期: {{ formatDate(item.due_date) }}</span>
                <span> · 计划: </span>
                <AmountText :value="item.planned_amount" size="sm" tone="warning" />
                <template v-if="item.status !== 'PENDING'">
                  <span> · 已回款: </span>
                  <AmountText :value="item.paid_amount ?? 0" size="sm" />
                </template>
              </span>
            </div>
          </template>
          <template #badges>
            <StatusBadge type="paymentState" :status="resolvePaymentProgress(item)" size="small" />
          </template>
          <template v-if="hasActions(item)" #actions>
            <Tooltip v-if="shouldShowAction(canRecord, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`为 ${item.stage_name} 登记回款`"
                  @click="handleRecord(item)"
                >
                  <CreditCard class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">登记回款</TooltipContent>
            </Tooltip>

            <Tooltip v-if="shouldShowAction(canEdit, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`编辑回款计划 ${item.stage_name}`"
                  @click="handleEdit(item)"
                >
                  <Pencil class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">编辑</TooltipContent>
            </Tooltip>

            <Tooltip v-if="shouldShowAction(canDelete, item)">
              <TooltipTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  class="h-7 w-7"
                  :aria-label="`删除回款计划 ${item.stage_name}`"
                  @click="handleDelete(item)"
                >
                  <Trash2 class="w-4 h-4" aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="top" align="center">删除</TooltipContent>
            </Tooltip>
          </template>
        </EntityRow>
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
