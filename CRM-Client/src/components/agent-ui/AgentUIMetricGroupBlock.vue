<script setup lang="ts">
import { formatAgentUIValue } from './agentUIFormatting'
import AgentUIProvenanceBar from './AgentUIProvenanceBar.vue'
import type { AgentUIBlock, AgentUIValue } from '@/schemas/agent-contracts'
import type { VerifyRoute } from '@/types/agentUi'

type MetricGroupBlock = Extract<AgentUIBlock, { type: 'metric_group' }>

defineProps<{
  block: MetricGroupBlock
  disabled?: boolean
}>()

const emit = defineEmits<{
  'verify-route': [route: VerifyRoute]
}>()

const changeToneClass = (change: AgentUIValue): string => {
  if (typeof change.value === 'number' && Number.isFinite(change.value)) {
    if (change.value > 0) return 'text-tone-success'
    if (change.value < 0) return 'text-tone-danger'
    return 'text-muted-foreground'
  }
  const formatted = formatAgentUIValue(change).trim()
  if (formatted.startsWith('+') || formatted.startsWith('↑')) return 'text-tone-success'
  if (formatted.startsWith('-') || formatted.startsWith('↓')) return 'text-tone-danger'
  return 'text-muted-foreground'
}
</script>

<template>
  <!-- 单容器 hairline 分栏：每格自带上、左边线，容器把外侧那两条裁掉 -->
  <div class="overflow-hidden rounded-lg border border-hairline bg-card" data-agent-ui-metric-group>
    <dl class="m-0 grid list-none p-0">
      <div class="-ml-px -mt-px grid grid-cols-2 sm:grid-cols-3">
        <div
          v-for="metric in block.metrics"
          :key="metric.key"
          class="grid min-w-0 gap-space-1 border-l border-t border-hairline bg-card px-space-4 py-space-3"
        >
          <dt class="text-caption text-muted-foreground">{{ metric.label }}</dt>
          <dd class="m-0 text-body font-semibold tabular-nums text-foreground">{{ formatAgentUIValue(metric.value) }}</dd>
          <span
            v-if="metric.change"
            class="text-caption font-medium tabular-nums"
            :class="changeToneClass(metric.change)"
            data-metric-change
          >
            {{ formatAgentUIValue(metric.change) }}
          </span>
        </div>
      </div>
    </dl>
    <AgentUIProvenanceBar
      v-if="block.provenance"
      :provenance="block.provenance"
      :disabled="disabled"
      @verify-route="emit('verify-route', $event)"
    />
  </div>
</template>
