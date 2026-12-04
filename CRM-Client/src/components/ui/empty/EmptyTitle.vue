<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { cn } from "@/lib/utils"

const props = defineProps<{
  class?: HTMLAttributes["class"]
}>()
</script>

<template>
  <div
    data-slot="empty-title"
    :class="cn(
      'text-[15px] font-semibold leading-snug tracking-tight text-foreground group-data-[density=compact]/empty:text-sm group-data-[density=compact]/empty:font-medium group-data-[density=compact]/empty:tracking-normal group-data-[density=compact]/empty:text-muted-foreground',
      props.class,
    )"
  >
    <slot />
  </div>
</template>
