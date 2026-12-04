<script setup lang="ts">
import { cn } from '@/lib/utils'

interface Props {
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})
</script>

<template>
  <div :class="cn('grid grid-cols-2 gap-x-space-4 gap-y-[14px] md:grid-cols-4', props.class)">
    <slot />
  </div>
</template>
