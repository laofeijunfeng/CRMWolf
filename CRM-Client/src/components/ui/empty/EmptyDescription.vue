<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { cn } from "@/lib/utils"

const props = defineProps<{
  class?: HTMLAttributes["class"]
}>()
</script>

<template>
  <p
    data-slot="empty-description"
    :class="cn(
      'text-muted-foreground [&>a:hover]:text-brand text-[13px] leading-relaxed [&>a]:underline [&>a]:underline-offset-4 group-data-[density=compact]/empty:text-xs',
      props.class,
    )"
  >
    <slot />
  </p>
</template>
