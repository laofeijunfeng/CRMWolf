<script setup lang="ts">
/**
 * BatchConfirmReceiptDialog - 统一轻量批量确认与回执弹窗（CRM-318）
 * 承接：公海客户批量领取、线索批量退回公海、公海线索批量领取。
 */
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Loader2 } from 'lucide-vue-next'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import BatchActionResultView from './BatchActionResultView.vue'
import { useBatchCommand } from '@/composables/useBatchCommand'
import type { CommandExecutionResponse, CommandRequestOptions } from '@/api/command'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'

interface Props {
  open: boolean
  title: string
  description: string
  confirmLabel: string
  successSummaryText: string
  unit: string
  itemNames: readonly string[]
  executeCommand: (options: CommandRequestOptions) => Promise<CommandExecutionResponse>
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  completed: [summary: BatchActionSummaryResponse]
}>()

const batchCommand = useBatchCommand()
const frozenTitle = ref(props.title)

const previewNames = computed(() => props.itemNames.slice(0, 5))
const remainingCount = computed(() => Math.max(props.itemNames.length - previewNames.value.length, 0))

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      frozenTitle.value = props.title
      batchCommand.reset()
    }
  },
)

function handleOpenChange(nextOpen: boolean): void {
  if (!nextOpen && batchCommand.submitting.value) return
  emit('update:open', nextOpen)
}

async function handleConfirm(): Promise<void> {
  if (batchCommand.submitting.value || props.itemNames.length === 0) return
  const summary = await batchCommand.execute((options) => props.executeCommand(options))
  if (summary) {
    emit('completed', summary)
  }
}
</script>

<template>
  <Dialog :open="open" @update:open="handleOpenChange">
    <DialogContent size="sm" data-testid="batch-confirm-receipt-dialog">
      <DialogHeader>
        <div class="flex items-center justify-between gap-space-3 pr-space-6">
          <DialogTitle>{{ batchCommand.receipt.value ? frozenTitle : title }}</DialogTitle>
          <span class="inline-flex h-control-xs items-center whitespace-nowrap rounded-pill bg-muted px-space-2 text-caption font-medium text-muted-foreground">
            单次上限 50 条
          </span>
        </div>
      </DialogHeader>

      <div v-if="batchCommand.receipt.value" class="flex flex-col gap-space-3 py-space-2">
        <BatchActionResultView
          :summary="batchCommand.receipt.value"
          :unit="unit"
          :success-summary-text="successSummaryText"
        />
      </div>

      <div v-else class="flex flex-col gap-space-3 py-space-2">
        <p class="m-0 text-body text-foreground">{{ description }}</p>

        <div v-if="previewNames.length > 0" class="flex flex-wrap items-center gap-space-1 rounded-md bg-surface-inset px-space-3 py-space-2">
          <span
            v-for="(name, idx) in previewNames"
            :key="`${idx}-${name}`"
            class="inline-flex max-w-[180px] items-center truncate rounded-sm border border-hairline bg-card px-space-2 py-0.5 text-caption text-foreground"
          >
            {{ name }}
          </span>
          <span v-if="remainingCount > 0" class="text-caption text-muted-foreground">
            等共 {{ itemNames.length }} {{ unit }}
          </span>
        </div>

        <div class="flex items-start gap-space-2 rounded-md border border-warning/25 bg-warning/10 p-space-3 text-caption leading-5 text-tone-warning" role="note">
          <AlertTriangle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
          <span>按条安全执行并防重复提交：无权限、状态冲突或已被他人操作的记录绝不静默跳过，完成后展示明细。</span>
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
            data-testid="batch-confirm-done-btn"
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
            :disabled="batchCommand.submitting.value || itemNames.length === 0"
            data-testid="batch-confirm-submit-btn"
            @click="handleConfirm"
          >
            <Loader2 v-if="batchCommand.submitting.value" class="size-icon-sm animate-spin" aria-hidden="true" />
            {{ confirmLabel }}
          </Button>
        </template>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
