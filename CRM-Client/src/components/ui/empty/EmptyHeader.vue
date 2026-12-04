<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { cn } from "@/lib/utils"

const props = defineProps<{
  class?: HTMLAttributes["class"]
}>()
</script>

<template>
  <div
    data-slot="empty-header"
    :class="cn(
      'flex max-w-sm flex-col items-center gap-1.5 text-center group-data-[density=compact]/empty:max-w-none group-data-[density=compact]/empty:flex-row group-data-[density=compact]/empty:flex-wrap group-data-[density=compact]/empty:justify-center group-data-[density=compact]/empty:gap-2',
      props.class,
    )"
  >
    <slot />
  </div>
</template>
