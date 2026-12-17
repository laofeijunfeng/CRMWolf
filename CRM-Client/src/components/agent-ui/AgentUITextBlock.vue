<script setup lang="ts">
import { computed } from 'vue'

import AgentMessageBody from '@/components/agent/AgentMessageBody.vue'
import type { AgentUIBlock, EntityRef } from '@/schemas/agent-contracts'

type TextBlock = Extract<AgentUIBlock, { type: 'text' }>
type Mention = NonNullable<TextBlock['entity_mentions']>[number]

const props = defineProps<{ block: TextBlock }>()

const emit = defineEmits<{
  'open-entity': [entityRef: EntityRef]
}>()

interface Segment {
  text: string
  mention: Mention | null
}

const segments = computed<Segment[]>(() => {
  const mentions = props.block.entity_mentions ?? []
  if (mentions.length === 0) return [{ text: props.block.text, mention: null }]
  const sorted = [...mentions].sort((a, b) => props.block.text.indexOf(a.quote) - props.block.text.indexOf(b.quote))
  const result: Segment[] = []
  let cursor = 0
  for (const mention of sorted) {
    const index = props.block.text.indexOf(mention.quote, cursor)
    if (index < 0) continue
    if (index > cursor) result.push({ text: props.block.text.slice(cursor, index), mention: null })
    result.push({ text: mention.quote, mention })
    cursor = index + mention.quote.length
  }
  if (cursor < props.block.text.length) result.push({ text: props.block.text.slice(cursor), mention: null })
  return result
})
</script>

<template>
  <AgentMessageBody v-if="segments.length === 1 && segments[0]?.mention === null" :content="block.text" :format="block.format" />
  <div v-else class="agent-message-body agent-message-body--text">
    <template v-for="(segment, index) in segments" :key="index">
      <button
        v-if="segment.mention !== null"
        type="button"
        class="rounded-sm text-brand underline text-underline-offset-2 hover:bg-wash-hover"
        @click="emit('open-entity', segment.mention.entity_ref)"
      >{{ segment.text }}</button>
      <template v-else>{{ segment.text }}</template>
    </template>
  </div>
</template>
