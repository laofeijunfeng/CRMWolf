<script setup lang="ts">
// 历史跟进任务处置
import { ChevronRight } from 'lucide-vue-next'
import StatusBadge from '@/components/crmwolf/StatusBadge.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Label } from '@/components/ui/label'

import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  block,
  controlsDisabled,
  dispositionGroups,
  dispositionStateLabels,
  interactionRef,
  isActive,
  optionSelected,
  submitDisposition,
  submitting,
  toggleOption,
  visibleDispositionCount,
  weeklySuppression
} = useInjectedAgentInteraction()
</script>

<template>
  <section
    ref="interactionRef"
    class="agent-ui-interaction grid min-w-0 overflow-hidden rounded-lg border border-hairline bg-card text-foreground shadow-1"
    :aria-labelledby="`${block.id}-prompt`"
    :aria-busy="submitting"
  >
    <header class="flex items-start justify-between gap-space-3 px-space-4 pt-space-4">
      <h4 :id="`${block.id}-prompt`" class="m-0 min-w-0 text-body font-semibold text-foreground [overflow-wrap:anywhere]">{{ block.prompt }}</h4>
      <Badge variant="secondary" class="shrink-0 font-semibold">共 {{ block.disposition_items.length }} 项</Badge>
    </header>
    <p v-if="block.hint" class="m-0 px-space-4 pt-space-2 text-body text-muted-foreground" data-agent-ui-disposition-summary>{{ block.hint }}</p>
    <component :is="groupIndex === 0 ? 'div' : 'details'" v-for="(items, groupIndex) in dispositionGroups" :key="groupIndex">
      <summary v-if="groupIndex > 0" class="min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target cursor-pointer px-space-4 py-space-3 text-body text-foreground focus-visible:outline-ring">
        其余 {{ items.length }} 项
      </summary>
      <ol :start="groupIndex === 0 ? 1 : visibleDispositionCount + 1" class="m-0 mt-space-3 grid list-none gap-0 border-t border-hairline p-0">
        <li
          v-for="(item, index) in items"
          :key="item.item_id"
          class="grid gap-space-1 border-b border-hairline px-space-4 py-space-2 last:border-b-0"
        >
          <div class="flex items-start justify-between gap-space-2">
            <Label v-if="isActive" class="flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target min-w-0 cursor-pointer items-center gap-space-2 text-body font-normal text-foreground">
              <Checkbox
                :value="item.item_id"
                :model-value="optionSelected(item.item_id)"
                :disabled="controlsDisabled || block.options[groupIndex === 0 ? index : visibleDispositionCount + index]?.disabled !== false"
                @update:model-value="toggleOption(item.item_id)"
              />
              <span><span class="sr-only">标记完成：</span>{{ item.title }}</span>
            </Label>
            <p v-else class="m-0 min-w-0 text-body text-foreground">{{ item.title }}</p>
            <StatusBadge
              class="shrink-0"
              :status="item.state"
              type="agentDisposition"
              size="small"
              :label="item.result_title || dispositionStateLabels[item.state]"
            />
        </div>
        <p v-if="item.owner_line" class="m-0 text-caption text-muted-foreground">{{ item.owner_line }}</p>
        <Collapsible v-if="item.related && item.evidence_quote" v-slot="{ open }" class="grid gap-space-1">
          <CollapsibleTrigger as-child>
            <button
              type="button"
              class="flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target w-full items-center gap-space-2 text-left text-caption text-muted-foreground transition-colors hover:text-foreground"
              data-agent-ui-related-toggle
            >
              <ChevronRight
                class="size-icon-sm shrink-0 transition-transform"
                :class="open ? 'rotate-90' : ''"
                aria-hidden="true"
              />
              查看关联信息
            </button>
          </CollapsibleTrigger>
          <CollapsibleContent>
            <p class="m-0 rounded-md bg-muted px-space-3 py-space-2 text-body text-foreground" data-agent-ui-related-line>
              本次跟进：“{{ item.evidence_quote }}”
            </p>
          </CollapsibleContent>
        </Collapsible>
        <p v-if="item.result_message" class="m-0 text-caption text-foreground">{{ item.result_message }}</p>
        </li>
      </ol>
    </component>
    <div v-if="isActive" class="flex flex-wrap gap-space-2 px-space-4 pb-space-4 pt-space-3">
      <Button type="button" class="max-sm:min-h-touch-target" :disabled="controlsDisabled" @click="submitDisposition(false)">
        {{ block.submit_label }}
      </Button>
      <Button
        v-if="weeklySuppression"
        type="button"
        variant="outline"
        class="max-sm:min-h-touch-target"
        :disabled="controlsDisabled || weeklySuppression.disabled"
        @click="submitDisposition(true)"
      >
        {{ weeklySuppression.label }}
      </Button>
    </div>
  </section>
</template>
