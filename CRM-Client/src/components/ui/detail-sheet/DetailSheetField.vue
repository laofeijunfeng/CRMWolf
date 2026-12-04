<script setup lang="ts">
import type { Component } from 'vue'
import { cn } from '@/lib/utils'

interface Props {
  label: string
  icon: Component
  value?: string | number | null | undefined
  wide?: boolean | undefined
  mono?: boolean | undefined
  tabular?: boolean | undefined
  muted?: boolean | undefined
  class?: string | undefined
  valueClass?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  value: undefined,
  wide: false,
  mono: false,
  tabular: false,
  muted: false,
  class: undefined,
  valueClass: undefined,
})
</script>

<template>
  <div :class="cn('flex min-w-0 flex-col gap-space-1', wide && 'col-span-full', props.class)">
    <span class="inline-flex items-center gap-space-1 text-caption font-medium text-muted-foreground">
      <component :is="icon" class="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span>{{ label }}</span>
    </span>
    <div
      :class="
        cn(
          'text-body font-medium text-foreground break-words',
          mono && 'font-mono tabular-nums',
          tabular && 'tabular-nums',
          muted && 'font-normal text-muted-foreground',
          props.valueClass,
        )
      "
    >
      <slot>{{ value !== undefined && value !== null && value !== '' ? value : '-' }}</slot>
    </div>
  </div>
</template>
