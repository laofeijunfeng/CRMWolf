<script setup lang="ts">
// 字段表单：未分组字段按顺序平铺，服务端标了 group 的选填字段收进折叠组；折叠只影响展示，提交仍带全部字段。
// 折叠组用同步 v-if 而非 Collapsible：Collapsible 的 Presence 要隔几个 tick 才挂载内容，提交校验时来不及展开后聚焦错误字段。
import { ChevronRight } from 'lucide-vue-next'
import { computed } from 'vue'

import AgentUIFieldCell from './AgentUIFieldCell.vue'
import { AGENT_UI_FIELD_RENDERERS, type AgentUIFieldBinding } from './agentUIFieldRenderers'
import { useInjectedAgentInteraction } from './useAgentInteractionState'

const {
  availableFieldOptions,
  block,
  booleanValue,
  controlsDisabled,
  fieldGroupOpen,
  formColumns,
  numberValue,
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

type FieldView = (typeof fieldViews.value)[number]

const ungroupedViews = computed(() => fieldViews.value.filter(view => view.field.group == null))

/** Folds in first-appearance order; one starts open when it already holds a value or a server error. */
const fieldGroups = computed(() => {
  const groups = new Map<string, FieldView[]>()
  for (const view of fieldViews.value) {
    const title = view.field.group
    if (title == null) continue
    const views = groups.get(title)
    if (views === undefined) groups.set(title, [view])
    else views.push(view)
  }
  return [...groups].map(([title, views]) => ({
    title,
    views,
    open: fieldGroupOpen.value[title] ?? views.some(({ field }) => (
      field.error_message != null ||
      !(field.default_value === null || field.default_value === '' || field.default_value === false ||
        (Array.isArray(field.default_value) && field.default_value.length === 0))
    ))
  }))
})

const gridClass = computed(() => ['grid gap-space-3', formColumns.value && 'sm:grid-cols-2 sm:items-start'])
</script>

<template>
  <form class="grid gap-space-3" novalidate @submit.prevent="submit">
    <div v-if="ungroupedViews.length > 0" :class="gridClass">
      <AgentUIFieldCell v-for="view in ungroupedViews" :key="view.field.key" v-bind="view" :binding="binding" />
    </div>
    <section
      v-for="(group, index) in fieldGroups"
      :key="group.title"
      class="grid gap-0 border-t border-hairline"
      data-agent-ui-field-group
    >
      <button
        type="button"
        class="flex min-h-[var(--control-h-lg)] max-[767px]:min-h-touch-target w-full items-center gap-space-2 text-left text-caption text-muted-foreground transition-colors hover:text-foreground"
        :aria-expanded="group.open"
        :aria-controls="`${block.id}-fold-${index}`"
        @click="fieldGroupOpen[group.title] = !group.open"
      >
        <ChevronRight
          class="size-icon-sm shrink-0 transition-transform"
          :class="group.open ? 'rotate-90' : ''"
          aria-hidden="true"
        />
        <span class="min-w-0 truncate">{{ group.title }}</span>
        <span class="ml-auto shrink-0 tabular-nums">{{ group.views.length }} 项</span>
      </button>
      <div v-if="group.open" :id="`${block.id}-fold-${index}`" :class="gridClass" class="pb-space-1">
        <AgentUIFieldCell v-for="view in group.views" :key="view.field.key" v-bind="view" :binding="binding" />
      </div>
    </section>
  </form>
</template>
