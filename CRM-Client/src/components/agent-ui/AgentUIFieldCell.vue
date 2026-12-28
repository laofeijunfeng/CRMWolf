<script setup lang="ts">
// 单个字段：只读字段就地展示，其余按渲染器出控件；服务端候选值渲染为一键填入的芯片，输入框本身不预填
import { computed } from 'vue'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

import type { AgentUIFieldBinding, AgentUIFieldRenderer } from './agentUIFieldRenderers'
import { useInjectedAgentInteraction, type InteractionField } from './useAgentInteractionState'

const props = defineProps<{
  field: InteractionField
  renderer: AgentUIFieldRenderer
  fieldProps: Record<string, unknown>
  binding: AgentUIFieldBinding
}>()

const { controlsDisabled, formColumns, isWideField, numberValue, readonly, textValue, updateNumberValue, updateTextValue } = useInjectedAgentInteraction()

const SUGGESTION_FIELD_TYPES: ReadonlySet<InteractionField['field_type']> = new Set(['text', 'textarea', 'number', 'date'])

const showSuggestions = computed(() => (
  !props.field.read_only && !readonly.value && SUGGESTION_FIELD_TYPES.has(props.field.field_type) && props.field.suggestions.length > 0
))
const currentValue = computed(() => (
  props.field.field_type === 'number' ? String(numberValue(props.field) ?? '') : textValue(props.field)
))
const pickSuggestion = (suggestion: string): void => {
  if (props.field.field_type === 'number') updateNumberValue(props.field, suggestion)
  else updateTextValue(props.field, suggestion)
}
</script>

<template>
  <div
    class="grid min-w-0 gap-space-2"
    :class="formColumns && isWideField(field) && 'sm:col-span-2'"
    data-agent-ui-field
  >
    <div
      v-if="field.read_only"
      class="grid gap-space-1"
      data-agent-ui-readonly-field
    >
      <div class="flex items-center justify-between gap-space-2">
        <span class="text-caption font-medium text-muted-foreground">{{ field.label }}</span>
        <Badge variant="outline" class="text-caption font-normal text-muted-foreground">只读</Badge>
      </div>
      <div
        class="rounded-md border border-border bg-muted/40 px-space-3 py-space-2 text-body text-foreground whitespace-pre-wrap [overflow-wrap:anywhere]"
        role="textbox"
        aria-readonly="true"
        :aria-label="field.label"
      >{{ textValue(field) }}</div>
    </div>
    <component
      :is="renderer.component"
      v-else
      v-bind="fieldProps"
      @update:model-value="renderer.update(field, $event, binding)"
    />
    <div
      v-if="showSuggestions"
      class="flex flex-wrap gap-space-2"
      role="group"
      :aria-label="`${field.label}候选`"
      data-agent-ui-suggestions
    >
      <Button
        v-for="suggestion in field.suggestions"
        :key="suggestion"
        type="button"
        variant="outline"
        size="sm"
        class="min-h-control max-[767px]:min-h-touch-target"
        :aria-pressed="currentValue === suggestion"
        :disabled="controlsDisabled"
        @click="pickSuggestion(suggestion)"
      >
        {{ suggestion }}
      </Button>
    </div>
  </div>
</template>
