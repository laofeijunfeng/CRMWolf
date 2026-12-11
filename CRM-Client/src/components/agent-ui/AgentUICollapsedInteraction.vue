<script setup lang="ts">
// 非 ACTIVE 交互：原地收敛为单行只读摘要条
import { Check, Circle } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
  collapsedIconSuccess,
  collapsedSummary,
  grouped,
  interactionRef,
  isEntityForm,
  readonly,
  stateStatus,
  submittedChoiceValue
} = useInjectedAgentInteraction()
</script>

<template>
  <section
    ref="interactionRef"
    class="agent-ui-interaction flex min-h-[var(--control-h-lg)] max-sm:min-h-touch-target items-center justify-between gap-space-2 overflow-hidden px-space-4 py-space-2 text-foreground"
    :class="grouped ? '' : 'rounded-lg border border-hairline bg-card shadow-1'"
    :data-state="readonly ? 'readonly' : undefined"
    :aria-labelledby="`${block.id}-prompt`"
  >
    <div class="flex min-w-0 flex-1 items-center gap-space-2" :data-agent-ui-collapsed-form="isEntityForm ? '' : undefined">
      <component
        :is="collapsedIconSuccess ? Check : Circle"
        class="size-icon-sm shrink-0"
        :class="collapsedIconSuccess ? 'text-tone-success' : 'text-muted-foreground'"
        aria-hidden="true"
      />
      <Tooltip>
        <TooltipTrigger as-child>
          <p
            :id="`${block.id}-prompt`"
            class="m-0 min-w-0 truncate text-body text-muted-foreground"
            :data-agent-ui-submitted-choice="submittedChoiceValue !== null ? '' : undefined"
          >{{ collapsedSummary }}</p>
        </TooltipTrigger>
        <TooltipContent>{{ collapsedSummary }}</TooltipContent>
      </Tooltip>
    </div>
    <StatusBadge class="shrink-0" :status="stateStatus" type="agentInteraction" size="small" />
  </section>
</template>
