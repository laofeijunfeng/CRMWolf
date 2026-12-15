<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info } from 'lucide-vue-next'

import AgentUIActionBar from './AgentUIActionBar.vue'
import AgentUIBanner from './AgentUIBanner.vue'
import type { AgentUIBlock } from '@/schemas/agent-contracts'

type NoticeBlock = Extract<AgentUIBlock, { type: 'notice' }>

defineProps<{ block: NoticeBlock; disabled?: boolean }>()

const emit = defineEmits<{
  action: [actionId: string]
}>()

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
      tone="neutral"
      role="status"
      :aria-label="block.text"
      data-agent-ui-notice="text"
    >
      <p class="m-0 text-caption text-muted-foreground">{{ block.text }}</p>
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
      <p class="m-0 text-caption text-muted-foreground">{{ block.text }}</p>
    </AgentUIBanner>
    <!-- 服务端签发的改问入口：紧挨着没回答的那一项，点击即查；只是次要动作，不是主交互。 -->
    <div
      v-if="block.actions !== undefined && block.actions.length > 0"
      class="flex flex-wrap items-center gap-space-2"
      data-agent-ui-notice-actions
    >
      <span class="text-caption text-muted-foreground">可以改问：</span>
      <AgentUIActionBar
        :actions="block.actions"
        :disabled="disabled === true"
        @action="emit('action', $event)"
      />
    </div>
  </div>
</template>
