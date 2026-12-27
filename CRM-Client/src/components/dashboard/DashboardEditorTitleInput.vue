<script setup lang="ts">
import { Input } from '@/components/ui/input'

interface Props {
  modelValue: string
  placeholder?: string
}

withDefaults(defineProps<Props>(), {
  placeholder: '输入图表名称…',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()
</script>

<template>
  <Input
    :model-value="modelValue"
    :placeholder="placeholder"
    maxlength="120"
    aria-label="图表标题"
    data-testid="chart-editor-title-input"
    class="h-control-lg max-w-sm border-transparent bg-transparent px-space-2 text-title font-semibold text-foreground shadow-none transition-colors hover:border-border hover:bg-card focus-visible:border-brand focus-visible:bg-card"
    @update:model-value="emit('update:modelValue', String($event))"
  />
</template>
