<script setup lang="ts">
import { computed } from 'vue'
import { Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import InputField from '@/components/crmwolf/InputField.vue'
import MultiSelectField from '@/components/crmwolf/MultiSelectField.vue'
import SelectField from '@/components/crmwolf/SelectField.vue'
import type { AutomationCatalogField, AutomationCatalogObject, AutomationCondition } from '@/schemas/automation'

interface Props {
  modelValue: AutomationCondition[]
  objectCatalog?: AutomationCatalogObject | null
  disabled?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  objectCatalog: null,
  disabled: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: AutomationCondition[]]
}>()

const OPERATOR_LABELS: Record<string, string> = {
  in: '属于',
  not_in: '不属于',
  eq: '等于',
  neq: '不等于',
  gt: '大于',
  gte: '大于等于',
  lt: '小于',
  lte: '小于等于',
  older_than_days: '超过（天）',
  due_in_days: '距离到期不超过（天）',
  within_days: '近（天）内',
  is_empty: '为空',
  not_empty: '不为空',
}

const fieldOptions = computed(() =>
  (props.objectCatalog?.fields ?? []).map((f) => ({ value: f.value, label: f.label })),
)

const fieldMeta = (fieldName: string): AutomationCatalogField | undefined =>
  props.objectCatalog?.fields.find((f) => f.value === fieldName)

const operatorOptionsFor = (fieldName: string): { value: string; label: string }[] => {
  const ops = fieldMeta(fieldName)?.operators ?? []
  if (ops.length === 0) return [{ value: 'eq', label: OPERATOR_LABELS['eq'] ?? '等于' }]
  return ops.map((op) => ({ value: String(op.value), label: op.label !== '' ? op.label : (OPERATOR_LABELS[String(op.value)] ?? String(op.value)) }))
}

const addCondition = (): void => {
  const firstField = props.objectCatalog?.fields[0]
  if (!firstField) return
  const firstOp = firstField.operators[0] ? String(firstField.operators[0].value) : 'eq'
  const defaultVal =
    firstOp === 'in' || firstOp === 'not_in'
      ? firstField.options?.[0] ? [String(firstField.options[0].value)] : []
      : firstOp === 'is_empty' || firstOp === 'not_empty'
        ? null
        : firstField.kind === 'date' || firstField.kind === 'number' || firstOp === 'older_than_days' || firstOp === 'due_in_days'
          ? 3
          : ''
  emit('update:modelValue', [
    ...props.modelValue,
    {
      object_type: props.objectCatalog?.object_type,
      field: firstField.value,
      operator: firstOp,
      value: defaultVal,
    },
  ])
}

const removeCondition = (index: number): void => {
  emit(
    'update:modelValue',
    props.modelValue.filter((_, idx) => idx !== index),
  )
}

const updateCondition = (index: number, patch: Partial<AutomationCondition>): void => {
  const next = props.modelValue.map((item, idx) => {
    if (idx !== index) return item
    const updated: AutomationCondition = { ...item, ...patch }
    if (patch.field !== undefined && patch.field !== '' && patch.field !== item.field) {
      const meta = fieldMeta(patch.field)
      const nextOp = meta?.operators[0] ? String(meta.operators[0].value) : 'eq'
      updated.operator = nextOp
      updated.value =
        nextOp === 'in' || nextOp === 'not_in'
          ? []
          : nextOp === 'is_empty' || nextOp === 'not_empty'
            ? null
            : meta?.kind === 'date' || meta?.kind === 'number' || nextOp === 'older_than_days' || nextOp === 'due_in_days'
              ? 3
              : ''
    }
    if (patch.operator === 'is_empty' || patch.operator === 'not_empty') {
      updated.value = null
    }
    return updated
  })
  emit('update:modelValue', next)
}

const asStringArray = (val: unknown): string[] =>
  Array.isArray(val) ? val.map((v) => String(v)) : []

const asInputValue = (val: unknown): string | number =>
  typeof val === 'number' || typeof val === 'string' ? val : ''
</script>

<template>
  <div class="flex flex-col gap-3">
    <div v-if="modelValue.length === 0" class="rounded-lg border border-dashed border-border bg-muted/30 px-4 py-3 text-xs text-muted-foreground">
      当前不限制额外条件；所有触发事件或定时扫描对象都会进入下一步。
    </div>

    <div
      v-for="(cond, idx) in modelValue"
      :key="`${cond.field}-${idx}`"
      class="grid grid-cols-1 items-end gap-2.5 rounded-lg border border-border bg-muted/20 p-3 md:grid-cols-[1fr_1fr_1.2fr_auto]"
    >
      <SelectField
        :model-value="cond.field"
        :options="fieldOptions"
        label="字段"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { field: String(val) })"
      />
      <SelectField
        :model-value="cond.operator"
        :options="operatorOptionsFor(cond.field)"
        label="判断"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { operator: String(val) })"
      />
      <div v-if="cond.operator === 'is_empty' || cond.operator === 'not_empty'" class="pb-2 text-xs text-muted-foreground">
        无需填写比较值
      </div>
      <MultiSelectField
        v-else-if="(cond.operator === 'in' || cond.operator === 'not_in') && (fieldMeta(cond.field)?.options?.length ?? 0) > 0"
        :model-value="asStringArray(cond.value)"
        :options="fieldMeta(cond.field)?.options ?? []"
        label="可选值"
        placeholder="选择匹配值"
        :disabled="disabled ?? false"
        @update:model-value="(vals) => updateCondition(idx, { value: vals })"
      />
      <InputField
        v-else-if="cond.operator === 'older_than_days' || cond.operator === 'due_in_days' || cond.operator === 'within_days' || fieldMeta(cond.field)?.kind === 'number'"
        :model-value="asInputValue(cond.value)"
        type="number"
        label="数值"
        placeholder="输入整数"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { value: Number(val) })"
      />
      <InputField
        v-else
        :model-value="asInputValue(cond.value)"
        label="匹配值"
        placeholder="输入条件值"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { value: String(val) })"
      />
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="删除条件"
        :disabled="disabled"
        @click="removeCondition(idx)"
      >
        <Trash2 class="size-4 text-muted-foreground" aria-hidden="true" />
      </Button>
    </div>

    <div v-if="!disabled && fieldOptions.length > 0">
      <Button type="button" variant="outline" size="sm" @click="addCondition">
        <Plus class="mr-1.5 size-3.5" aria-hidden="true" />
        添加条件
      </Button>
    </div>
  </div>
</template>
