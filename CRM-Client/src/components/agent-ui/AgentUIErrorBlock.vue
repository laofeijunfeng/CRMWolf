<script setup lang="ts">
import { AlertCircle } from 'lucide-vue-next'

import AgentUIActionBar from './AgentUIActionBar.vue'
import AgentUIBanner from './AgentUIBanner.vue'
import type { AgentUIBlock } from '@/schemas/agent-contracts'

type ErrorBlock = Extract<AgentUIBlock, { type: 'error' }>

defineProps<{ block: ErrorBlock; disabled?: boolean }>()

const emit = defineEmits<{
  action: [actionId: string]
}>()
</script>

<template>
  <div class="grid min-w-0 gap-space-2">
    <AgentUIBanner
      role="alert"
      tone="danger"
      :icon="AlertCircle"
      :title="block.title"
      :data-trace-id="block.trace_id || undefined"
    >
      <p
        v-if="block.message.trim() !== '' && block.message.trim() !== block.title.trim()"
        class="m-0 text-caption text-muted-foreground"
      >{{ block.message }}</p>
      <p
        v-if="block.retryable && (block.actions?.length ?? 0) === 0"
        class="m-0 text-caption text-muted-foreground"
      >可以稍后重试</p>
    </AgentUIBanner>
    <AgentUIActionBar
      v-if="(block.actions?.length ?? 0) > 0"
      :actions="block.actions ?? []"
      :disabled="disabled === true"
      @action="emit('action', $event)"
    />
  </div>
</template>
