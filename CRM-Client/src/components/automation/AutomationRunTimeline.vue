<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Clock, Coins, FileText, Wrench } from 'lucide-vue-next'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import AmountText from '@/components/crmwolf/AmountText.vue'
import CopyableText from '@/components/crmwolf/CopyableText.vue'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import type { AutomationRunDetail, AutomationRunStep } from '@/schemas/automation'
interface Props {
  run: AutomationRunDetail
}

defineProps<Props>()

const formatElapsed = (ms: number | null | undefined): string => {
  if (ms === null || ms === undefined || ms <= 0) return '—'
  if (ms < 1000) return `${ms} 毫秒`
  return `${(ms / 1000).toFixed(1)} 秒`
}

const toolCallsOf = (step: AutomationRunStep): { tool?: string; ok?: boolean; error_message?: string }[] => {
  const out = step.output_json
  if (!out || !Array.isArray(out['tool_calls'])) return []
  return out['tool_calls'] as { tool?: string; ok?: boolean; error_message?: string }[]
}

const stepConclusionOf = (step: AutomationRunStep): string => {
  const val = step.output_json?.['conclusion']
  return typeof val === 'string' ? val : ''
}
</script>

<template>
  <div class="flex flex-col gap-space-4">
    <Alert v-if="run.error" variant="destructive" class="flex flex-col gap-space-2">
      <AlertTriangle class="size-4" aria-hidden="true" />
      <div class="flex flex-wrap items-center justify-between gap-space-2">
        <AlertTitle class="mb-0">本次运行未能完成</AlertTitle>
        <Badge variant="outline" class="font-medium tabular-nums">
          {{ run.error.retryable ? `系统将自动重试（已尝试 ${run.error.attempt_count} 次）` : '未自动重试' }}
        </Badge>
      </div>
      <AlertDescription class="flex flex-col gap-space-2">
        <p class="text-body text-foreground">{{ run.error.message }}</p>
        <p v-if="run.error.suggestion" class="text-caption text-muted-foreground">
          处理建议：{{ run.error.suggestion }}
        </p>
        <div v-if="$slots['error-actions']" class="flex flex-wrap gap-space-2 pt-space-1">
          <slot name="error-actions" />
        </div>
      </AlertDescription>
    </Alert>

    <Card v-if="run.conclusion" class="flex flex-col gap-space-3 p-space-4">
      <div class="flex items-center gap-space-2">
        <CheckCircle2 class="size-4 text-tone-success" aria-hidden="true" />
        <h3 class="text-body-strong text-foreground">分析结论</h3>
      </div>
      <p class="whitespace-pre-wrap text-body leading-relaxed text-foreground">{{ run.conclusion }}</p>
      <div v-if="run.draft_summary" class="rounded-lg bg-muted/40 p-space-3 text-caption text-muted-foreground">
        <div class="mb-space-1 font-medium text-foreground">生成草稿摘要</div>
        <p class="whitespace-pre-wrap">{{ run.draft_summary }}</p>
      </div>
      <div v-if="run.evidence.length > 0" class="flex flex-col gap-space-2 pt-space-1">
        <div class="flex items-center gap-space-1 text-caption font-medium text-muted-foreground">
          <FileText class="size-3.5" aria-hidden="true" />
          <span>引用依据</span>
        </div>
        <ul class="grid grid-cols-1 gap-space-2">
          <li
            v-for="(item, idx) in run.evidence"
            :key="idx"
            class="rounded-md border border-hairline bg-background px-space-3 py-space-2 text-caption"
          >
            <div class="flex flex-wrap items-center justify-between gap-space-2">
              <span class="font-medium text-foreground">{{ item.title || item.record_id || '业务记录' }}</span>
              <CopyableText
                v-if="item.record_id && item.title"
                :value="item.record_id"
                label="记录编号"
                class="text-caption"
              />
            </div>
            <p v-if="item.detail" class="mt-space-1 text-muted-foreground">{{ item.detail }}</p>
          </li>
        </ul>
      </div>
    </Card>

    <Card class="flex flex-col gap-space-3 p-space-4">
      <div class="flex flex-wrap items-center justify-between gap-space-2">
        <h3 class="text-body-strong text-foreground">执行步骤</h3>
        <div class="flex flex-wrap items-center gap-space-3 text-caption text-muted-foreground">
          <span class="inline-flex items-center gap-space-1 tabular-nums">
            <Wrench class="size-3.5" aria-hidden="true" />
            工具步数：{{ run.step_count }}
          </span>
          <span class="inline-flex items-center gap-space-1">
            <Coins class="size-3.5" aria-hidden="true" />
            <span>{{ run.cost_is_estimated ? '估算成本' : '成本' }}：</span>
            <AmountText :value="run.estimated_cost" size="sm" tone="muted" />
          </span>
          <span class="inline-flex items-center gap-space-1 tabular-nums">
            <Clock class="size-3.5" aria-hidden="true" />
            耗时：{{ formatElapsed(run.elapsed_ms) }}
          </span>
        </div>
      </div>

      <ol class="flex flex-col gap-space-3">
        <li
          v-for="step in run.steps"
          :key="step.step_index"
          class="flex flex-col gap-space-2 rounded-lg border border-hairline bg-muted/20 p-space-3"
        >
          <div class="flex flex-wrap items-center justify-between gap-space-2">
            <div class="flex items-center gap-space-2">
              <span class="flex size-5 items-center justify-center rounded-pill bg-secondary text-caption font-medium tabular-nums text-foreground">
                {{ step.step_index + 1 }}
              </span>
              <span class="text-body font-medium text-foreground">{{ step.title }}</span>
              <StatusBadge type="automationStep" :status="step.status" size="small" />
            </div>
            <span class="text-caption tabular-nums text-muted-foreground">{{ formatElapsed(step.elapsed_ms) }}</span>
          </div>

          <p v-if="step.error_message" class="text-caption text-tone-danger">
            {{ step.error_message }}
          </p>

          <p v-if="stepConclusionOf(step)" class="whitespace-pre-wrap text-caption text-muted-foreground">
            {{ stepConclusionOf(step) }}
          </p>

          <div v-if="toolCallsOf(step).length > 0" class="flex flex-wrap gap-space-1 pt-space-1">
            <span
              v-for="(tc, idx) in toolCallsOf(step)"
              :key="idx"
              class="inline-flex items-center rounded-md bg-muted px-space-2 py-space-1 text-caption font-medium text-muted-foreground"
            >
              {{ tc.tool || '数据查询' }} · {{ tc.ok === false ? (tc.error_message || '失败') : '成功' }}
            </span>
          </div>
        </li>
      </ol>
    </Card>
  </div>
</template>
