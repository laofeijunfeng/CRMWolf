<script setup lang="ts">
import type { ProgressRootProps } from "reka-ui"
import { computed, type HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import {
  ProgressIndicator,
  ProgressRoot,
} from "reka-ui"
import { cn, omitUndefined } from "@/lib/utils"

export type ProgressTone = "brand" | "info" | "success" | "warning" | "danger" | "neutral"

const TONE_INDICATOR_CLASSES: Record<ProgressTone, string> = {
  brand: "bg-gradient-to-r from-brand-indicator to-info-indicator",
  info: "bg-info-indicator",
  success: "bg-success-indicator",
  warning: "bg-warning-indicator",
  danger: "bg-danger-indicator",
  neutral: "bg-muted-foreground",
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
        'relative h-2 w-full overflow-hidden rounded-full bg-secondary',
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
