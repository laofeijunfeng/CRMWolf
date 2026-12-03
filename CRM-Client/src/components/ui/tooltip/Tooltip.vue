<script setup lang="ts">
import { omitUndefined } from "@/lib/utils"
import type { TooltipRootEmits, TooltipRootProps } from "reka-ui"
import { injectTooltipProviderContext, TooltipProvider, TooltipRoot, useForwardPropsEmits } from "reka-ui"

const props = defineProps<TooltipRootProps>()
const emits = defineEmits<TooltipRootEmits>()

const forwarded = useForwardPropsEmits(props, emits)
const hasProvider = injectTooltipProviderContext(null) !== null
</script>

<template>
  <TooltipRoot v-if="hasProvider" v-bind="omitUndefined(forwarded)">
    <slot />
  </TooltipRoot>
  <TooltipProvider v-else :delay-duration="250">
    <TooltipRoot v-bind="omitUndefined(forwarded)">
      <slot />
    </TooltipRoot>
  </TooltipProvider>
</template>
