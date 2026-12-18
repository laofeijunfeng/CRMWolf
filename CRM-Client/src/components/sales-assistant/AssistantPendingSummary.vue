<script lang="ts">
/** 待处理入口的范围：某一类，或全部。 */
export type AssistantPendingScope = 'confirm' | 'supplement' | 'reconcile' | 'all'
</script>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import type { PendingSummary } from '@/schemas/assistantConversations'

const props = defineProps<{
  summary: PendingSummary | null
  /** 处理中不能切到别的卡片：按钮保留但不响应。 */
  disabled: boolean
}>()

const emit = defineEmits<{
  open: [kind: AssistantPendingScope]
}>()

const COUNTERS = [
  { kind: 'confirm', label: '待确认' },
  { kind: 'supplement', label: '待补充' },
  { kind: 'reconcile', label: '待核对' }
] as const

const visibleSummary = computed(() => (
  props.summary !== null && props.summary.total > 0 ? props.summary : null
))

const visibleCounters = computed(() => {
  const summary = visibleSummary.value
  if (summary === null) return []
  return COUNTERS.filter(counter => summary[counter.kind] > 0)
    .map(counter => ({ ...counter, value: summary[counter.kind] }))
})
</script>

<template>
  <div
    v-if="visibleSummary !== null"
    class="flex min-w-0 flex-wrap items-center gap-space-2"
    role="group"
    aria-label="待处理"
    data-assistant-pending-summary
  >
    <span class="text-caption text-muted-foreground">待处理 {{ visibleSummary.total }}：</span>
    <Button
      v-for="counter in visibleCounters"
      :key="counter.kind"
      type="button"
      variant="secondary"
      size="sm"
      class="rounded-full tabular-nums max-[767px]:min-h-touch-target"
      :disabled="disabled"
      @click="emit('open', counter.kind)"
    >
      {{ counter.label }} {{ counter.value }}
    </Button>
    <Button type="button" variant="ghost" size="sm" class="max-[767px]:min-h-touch-target" :disabled="disabled" @click="emit('open', 'all')">查看</Button>
  </div>
</template>
