<script setup lang="ts">
import { computed } from 'vue'

import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import type { AgentUIEnvelope } from '@/schemas/agent-contracts'
import { flattenAgentUIBlocks } from '@/schemas/agent-contracts/ui-blocks'
import { copyToClipboard } from '@/utils/clipboard'
import { composeAnswerMarkdown } from './answerCopy'
/** The part of a chat entry the action row reads; the host's entry satisfies it structurally. */
export interface AssistantMessageActionsEntry {
  ui?: AgentUIEnvelope | null | undefined
}

export type AssistantFeedbackRating = 'useful' | 'not_useful'

const props = defineProps<{
  entry: AssistantMessageActionsEntry
  /** 处理中：整行禁用。 */
  busy: boolean
}>()

const emit = defineEmits<{
  feedback: [rating: AssistantFeedbackRating]
  reanswer: [actionId: string]
  'edit-reask': []
  'open-trace': []
}>()

const CONFIG_FAILURE_CODES = new Set(['CONFIGURATION_ERROR', 'AUTHENTICATION_ERROR', 'REQUEST_PROTOCOL_ERROR'])
const reanswerActions = computed(() => props.entry.ui?.suggested_actions.filter((action) => action.type === 'reanswer') ?? [])
const isConfigFailure = computed(() => (
  reanswerActions.value.length === 0
  && flattenAgentUIBlocks(props.entry.ui?.blocks ?? []).some(
    (block) => block.type === 'error' && CONFIG_FAILURE_CODES.has(block.code)
  )
))
const copyText = computed(() => composeAnswerMarkdown(props.entry.ui?.blocks ?? []))
const copyAnswer = (): void => {
  void copyToClipboard(copyText.value, '回答')
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-space-1" data-assistant-reanswer>
    <Button
      v-if="!isConfigFailure"
      type="button"
      variant="ghost"
      size="sm"
      class="px-space-1 max-[767px]:min-h-touch-target"
      :disabled="busy"
      data-assistant-feedback="useful"
      @click="emit('feedback', 'useful')"
    >有用</Button>
    <Button
      v-if="!isConfigFailure"
      type="button"
      variant="ghost"
      size="sm"
      class="px-space-1 max-[767px]:min-h-touch-target"
      :disabled="busy"
      data-assistant-feedback="not_useful"
      @click="emit('feedback', 'not_useful')"
    >没用</Button>
    <Button
      type="button"
      variant="ghost"
      size="sm"
      class="px-space-1 max-[767px]:min-h-touch-target"
      :disabled="busy || copyText === ''"
      data-assistant-copy
      @click="copyAnswer"
    >复制</Button>
    <DropdownMenu v-if="reanswerActions.length > 0">
      <DropdownMenuTrigger as-child>
        <Button type="button" variant="ghost" size="sm" class="px-space-1 max-[767px]:min-h-touch-target" :disabled="busy">重新回答</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuItem
          v-for="action in reanswerActions"
          :key="action.action_id"
          @select="emit('reanswer', action.action_id)"
        >{{ action.label }}</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
    <Button
      v-if="!isConfigFailure"
      type="button"
      variant="ghost"
      size="sm"
      class="px-space-1 max-[767px]:min-h-touch-target"
      :disabled="busy"
      data-assistant-edit-reask
      @click="emit('edit-reask')"
    >编辑重问</Button>
    <Button
      type="button"
      variant="ghost"
      size="sm"
      class="px-space-1 max-[767px]:min-h-touch-target"
      :disabled="busy"
      data-assistant-open-trace
      @click="emit('open-trace')"
    >这一轮的记录</Button>
  </div>
</template>
