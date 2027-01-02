<script setup lang="ts">
import { computed } from 'vue'
import { XCircle } from 'lucide-vue-next'

import { DetailGroup, SpecTable, type SpecTableItem } from '@/components/ui/detail-sheet'
import {
  failureText,
  formatElapsed,
  hitsText,
  processCallStatusLabel,
  processStatusLabel,
  processToolLabel,
} from '@/components/agent-ui/agentUIProcess'
import { verifyRouteLabel } from '@/components/agent-ui/verifyRoute'
import type { LoopTraceStep, LoopTraceToolCall } from '@/schemas/assistantTrace'

interface TraceCallBlock {
  key: string
  /** 「第一次失败：…」 when an earlier attempt of the same call failed. */
  firstFailure: string | null
  items: SpecTableItem[]
  conditions: string[]
  /** Permission clipping; the reason is the server's sentence for it. */
  scopeClipped: boolean
  clipReason: string
  /** The result was cut because it was too large (stored under the legacy name `clipped`). */
  truncated: boolean
  result: string
  resultDanger: boolean
}

interface TraceStepView {
  key: string
  title: string
  status: string
  failed: boolean
  /** `模型 1.2s · 工具 3.0s`; null when the step was not timed, so no `0ms` is shown for it. */
  timing: string | null
  hasDescription: boolean
  description: string | null
  calls: TraceCallBlock[]
}

interface TraceModelCallView {
  key: string
  step: number
  /** Stored model name; older records kept none. */
  model: string
  elapsed: string
  result: string
  failed: boolean
}

const props = defineProps<{
  /** The steps of one attempt, stored order. */
  steps: LoopTraceStep[]
}>()

/** Label/value rows of one call; a row that carries nothing (no arguments, source, conditions or count) is left out. */
const callRows = (call: LoopTraceToolCall, conditions: string[], clipped: boolean): SpecTableItem[] => {
  const items: SpecTableItem[] = [{ key: 'tool', label: '工具', value: processToolLabel(call.tool) }]
  if (call.arguments_summary !== '') {
    items.push({ key: 'arguments', label: '参数摘要', value: call.arguments_summary, mono: true })
  }
  if (call.source !== '') items.push({ key: 'source', label: '来源', value: call.source })
  if (conditions.length > 0) items.push({ key: 'conditions', label: '条件', value: '' })
  const route = call.verify_route === null ? null : verifyRouteLabel(call.verify_route)
  if (route !== null) items.push({ key: 'verify', label: '核对入口', value: route })
  const hits = hitsText(call.hits, call.empty)
  if (hits !== '') items.push({ key: 'hits', label: '命中', value: hits })
  if (clipped) items.push({ key: 'clip', label: '裁剪', value: '' })
  items.push({ key: 'elapsed', label: '耗时', value: formatElapsed(call.elapsed_ms) }, { key: 'result', label: '结果', value: '' })
  return items
}

/** A retry keeps both records under one `call_index`: only the last one becomes a block, carrying the first failure. */
const callBlock = (calls: LoopTraceToolCall[], call: LoopTraceToolCall, index: number): TraceCallBlock | null => {
  const attempts = calls.filter((candidate) => candidate.call_index === call.call_index)
  // A retry is told apart by its attempt number; records that share one are separate calls of the same step.
  const retried = attempts.some((candidate) => candidate.attempt !== attempts[0]?.attempt)
  if (retried && call !== attempts[attempts.length - 1]) return null
  const first = retried ? attempts[0] : undefined
  const firstFailure = first !== undefined && first !== call && first.status === 'FAILED'
    ? `第一次${failureText(first.error_message, first.error_code)}`
    : null
  const conditions = call.conditions.filter((condition) => condition !== '')
  const resultDanger = call.status === 'FAILED'
  return {
    key: `${index}`,
    firstFailure,
    items: callRows(call, conditions, call.scope_clipped || call.clipped),
    conditions,
    scopeClipped: call.scope_clipped,
    clipReason: call.scope_clip_reason ?? '',
    truncated: call.clipped,
    result: resultDanger ? failureText(call.error_message, call.error_code) : processCallStatusLabel(call.status),
    resultDanger,
  }
}

const stepView = (step: LoopTraceStep, index: number): TraceStepView => ({
  key: `${index}:${step.step}`,
  title: `第 ${step.step} 步 · ${step.title}`,
  status: processStatusLabel(step.status),
  failed: step.status === 'FAILED',
  timing: step.model_ms === 0 && step.tool_ms === 0
    ? null
    : `模型 ${formatElapsed(step.model_ms)} · 工具 ${formatElapsed(step.tool_ms)}`,
  hasDescription: step.description !== null && step.description !== '',
  description: step.description,
  calls: step.calls.flatMap((call, callIndex) => {
    const block = callBlock(step.calls, call, callIndex)
    return block === null ? [] : [block]
  }),
})

const stepViews = computed<TraceStepView[]>(() => props.steps.map(stepView))

const MODEL_CALL_ERROR_LABELS: Readonly<Record<string, string>> = {
  CONFIGURATION_ERROR: '助手服务未配置完成',
  AUTHENTICATION_ERROR: '模型认证失败',
  REQUEST_PROTOCOL_ERROR: '模型协议或参数不兼容',
  UPSTREAM_TIMEOUT: '助手响应超时',
  UPSTREAM_UNAVAILABLE: '助手暂时没有响应',
  MODEL_OUTPUT_INVALID: '整理结果异常',
  INTERNAL_ERROR: '处理失败',
}

const modelCallResultText = (result: 'success' | 'error', code: string | null): string => {
  if (result !== 'error') return '成功'
  if (code === null || code === '') return '失败'
  return `失败：${MODEL_CALL_ERROR_LABELS[code] ?? code}`
}

/** Every model call of the attempt in step order; a call's step is the step that holds it. */
const modelCalls = computed<TraceModelCallView[]>(() => props.steps.flatMap((step, stepIndex) => (
  step.model_calls.map((call, callIndex): TraceModelCallView => ({
    key: `${stepIndex}:${callIndex}`,
    step: step.step,
    model: call.model === '' ? '-' : call.model,
    elapsed: formatElapsed(call.duration_ms),
    result: modelCallResultText(call.result, call.code),
    failed: call.result === 'error',
  }))
)))
</script>

<template>
  <div data-assistant-trace-steps>
    <DetailGroup v-for="step in stepViews" :key="step.key" :title="step.title" flat>
      <template #headerExtra>
        <span class="flex flex-wrap items-center gap-space-1 text-caption text-muted-foreground">
          <span v-if="step.failed" class="inline-flex items-center gap-space-1 text-tone-danger">
            <XCircle class="size-icon-xs text-tone-danger" aria-hidden="true" />{{ step.status }}
          </span>
          <template v-else>{{ step.status }}</template>
          <template v-if="step.timing !== null">
            <span aria-hidden="true">·</span>
            <span class="tabular-nums">{{ step.timing }}</span>
          </template>
        </span>
      </template>
      <p
        v-if="step.hasDescription"
        class="m-0 whitespace-pre-wrap text-body text-foreground [overflow-wrap:anywhere]"
        data-assistant-trace-step-description
      >{{ step.description }}</p>
      <div
        v-for="(call, callIndex) in step.calls"
        :key="call.key"
        class="grid gap-space-1"
        :class="callIndex > 0 || step.hasDescription ? 'border-t border-hairline pt-space-2' : ''"
        data-assistant-trace-call
      >
        <p v-if="call.firstFailure !== null" class="m-0 text-caption text-muted-foreground" data-assistant-trace-first-failure>{{ call.firstFailure }}</p>
        <SpecTable :items="call.items">
          <template v-if="call.conditions.length > 0" #value-conditions>
            <span v-for="(condition, conditionIndex) in call.conditions" :key="conditionIndex" class="block">{{ condition }}</span>
          </template>
          <template #value-clip>
            <span v-if="call.scopeClipped" class="block text-tone-warning">已裁剪<template v-if="call.clipReason !== ''">：{{ call.clipReason }}</template></span>
            <span v-if="call.truncated" class="block">已截断</span>
          </template>
          <template #value-result>
            <span :class="call.resultDanger ? 'text-tone-danger' : ''" data-assistant-trace-call-result>{{ call.result }}</span>
          </template>
        </SpecTable>
      </div>
    </DetailGroup>
    <DetailGroup v-if="modelCalls.length > 0" :title="`模型调用 ${modelCalls.length} 次`" flat data-assistant-trace-model-calls>
      <ul class="m-0 grid list-none gap-space-1 p-0 text-body">
        <li v-for="call in modelCalls" :key="call.key" class="tabular-nums" data-assistant-trace-model-call>
          第 {{ call.step }} 步 · {{ call.model }} · {{ call.elapsed }} ·
          <span :class="call.failed ? 'text-tone-danger' : ''">{{ call.result }}</span>
        </li>
      </ul>
    </DetailGroup>
  </div>
</template>
