<script setup lang="ts">
/**
 * BatchActionResultView - 批量流转执行回执卡（CRM-318，对齐图 4 右下）
 * 清晰展示全部成功汇总、部分跳过（如锁定合同）与失败原因明细，绝不静默丢单。
 */
import { computed } from 'vue'
import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-vue-next'
import type { BatchActionSummaryResponse } from '@/schemas/batchAction'

interface Props {
  summary: BatchActionSummaryResponse
  /** 单位，如「家」或「条」 */
  unit?: string
  /** 成功对象的统一动作描述（如「已全部移交至陈思远」） */
  successSummaryText?: string
}

const props = withDefaults(defineProps<Props>(), {
  unit: '条',
  successSummaryText: '',
})

const succeededItems = computed(() => props.summary.items.filter((item) => item.status === 'succeeded'))
const partialItems = computed(() => props.summary.items.filter((item) => item.status === 'partial'))
const failedItems = computed(() => props.summary.items.filter((item) => item.status === 'failed'))

const totalTransferredOpportunities = computed(() =>
  succeededItems.value.reduce((acc, item) => acc + item.transferred_opportunities, 0),
)
const totalTransferredContracts = computed(() =>
  succeededItems.value.reduce((acc, item) => acc + item.transferred_contracts, 0),
)

const headlineParts = computed(() => {
  const parts: string[] = []
  parts.push(`成功 ${props.summary.succeeded_count} ${props.unit}`)
  if (props.summary.partial_count > 0) {
    parts.push(`部分跳过 ${props.summary.partial_count} ${props.unit}`)
  }
  if (props.summary.failed_count > 0) {
    parts.push(`失败 ${props.summary.failed_count} ${props.unit}`)
  }
  return parts.join(' · ')
})

const succeededNamesText = computed(() =>
  succeededItems.value.map((item) => (item.name !== null && item.name !== '' ? item.name : item.id)).join('、'),
)

const succeededCascadeDetail = computed(() => {
  const parts: string[] = []
  if (totalTransferredOpportunities.value > 0) {
    parts.push(`${totalTransferredOpportunities.value} 个商机`)
  }
  if (totalTransferredContracts.value > 0) {
    parts.push(`${totalTransferredContracts.value} 份合同`)
  }
  return parts.length > 0 ? `（同步移交 ${parts.join('、')}）` : ''
})
</script>

<template>
  <div class="flex flex-col gap-space-3" data-testid="batch-action-result">
    <div class="flex items-center justify-between gap-space-2">
      <div class="inline-flex min-w-0 items-center gap-space-2">
        <CheckCircle2
          v-if="summary.failed_count === 0 && summary.partial_count === 0"
          class="size-icon-lg shrink-0 text-tone-success"
          aria-hidden="true"
        />
        <AlertTriangle
          v-else-if="summary.succeeded_count > 0 || summary.partial_count > 0"
          class="size-icon-lg shrink-0 text-tone-warning"
          aria-hidden="true"
        />
        <XCircle
          v-else
          class="size-icon-lg shrink-0 text-tone-danger"
          aria-hidden="true"
        />
        <span class="text-body-strong font-semibold tabular-nums text-foreground" data-testid="batch-result-headline">
          {{ headlineParts }}
        </span>
      </div>
      <span class="inline-flex h-control-xs items-center whitespace-nowrap rounded-pill bg-warning/10 px-space-2 text-caption font-semibold text-tone-warning">
        不静默丢单
      </span>
    </div>

    <div
      v-if="succeededItems.length > 0"
      class="flex items-start gap-space-2 rounded-md border border-success/25 bg-success/10 p-space-3 text-control-sm text-tone-success"
      data-testid="batch-result-succeeded-card"
    >
      <CheckCircle2 class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
      <div class="min-w-0 flex-1 break-words">
        <strong>{{ succeededNamesText }}</strong>
        <span>
          {{ successSummaryText ? ` ${successSummaryText}` : ` 共 ${succeededItems.length} ${unit}已处理完成` }}{{ succeededCascadeDetail }}。
        </span>
      </div>
    </div>

    <div
      v-for="item in partialItems"
      :key="`partial-${item.id}`"
      class="flex items-start gap-space-2 rounded-md border border-warning/25 bg-warning/10 p-space-3 text-control-sm text-tone-warning"
      :data-testid="`batch-result-partial-${item.id}`"
    >
      <AlertTriangle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
      <div class="min-w-0 flex-1 break-words">
        <strong>{{ item.name || item.id }}：</strong>
        <span>{{ item.message }}</span>
        <ul v-if="item.skipped_objects.length > 0" class="mt-space-1 flex list-disc flex-col gap-space-1 pl-space-4">
          <li
            v-for="obj in item.skipped_objects"
            :key="`${obj.object_type}-${obj.public_id}`"
            class="text-caption leading-snug"
          >
            <span class="font-semibold tabular-nums">{{ obj.public_id }}</span>
            <span v-if="obj.label !== undefined && obj.label !== null && obj.label !== '' && obj.label !== obj.public_id">（{{ obj.label }}）</span>
            <span>：{{ obj.reason }}</span>
          </li>
        </ul>
      </div>
    </div>

    <div
      v-for="item in failedItems"
      :key="`failed-${item.id}`"
      class="flex items-start gap-space-2 rounded-md border border-danger/25 bg-danger/10 p-space-3 text-control-sm text-tone-danger"
      :data-testid="`batch-result-failed-${item.id}`"
    >
      <XCircle class="mt-0.5 size-icon-sm shrink-0" aria-hidden="true" />
      <div class="min-w-0 flex-1 break-words">
        <strong>{{ item.name || item.id }}：</strong>
        <span>{{ item.message }}</span>
      </div>
    </div>
  </div>
</template>
