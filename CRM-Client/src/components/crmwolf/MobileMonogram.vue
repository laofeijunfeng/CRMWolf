<template>
  <span class="mobile-monogram" :data-tone="resolvedTone" aria-hidden="true">
    {{ initial }}
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'

type MonogramTone = 'info' | 'success' | 'warning' | 'danger' | 'neutral'

const TONE_POOL: readonly MonogramTone[] = ['info', 'warning', 'success']

const props = defineProps<{
  name?: string | null | undefined
  tone?: MonogramTone | undefined
}>()

const initial = computed<string>(() => {
  const trimmed = (props.name ?? '').trim()
  return trimmed ? trimmed.slice(0, 1).toUpperCase() : '?'
})

const resolvedTone = computed<MonogramTone>(() => {
  if (props.tone) return props.tone
  const text = (props.name ?? '').trim()
  if (!text) return 'neutral'
  let hash = 0
  for (let i = 0; i < text.length; i += 1) {
    hash = (hash * 31 + text.charCodeAt(i)) >>> 0
  }
  return TONE_POOL[hash % TONE_POOL.length] ?? 'info'
})
</script>

<style scoped lang="scss">
.mobile-monogram {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--mobile-avatar-size, 44px);
  height: var(--mobile-avatar-size, 44px);
  border-radius: 13px;
  flex-shrink: 0;
  font-size: var(--font-size-title);
  font-weight: 700;
  line-height: 1;
  background-color: color-mix(in srgb, hsl(var(--tone, var(--brand))) 13%, hsl(var(--card)));
  color: color-mix(in srgb, hsl(var(--tone, var(--brand))) 82%, hsl(var(--foreground)));
}
</style>
