<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import type { EmptyVariants } from "."
import { cn } from "@/lib/utils"
import { emptyVariants } from "."

const props = withDefaults(defineProps<{
  class?: HTMLAttributes["class"]
  density?: EmptyVariants["density"]
  variant?: EmptyVariants["variant"]
}>(), {
  density: "default",
  variant: "plain",
})
</script>

<template>
  <div
    data-slot="empty"
    :data-density="props.density"
    :data-variant="props.variant"
    :class="cn(emptyVariants({ density: props.density, variant: props.variant }), props.class)"
  >
    <slot />
  </div>
</template>
