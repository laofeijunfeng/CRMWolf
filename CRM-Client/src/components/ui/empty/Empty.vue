<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import type { EmptyVariants } from "."
import { Primitive } from "reka-ui"
import { cn } from "@/lib/utils"
import { emptyVariants } from "."

const props = withDefaults(defineProps<{
  class?: HTMLAttributes["class"]
  density?: EmptyVariants["density"]
  variant?: EmptyVariants["variant"]
  /** Root element tag. Pass "button" (with type="button") when the empty state is itself the action. */
  as?: string
}>(), {
  as: "div",
  density: "default",
  variant: "plain",
})
</script>

<template>
  <Primitive
    :as="as ?? 'div'"
    data-slot="empty"
    :data-density="props.density"
    :data-variant="props.variant"
    :class="cn(emptyVariants({ density: props.density, variant: props.variant }), props.class)"
  >
    <slot />
  </Primitive>
</template>
