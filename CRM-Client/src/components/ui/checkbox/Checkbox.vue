<script setup lang="ts">
import type { CheckboxRootEmits, CheckboxRootProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import { Check, Minus } from "lucide-vue-next"
import { CheckboxIndicator, CheckboxRoot } from "reka-ui"
import { computed } from "vue"
import { cn, omitUndefined } from "@/lib/utils"

type CheckedValue = boolean | "indeterminate"

const props = withDefaults(defineProps<Omit<CheckboxRootProps, "modelValue"> & {
  class?: HTMLAttributes["class"]
  checked?: CheckedValue | null | undefined
  modelValue?: CheckedValue | null | undefined
  indeterminate?: boolean
}>(), {
  checked: undefined,
  modelValue: undefined,
})

const emits = defineEmits<{
  "update:modelValue": CheckboxRootEmits["update:modelValue"]
  "update:checked": [value: boolean]
}>()

const delegatedProps = computed<Record<string, unknown>>(() => {
  const rest = { ...props } as Record<string, unknown>
  delete rest["class"]
  delete rest["checked"]
  delete rest["indeterminate"]
  delete rest["modelValue"]

  return Object.fromEntries(
    Object.entries(rest).filter(([, value]) => value !== undefined)
  )
})

const modelValue = computed(() => {
  if (props.indeterminate) return "indeterminate"
  return props.checked ?? props.modelValue ?? null
})

const handleUpdate = (value: CheckedValue): void => {
  emits("update:modelValue", value)
  emits("update:checked", value === true)
}
</script>

<template>
  <CheckboxRoot
    v-bind="omitUndefined(delegatedProps)"
    :model-value="modelValue"
    :class="
      cn('grid place-content-center peer h-space-4 w-space-4 min-h-0 min-w-0 shrink-0 rounded-[4px] border border-muted-foreground/45 bg-card transition-colors ring-offset-background hover:border-brand/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 data-[state=checked]:border-brand data-[state=checked]:bg-brand data-[state=checked]:text-brand-foreground data-[state=indeterminate]:border-brand data-[state=indeterminate]:bg-brand data-[state=indeterminate]:text-brand-foreground',
         props.class)"
    @update:model-value="handleUpdate"
  >
    <CheckboxIndicator class="grid place-content-center text-current">
      <slot>
        <Minus v-if="modelValue === 'indeterminate'" class="h-space-3 w-space-3 stroke-[2.5]" />
        <Check v-else class="h-space-3 w-space-3 stroke-[2.5]" />
      </slot>
    </CheckboxIndicator>
  </CheckboxRoot>
</template>
