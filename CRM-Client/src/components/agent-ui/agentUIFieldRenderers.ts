import type { Component } from 'vue'

import CheckboxField from '@/components/crmwolf/CheckboxField.vue'
import InputField from '@/components/crmwolf/InputField.vue'
import MultiSelectField from '@/components/crmwolf/MultiSelectField.vue'
import SelectField from '@/components/crmwolf/SelectField.vue'
import TextareaField from '@/components/crmwolf/TextareaField.vue'

import type { InteractionField } from './useAgentInteractionState'

/** 字段值的读写端口；渲染器只通过它碰表单状态，不直接依赖卡片内部。 */
export interface AgentUIFieldBinding {
  textValue: (field: InteractionField) => string
  numberValue: (field: InteractionField) => number | undefined
  booleanValue: (field: InteractionField) => boolean
  selectedFieldValues: (field: InteractionField) => string[]
  availableFieldOptions: (field: InteractionField) => InteractionField['options']
  updateTextValue: (field: InteractionField, value: string | number | undefined) => void
  updateNumberValue: (field: InteractionField, value: string | number | undefined) => void
  updateBooleanValue: (field: InteractionField, value: boolean) => void
  updateSelectValue: (field: InteractionField, value: unknown) => void
  updateMultiSelectValue: (field: InteractionField, value: unknown) => void
}

export interface AgentUIFieldRenderContext {
  /** `${block.id}-${field.key}`：标签关联与错误聚焦都依赖这个 id */
  id: string
  disabled: boolean
  error: string | null
  binding: AgentUIFieldBinding
}

export interface AgentUIFieldRenderer {
  component: Component
  props: (field: InteractionField, context: AgentUIFieldRenderContext) => Record<string, unknown>
  update: (field: InteractionField, value: unknown, binding: AgentUIFieldBinding) => void
}

type FieldType = InteractionField['field_type']

const inputValue = (value: unknown): string | number | undefined => (
  typeof value === 'string' || typeof value === 'number' ? value : undefined
)

const baseProps = (field: InteractionField, context: AgentUIFieldRenderContext): Record<string, unknown> => ({
  id: context.id,
  label: field.label,
  helperText: field.source_label ?? '',
  required: field.required,
  disabled: context.disabled,
  error: context.error ?? '',
  'data-agent-ui-error-focus': context.error !== null ? 'true' : undefined
})

const textInput: AgentUIFieldRenderer = {
  component: InputField,
  props: (field, context) => ({
    ...baseProps(field, context),
    type: field.field_type === 'datetime' ? 'datetime-local' : field.field_type,
    modelValue: context.binding.textValue(field),
    placeholder: field.placeholder ?? '',
    minlength: field.min_length ?? undefined,
    maxlength: field.max_length ?? undefined
  }),
  update: (field, value, binding) => binding.updateTextValue(field, inputValue(value))
}

const optionsProps = (field: InteractionField, context: AgentUIFieldRenderContext): Record<string, unknown> => {
  const options = context.binding.availableFieldOptions(field)
  return {
    ...baseProps(field, context),
    options,
    placeholder: field.placeholder ?? `请选择${field.label}`,
    disabled: context.disabled || options.length === 0
  }
}

/**
 * 按 field_type 注册字段渲染器（Q4 逃生舱客户端一半）。
 * 新增字段种类只在这里登记一项；Record 覆盖完整 field_type 枚举，漏登记会在类型检查时失败。
 * 不引入自由 block 类型：渲染器只决定一个字段怎么输入，提交仍走卡片的统一校验与命令。
 */
export const AGENT_UI_FIELD_RENDERERS: Readonly<Record<FieldType, AgentUIFieldRenderer>> = Object.freeze({
  text: textInput,
  date: textInput,
  datetime: textInput,
  textarea: {
    component: TextareaField,
    props: (field, context) => ({
      ...baseProps(field, context),
      modelValue: context.binding.textValue(field),
      placeholder: field.placeholder ?? '',
      rows: '3',
      minlength: field.min_length ?? undefined,
      maxlength: field.max_length ?? undefined
    }),
    update: (field, value, binding) => binding.updateTextValue(field, inputValue(value))
  },
  number: {
    component: InputField,
    props: (field, context) => ({
      ...baseProps(field, context),
      type: 'number',
      modelValue: context.binding.numberValue(field) ?? '',
      placeholder: field.placeholder ?? '',
      min: field.minimum ?? undefined,
      max: field.maximum ?? undefined
    }),
    update: (field, value, binding) => binding.updateNumberValue(field, inputValue(value))
  },
  select: {
    component: SelectField,
    props: (field, context) => ({
      ...optionsProps(field, context),
      modelValue: context.binding.textValue(field)
    }),
    update: (field, value, binding) => binding.updateSelectValue(field, value)
  },
  multi_select: {
    component: MultiSelectField,
    props: (field, context) => ({
      ...optionsProps(field, context),
      modelValue: context.binding.selectedFieldValues(field)
    }),
    update: (field, value, binding) => binding.updateMultiSelectValue(field, value)
  },
  boolean: {
    component: CheckboxField,
    props: (field, context) => ({
      ...baseProps(field, context),
      modelValue: context.binding.booleanValue(field)
    }),
    update: (field, value, binding) => binding.updateBooleanValue(field, value === true)
  }
})
