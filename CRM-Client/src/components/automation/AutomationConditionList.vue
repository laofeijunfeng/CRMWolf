<script setup lang="ts">
import { computed } from 'vue'
import { Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import DateField from '@/components/crmwolf/DateField.vue'
import InputField from '@/components/crmwolf/InputField.vue'
import MultiSelectField from '@/components/crmwolf/MultiSelectField.vue'
import SelectField from '@/components/crmwolf/SelectField.vue'
import { formatLocalDate } from '@/utils/format'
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
const RELATIVE_DAY_OPERATORS = new Set(['older_than_days', 'due_in_days', 'within_days'])

const fieldOptions = computed(() =>
  (props.objectCatalog?.fields ?? []).map((f) => ({ value: f.value, label: f.label })),
)

const fieldMeta = (fieldName: string): AutomationCatalogField | undefined =>
  props.objectCatalog?.fields.find((f) => f.value === fieldName)

const operatorOptionsFor = (fieldName: string): { value: string; label: string }[] => {
  const ops = fieldMeta(fieldName)?.operators ?? []
  if (ops.length === 0) return [{ value: 'eq', label: OPERATOR_LABELS['eq'] ?? '等于' }]
  return ops.map((op) => ({
    value: String(op.value),
    label: op.label !== '' ? op.label : (OPERATOR_LABELS[String(op.value)] ?? String(op.value)),
  }))
}

const enumOptionsFor = (fieldName: string): { value: string; label: string }[] =>
  (fieldMeta(fieldName)?.options ?? []).map((opt) => ({
    value: String(opt.value),
    label: opt.label,
  }))

const resolveDefaultConditionValue = (meta: AutomationCatalogField | undefined, operator: string): unknown => {
  if (operator === 'in' || operator === 'not_in') {
    return meta?.options?.[0] ? [String(meta.options[0].value)] : []
  }
  if (operator === 'is_empty' || operator === 'not_empty') {
    return null
  }
  if (RELATIVE_DAY_OPERATORS.has(operator) || meta?.kind === 'number') {
    return 3
  }
  if (meta?.kind === 'date') {
    return ''
  }
  if ((meta?.options?.length ?? 0) > 0) {
    return String(meta?.options?.[0]?.value ?? '')
  }
  return ''
}

const parseDateConditionValue = (val: unknown): Date | null => {
  if (typeof val !== 'string' || val.trim() === '') return null
  const trimmed = val.trim()
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
  if (match) {
    const year = Number(match[1])
    const month = Number(match[2]) - 1
    const day = Number(match[3])
    const local = new Date(year, month, day)
    if (!Number.isNaN(local.getTime())) return local
  }
  const parsed = new Date(trimmed)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

const addCondition = (): void => {
  const firstField = props.objectCatalog?.fields[0]
  if (!firstField) return
  const firstOp = firstField.operators[0] ? String(firstField.operators[0].value) : 'eq'
  emit('update:modelValue', [
    ...props.modelValue,
    {
      object_type: props.objectCatalog?.object_type,
      field: firstField.value,
      operator: firstOp,
      value: resolveDefaultConditionValue(firstField, firstOp),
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
      updated.value = resolveDefaultConditionValue(meta, nextOp)
      return updated
    }
    if (patch.operator !== undefined && patch.operator !== item.operator) {
      const meta = fieldMeta(updated.field)
      if (patch.operator === 'is_empty' || patch.operator === 'not_empty') {
        updated.value = null
      } else if (patch.operator === 'in' || patch.operator === 'not_in') {
        updated.value = Array.isArray(item.value) ? item.value : []
      } else if (RELATIVE_DAY_OPERATORS.has(patch.operator)) {
        updated.value = typeof item.value === 'number' && Number.isFinite(item.value) ? item.value : 3
      } else if (meta?.kind === 'date') {
        updated.value = typeof item.value === 'string' ? item.value : ''
      } else if ((meta?.options?.length ?? 0) > 0 && Array.isArray(item.value)) {
        updated.value = item.value[0] !== undefined ? String(item.value[0]) : ''
      }
    }
    return updated
  })
  emit('update:modelValue', next)
}

const isRelativeDayOp = (operator: string): boolean => RELATIVE_DAY_OPERATORS.has(operator)

const isAbsoluteDateCondition = (cond: AutomationCondition): boolean =>
  fieldMeta(cond.field)?.kind === 'date' && !RELATIVE_DAY_OPERATORS.has(cond.operator)

const asStringArray = (val: unknown): string[] =>
  Array.isArray(val) ? val.map((v) => String(v)) : []

const asInputValue = (val: unknown): string | number =>
  typeof val === 'number' || typeof val === 'string' ? val : ''
</script>

<template>
  <div class="flex flex-col gap-space-3">
    <div
      v-if="modelValue.length === 0"
      class="rounded-lg border border-dashed border-hairline bg-muted/30 px-space-4 py-space-3 text-caption text-muted-foreground"
    >
      当前不限制额外条件；所有触发事件或定时扫描对象都会进入下一步。
    </div>

    <div
      v-for="(cond, idx) in modelValue"
      :key="`${cond.field}-${idx}`"
      class="grid grid-cols-1 items-end gap-space-3 rounded-lg border border-hairline bg-muted/20 p-space-3 md:grid-cols-[1fr_1fr_1.2fr_auto]"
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
      <div
        v-if="cond.operator === 'is_empty' || cond.operator === 'not_empty'"
        class="pb-space-2 text-caption text-muted-foreground"
      >
        无需填写比较值
      </div>
      <MultiSelectField
        v-else-if="(cond.operator === 'in' || cond.operator === 'not_in') && enumOptionsFor(cond.field).length > 0"
        :model-value="asStringArray(cond.value)"
        :options="enumOptionsFor(cond.field)"
        label="可选值"
        placeholder="选择匹配值"
        :disabled="disabled ?? false"
        @update:model-value="(vals) => updateCondition(idx, { value: vals })"
      />
      <SelectField
        v-else-if="enumOptionsFor(cond.field).length > 0"
        :model-value="String(asInputValue(cond.value))"
        :options="enumOptionsFor(cond.field)"
        label="匹配值"
        placeholder="选择匹配值"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { value: String(val) })"
      />
      <InputField
        v-else-if="isRelativeDayOp(cond.operator)"
        :model-value="asInputValue(cond.value)"
        type="number"
        label="天数"
        suffix="天"
        placeholder="输入整数"
        :disabled="disabled ?? false"
        @update:model-value="(val) => updateCondition(idx, { value: Number(val) })"
      />
      <DateField
        v-else-if="isAbsoluteDateCondition(cond)"
        :model-value="parseDateConditionValue(cond.value)"
        label="日期"
        placeholder="选择日期"
        :disabled="disabled ?? false"
        @update:model-value="(date) => updateCondition(idx, { value: date ? formatLocalDate(date) : '' })"
      />
      <InputField
        v-else-if="fieldMeta(cond.field)?.kind === 'number'"
        :model-value="asInputValue(cond.value)"
        type="number"
        label="数值"
        placeholder="输入数值"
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
      <Tooltip>
        <TooltipTrigger as-child>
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
        </TooltipTrigger>
        <TooltipContent>删除条件</TooltipContent>
      </Tooltip>
    </div>

    <div v-if="!disabled && fieldOptions.length > 0">
      <Button type="button" variant="outline" size="sm" @click="addCondition">
        <Plus class="size-3.5" aria-hidden="true" />
        添加条件
      </Button>
    </div>
  </div>
</template>
