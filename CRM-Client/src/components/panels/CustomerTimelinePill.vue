<script setup lang="ts">
/**
 * Small timeline label: a tinted type tag (`tone`) or a journey capsule with a
 * leading color dot (`dotColor`). `interactive` renders a button that does not
 * bubble to the surrounding card toggle.
 */
import { computed } from 'vue'
import type { TimelineTone } from '@/utils/customerTimeline'

const props = withDefaults(defineProps<{
  label: string
  tone?: TimelineTone | undefined
  /** CSS color value for the dot, e.g. `var(--chart-2)` (an HSL triple). */
  dotColor?: string | undefined
  interactive?: boolean
}>(), {
  tone: undefined,
  dotColor: undefined,
  interactive: false
})

const emit = defineEmits<{ click: [] }>()

const bindings = computed(() => ({
  class: ['timeline-pill', props.dotColor !== undefined ? 'timeline-pill--capsule' : '', props.tone !== undefined ? 'tone-surface' : ''],
  ...(props.tone !== undefined ? { 'data-tone': props.tone } : {}),
  ...(props.dotColor !== undefined ? { style: { '--journey-color': props.dotColor } } : {})
}))
</script>

<template>
  <button
    v-if="interactive"
    type="button"
    v-bind="bindings"
    class="timeline-pill--interactive"
    @click.stop="emit('click')"
  >
    <span v-if="dotColor !== undefined" class="timeline-pill__dot" aria-hidden="true" />
    <span class="timeline-pill__label">{{ label }}</span>
  </button>
  <span v-else v-bind="bindings">
    <span v-if="dotColor !== undefined" class="timeline-pill__dot" aria-hidden="true" />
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
  line-height: 20px;
  white-space: nowrap;
}

.timeline-pill--capsule {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-pill);
  background: hsl(var(--card));
  color: hsl(var(--muted-foreground));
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

.timeline-pill__dot {
  width: 6px;
  height: 6px;
  flex-shrink: 0;
  border-radius: 50%;
  background: hsl(var(--journey-color));
}

.timeline-pill__label {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
