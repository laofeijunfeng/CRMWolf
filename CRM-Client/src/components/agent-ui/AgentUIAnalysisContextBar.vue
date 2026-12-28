<script setup lang="ts">
import { computed } from 'vue'

import type { AnalysisContextChip } from '@/types/agentUi'

const props = defineProps<{
  items: readonly AnalysisContextChip[]
  subject?: string | null | undefined
}>()

const hasInherited = computed(() => props.items.some((item) => item.origin === 'inherited'))
const prefixLabel = computed(() => (hasInherited.value ? '已沿用上轮筛选：' : '当前分析条件：'))

const chipText = (item: AnalysisContextChip): string => (
  item.display.startsWith(item.label) ? item.display : `${item.label}：${item.display}`
)
</script>

<template>
  <div
    v-if="items.length > 0"
    class="flex flex-wrap items-center gap-space-2 text-caption text-muted-foreground"
    role="region"
    :aria-label="subject ? `${subject} 分析条件` : '分析条件'"
    data-agent-ui-analysis-context
  >
    <span class="shrink-0">{{ prefixLabel }}</span>
    <span
      v-for="item in items"
      :key="`${item.target}:${item.key}`"
      class="inline-flex max-w-full items-center rounded-pill border px-2 py-0.5 text-caption font-medium"
      :class="item.origin === 'current'
        ? 'tone-surface border-transparent'
        : 'border-hairline bg-muted/60 text-muted-foreground'"
      :data-tone="item.origin === 'current' ? 'brand' : undefined"
      :data-origin="item.origin"
      data-analysis-context-chip
    >
      <span class="truncate">{{ chipText(item) }}</span>
    </span>
  </div>
</template>
