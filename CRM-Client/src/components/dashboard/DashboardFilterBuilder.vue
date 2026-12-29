<script setup lang="ts">
import { computed } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { DatePicker } from '@/components/ui/date-picker'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { SegmentedChoiceControl } from '@/components/crmwolf'
import { parseLocalDate, serializeLocalDate } from './dashboardPalette'
import {
  CURRENT_USER_SENTINEL,
  type DashboardFieldMeta,
  type DashboardFilterCondition,
  type DashboardFilterGroup,
  type DashboardFilterLogic,
  type DashboardFilterOp,
  type DashboardMemberOption,
  type DashboardOptionItem,
} from '@/schemas/dashboard'

interface Props {
  modelValue: DashboardFilterGroup
  fields: DashboardFieldMeta[]
  members: DashboardMemberOption[]
  products: DashboardOptionItem[]
  datePresets: DashboardOptionItem[]
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:modelValue': [value: DashboardFilterGroup]
}>()

const OP_LABELS: Record<DashboardFilterOp, string> = {
  eq: '是',
  neq: '不是',
  in: '包含任一',
  not_in: '不包含',
  contains: '包含文字',
  gt: '大于',
  gte: '大于等于',
  lt: '小于',
  lte: '小于等于',
  between: '介于',
  is_null: '为空',
  is_not_null: '不为空',
  relative_period: '在',
  ever_entered: '曾经进入过',
}


const LOGIC_OPTIONS: { value: DashboardFilterLogic; label: string }[] = [
  { value: 'and', label: '且' },
  { value: 'or', label: '或' },
]
const RETIRED_FILTER_FIELDS: Record<string, true> = {
  effectiveness_is_valid: true,
  effectiveness_score: true,
}

const filterableFields = computed<DashboardFieldMeta[]>(() =>
  props.fields.filter((f) => f.filterable && RETIRED_FILTER_FIELDS[f.key] !== true),
)
function fieldByKey(key: string): DashboardFieldMeta | undefined {
  return props.fields.find((f) => f.key === key)
}

function isNumericField(field: DashboardFieldMeta | undefined): boolean {
  if (field === undefined) return false
  return (
    field.kind === 'amount' ||
    field.kind === 'count' ||
    field.kind === 'number' ||
    field.kind === 'currency' ||
    field.kind === 'percent'
  )
}

function isIsoDateString(val: unknown): boolean {
  return typeof val === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(val.trim())
}

function opsForField(field: DashboardFieldMeta | undefined): DashboardFilterOp[] {
  if (field === undefined) return ['eq', 'neq']
  if (field.filter_ops.length > 0) {
    return field.filter_ops as DashboardFilterOp[]
  }
  if (field.temporal) return ['relative_period', 'between', 'gte', 'lte']
  if (isNumericField(field)) {
    return ['gte', 'lte', 'between', 'gt', 'lt', 'eq']
  }
  if (field.options.length > 0 || field.supports_current_user || field.key === 'product_id') {
    return ['eq', 'neq', 'in', 'not_in']
  }
  return ['eq', 'contains', 'is_not_null', 'is_null']
}

function optionsForField(
  field: DashboardFieldMeta | undefined,
  operator?: DashboardFilterOp,
): DashboardOptionItem[] {
  if (operator === 'relative_period') {
    return props.datePresets
  }
  if (field === undefined) return []
  if (field.supports_current_user) {
    return [
      { value: CURRENT_USER_SENTINEL, label: '当前登录人' },
      ...props.members.map((m) => ({
        value: m.id,
        label: m.is_me ? `${m.name}（我）` : m.name,
      })),
    ]
  }
  if (field.key === 'product_id') {
    return props.products
  }
  if (field.temporal) {
    return []
  }
  return field.options
}

function updateGroup(patch: Partial<DashboardFilterGroup>): void {
  emit('update:modelValue', {
    logic: patch.logic ?? props.modelValue.logic,
    conditions: patch.conditions ?? props.modelValue.conditions,
  })
}

function setLogic(logic: DashboardFilterLogic): void {
  updateGroup({ logic })
}

function defaultValueFor(
  field: DashboardFieldMeta | undefined,
  op: DashboardFilterOp,
): DashboardFilterCondition['value'] {
  if (op === 'is_null' || op === 'is_not_null') return null
  if (op === 'relative_period') return props.datePresets[0]?.value ?? 'last_6_months'
  if (op === 'between') return ['', '']
  const opts = optionsForField(field, op)
  if (op === 'in' || op === 'not_in') {
    return opts[0] !== undefined ? [opts[0].value] : []
  }
  return opts[0]?.value ?? ''
}

function addCondition(): void {
  const defaultField = filterableFields.value[0]
  if (defaultField === undefined) return
  const defaultOp = opsForField(defaultField)[0] ?? 'eq'
  const defaultValue = defaultValueFor(defaultField, defaultOp)
  updateGroup({
    conditions: [
      ...props.modelValue.conditions,
      { field: defaultField.key, operator: defaultOp, value: defaultValue },
    ],
  })
}

function removeCondition(index: number): void {
  updateGroup({
    conditions: props.modelValue.conditions.filter((_, idx) => idx !== index),
  })
}

function updateConditionField(index: number, nextFieldKey: string): void {
  const field = fieldByKey(nextFieldKey)
  const nextOp = opsForField(field)[0] ?? 'eq'
  const nextVal = defaultValueFor(field, nextOp)
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { field: nextFieldKey, operator: nextOp, value: nextVal } : cond,
  )
  updateGroup({ conditions: next })
}

function updateConditionOp(index: number, nextOp: string): void {
  const op = nextOp as DashboardFilterOp
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const field = fieldByKey(current.field)
  let nextVal: DashboardFilterCondition['value'] = current.value
  if (op === 'is_null' || op === 'is_not_null') {
    nextVal = null
  } else if (op === 'relative_period') {
    const presetKeys = new Set(props.datePresets.map((p) => p.value))
    nextVal =
      typeof current.value === 'string' && presetKeys.has(current.value)
        ? current.value
        : (props.datePresets[0]?.value ?? 'last_6_months')
  } else if (op === 'between') {
    if (Array.isArray(current.value) && current.value.length >= 2) {
      nextVal = [current.value[0] ?? '', current.value[1] ?? '']
    } else if (field?.temporal === true) {
      nextVal = isIsoDateString(current.value) ? [String(current.value), ''] : ['', '']
    } else if (typeof current.value === 'number' || (typeof current.value === 'string' && current.value.trim() !== '')) {
      nextVal = [current.value, '']
    } else {
      nextVal = ['', '']
    }
  } else if (op === 'in' || op === 'not_in') {
    if (Array.isArray(current.value)) {
      nextVal = [...current.value]
    } else if (
      current.value !== null &&
      current.value !== undefined &&
      String(current.value).trim() !== ''
    ) {
      nextVal = [String(current.value)]
    } else {
      const opts = optionsForField(field, op)
      nextVal = opts[0] !== undefined ? [opts[0].value] : []
    }
  } else {
    if (Array.isArray(nextVal)) {
      nextVal = nextVal[0] ?? ''
    }
    if (field?.temporal === true && !isIsoDateString(nextVal)) {
      nextVal = ''
    } else if (nextVal === null || nextVal === undefined) {
      nextVal = optionsForField(field, op)[0]?.value ?? ''
    }
  }
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, operator: op, value: nextVal } : cond,
  )
  updateGroup({ conditions: next })
}

function parseScalarValue(field: DashboardFieldMeta | undefined, raw: string | number): string | number {
  if (isNumericField(field)) {
    const str = String(raw).trim()
    if (str === '') return ''
    const num = Number(str)
    return Number.isFinite(num) ? num : str
  }
  return String(raw)
}

function updateConditionValue(index: number, raw: string | number): void {
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const field = fieldByKey(current.field)
  const parsed = parseScalarValue(field, raw)
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, value: parsed } : cond,
  )
  updateGroup({ conditions: next })
}

function betweenValues(val: DashboardFilterCondition['value']): [string, string] {
  if (Array.isArray(val)) {
    return [String(val[0] ?? ''), String(val[1] ?? '')]
  }
  if (val === null || val === undefined) return ['', '']
  return [String(val), '']
}

function updateBetweenValue(index: number, part: 0 | 1, raw: string | number): void {
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const field = fieldByKey(current.field)
  const [start, end] = betweenValues(current.value)
  const nextPair: [string | number, string | number] = [
    part === 0 ? parseScalarValue(field, raw) : parseScalarValue(field, start),
    part === 1 ? parseScalarValue(field, raw) : parseScalarValue(field, end),
  ]
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, value: nextPair } : cond,
  )
  updateGroup({ conditions: next })
}

function multiValues(val: DashboardFilterCondition['value']): string[] {
  if (Array.isArray(val)) {
    return val.map((item) => String(item))
  }
  if (val === null || val === undefined) return []
  const str = String(val).trim()
  return str === '' ? [] : [str]
}

function toggleMultiOption(index: number, optionValue: string): void {
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const list = multiValues(current.value)
  const exists = list.includes(optionValue)
  const nextList = exists ? list.filter((item) => item !== optionValue) : [...list, optionValue]
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, value: nextList } : cond,
  )
  updateGroup({ conditions: next })
}

function updateMultiText(index: number, raw: string | number): void {
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const field = fieldByKey(current.field)
  const items = String(raw)
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter((s) => s !== '')
    .map((s) => parseScalarValue(field, s))
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, value: items } : cond,
  )
  updateGroup({ conditions: next })
}

function valueAsString(val: DashboardFilterCondition['value']): string {
  if (val === null || val === undefined) return ''
  if (Array.isArray(val)) return String(val[0] ?? '')
  return String(val)
}
</script>

<template>
  <div class="flex flex-col gap-space-2" data-testid="dashboard-filter-builder">
    <div class="flex items-center justify-between gap-space-2">
      <span class="text-caption font-medium text-muted-foreground">筛选条件</span>
      <div class="flex items-center gap-space-2">
        <SegmentedChoiceControl
          v-if="modelValue.conditions.length > 1"
          :model-value="modelValue.logic"
          :options="LOGIC_OPTIONS"
          aria-label="筛选组合逻辑"
          @update:model-value="setLogic($event as DashboardFilterLogic)"
        />
        <button
          type="button"
          class="inline-flex items-center gap-1 text-caption font-medium text-brand hover:underline"
          data-testid="filter-builder-add-btn"
          @click="addCondition"
        >
          <Plus class="h-3.5 w-3.5" aria-hidden="true" />
          添加
        </button>
      </div>
    </div>

    <p v-if="modelValue.conditions.length === 0" class="m-0 rounded-md bg-surface-inset px-space-3 py-space-2 text-caption text-muted-foreground">
      暂无筛选条件，统计当前对象全部可见数据
    </p>

    <div v-else class="flex flex-col gap-space-2">
      <div
        v-for="(cond, idx) in modelValue.conditions"
        :key="idx"
        class="flex flex-col gap-1.5 rounded-lg border border-hairline bg-surface-inset p-space-2"
        data-testid="filter-condition-row"
      >
        <div class="flex items-center gap-1.5">
          <!-- Field select -->
          <Select
            :model-value="cond.field"
            @update:model-value="updateConditionField(idx, String($event))"
          >
            <SelectTrigger class="h-control flex-1 bg-card text-caption" aria-label="筛选字段">
              <SelectValue placeholder="字段" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem v-for="f in filterableFields" :key="f.key" :value="f.key">
                {{ f.label }}
              </SelectItem>
              <SelectItem
                v-if="!filterableFields.some((f) => f.key === cond.field)"
                :value="cond.field"
              >
                {{ fieldByKey(cond.field)?.label ?? cond.field }}
              </SelectItem>
            </SelectContent>
          </Select>

          <!-- Operator select -->
          <Select
            :model-value="cond.operator"
            @update:model-value="updateConditionOp(idx, String($event))"
          >
            <SelectTrigger class="h-control w-28 shrink-0 bg-card text-caption" aria-label="筛选条件">
              <SelectValue placeholder="条件" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="op in opsForField(fieldByKey(cond.field))"
                :key="op"
                :value="op"
              >
                {{ OP_LABELS[op] }}
              </SelectItem>
            </SelectContent>
          </Select>

          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            class="shrink-0 text-muted-foreground hover:text-tone-danger"
            aria-label="删除条件"
            @click="removeCondition(idx)"
          >
            <X class="size-icon-xs" aria-hidden="true" />
          </Button>
        </div>

        <!-- Value control -->
        <template v-if="cond.operator !== 'is_null' && cond.operator !== 'is_not_null'">
          <!-- Range input for between (dates or numbers) -->
          <div
            v-if="cond.operator === 'between'"
            class="flex items-center gap-1.5"
            data-testid="filter-between-group"
          >
            <template v-if="fieldByKey(cond.field)?.temporal">
              <div class="min-w-0 flex-1" data-testid="filter-between-start">
                <DatePicker
                  :model-value="parseLocalDate(betweenValues(cond.value)[0])"
                  placeholder="开始日期"
                  class="h-control bg-card text-caption"
                  @update:model-value="updateBetweenValue(idx, 0, serializeLocalDate($event) ?? '')"
                />
              </div>
              <span class="shrink-0 text-caption text-muted-foreground">至</span>
              <div class="min-w-0 flex-1" data-testid="filter-between-end">
                <DatePicker
                  :model-value="parseLocalDate(betweenValues(cond.value)[1])"
                  placeholder="结束日期"
                  class="h-control bg-card text-caption"
                  @update:model-value="updateBetweenValue(idx, 1, serializeLocalDate($event) ?? '')"
                />
              </div>
            </template>
            <template v-else>
              <Input
                :type="isNumericField(fieldByKey(cond.field)) ? 'number' : 'text'"
                :model-value="betweenValues(cond.value)[0]"
                placeholder="最小值"
                class="h-control min-w-0 flex-1 bg-card text-caption"
                data-testid="filter-between-start"
                @update:model-value="updateBetweenValue(idx, 0, $event)"
              />
              <span class="shrink-0 text-caption text-muted-foreground">至</span>
              <Input
                :type="isNumericField(fieldByKey(cond.field)) ? 'number' : 'text'"
                :model-value="betweenValues(cond.value)[1]"
                placeholder="最大值"
                class="h-control min-w-0 flex-1 bg-card text-caption"
                data-testid="filter-between-end"
                @update:model-value="updateBetweenValue(idx, 1, $event)"
              />
            </template>
          </div>
          <!-- Multi-select toggle pills for in / not_in -->
          <div
            v-else-if="
              (cond.operator === 'in' || cond.operator === 'not_in') &&
              optionsForField(fieldByKey(cond.field), cond.operator).length > 0
            "
            class="flex flex-wrap gap-1.5 rounded-md border border-hairline bg-card p-1.5"
            role="group"
            aria-label="多选筛选值"
            data-testid="filter-multi-group"
          >
            <button
              v-for="opt in optionsForField(fieldByKey(cond.field), cond.operator)"
              :key="opt.value"
              type="button"
              class="rounded-pill px-2 py-0.5 text-caption transition-colors"
              :class="
                multiValues(cond.value).includes(opt.value)
                  ? 'tone-surface font-medium'
                  : 'border border-hairline bg-surface-inset text-foreground hover:bg-wash-hover'
              "
              :data-tone="multiValues(cond.value).includes(opt.value) ? 'brand' : undefined"
              :aria-pressed="multiValues(cond.value).includes(opt.value)"
              data-testid="filter-multi-option"
              @click="toggleMultiOption(idx, opt.value)"
            >
              {{ opt.label }}
            </button>
          </div>

          <Input
            v-else-if="cond.operator === 'in' || cond.operator === 'not_in'"
            type="text"
            :model-value="multiValues(cond.value).join(', ')"
            placeholder="多个值用逗号分隔…"
            class="h-control bg-card text-caption"
            data-testid="filter-multi-text"
            @update:model-value="updateMultiText(idx, $event)"
          />

          <!-- Single select (relative_period or enum/owner/product options) -->
          <Select
            v-else-if="optionsForField(fieldByKey(cond.field), cond.operator).length > 0"
            :model-value="valueAsString(cond.value)"
            @update:model-value="updateConditionValue(idx, String($event))"
          >
            <SelectTrigger class="h-control bg-card text-caption" aria-label="筛选值">
              <SelectValue placeholder="选择值" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="opt in optionsForField(fieldByKey(cond.field), cond.operator)"
                :key="opt.value"
                :value="opt.value"
              >
                {{ opt.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <!-- Single date input (gte / lte / eq / neq on temporal fields) -->
          <div v-else-if="fieldByKey(cond.field)?.temporal" data-testid="filter-date-input">
            <DatePicker
              :model-value="parseLocalDate(valueAsString(cond.value))"
              placeholder="选择日期"
              class="h-control bg-card text-caption"
              @update:model-value="updateConditionValue(idx, serializeLocalDate($event) ?? '')"
            />
          </div>

          <!-- Numeric or plain text input -->
          <Input
            v-else
            :type="isNumericField(fieldByKey(cond.field)) ? 'number' : 'text'"
            :model-value="valueAsString(cond.value)"
            placeholder="输入筛选值…"
            class="h-control bg-card text-caption"
            @update:model-value="updateConditionValue(idx, $event)"
          />
        </template>
      </div>
    </div>
  </div>
</template>
