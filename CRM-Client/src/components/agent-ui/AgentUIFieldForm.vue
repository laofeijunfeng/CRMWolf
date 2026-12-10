<script setup lang="ts">
// 字段表单：只读字段就地展示，其余按 field_type 从渲染器注册表取控件
import { computed } from 'vue'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

import { AGENT_UI_FIELD_RENDERERS, type AgentUIFieldBinding } from './agentUIFieldRenderers'
import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  availableFieldOptions,
  block,
  booleanValue,
  controlsDisabled,
  formColumns,
  isWideField,
  numberValue,
  readonly,
  selectedFieldValues,
  submit,
  textValue,
  updateBooleanValue,
  updateMultiSelectValue,
  updateNumberValue,
  updateSelectValue,
  updateTextValue,
  visibleFieldError
} = useInjectedAgentInteraction()

const binding: AgentUIFieldBinding = {
  textValue,
  numberValue,
  booleanValue,
  selectedFieldValues,
  availableFieldOptions,
  updateTextValue,
  updateNumberValue,
  updateBooleanValue,
  updateSelectValue,
  updateMultiSelectValue
}

const fieldViews = computed(() => block.value.fields.map((field) => {
  const renderer = AGENT_UI_FIELD_RENDERERS[field.field_type]
  const fieldProps = renderer.props(field, {
    id: `${block.value.id}-${field.key}`,
    disabled: controlsDisabled.value,
    error: visibleFieldError(field),
    binding
  })
  return { field, renderer, fieldProps }
}))
</script>

<template>
  <form class="grid gap-space-3" :class="formColumns && 'sm:grid-cols-2 sm:items-start'" novalidate @submit.prevent="submit">
    <div
      v-for="{ field, renderer, fieldProps } in fieldViews"
      :key="field.key"
      class="grid min-w-0 gap-space-2"
      :class="formColumns && isWideField(field) && 'sm:col-span-2'"
      data-agent-ui-field
    >
      <div
        v-if="field.read_only"
        class="grid gap-space-1.5"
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
        v-if="!field.read_only && (field.field_type === 'text' || field.field_type === 'textarea') && field.suggestions.length > 0 && !readonly"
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
          class="min-h-11"
          :aria-pressed="textValue(field) === suggestion"
          :disabled="controlsDisabled"
          @click="updateTextValue(field, suggestion)"
        >
          {{ suggestion }}
        </Button>
      </div>
    </div>
  </form>
</template>
