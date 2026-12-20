<script setup lang="ts">
/**
 * Small timeline label: a tinted type tag (`tone`) or a neutral journey capsule
 * (v2: white surface, hairline border, map icon + journey name; no per-journey
 * colour). `interactive` renders a button that does not bubble to the surrounding
 * card toggle.
 */
import { computed } from 'vue'
import { Map } from 'lucide-vue-next'
import type { TimelineTone } from '@/utils/customerTimeline'

const props = withDefaults(defineProps<{
  label: string
  tone?: TimelineTone | undefined
  /** 旅程胶囊：中性底 + 地图图标 */
  capsule?: boolean
  interactive?: boolean
}>(), {
  tone: undefined,
  capsule: false,
  interactive: false
})

const emit = defineEmits<{ click: [] }>()

const bindings = computed(() => ({
  class: ['timeline-pill', props.capsule ? 'timeline-pill--capsule' : '', props.tone !== undefined ? 'tone-surface' : ''],
  ...(props.tone !== undefined ? { 'data-tone': props.tone } : {})
}))
</script>

<template>
  <button
    v-if="interactive"
    type="button"
    v-bind="bindings"
    class="timeline-pill--interactive"
    :aria-label="label"
    @click.stop="emit('click')"
  >
    <Map v-if="capsule" class="timeline-pill__icon" aria-hidden="true" />
    <span class="timeline-pill__label">{{ label }}</span>
  </button>
  <span v-else v-bind="bindings">
    <Map v-if="capsule" class="timeline-pill__icon" aria-hidden="true" />
    <span class="timeline-pill__label">{{ label }}</span>
  </span>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.timeline-pill {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: $space-1;
  max-width: 100%;
  min-width: 0;
  height: 20px;
  padding: 0 $space-2;
  border: 0;
  border-radius: var(--radius-sm);
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: var(--line-height-caption);
  white-space: nowrap;

  // 中性（无 tone）：浅底 + 次要色文字（设计稿 .tpill）
  &:not(.tone-surface):not(.timeline-pill--capsule) {
    background: var(--wash-hover);
    color: hsl(var(--muted-foreground));
  }
}

/* Journey capsule (v2): neutral surface + hairline, so colour stays reserved for good / attention / bad signals. */
.timeline-pill--capsule {
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: hsl(var(--card));
  color: hsl(var(--muted-foreground));
}

.timeline-pill__icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
}

.timeline-pill--interactive {
  cursor: pointer;

  &:hover {
    color: hsl(var(--foreground));
    background: var(--wash-hover);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--brand));
    outline-offset: 1px;
  }
}

.timeline-pill__label {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
