<script setup lang="ts">
import { computed } from 'vue'

import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

import {
  formatElapsed,
  hitsText,
  processCallResult,
  processCallStatusLabel,
  processToolLabel,
  type ProcessItemCall,
} from './agentUIProcess'

interface CallRow {
  key: string
  label: string
  /** Several values render one per line. */
  values: string[]
  danger: boolean
}

interface CallDetail {
  key: string
  tool: string
  status: string
  statusDanger: boolean
  clipped: boolean
  clipTitle: string | null
  truncated: boolean
  retried: boolean
  rows: CallRow[]
}

const props = defineProps<{
  /** Calls of one process step, in nomination order. */
  calls: ProcessItemCall[]
}>()

const detailOf = (call: ProcessItemCall, index: number): CallDetail => {
  const rows: CallRow[] = []
  const source = call.source ?? ''
  if (source !== '') rows.push({ key: 'source', label: '来源', values: [source], danger: false })
  const conditions = (call.conditions ?? []).filter((condition) => condition !== '')
  if (conditions.length > 0) rows.push({ key: 'conditions', label: '条件', values: conditions, danger: false })
  const hits = hitsText(call.hits, call.empty)
  if (hits !== '') rows.push({ key: 'hits', label: '命中', values: [hits], danger: false })
  if (call.elapsed_ms !== null && call.elapsed_ms !== undefined) {
    rows.push({ key: 'elapsed', label: '耗时', values: [formatElapsed(call.elapsed_ms)], danger: false })
  }
  const failed = call.status === 'FAILED'
  rows.push({ key: 'result', label: '结果', values: [processCallResult(call)], danger: failed })
  return {
    key: `${index}`,
    tool: processToolLabel(call.tool),
    status: processCallStatusLabel(call.status),
    statusDanger: failed,
    clipped: call.scope_clipped === true,
    clipTitle: call.scope_clip_reason ?? null,
    truncated: call.truncated === true,
    retried: call.retried === true,
    rows,
  }
}

const details = computed<CallDetail[]>(() => props.calls.map(detailOf))
</script>

<template>
  <div class="grid gap-space-2" data-agent-ui-call-detail>
    <section v-for="call in details" :key="call.key" class="grid gap-space-1" data-agent-ui-call>
      <div class="flex flex-wrap items-center gap-space-1">
        <span class="text-caption font-medium text-foreground">{{ call.tool }}</span>
        <Tooltip v-if="call.clipped && call.clipTitle">
          <TooltipTrigger as-child>
            <Badge variant="status" data-tone="warning" class="font-medium">已裁剪</Badge>
          </TooltipTrigger>
          <TooltipContent>{{ call.clipTitle }}</TooltipContent>
        </Tooltip>
        <Badge v-else-if="call.clipped" variant="status" data-tone="warning" class="font-medium">已裁剪</Badge>
        <Badge v-if="call.truncated" variant="status" data-tone="neutral" class="font-medium">已截断</Badge>
        <Badge v-if="call.retried" variant="status" data-tone="neutral" class="font-medium">已重试</Badge>
        <span
          class="ml-auto shrink-0 text-caption tabular-nums"
          :class="call.statusDanger ? 'text-tone-danger' : 'text-muted-foreground'"
        >{{ call.status }}</span>
      </div>
      <dl class="m-0 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-space-2 gap-y-space-1 text-caption">
        <template v-for="row in call.rows" :key="row.key">
          <dt class="text-muted-foreground">{{ row.label }}</dt>
          <dd
            class="m-0 min-w-0 text-foreground [overflow-wrap:anywhere]"
            :class="[row.danger ? 'text-tone-danger' : '', row.values.length > 1 ? 'grid' : '']"
          >
            <span v-for="(value, valueIndex) in row.values" :key="valueIndex">{{ value }}</span>
          </dd>
        </template>
      </dl>
    </section>
  </div>
</template>
