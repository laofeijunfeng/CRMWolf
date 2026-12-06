import type { ComputedRef, InjectionKey } from 'vue'
import type { ColumnConfigOption } from './columnConfigTypes'
import {
  isDatePresetOperator,
  listFilterOperatorsByType,
  normalizeListFilterOperator,
  type ListFilterCondition,
  type ListFilterField,
  type ListFilterOption,
  type ListFilterRangeConfig,
} from './listFilterTypes'
import type { ListSortCondition, ListSortField } from './listSortTypes'
export const DATA_TABLE_FILTER_FIELDS_KEY: InjectionKey<ComputedRef<ListFilterField[]>> = Symbol('data-table-filter-fields')


export interface FilterSummaryItem {
  id: string
  field: string
  fieldLabel: string
  operator: ListFilterCondition['op']
  operatorLabel: string
  valueLabel?: string
  value?: ListFilterCondition['value']
  removable: boolean
  plainValue?: boolean
}

export interface SortSummaryItem {
  id: string
  field: string
  fieldLabel: string
  direction: ListSortCondition['direction']
  directionLabel: string
  priority: number
}

const sortDirectionLabelsByType: Record<ListSortField['type'], Record<ListSortCondition['direction'], string>> = {
  text: { asc: 'A-Z', desc: 'Z-A' },
  enum: { asc: '选项顺序', desc: '选项倒序' },
  date: { asc: '最早-最晚', desc: '最晚-最早' },
  number: { asc: '从小到大', desc: '从大到小' },
}

function formatOptionValue(value: string | number, options: ListFilterOption[]): string {
  return options.find((option) => String(option.value) === String(value))?.label ?? String(value)
}

function isValuelessOperator(operator: ListFilterCondition['op']): boolean {
  return operator === 'is_empty' || operator === 'is_not_empty' || isDatePresetOperator(operator)
}

function isMeaningfulValue(value: ListFilterCondition['value']): boolean {
  if (Array.isArray(value)) return value.length > 0
  return value !== null && value !== undefined && String(value).trim() !== ''
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function formatDateRange(value: ListFilterCondition['value']): string | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined
  const dates = value.map((item) => String(item).trim())
  const first = dates[0]
  const second = dates[1]
  if (first === undefined || second === undefined) return undefined
  if (!ISO_DATE.test(first) || !ISO_DATE.test(second)) return undefined
  const [start, end] = first <= second ? [first, second] : [second, first]
  return `${start} 至 ${end}`
}

function formatNumberRange(
  value: ListFilterCondition['value'],
  range?: ListFilterRangeConfig,
): string | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined
  const first = Number(value[0])
  const second = Number(value[1])
  if (!Number.isFinite(first) || !Number.isFinite(second)) return undefined
  const [start, end] = first <= second ? [first, second] : [second, first]
  const formatter = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
  const unit = range?.unit ?? ''
  return `${formatter.format(start)}${unit} – ${formatter.format(end)}${unit}`
}

export function formatFilterValue(
  field: ListFilterField,
  value: ListFilterCondition['value'],
): string | undefined {
  if (!isMeaningfulValue(value)) return undefined

  if (field.type === 'date' && Array.isArray(value)) {
    return formatDateRange(value)
  }

  if (field.type === 'number' && Array.isArray(value)) {
    return formatNumberRange(value, field.range)
  }

  if (Array.isArray(value)) {
    return value
      .map((item) => formatOptionValue(item, field.options ?? []))
      .join('、')
  }

  if (value === null || value === undefined) return undefined

  if (field.type === 'enum') {
    return formatOptionValue(value, field.options ?? [])
  }

  if (field.type === 'number') {
    const numericValue = typeof value === 'number' ? value : Number(value)
    if (Number.isFinite(numericValue)) {
      return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(numericValue)
    }
  }

  return String(value).trim()
}

function buildFilterItemId(condition: ListFilterCondition, index: number): string {
  return `filter:${index}:${condition.field}:${condition.op}`
}

export function buildFilterSummaryItems(
  filters: ListFilterCondition[],
  fields: ListFilterField[],
): FilterSummaryItem[] {
  const fieldByKey = new Map(fields.map((field) => [field.key, field]))
  const operatorLabelByType = new Map(
    fields.flatMap((field) => listFilterOperatorsByType[field.type].map((option) => [
      `${field.type}:${option.value}`,
      option.label,
    ])),
  )

  return filters.flatMap((condition, index) => {
    const field = fieldByKey.get(condition.field)
    if (!field) return []

    const isNumberBetween = field.type === 'number' && condition.op === 'between'
    const isNumberRangeBetween = isNumberBetween && field.range !== undefined
    const normalizedOperator = isNumberBetween
      ? 'between'
      : normalizeListFilterOperator(field.type, condition.op, field.operators)
    if (normalizedOperator === undefined) return []
    const operatorLabel = isNumberRangeBetween
      ? ''
      : isNumberBetween
        ? '介于'
        : operatorLabelByType.get(`${field.type}:${normalizedOperator}`)
    if (operatorLabel === undefined) return []

    if (normalizedOperator === 'between') {
      const validBetween = isNumberBetween
        ? formatNumberRange(condition.value, field.range) !== undefined
        : formatDateRange(condition.value) !== undefined
      if (!validBetween) return []
    }
    if (!isValuelessOperator(condition.op) && !isMeaningfulValue(condition.value)) return []

    const valueLabel = isValuelessOperator(condition.op)
      ? undefined
      : formatFilterValue(field, condition.value)
    if (!isValuelessOperator(condition.op) && valueLabel === undefined) return []

    return [{
      id: buildFilterItemId(condition, index),
      field: field.key,
      fieldLabel: field.label,
      operator: condition.op,
      operatorLabel,
      ...(valueLabel === undefined ? {} : { valueLabel }),
      value: condition.value,
      ...(isNumberRangeBetween ? { plainValue: true } : {}),
      removable: true,
    }]
  })
}


export function findFilterSummaryIndex(id: string): number | undefined {
  const match = /^filter:(\d+):/.exec(id)
  if (!match) return undefined
  const index = Number(match[1])
  return Number.isInteger(index) ? index : undefined
}

export function buildSortSummaryItems(
  sorts: ListSortCondition[],
  fields: ListSortField[],
): SortSummaryItem[] {
  const fieldByKey = new Map(fields.map((field) => [field.key, field]))

  return sorts.flatMap((sort, index) => {
    const field = fieldByKey.get(sort.field)
    if (!field) return []

    return [{
      id: `sort:${index}:${sort.field}:${sort.direction}`,
      field: field.key,
      fieldLabel: field.label,
      direction: sort.direction,
      directionLabel: sortDirectionLabelsByType[field.type][sort.direction],
      priority: index + 1,
    }]
  })
}

export function countHiddenColumns(columns: ColumnConfigOption[]): number {
  return columns.filter((column) =>
    column.hideable
    && column.configurable
    && column.defaultVisible !== false
    && !column.visible,
  ).length
}

/**
 * 统计当前列配置与注册表默认配置的差异数（可见性差异 ∪ 顺序变动）。
 * 默认隐藏列未改动时不计入差异。
 */
export function countColumnConfigDiffs(
  current: readonly ColumnConfigOption[],
  defaults: readonly ColumnConfigOption[],
): number {
  const currentConfigurable = current.filter((column) => column.configurable)
  const defaultConfigurable = defaults.filter((column) => column.configurable)
  const defaultByKey = new Map(defaultConfigurable.map((column, index) => [column.key, { column, index }]))
  const diffKeys = new Set<string>()

  currentConfigurable.forEach((column, index) => {
    const baseline = defaultByKey.get(column.key)
    if (!baseline) return
    if (column.visible !== baseline.column.visible || index !== baseline.index) {
      diffKeys.add(column.key)
    }
  })

  return diffKeys.size
}
