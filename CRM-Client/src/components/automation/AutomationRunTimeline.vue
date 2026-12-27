<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Clock, Coins, FileText, Wrench } from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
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
  <div class="flex flex-col gap-4">
    <section
      v-if="run.error"
      class="flex flex-col gap-3 rounded-xl border border-destructive/40 bg-destructive/5 p-5"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-sm font-semibold text-destructive">
          <AlertTriangle class="size-4" aria-hidden="true" />
          <span>本次运行未能完成</span>
        </div>
        <Badge variant="outline">
          {{ run.error.retryable ? `系统将自动重试（已尝试 ${run.error.attempt_count} 次）` : '未自动重试' }}
        </Badge>
      </div>
      <p class="text-sm text-foreground">{{ run.error.message }}</p>
      <p v-if="run.error.suggestion" class="text-xs text-muted-foreground">
        处理建议：{{ run.error.suggestion }}
      </p>
      <div v-if="$slots['error-actions']" class="flex flex-wrap gap-2 pt-1">
        <slot name="error-actions" />
      </div>
    </section>

    <section
      v-if="run.conclusion"
      class="flex flex-col gap-3 rounded-xl border border-border bg-card p-5 shadow-xs"
    >
      <div class="flex items-center gap-2 text-sm font-semibold text-foreground">
        <CheckCircle2 class="size-4 text-primary" aria-hidden="true" />
        <span>分析结论</span>
      </div>
      <p class="whitespace-pre-wrap text-sm leading-relaxed text-foreground">{{ run.conclusion }}</p>
      <div v-if="run.draft_summary" class="rounded-lg bg-muted/40 p-3 text-xs text-muted-foreground">
        <div class="mb-1 font-medium text-foreground">生成草稿摘要</div>
        <p class="whitespace-pre-wrap">{{ run.draft_summary }}</p>
      </div>
      <div v-if="run.evidence.length > 0" class="flex flex-col gap-1.5 pt-1">
        <div class="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <FileText class="size-3.5" aria-hidden="true" />
          <span>引用依据</span>
        </div>
        <ul class="grid grid-cols-1 gap-1.5">
          <li
            v-for="(item, idx) in run.evidence"
            :key="idx"
            class="rounded-md border border-border/60 bg-background px-3 py-2 text-xs"
          >
            <div class="font-medium text-foreground">{{ item.title || item.record_id || '业务记录' }}</div>
            <p v-if="item.detail" class="mt-0.5 text-muted-foreground">{{ item.detail }}</p>
          </li>
        </ul>
      </div>
    </section>

    <section class="flex flex-col gap-3 rounded-xl border border-border bg-card p-5 shadow-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold text-foreground">执行步骤</h3>
        <div class="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <span class="inline-flex items-center gap-1">
            <Wrench class="size-3.5" aria-hidden="true" />
            工具步数：{{ run.step_count }}
          </span>
          <span class="inline-flex items-center gap-1">
            <Coins class="size-3.5" aria-hidden="true" />
            {{ run.cost_is_estimated ? '估算成本' : '成本' }}：¥{{ run.estimated_cost }}
          </span>
          <span class="inline-flex items-center gap-1">
            <Clock class="size-3.5" aria-hidden="true" />
            耗时：{{ formatElapsed(run.elapsed_ms) }}
          </span>
        </div>
      </div>

      <ol class="flex flex-col gap-3">
        <li
          v-for="step in run.steps"
          :key="step.step_index"
          class="flex flex-col gap-2 rounded-lg border border-border/70 bg-muted/20 p-3.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="flex size-5 items-center justify-center rounded-full bg-secondary text-xs font-medium text-foreground">
                {{ step.step_index + 1 }}
              </span>
              <span class="text-sm font-medium text-foreground">{{ step.title }}</span>
              <StatusBadge type="automationStep" :status="step.status" size="small" />
            </div>
            <span class="text-xs text-muted-foreground">{{ formatElapsed(step.elapsed_ms) }}</span>
          </div>

          <p v-if="step.error_message" class="text-xs text-destructive">
            {{ step.error_message }}
          </p>

          <p v-if="stepConclusionOf(step)" class="whitespace-pre-wrap text-xs text-muted-foreground">
            {{ stepConclusionOf(step) }}
          </p>

          <div v-if="toolCallsOf(step).length > 0" class="flex flex-wrap gap-1.5 pt-0.5">
            <Badge
              v-for="(tc, idx) in toolCallsOf(step)"
              :key="idx"
              variant="secondary"
            >
              {{ tc.tool || '只读工具' }} · {{ tc.ok === false ? (tc.error_message || '失败') : '成功' }}
            </Badge>
          </div>
        </li>
      </ol>
    </section>
  </div>
</template>
