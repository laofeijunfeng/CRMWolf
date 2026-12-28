<script setup lang="ts">
import { computed } from 'vue'
import type { HighlightRange } from '@/schemas/globalSearch'
import {
  splitTextByRanges,
  splitTextByTerms,
  type TextHighlightChunk,
} from './highlightText'

const props = withDefaults(
  defineProps<{
    text?: string | undefined
    query?: string | undefined
    ranges?: readonly HighlightRange[] | undefined
    terms?: readonly string[] | undefined
    chunks?: readonly TextHighlightChunk[] | undefined
  }>(),
  {
    text: '',
    query: undefined,
    ranges: undefined,
    terms: undefined,
    chunks: undefined,
  },
)

const resolvedChunks = computed<readonly TextHighlightChunk[]>(() => {
  if (props.chunks !== undefined) {
    return props.chunks
  }
  if (props.ranges !== undefined) {
    return splitTextByRanges(props.text, props.ranges)
  }
  if (props.terms !== undefined) {
    return splitTextByTerms(props.text, props.terms)
  }
  if (props.query !== undefined && props.query.trim() !== '') {
    return splitTextByTerms(props.text, [props.query])
  }
  return props.text !== '' ? [{ text: props.text, highlighted: false }] : []
})
</script>

<template>
  <template v-for="(chunk, idx) in resolvedChunks" :key="idx">
    <mark v-if="chunk.highlighted" class="gs-mark">{{ chunk.text }}</mark>
    <template v-else>{{ chunk.text }}</template>
  </template>
</template>

<style scoped lang="scss">
.gs-mark {
  background-color: color-mix(in srgb, hsl(var(--brand)) 16%, transparent);
  color: hsl(var(--brand));
  font-weight: 600;
  border-radius: 3px;
  padding: 0 2px;
}
</style>
