<script setup lang="ts">
// UNKNOWN_COMMIT_RESULT：写入结果未知，只允许对账，不展示成功态或确认写入按钮
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Button } from '@/components/ui/button'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
  collapsedTitle,
  emit,
  interactionRef,
  reconciling
} = useInjectedAgentInteraction()
</script>

<template>
  <section
    ref="interactionRef"
    data-tone="warning"
    role="status"
    data-agent-ui-unknown-commit
    class="agent-ui-interaction tone-surface grid min-w-0 gap-space-3 rounded-lg border border-border px-space-4 py-space-4 text-foreground shadow-1"
    :aria-labelledby="`${block.id}-prompt`"
    :aria-busy="reconciling === true"
  >
    <header class="flex items-start justify-between gap-space-3">
      <p :id="`${block.id}-prompt`" class="m-0 min-w-0 text-body font-semibold text-foreground [overflow-wrap:anywhere]">
        {{ collapsedTitle }}
      </p>
      <StatusBadge class="shrink-0" status="warning" type="generic" size="small" label="待核对" />
    </header>
    <p class="m-0 text-body text-foreground">
      本次写入结果尚未确认，为避免重复写入已锁定提交。请先核对写入结果。
    </p>
    <div class="flex flex-wrap items-center gap-space-2">
      <Button
        type="button"
        variant="outline"
        class="max-sm:min-h-touch-target"
        :disabled="reconciling === true"
        :loading="reconciling === true"
        @click="emit('reconcile')"
      >
        {{ reconciling === true ? '核对中...' : '核对写入结果' }}
      </Button>
    </div>
  </section>
</template>
