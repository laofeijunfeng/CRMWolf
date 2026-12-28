<script setup lang="ts">
// 待办任务：列表单行
import { Check, Circle, LoaderCircle } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
  compactCompletionSucceeded,
  compactStateLabel,
  compactStatus,
  completeCompactTask,
  controlsDisabled,
  grouped,
  interactionRef,
  isActive,
  submitting
} = useInjectedAgentInteraction()
</script>

<template>
  <section
    ref="interactionRef"
    class="agent-ui-interaction flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target items-center gap-space-2 px-space-3 text-foreground"
    :class="grouped ? '' : 'rounded-lg border border-hairline bg-card'"
    :aria-labelledby="`${block.id}-prompt`"
    :aria-busy="submitting"
  >
    <button
      v-if="isActive"
      type="button"
      class="-ml-space-2 grid size-control shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-wash-hover hover:text-brand disabled:cursor-default max-[767px]:h-touch-target max-[767px]:min-w-touch-target"
      aria-label="标记完成"
      :disabled="controlsDisabled"
      @click="completeCompactTask"
    >
      <LoaderCircle
        v-if="submitting"
        class="size-icon-sm animate-spin text-brand motion-reduce:animate-none"
        aria-hidden="true"
      />
      <Circle v-else class="size-icon-sm" aria-hidden="true" />
    </button>
    <span
      v-else
      class="grid h-space-4 w-space-4 shrink-0 place-items-center"
      :class="compactCompletionSucceeded ? 'text-tone-success' : 'text-muted-foreground'"
      role="img"
      :aria-label="compactStateLabel"
    >
      <Check v-if="compactCompletionSucceeded" class="size-icon-sm" aria-hidden="true" />
      <Circle v-else class="size-icon-sm" aria-hidden="true" />
    </span>
    <p :id="`${block.id}-prompt`" class="m-0 min-w-0 flex-1 text-body text-foreground">
      {{ block.prompt }}
    </p>
    <StatusBadge
      class="shrink-0"
      :status="compactStatus"
      type="agentInteraction"
      size="small"
      :label="compactStateLabel"
    />
  </section>
</template>
