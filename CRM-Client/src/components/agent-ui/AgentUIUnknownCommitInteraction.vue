<script setup lang="ts">
// UNKNOWN_COMMIT_RESULT：写入结果未知，只允许对账，不展示成功态或确认写入按钮
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Button } from '@/components/ui/button'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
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
        结果待核对
      </p>
      <StatusBadge class="shrink-0" status="warning" type="generic" size="small" label="待核对" />
    </header>
    <!-- 待核对 (CRM-296)：不说已保存也不说没保存；唯一动作是核对，核对完成前不能再提交。 -->
    <p class="m-0 text-body text-foreground" data-agent-ui-unknown-commit-copy>
      已提交保存这条跟进，但没拿到确认回执，现在不能说已保存，也不能说没保存。不会重复提交，核对完成前不能再次提交这条。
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
