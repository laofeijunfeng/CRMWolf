<script setup lang="ts">
import type { ProgressRootProps } from "reka-ui"
import { computed, type HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import {
  ProgressIndicator,
  ProgressRoot,
} from "reka-ui"
import { cn, omitUndefined } from "@/lib/utils"

import type { ProgressTone } from "./index"
export type { ProgressTone }

const TONE_INDICATOR_CLASSES: Record<ProgressTone, string> = {
  brand: "bg-gradient-to-r from-brand-indicator to-info-indicator",
  info: "bg-gradient-to-r from-info-indicator to-brand-indicator",
  success: "bg-gradient-to-r from-success to-success-indicator",
  warning: "bg-gradient-to-r from-warning to-warning-indicator",
  danger: "bg-gradient-to-r from-danger to-danger-indicator",
  neutral: "bg-muted-foreground/70",
}

const props = withDefaults(
  defineProps<ProgressRootProps & {
    class?: HTMLAttributes["class"]
    indicatorClass?: HTMLAttributes["class"]
    tone?: ProgressTone
  }>(),
  {
    modelValue: 0,
    tone: "brand",
  },
)

const delegatedProps = reactiveOmit(props, "class", "indicatorClass", "tone")
const hasCustomBg = computed(() => /\bbg-/.test(cn(props.indicatorClass)))
const toneIndicatorClass = computed(() => TONE_INDICATOR_CLASSES[props.tone])
</script>

<template>
  <ProgressRoot
    v-bind="omitUndefined(delegatedProps)"
    :class="
      cn(
        'relative h-2 w-full overflow-hidden rounded-full bg-[var(--surface-segmented)]',
        props.class,
      )
    "
  >
    <ProgressIndicator
      :class="cn('h-full w-full flex-1 rounded-full transition-transform', !hasCustomBg && toneIndicatorClass, props.indicatorClass)"
      :style="`transform: translateX(-${100 - (props.modelValue ?? 0)}%);`"
    />
  </ProgressRoot>
</template>
