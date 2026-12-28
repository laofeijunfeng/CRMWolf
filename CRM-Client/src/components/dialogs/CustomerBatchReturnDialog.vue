<script setup lang="ts">
/**
 * CustomerBatchReturnDialog - 批量退回公海弹窗（CRM-318）
 * 统一选择 1 个必填退回原因 + 选填详细说明；提交后展示逐条执行回执。
 */
import { computed, reactive, watch } from 'vue'
import { AlertTriangle, Loader2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { SelectField, TextareaField } from '@/components/crmwolf'
import BatchActionResultView from './BatchActionResultView.vue'
import customerApi, { type CustomerResponse, type ReturnReasonEnum } from '@/api/customer'
import { useBatchCommand } from '@/composables/useBatchCommand'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'

interface Props {
  open: boolean
  customers: readonly CustomerResponse[]
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  completed: [summary: BatchActionSummaryResponse]
}>()

const batchCommand = useBatchCommand()

const returnReasonOptions: readonly { value: ReturnReasonEnum; label: string }[] = [
  { value: '丢单', label: '丢单 - 客户已选择竞争对手' },
  { value: '无意向', label: '无意向 - 客户暂无采购需求' },
  { value: '信息错误', label: '信息错误 - 联系方式无效或重复' },
  { value: '长期未跟进', label: '长期未跟进 - 超过跟进周期' },
  { value: '预算不足', label: '预算不足 - 客户暂无预算' },
  { value: '其他', label: '其他原因' },
]

const form = reactive<{
  return_reason: ReturnReasonEnum | ''
  detailed_reason: string
}>({
  return_reason: '',
  detailed_reason: '',
})

const canSubmit = computed(() =>
  !batchCommand.submitting.value
  && props.customers.length > 0
  && form.return_reason !== '',
)

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      batchCommand.reset()
      form.return_reason = ''
      form.detailed_reason = ''
    }
  },
)

function handleOpenChange(nextOpen: boolean): void {
  if (!nextOpen && batchCommand.submitting.value) return
  emit('update:open', nextOpen)
}

async function handleSubmit(): Promise<void> {
  if (!canSubmit.value || form.return_reason === '') return
  const reason = form.return_reason
  const summary = await batchCommand.execute((options) =>
    customerApi.batchReturnCustomersToPool(
      {
        items: props.customers.map((customer) => ({
          id: customer.id,
          expected_version: customer.version,
        })),
        return_reason: reason,
        detailed_reason: form.detailed_reason.trim() || null,
      },
      options,
    ),
  )
  if (summary) {
    emit('completed', summary)
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="handleOpenChange">
    <DialogContent size="md" data-testid="customer-batch-return-dialog">
      <DialogHeader>
        <div class="flex items-center justify-between gap-space-3 pr-space-6">
          <DialogTitle>批量退回 {{ batchCommand.receipt.value?.total_count ?? customers.length }} 家客户至公海</DialogTitle>
          <span class="inline-flex h-control-xs items-center whitespace-nowrap rounded-pill bg-muted px-space-2 text-caption font-medium text-muted-foreground">
            单次上限 50 条
          </span>
        </div>
      </DialogHeader>

      <div v-if="batchCommand.receipt.value" class="flex flex-col gap-space-4 py-space-2">
        <BatchActionResultView
          :summary="batchCommand.receipt.value"
          unit="家"
          success-summary-text="已退回至公海池"
        />
      </div>

      <div v-else class="flex flex-col gap-space-4 py-space-2">
        <SelectField
          id="batch-return-reason"
          v-model="form.return_reason"
          label="退回原因"
          required
          placeholder="请选择退回原因"
          :options="returnReasonOptions"
          :disabled="batchCommand.submitting.value"
          data-testid="batch-return-reason-select"
        />

        <TextareaField
          id="batch-return-detail"
          v-model="form.detailed_reason"
          label="详细说明（选填）"
          placeholder="补充说明退回公海的背景（选填）"
          :maxlength="500"
          :rows="3"
          :disabled="batchCommand.submitting.value"
          data-testid="batch-return-detail-input"
        />

        <div class="flex items-start gap-space-2 rounded-md border border-warning/25 bg-warning/10 p-space-3 text-caption leading-5 text-tone-warning" role="note">
          <AlertTriangle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
          <span>按条安全执行并防重复提交：无权限或版本冲突记录将逐条说明，不影响其余合法客户退回。</span>
        </div>

        <div
          v-if="batchCommand.submitError.value"
          class="rounded-md border border-danger/25 bg-danger/10 px-space-3 py-space-2 text-control-sm text-tone-danger"
          role="alert"
        >
          {{ batchCommand.submitError.value }}
        </div>
      </div>

      <DialogFooter>
        <template v-if="batchCommand.receipt.value">
          <Button
            type="button"
            data-testid="batch-return-done-btn"
            @click="handleOpenChange(false)"
          >
            完成
          </Button>
        </template>
        <template v-else>
          <Button
            type="button"
            variant="outline"
            :disabled="batchCommand.submitting.value"
            @click="handleOpenChange(false)"
          >
            取消
          </Button>
          <Button
            type="button"
            :disabled="!canSubmit"
            data-testid="batch-return-confirm-btn"
            @click="handleSubmit"
          >
            <Loader2 v-if="batchCommand.submitting.value" class="size-icon-sm animate-spin" aria-hidden="true" />
            确认退回 {{ customers.length }} 家客户
          </Button>
        </template>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
