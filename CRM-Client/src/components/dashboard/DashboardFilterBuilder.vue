<script setup lang="ts">
import { computed } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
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

const filterableFields = computed<DashboardFieldMeta[]>(() =>
  props.fields.filter((f) => f.filterable),
)

function fieldByKey(key: string): DashboardFieldMeta | undefined {
  return props.fields.find((f) => f.key === key)
}

function opsForField(field: DashboardFieldMeta | undefined): DashboardFilterOp[] {
  if (field === undefined) return ['eq', 'neq']
  if (field.filter_ops.length > 0) {
    return field.filter_ops as DashboardFilterOp[]
  }
  if (field.temporal) return ['relative_period', 'gte', 'lte']
  if (field.kind === 'number' || field.kind === 'currency' || field.kind === 'percent') {
    return ['gte', 'lte', 'gt', 'lt', 'eq']
  }
  if (field.options.length > 0 || field.supports_current_user || field.key === 'product_id') {
    return ['eq', 'neq', 'in']
  }
  return ['eq', 'contains', 'is_not_null', 'is_null']
}

function optionsForField(field: DashboardFieldMeta | undefined): DashboardOptionItem[] {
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
    return props.datePresets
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

function addCondition(): void {
  const defaultField = filterableFields.value[0]
  if (defaultField === undefined) return
  const defaultOp = opsForField(defaultField)[0] ?? 'eq'
  const opts = optionsForField(defaultField)
  const defaultValue = defaultOp === 'is_null' || defaultOp === 'is_not_null' ? null : (opts[0]?.value ?? '')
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
  const opts = optionsForField(field)
  const nextVal = nextOp === 'is_null' || nextOp === 'is_not_null' ? null : (opts[0]?.value ?? '')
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
  let nextVal = current.value
  if (op === 'is_null' || op === 'is_not_null') {
    nextVal = null
  } else if (op === 'relative_period') {
    nextVal = props.datePresets[0]?.value ?? 'last_6_months'
  } else if (nextVal === null || nextVal === undefined) {
    nextVal = optionsForField(field)[0]?.value ?? ''
  }
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, operator: op, value: nextVal } : cond,
  )
  updateGroup({ conditions: next })
}

function updateConditionValue(index: number, raw: string | number): void {
  const current = props.modelValue.conditions[index]
  if (current === undefined) return
  const field = fieldByKey(current.field)
  let parsed: DashboardFilterCondition['value'] = String(raw)
  if (field !== undefined && (field.kind === 'number' || field.kind === 'currency' || field.kind === 'percent')) {
    const num = Number(raw)
    parsed = Number.isFinite(num) && String(raw).trim() !== '' ? num : String(raw)
  }
  const next = props.modelValue.conditions.map((cond, idx) =>
    idx === index ? { ...cond, value: parsed } : cond,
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
        <div
          v-if="modelValue.conditions.length > 1"
          class="inline-flex rounded-pill bg-[var(--surface-segmented)] p-0.5"
          role="group"
          aria-label="筛选组合逻辑"
        >
          <button
            type="button"
            class="rounded-pill px-space-2 py-0.5 text-caption transition-colors"
            :class="modelValue.logic === 'and' ? 'bg-card font-medium text-foreground shadow-1' : 'text-muted-foreground'"
            @click="setLogic('and')"
          >
            且
          </button>
          <button
            type="button"
            class="rounded-pill px-space-2 py-0.5 text-caption transition-colors"
            :class="modelValue.logic === 'or' ? 'bg-card font-medium text-foreground shadow-1' : 'text-muted-foreground'"
            @click="setLogic('or')"
          >
            或
          </button>
        </div>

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
            <SelectTrigger class="h-control-sm flex-1 bg-card text-caption">
              <SelectValue placeholder="字段" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem v-for="f in filterableFields" :key="f.key" :value="f.key">
                {{ f.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <!-- Operator select -->
          <Select
            :model-value="cond.operator"
            @update:model-value="updateConditionOp(idx, String($event))"
          >
            <SelectTrigger class="h-control-sm w-28 shrink-0 bg-card text-caption">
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
            size="icon"
            class="h-control-sm w-7 shrink-0 text-muted-foreground hover:text-destructive"
            aria-label="删除筛选条件"
            @click="removeCondition(idx)"
          >
            <X class="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
        </div>

        <!-- Value control -->
        <template v-if="cond.operator !== 'is_null' && cond.operator !== 'is_not_null'">
          <Select
            v-if="
              cond.operator === 'relative_period' ||
              optionsForField(fieldByKey(cond.field)).length > 0
            "
            :model-value="valueAsString(cond.value)"
            @update:model-value="updateConditionValue(idx, String($event))"
          >
            <SelectTrigger class="h-control-sm bg-card text-caption">
              <SelectValue placeholder="选择值" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                v-for="opt in optionsForField(fieldByKey(cond.field))"
                :key="opt.value"
                :value="opt.value"
              >
                {{ opt.label }}
              </SelectItem>
            </SelectContent>
          </Select>

          <Input
            v-else-if="fieldByKey(cond.field)?.temporal"
            type="date"
            :model-value="valueAsString(cond.value)"
            class="h-control-sm bg-card text-caption"
            @update:model-value="updateConditionValue(idx, $event)"
          />

          <Input
            v-else
            :type="
              fieldByKey(cond.field)?.kind === 'number' ||
              fieldByKey(cond.field)?.kind === 'currency' ||
              fieldByKey(cond.field)?.kind === 'percent'
                ? 'number'
                : 'text'
            "
            :model-value="valueAsString(cond.value)"
            placeholder="输入筛选值…"
            class="h-control-sm bg-card text-caption"
            @update:model-value="updateConditionValue(idx, $event)"
          />
        </template>
      </div>
    </div>
  </div>
</template>
