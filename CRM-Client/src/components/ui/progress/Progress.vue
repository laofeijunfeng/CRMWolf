<script setup lang="ts">
import type { ProgressRootProps } from "reka-ui"
import { computed, type HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import {
  ProgressIndicator,
  ProgressRoot,
} from "reka-ui"
import { cn, omitUndefined } from "@/lib/utils"

const props = withDefaults(
  defineProps<ProgressRootProps & {
    class?: HTMLAttributes["class"]
    indicatorClass?: HTMLAttributes["class"]
  }>(),
  {
    modelValue: 0,
  },
)

const delegatedProps = reactiveOmit(props, "class", "indicatorClass")
const hasCustomBg = computed(() => /\bbg-/.test(cn(props.indicatorClass)))
</script>

<template>
  <ProgressRoot
    v-bind="omitUndefined(delegatedProps)"
    :class="
      cn(
        'relative h-2 w-full overflow-hidden rounded-full bg-secondary',
        props.class,
      )
    "
  >
    <ProgressIndicator
      :class="cn('h-full w-full flex-1 rounded-full transition-transform', !hasCustomBg && 'bg-gradient-to-r from-brand-indicator to-info-indicator', props.indicatorClass)"
      :style="`transform: translateX(-${100 - (props.modelValue ?? 0)}%);`"
    />
  </ProgressRoot>
</template>
