<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'

const props = defineProps<{
  class?: HTMLAttributes['class']
}>()
</script>

<template>
  <kbd
    :class="cn(
      'inline-flex shrink-0 items-center justify-center rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 font-mono text-caption leading-none text-muted-foreground select-none',
      props.class,
    )"
  >
    <slot />
  </kbd>
</template>
