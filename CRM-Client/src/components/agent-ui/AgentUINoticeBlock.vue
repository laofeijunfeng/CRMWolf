<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, ArrowRight, CheckCircle2, Info } from 'lucide-vue-next'

import { Button } from '@/components/ui/button'
import AgentUIActionBar from './AgentUIActionBar.vue'
import AgentUIBanner from './AgentUIBanner.vue'
import type { AgentUIAction, AgentUIBlock } from '@/schemas/agent-contracts'

type NoticeBlock = Extract<AgentUIBlock, { type: 'notice' }>

const props = defineProps<{ block: NoticeBlock; disabled?: boolean }>()

const emit = defineEmits<{
  action: [actionId: string]
}>()

// 「可以改问：」 introduces questions and refinements only; open_page sits inline inside the banner;
// another issued command (「回到确认卡」) stands on its own row.
const isQuestion = (action: AgentUIAction): boolean => action.type === 'ask_question' || action.type === 'query_refinement'
const inlineOpenPageActions = computed(() => (props.block.actions ?? []).filter((action) => action.type === 'open_page'))
const questionActions = computed(() => (props.block.actions ?? []).filter(isQuestion))
const commandActions = computed(() => (
  (props.block.actions ?? []).filter((action) => !isQuestion(action) && action.type !== 'open_page')
))

const iconByTone = {
  info: Info,
  success: CheckCircle2,
  warning: AlertTriangle
} satisfies Record<NoticeBlock['tone'], unknown>
</script>

<template>
  <div class="grid min-w-0 gap-space-2">
    <AgentUIBanner
      v-if="block.title === null"
      :tone="block.tone"
      role="status"
      :aria-label="block.text"
      data-agent-ui-notice="text"
    >
      <p class="m-0 text-caption text-muted-foreground">{{ block.text }}</p>
      <div v-if="inlineOpenPageActions.length > 0" class="mt-space-2 flex flex-wrap gap-space-2">
        <Button
          v-for="action in inlineOpenPageActions"
          :key="action.action_id"
          type="button"
          size="sm"
          variant="outline"
          class="bg-card text-foreground hover:bg-muted"
          :disabled="disabled === true"
          :data-agent-notice-action="action.type"
          @click="emit('action', action.action_id)"
        >
          {{ action.label }}
          <ArrowRight class="size-icon-xs" aria-hidden="true" />
        </Button>
      </div>
    </AgentUIBanner>
    <AgentUIBanner
      v-else
      :tone="block.tone"
      :icon="iconByTone[block.tone]"
      :title="block.title"
      role="status"
      :aria-label="block.title"
      data-agent-ui-notice="titled"
    >
      <p
        v-if="block.text.trim() !== '' && block.text.trim() !== (block.title ?? '').trim()"
        class="m-0 text-caption text-muted-foreground"
      >{{ block.text }}</p>
      <div v-if="inlineOpenPageActions.length > 0" class="mt-space-2 flex flex-wrap gap-space-2">
        <Button
          v-for="action in inlineOpenPageActions"
          :key="action.action_id"
          type="button"
          size="sm"
          variant="outline"
          class="bg-card text-foreground hover:bg-muted"
          :disabled="disabled === true"
          :data-agent-notice-action="action.type"
          @click="emit('action', action.action_id)"
        >
          {{ action.label }}
          <ArrowRight class="size-icon-xs" aria-hidden="true" />
        </Button>
      </div>
    </AgentUIBanner>
    <!-- 服务端签发的改问入口：紧挨着没回答的那一项，点击即查；只是次要动作，不是主交互。 -->
    <div
      v-if="questionActions.length > 0"
      class="flex flex-wrap items-center gap-space-2"
      data-agent-ui-notice-actions
    >
      <span class="text-caption text-muted-foreground">可以改问：</span>
      <AgentUIActionBar
        :actions="questionActions"
        :disabled="disabled === true"
        @action="emit('action', $event)"
      />
    </div>
    <div
      v-if="commandActions.length > 0"
      class="flex flex-wrap items-center gap-space-2"
      data-agent-ui-notice-commands
    >
      <AgentUIActionBar
        :actions="commandActions"
        :disabled="disabled === true"
        @action="emit('action', $event)"
      />
    </div>
  </div>
</template>
