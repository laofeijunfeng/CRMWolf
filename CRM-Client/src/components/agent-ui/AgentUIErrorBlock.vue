<script setup lang="ts">
import { computed } from 'vue'
import { AlertCircle, ArrowRight } from 'lucide-vue-next'

import { Button } from '@/components/ui/button'
import AgentUIActionBar from './AgentUIActionBar.vue'
import AgentUIBanner from './AgentUIBanner.vue'
import type { AgentUIBlock } from '@/schemas/agent-contracts'

type ErrorBlock = Extract<AgentUIBlock, { type: 'error' }>

const props = defineProps<{ block: ErrorBlock; disabled?: boolean }>()

const emit = defineEmits<{
  action: [actionId: string]
}>()

const inlineOpenPageActions = computed(() => (
  (props.block.actions ?? []).filter((action) => action.type === 'open_page')
))
const externalActions = computed(() => (
  (props.block.actions ?? []).filter((action) => action.type !== 'open_page')
))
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
      <div v-if="inlineOpenPageActions.length > 0" class="mt-space-2 flex flex-wrap gap-space-2">
        <Button
          v-for="action in inlineOpenPageActions"
          :key="action.action_id"
          type="button"
          size="sm"
          variant="outline"
          class="bg-card text-foreground hover:bg-muted"
          :disabled="disabled === true"
          :data-agent-error-action="action.type"
          @click="emit('action', action.action_id)"
        >
          {{ action.label }}
          <ArrowRight class="ml-1 size-icon-xs" aria-hidden="true" />
        </Button>
      </div>
    </AgentUIBanner>
    <AgentUIActionBar
      v-if="externalActions.length > 0"
      :actions="externalActions"
      :disabled="disabled === true"
      @action="emit('action', $event)"
    />
  </div>
</template>
