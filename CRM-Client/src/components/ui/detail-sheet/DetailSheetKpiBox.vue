<script setup lang="ts">
import type { Component } from 'vue'
import { computed } from 'vue'
import { cn } from '@/lib/utils'

interface Props {
  label: string
  icon?: Component | undefined
  value?: string | number | null | undefined
  tone?: 'default' | 'brand' | 'warning' | 'success' | 'danger' | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  icon: undefined,
  value: undefined,
  tone: 'default',
  class: undefined,
})

const toneClass = computed<string>(() => {
  switch (props.tone) {
    case 'brand':
      return 'text-brand'
    case 'warning':
      return 'text-tone-warning'
    case 'success':
      return 'text-tone-success'
    case 'danger':
      return 'text-tone-danger'
    default:
      return 'text-foreground'
  }
})
</script>

<template>
  <div
    :class="
      cn(
        'flex min-w-[120px] shrink-0 flex-col gap-0.5 rounded-lg border border-hairline bg-card px-space-3 py-space-2 text-left shadow-1',
        props.class,
      )
    "
  >
    <span class="inline-flex items-center gap-space-1 text-caption leading-4 text-muted-foreground">
      <component :is="icon" v-if="icon" class="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span>{{ label }}</span>
    </span>
    <div :class="cn('text-[16px] leading-6 font-semibold tabular-nums', toneClass)">
      <slot>{{ value !== undefined && value !== null && value !== '' ? value : '-' }}</slot>
    </div>
  </div>
</template>
