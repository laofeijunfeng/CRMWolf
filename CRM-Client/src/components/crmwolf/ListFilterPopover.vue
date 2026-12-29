<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { CalendarDate, getLocalTimeZone, today, type DateValue } from '@internationalized/date'
import { CalendarDays, ChevronRight, Circle, Filter, Hash, MapPin, Search, Type, UserRound, X } from 'lucide-vue-next'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Slider } from '@/components/ui/slider'
import Calendar from '@/components/ui/calendar/Calendar.vue'
import TableToolbarButton from './TableToolbarButton.vue'
import {
  Popover,
  PopoverAnchor,
  PopoverContent,
  PopoverTrigger
} from '@/components/ui/popover'
import {
  Dialog,
  DialogContent,
  DialogTrigger
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { formatLocalDate } from '@/utils/format'
import {
  isDatePresetOperator,
  listFilterOperatorsByType,
  normalizeListFilterOperator,
  operatorNeedsValue
} from './listFilterTypes'
import type {
  ListFilterCondition,
  ListFilterField,
  ListFilterOperator,
  ListFilterOperatorOption,
  ListFilterPreset,
  ListFilterRangeConfig
} from './listFilterTypes'
import { resolveListFieldGroupAccentToken, type ListFieldGroupMeta } from './listFieldCatalog'

const NARROW_QUERY = '(max-width: 767px)'
const NUMBER_BETWEEN_OPTION: ListFilterOperatorOption = { value: 'between', label: '介于' }

const props = withDefaults(defineProps<{
  fields: ListFilterField[]
  fieldGroups?: readonly ListFieldGroupMeta[] | undefined
  modelValue?: ListFilterCondition[]
  saveViewEnabled?: boolean
}>(), {
  fieldGroups: undefined,
  modelValue: () => [],
  saveViewEnabled: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: ListFilterCondition[]]
  apply: [value: ListFilterCondition[]]
  'save-view': [value: ListFilterCondition[]]
}>()
const open = ref(false)
const activeFieldKey = ref('')
const panelTop = ref(0)
const fieldListRef = ref<HTMLElement | null>(null)
const narrow = ref(false)
const optionQuery = ref('')
const fieldSearchQuery = ref('')
const textDraft = ref('')
const numberDraft = ref('')
const numberBetweenMinDraft = ref('')
const numberBetweenMaxDraft = ref('')
const rangeMinDraft = ref('')
const rangeMaxDraft = ref('')
const rangeSliderValue = ref<[number, number]>([0, 100])
const rangeDirty = ref(false)
const draftOperator = ref<ListFilterOperator | ''>('')
const pendingRangeStart = ref('')
const calendarPlaceholder = shallowRef<DateValue>(today(getLocalTimeZone()))
const draftConditions = ref<ListFilterCondition[]>([])
let hoverTimer: ReturnType<typeof setTimeout> | undefined
let mediaQuery: MediaQueryList | undefined

const isGroupedMode = computed(() => (props.fieldGroups?.length ?? 0) > 0)
const committedConditions = computed(() => normalizeConditions(props.modelValue))
const activeConditions = computed(() => (
  isGroupedMode.value ? draftConditions.value : committedConditions.value
))
const activeFilterCount = computed(() => committedConditions.value.length)
const draftFilterCount = computed(() => draftConditions.value.length)
const RootShell = computed(() => (narrow.value ? Dialog : Popover))
const ContentShell = computed(() => (narrow.value ? DialogContent : PopoverContent))

interface FilterFieldGroupSection {
  key: string
  label: string
  accent: string
  fields: ListFilterField[]
  enabledCount: number
}

const groupedFieldSections = computed<FilterFieldGroupSection[]>(() => {
  if (!isGroupedMode.value) return []
  const query = fieldSearchQuery.value.trim().toLowerCase()
  const groups = props.fieldGroups ?? []
  const groupKeySet = new Set(groups.map((group) => group.key))
  const byGroup: Record<string, ListFilterField[]> = {}
  const ungrouped: ListFilterField[] = []

  for (const field of props.fields) {
    if (field.group !== undefined && groupKeySet.has(field.group)) {
      const bucket = byGroup[field.group] ?? []
      bucket.push(field)
      byGroup[field.group] = bucket
    } else {
      ungrouped.push(field)
    }
  }

  const sections: FilterFieldGroupSection[] = []
  for (const group of groups) {
    const groupFields = byGroup[group.key] ?? []
    if (groupFields.length === 0) continue
    const labelMatches = query !== '' && group.label.toLowerCase().includes(query)
    const matched = query === '' || labelMatches
      ? groupFields
      : groupFields.filter((field) => field.label.toLowerCase().includes(query))
    if (matched.length === 0) continue
    const enabledCount = groupFields.filter((field) => conditionFor(field.key) !== undefined).length
    sections.push({
      key: group.key,
      label: group.label,
      accent: resolveListFieldGroupAccentToken(group.accent),
      fields: matched,
      enabledCount,
    })
  }

  if (ungrouped.length > 0) {
    const matchedUngrouped = query === ''
      ? ungrouped
      : ungrouped.filter((field) => field.label.toLowerCase().includes(query))
    if (matchedUngrouped.length > 0) {
      const enabledCount = ungrouped.filter((field) => conditionFor(field.key) !== undefined).length
      sections.push({
        key: '__ungrouped__',
        label: '其他字段',
        accent: '--muted-foreground',
        fields: matchedUngrouped,
        enabledCount,
      })
    }
  }

  return sections
})

function clearAllFilters(): void {
  if (isGroupedMode.value) {
    draftConditions.value = []
    if (activeField.value !== undefined) {
      syncDrafts(activeField.value)
    }
    return
  }
  emit('update:modelValue', [])
  emit('apply', [])
}
const filterTooltip = computed(() =>
  activeFilterCount.value > 0 ? `筛选（${activeFilterCount.value} 项）` : '筛选'
)
const activeField = computed(() => props.fields.find((field) => field.key === activeFieldKey.value))
const activeOperatorOptions = computed<readonly ListFilterOperatorOption[]>(() => {
  if (activeField.value === undefined) return []
  const base = listFilterOperatorsByType[activeField.value.type]
  const allowed = activeField.value.operators
  if (allowed === undefined) return base
  const filtered = base.filter((operator) => allowed.includes(operator.value))
  if (
    activeField.value.type === 'number'
    && allowed.includes('between')
    && !filtered.some((operator) => operator.value === 'between')
  ) {
    const emptyIdx = filtered.findIndex((operator) => operator.value === 'is_empty')
    if (emptyIdx >= 0) {
      filtered.splice(emptyIdx, 0, NUMBER_BETWEEN_OPTION)
    } else {
      filtered.push(NUMBER_BETWEEN_OPTION)
    }
  }
  return filtered
})
const filteredOptions = computed(() => {
  const options = activeField.value?.options ?? []
  const query = optionQuery.value.trim().toLowerCase()
  if (query === '') return options
  return options.filter((option) => option.label.toLowerCase().includes(query))
})

function getField(fieldKey: string): ListFilterField | undefined {
  return props.fields.find((field) => field.key === fieldKey)
}

function conditionFor(fieldKey: string): ListFilterCondition | undefined {
  return [...activeConditions.value].reverse().find((condition) => condition.field === fieldKey)
}
function isRangeNumberField(
  field: ListFilterField | undefined
): field is ListFilterField & { range: ListFilterRangeConfig } {
  return field !== undefined && field.type === 'number' && field.range !== undefined
}

function orderedNumberRange(
  value: ListFilterCondition['value'],
  range: ListFilterRangeConfig
): [number, number] | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined
  const first = Number(value[0])
  const second = Number(value[1])
  if (!Number.isFinite(first) || !Number.isFinite(second)) return undefined
  const clampedFirst = Math.min(range.max, Math.max(range.min, first))
  const clampedSecond = Math.min(range.max, Math.max(range.min, second))
  return clampedFirst <= clampedSecond
    ? [clampedFirst, clampedSecond]
    : [clampedSecond, clampedFirst]
}

function orderedUnboundedNumberRange(
  value: ListFilterCondition['value']
): [number, number] | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined
  const first = Number(value[0])
  const second = Number(value[1])
  if (!Number.isFinite(first) || !Number.isFinite(second)) return undefined
  return first <= second ? [first, second] : [second, first]
}

function activeOperator(field: ListFilterField): ListFilterOperator {
  if (draftOperator.value !== '' && activeFieldKey.value === field.key) return draftOperator.value
  const defaultOp = field.operators?.[0] ?? listFilterOperatorsByType[field.type][0]?.value ?? 'eq'
  const current = conditionFor(field.key)
  if (current === undefined) return defaultOp
  return normalizeListFilterOperator(field.type, current.op, field.operators) ?? defaultOp
}
function selectedEnumValues(field: ListFilterField): string[] {
  const current = conditionFor(field.key)
  if (current === undefined || !Array.isArray(current.value)) return []
  return current.value.map((item) => String(item))
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function parseCalendarDate(value: string): DateValue | undefined {
  if (!ISO_DATE.test(value)) return undefined
  const [year, month, day] = value.split('-').map(Number)
  if (year === undefined || month === undefined || day === undefined) return undefined
  return new CalendarDate(year, month, day)
}

function orderedDateRange(value: ListFilterCondition['value']): [string, string] | undefined {
  if (!Array.isArray(value) || value.length !== 2) return undefined
  const dates = value.map((item) => String(item).trim())
  const first = dates[0]
  const second = dates[1]
  if (first === undefined || second === undefined) return undefined
  if (!ISO_DATE.test(first) || !ISO_DATE.test(second)) return undefined
  return first <= second ? [first, second] : [second, first]
}

function selectedDate(field: ListFilterField): DateValue | undefined {
  const current = conditionFor(field.key)
  if (current === undefined || current.op !== 'eq' || typeof current.value !== 'string') return undefined
  return parseCalendarDate(current.value)
}

function visibleRange(field: ListFilterField): { start?: DateValue; end?: DateValue } {
  if (pendingRangeStart.value !== '') {
    const start = parseCalendarDate(pendingRangeStart.value)
    return start === undefined ? {} : { start }
  }
  const current = conditionFor(field.key)
  if (current === undefined || current.op !== 'between') return {}
  const ordered = orderedDateRange(current.value)
  if (ordered === undefined) return {}
  const start = parseCalendarDate(ordered[0])
  const end = parseCalendarDate(ordered[1])
  if (start === undefined || end === undefined) return {}
  return { start, end }
}

function normalizeConditions(conditions: ListFilterCondition[]): ListFilterCondition[] {
  const result: ListFilterCondition[] = []
  for (const condition of conditions) {
    const field = getField(condition.field)
    if (!field) continue
    const allowed = field.operators
    const op = normalizeListFilterOperator(field.type, condition.op, allowed)
    if (op === undefined || (allowed !== undefined && !allowed.includes(op))) continue
    if (!operatorNeedsValue(op)) {
      result.push({ field: field.key, op, value: null })
      continue
    }
    if (op === 'between') {
      const ordered = isRangeNumberField(field)
        ? orderedNumberRange(condition.value, field.range)
        : field.type === 'number'
          ? orderedUnboundedNumberRange(condition.value)
          : orderedDateRange(condition.value)
      if (ordered === undefined) continue
      result.push({ field: field.key, op, value: ordered })
      continue
    }
    const value = condition.value
    if (Array.isArray(value) && value.length === 0) continue
    if (!Array.isArray(value) && (value === '' || value == null)) continue
    result.push({
      field: field.key,
      op,
      value: field.type === 'number' && !Array.isArray(value) ? Number(value) : value
    })
  }
  return result
}

function syncDrafts(field: ListFilterField, keepOperator = false): void {
  optionQuery.value = ''
  if (!keepOperator) draftOperator.value = ''
  const current = conditionFor(field.key)
  const operator = activeOperator(field)
  if (field.type === 'text') {
    textDraft.value = current !== undefined && operatorNeedsValue(operator) && !Array.isArray(current.value)
      ? String(current.value ?? '')
      : ''
  }
  if (isRangeNumberField(field)) {
    const ordered = current?.op === 'between' ? orderedNumberRange(current.value, field.range) : undefined
    const [minVal, maxVal] = ordered ?? [field.range.min, field.range.max]
    rangeSliderValue.value = [minVal, maxVal]
    rangeMinDraft.value = String(minVal)
    rangeMaxDraft.value = String(maxVal)
    rangeDirty.value = false
  } else if (field.type === 'number') {
    if (operator === 'between') {
      const ordered = current?.op === 'between' ? orderedUnboundedNumberRange(current.value) : undefined
      numberBetweenMinDraft.value = ordered === undefined ? '' : String(ordered[0])
      numberBetweenMaxDraft.value = ordered === undefined ? '' : String(ordered[1])
      numberDraft.value = ''
    } else {
      numberDraft.value = current !== undefined && operatorNeedsValue(operator) && !Array.isArray(current.value)
        ? String(current.value ?? '')
        : ''
      numberBetweenMinDraft.value = ''
      numberBetweenMaxDraft.value = ''
    }
  }
  if (field.type === 'date') {
    const current = conditionFor(field.key)
    const anchor = current?.op === 'between' && Array.isArray(current.value)
      ? parseCalendarDate(String(current.value[0]))
      : selectedDate(field)
    calendarPlaceholder.value = anchor ?? today(getLocalTimeZone())
  }
}

function filterValuesEqual(
  left: ListFilterCondition['value'],
  right: ListFilterCondition['value']
): boolean {
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) return false
    return left.every((value, index) => value === right[index])
  }
  return left === right
}

function conditionsEqual(left: ListFilterCondition[], right: ListFilterCondition[]): boolean {
  if (left.length !== right.length) return false
  return left.every((condition, index) => {
    const other = right[index]
    return other !== undefined
      && condition.field === other.field
      && condition.op === other.op
      && filterValuesEqual(condition.value, other.value)
  })
}

function replaceField(fieldKey: string, next: ListFilterCondition | null): void {
  const current = activeConditions.value
  const rest = current.filter((condition) => condition.field !== fieldKey)
  const conditions = next === null ? rest : [...rest, next]
  if (conditionsEqual(current, conditions)) return
  if (isGroupedMode.value) {
    draftConditions.value = conditions
    return
  }
  emit('update:modelValue', conditions)
  emit('apply', conditions)
}

function fieldOffset(fieldKey: string): number {
  const list = fieldListRef.value
  const item = list?.querySelector<HTMLElement>(`[data-field-key="${CSS.escape(fieldKey)}"]`)
  const anchor = list?.parentElement?.querySelector<HTMLElement>('.filter-panel-anchor')
  const panel = anchor?.querySelector<HTMLElement>('.filter-field-panel')
  if (item === null || item === undefined || anchor === null || anchor === undefined) return 0
  const raw = item.getBoundingClientRect().top - anchor.getBoundingClientRect().top
  if (panel === null || panel === undefined) return raw
  const margin = 8
  const viewportBottom = window.innerHeight - margin
  const projectedBottom = anchor.getBoundingClientRect().top + raw + panel.offsetHeight
  if (projectedBottom <= viewportBottom) return raw
  return Math.max(margin - anchor.getBoundingClientRect().top, raw - (projectedBottom - viewportBottom))
}

function selectedCount(field: ListFilterField): number {
  const current = conditionFor(field.key)
  if (current === undefined) return 0
  if (current.op === 'between') return 1
  if (Array.isArray(current.value)) return current.value.length
  return 1
}

function fieldIcon(type: ListFilterField['type'], label: string): typeof Circle {
  if (label.includes('城市')) return MapPin
  if (label.includes('负责人') || label.includes('成员') || label.includes('创建人') || label.includes('联系人')) return UserRound
  if (type === 'enum') return Circle
  if (type === 'date') return CalendarDays
  if (type === 'number') return Hash
  return Type
}

function placePanel(): void {
  if (activeFieldKey.value === '') return
  panelTop.value = fieldOffset(activeFieldKey.value)
}

function showField(fieldKey: string): void {
  panelTop.value = fieldOffset(fieldKey)
  void nextTick(placePanel)
  if (activeFieldKey.value === fieldKey) return
  pendingRangeStart.value = ''
  const previous = activeField.value
  if (previous !== undefined && previous.key !== fieldKey) {
    if (previous.type === 'text') commitText(previous)
    if (isRangeNumberField(previous)) {
      if (rangeDirty.value) commitRangeNumber(previous)
    } else if (previous.type === 'number') {
      commitNumber(previous)
    }
  }
  activeFieldKey.value = fieldKey
  const field = getField(fieldKey)
  if (field !== undefined) syncDrafts(field)
}

function scheduleShow(fieldKey: string): void {
  if (narrow.value) return
  if (hoverTimer !== undefined) clearTimeout(hoverTimer)
  hoverTimer = setTimeout(() => showField(fieldKey), 80)
}

function cancelHover(): void {
  if (hoverTimer !== undefined) clearTimeout(hoverTimer)
}

function handleFieldFocus(fieldKey: string): void {
  if (narrow.value) return
  showField(fieldKey)
}

function handleFieldClick(fieldKey: string): void {
  if (!narrow.value) return
  if (activeFieldKey.value === fieldKey) {
    activeFieldKey.value = ''
    return
  }
  showField(fieldKey)
}

function commitText(field: ListFilterField): void {
  const value = textDraft.value.trim()
  const op = activeOperator(field)
  if (!operatorNeedsValue(op)) {
    replaceField(field.key, { field: field.key, op, value: null })
    return
  }
  if (value === '') {
    replaceField(field.key, null)
    return
  }
  replaceField(field.key, { field: field.key, op, value })
}

function commitNumber(field: ListFilterField): void {
  const op = activeOperator(field)
  if (!operatorNeedsValue(op)) {
    replaceField(field.key, { field: field.key, op, value: null })
    return
  }
  if (op === 'between') {
    const minRaw = numberBetweenMinDraft.value.trim()
    const maxRaw = numberBetweenMaxDraft.value.trim()
    if (minRaw === '' && maxRaw === '') {
      replaceField(field.key, null)
      return
    }
    if (minRaw === '' || maxRaw === '') return
    const first = Number(minRaw)
    const second = Number(maxRaw)
    if (!Number.isFinite(first) || !Number.isFinite(second)) return
    const ordered: [number, number] = first <= second ? [first, second] : [second, first]
    numberBetweenMinDraft.value = String(ordered[0])
    numberBetweenMaxDraft.value = String(ordered[1])
    replaceField(field.key, { field: field.key, op: 'between', value: ordered })
    return
  }
  if (numberDraft.value.trim() === '') {
    replaceField(field.key, null)
    return
  }
  const parsed = Number(numberDraft.value)
  if (!Number.isFinite(parsed)) return
  replaceField(field.key, { field: field.key, op, value: parsed })
}

function applyPreset(field: ListFilterField, preset: ListFilterPreset): void {
  draftOperator.value = preset.op
  const value = operatorNeedsValue(preset.op) ? (preset.value ?? null) : null
  replaceField(field.key, { field: field.key, op: preset.op, value })
  syncDrafts(field, true)
}

function isPresetActive(field: ListFilterField, preset: ListFilterPreset): boolean {
  const current = conditionFor(field.key)
  if (current === undefined || current.op !== preset.op) return false
  if (!operatorNeedsValue(preset.op)) return true
  return filterValuesEqual(current.value, preset.value)
}

function flushActiveFieldDraft(): void {
  const field = activeField.value
  if (field === undefined) return
  if (field.type === 'text') {
    commitText(field)
  } else if (isRangeNumberField(field)) {
    if (rangeDirty.value) commitRangeNumber(field)
  } else if (field.type === 'number') {
    commitNumber(field)
  }
}

function applyDraftFilters(): void {
  flushActiveFieldDraft()
  const committed = normalizeConditions(draftConditions.value)
  emit('update:modelValue', committed)
  emit('apply', committed)
  open.value = false
}

function handleSaveDraftView(): void {
  flushActiveFieldDraft()
  const committed = normalizeConditions(draftConditions.value)
  emit('save-view', committed)
  open.value = false
}

function handleRangeSliderInput(
  field: ListFilterField & { range: ListFilterRangeConfig },
  values: number[] | undefined
): void {
  const ordered = orderedNumberRange(values, field.range)
  if (ordered === undefined) return
  rangeDirty.value = true
  rangeSliderValue.value = ordered
  rangeMinDraft.value = String(ordered[0])
  rangeMaxDraft.value = String(ordered[1])
}

function handleRangeSliderCommit(
  field: ListFilterField & { range: ListFilterRangeConfig },
  values: number[] | undefined
): void {
  const ordered = orderedNumberRange(values, field.range)
  if (ordered === undefined) return
  rangeSliderValue.value = ordered
  rangeMinDraft.value = String(ordered[0])
  rangeMaxDraft.value = String(ordered[1])
  rangeDirty.value = false
  replaceField(field.key, { field: field.key, op: 'between', value: ordered })
}

function handleRangeInputChange(
  field: ListFilterField & { range: ListFilterRangeConfig },
  bound: 'min' | 'max',
  raw: string
): void {
  rangeDirty.value = true
  if (bound === 'min') rangeMinDraft.value = raw
  else rangeMaxDraft.value = raw
  const trimmed = raw.trim()
  if (trimmed === '') return
  const parsed = Number(trimmed)
  if (!Number.isFinite(parsed)) return
  const clamped = Math.min(field.range.max, Math.max(field.range.min, parsed))
  if (bound === 'min') {
    const nextMin = Math.min(clamped, rangeSliderValue.value[1])
    rangeSliderValue.value = [nextMin, rangeSliderValue.value[1]]
  } else {
    const nextMax = Math.max(clamped, rangeSliderValue.value[0])
    rangeSliderValue.value = [rangeSliderValue.value[0], nextMax]
  }
}

function commitRangeNumber(
  field: ListFilterField & { range: ListFilterRangeConfig },
  edited?: 'min' | 'max'
): void {
  if (!rangeDirty.value) return
  const minRaw = rangeMinDraft.value.trim()
  const maxRaw = rangeMaxDraft.value.trim()
  if (minRaw === '' && maxRaw === '') {
    rangeDirty.value = false
    rangeSliderValue.value = [field.range.min, field.range.max]
    rangeMinDraft.value = String(field.range.min)
    rangeMaxDraft.value = String(field.range.max)
    replaceField(field.key, null)
    return
  }
  const parsedMin = minRaw === '' ? field.range.min : Number(minRaw)
  const parsedMax = maxRaw === '' ? field.range.max : Number(maxRaw)
  if (!Number.isFinite(parsedMin) || !Number.isFinite(parsedMax)) {
    rangeMinDraft.value = String(rangeSliderValue.value[0])
    rangeMaxDraft.value = String(rangeSliderValue.value[1])
    rangeDirty.value = false
    return
  }
  let nextMin = Math.min(field.range.max, Math.max(field.range.min, parsedMin))
  let nextMax = Math.min(field.range.max, Math.max(field.range.min, parsedMax))
  if (nextMin > nextMax) {
    if (edited === 'min') nextMin = nextMax
    else if (edited === 'max') nextMax = nextMin
    else [nextMin, nextMax] = [nextMax, nextMin]
  }
  rangeSliderValue.value = [nextMin, nextMax]
  rangeMinDraft.value = String(nextMin)
  rangeMaxDraft.value = String(nextMax)
  rangeDirty.value = false
  replaceField(field.key, { field: field.key, op: 'between', value: [nextMin, nextMax] })
}

function handleOperatorChange(field: ListFilterField, op: ListFilterOperator): void {
  if (field.type === 'enum') {
    if (!operatorNeedsValue(op)) {
      draftOperator.value = ''
      replaceField(field.key, { field: field.key, op, value: null })
      return
    }
    draftOperator.value = op
    const values = selectedEnumValues(field)
    replaceField(field.key, values.length > 0 ? { field: field.key, op, value: values } : null)
    return
  }
  if (field.type === 'date') {
    draftOperator.value = op
    pendingRangeStart.value = ''
    if (op === 'between') return
    if (isDatePresetOperator(op) || !operatorNeedsValue(op)) {
      replaceField(field.key, { field: field.key, op, value: null })
      return
    }
    const current = conditionFor(field.key)
    if (current?.op === 'between') return
    const value = current !== undefined && typeof current.value === 'string' ? current.value : ''
    replaceField(field.key, value === '' ? null : { field: field.key, op, value })
    return
  }
  if (field.type === 'text' || field.type === 'number') {
    draftOperator.value = op
    if (!operatorNeedsValue(op)) {
      replaceField(field.key, { field: field.key, op, value: null })
    }
  }
}

function toggleEnumValue(field: ListFilterField, value: string): void {
  const op = activeOperator(field)
  const selected = selectedEnumValues(field)
  const values = selected.includes(value)
    ? selected.filter((item) => item !== value)
    : [...selected, value]
  replaceField(field.key, values.length > 0 ? { field: field.key, op, value: values } : null)
}

function handleDateSelect(field: ListFilterField, value: DateValue | undefined): void {
  if (value === undefined) return
  const op = activeOperator(field)
  const day = formatLocalDate(value.toDate(getLocalTimeZone()))
  if (op === 'between') {
    if (pendingRangeStart.value === '') {
      pendingRangeStart.value = day
      return
    }
    const ordered = orderedDateRange([pendingRangeStart.value, day])
    pendingRangeStart.value = ''
    if (ordered === undefined) return
    replaceField(field.key, { field: field.key, op: 'between', value: ordered })
    return
  }
  const effectiveOp = operatorNeedsValue(op) ? op : 'eq'
  replaceField(field.key, {
    field: field.key,
    op: effectiveOp,
    value: day
  })
}

function handlePlaceholderChange(value: DateValue | undefined): void {
  calendarPlaceholder.value = value ?? today(getLocalTimeZone())
}

function handleMediaChange(event: MediaQueryListEvent): void {
  narrow.value = event.matches
}


onMounted(() => {
  mediaQuery = window.matchMedia(NARROW_QUERY)
  narrow.value = mediaQuery.matches
  mediaQuery.addEventListener('change', handleMediaChange)
})

onBeforeUnmount(() => {
  cancelHover()
  mediaQuery?.removeEventListener('change', handleMediaChange)
})

watch([activeFieldKey, draftOperator, calendarPlaceholder], () => {
  void nextTick(placePanel)
})

watch(open, (isOpen) => {
  if (isOpen) {
    if (isGroupedMode.value) {
      draftConditions.value = normalizeConditions(props.modelValue)
      fieldSearchQuery.value = ''
    }
    return
  }
  if (!isGroupedMode.value && isRangeNumberField(activeField.value) && rangeDirty.value) {
    commitRangeNumber(activeField.value)
  }
  if (isGroupedMode.value) {
    draftConditions.value = normalizeConditions(props.modelValue)
    fieldSearchQuery.value = ''
  }
  activeFieldKey.value = ''
  pendingRangeStart.value = ''
  draftOperator.value = ''
  rangeDirty.value = false
})

watch(() => props.modelValue, () => {
  if (!isGroupedMode.value && open.value && isRangeNumberField(activeField.value)) {
    syncDrafts(activeField.value)
  }
})

function openPopover(fieldKey?: string): void {
  open.value = true
  if (fieldKey !== undefined && fieldKey !== '') {
    void nextTick(() => {
      showField(fieldKey)
    })
  }
}

defineExpose({ openPopover })
</script>

<template>
  <component :is="RootShell" v-model:open="open">
    <PopoverAnchor v-if="!narrow" as-child>
      <span class="inline-flex">
          <Tooltip>
            <TooltipTrigger as-child>
              <PopoverTrigger as-child>
                <TableToolbarButton
                  icon-only
                  :active="activeFilterCount > 0"
                  :count="activeFilterCount"
                  :aria-label="filterTooltip"
                  data-testid="list-filter-trigger"
                >
                  <Filter class="h-4 w-4" aria-hidden="true" />
                </TableToolbarButton>
              </PopoverTrigger>
            </TooltipTrigger>
            <TooltipContent>{{ filterTooltip }}</TooltipContent>
          </Tooltip>
      </span>
    </PopoverAnchor>
    <DialogTrigger v-else as-child>
      <TableToolbarButton
        icon-only
        :active="activeFilterCount > 0"
        :count="activeFilterCount"
        :aria-label="filterTooltip"
        data-testid="list-filter-trigger"
      >
        <Filter class="h-4 w-4" aria-hidden="true" />
      </TableToolbarButton>
    </DialogTrigger>

    <component
      :is="ContentShell"
      :align="narrow ? undefined : 'end'"
      :class="['list-filter-popover', { 'list-filter-popover--grouped': isGroupedMode }]"
    >
      <div v-if="narrow" class="filter-mobile-header">
        <span class="filter-mobile-title">筛选条件</span>
        <span v-if="activeFilterCount > 0" class="filter-mobile-count">已选 {{ activeFilterCount }} 项</span>
      </div>
      <div class="filter-menu">
        <ul v-if="!isGroupedMode" ref="fieldListRef" class="filter-field-list">
          <li
            v-for="field in fields"
            :key="field.key"
            class="filter-field-item" :data-field-key="field.key"
          >
            <button
              type="button"
              class="filter-field-button"
              :class="{ 'filter-field-button-active': activeFieldKey === field.key }"
              :aria-expanded="activeFieldKey === field.key"
              @mouseenter="scheduleShow(field.key)"
              @focus="handleFieldFocus(field.key)"
              @click.stop="handleFieldClick(field.key)"
            >
              <span class="filter-field-label">
                <component :is="fieldIcon(field.type, field.label)" class="filter-field-icon" aria-hidden="true" />
                <span>{{ field.label }}</span>
              </span>
              <span v-if="selectedCount(field) > 0" class="filter-field-count">{{ selectedCount(field) }}</span>
              <ChevronRight class="filter-field-chevron" aria-hidden="true" />
            </button>
          </li>
        </ul>

        <div v-else class="filter-field-grouped-pane">
          <div class="filter-field-search">
            <Search class="filter-field-search-icon" aria-hidden="true" />
            <Input
              v-model="fieldSearchQuery"
              type="text"
              placeholder="搜索筛选字段"
              aria-label="搜索筛选字段"
              class="filter-field-search-input"
              data-testid="list-filter-search"
            />
            <button
              v-if="fieldSearchQuery.trim() !== ''"
              type="button"
              class="filter-field-search-clear"
              aria-label="清除搜索"
              @click="fieldSearchQuery = ''"
            >
              <X class="size-icon-sm" aria-hidden="true" />
            </button>
          </div>
          <div ref="fieldListRef" class="filter-field-list filter-field-list--grouped">
            <div v-if="groupedFieldSections.length === 0" class="filter-field-empty">无匹配字段</div>
            <div
              v-for="section in groupedFieldSections"
              :key="section.key"
              class="filter-group"
              :data-group-key="section.key"
            >
              <div class="filter-group-header">
                <span
                  class="filter-group-bar"
                  :style="{ backgroundColor: `hsl(var(${section.accent}))` }"
                  aria-hidden="true"
                />
                <span class="filter-group-label">{{ section.label }}</span>
                <span v-if="section.enabledCount > 0" class="filter-group-enabled">
                  {{ section.enabledCount }} 已启用
                </span>
              </div>
              <ul class="filter-group-list">
                <li
                  v-for="field in section.fields"
                  :key="field.key"
                  class="filter-field-item"
                  :data-field-key="field.key"
                >
                  <button
                    type="button"
                    class="filter-field-button"
                    :class="{ 'filter-field-button-active': activeFieldKey === field.key }"
                    :aria-expanded="activeFieldKey === field.key"
                    @mouseenter="scheduleShow(field.key)"
                    @focus="handleFieldFocus(field.key)"
                    @click.stop="showField(field.key)"
                  >
                    <span class="filter-field-label">
                      <component :is="fieldIcon(field.type, field.label)" class="filter-field-icon" aria-hidden="true" />
                      <span>{{ field.label }}</span>
                    </span>
                    <span v-if="selectedCount(field) > 0" class="filter-field-count">{{ selectedCount(field) }}</span>
                    <ChevronRight class="filter-field-chevron" aria-hidden="true" />
                  </button>
                </li>
              </ul>
            </div>
          </div>
        </div>

        <div class="filter-panel-anchor">
        <section
          v-if="activeField"
          class="filter-field-panel" :style="{ '--filter-panel-top': `${panelTop}px` }"
          :aria-label="activeField.label"
          @mouseenter="cancelHover"
        >
          <h3>{{ activeField.label }}</h3>
          <div v-if="!isRangeNumberField(activeField)" class="filter-operator-list" role="group" :aria-label="`${activeField.label}判断`">
            <button
              v-for="operator in activeOperatorOptions"
              :key="operator.value"
              type="button"
              class="filter-operator-button"
              :class="{ 'filter-operator-button-active': activeOperator(activeField) === operator.value }"
              @click="handleOperatorChange(activeField, operator.value)"
            >
              {{ operator.label }}
            </button>
          </div>

          <template v-if="activeField.type === 'enum' && operatorNeedsValue(activeOperator(activeField))">
            <Input
              :model-value="optionQuery"
              class="filter-option-search"
              placeholder="搜索选项"
              aria-label="搜索选项"
              @update:model-value="optionQuery = String($event)"
            />
            <ul class="filter-option-list">
              <li v-for="option in filteredOptions" :key="String(option.value)">
                <label class="filter-option-row">
                  <Checkbox
                    :checked="selectedEnumValues(activeField).includes(String(option.value))"
                    @update:checked="toggleEnumValue(activeField, String(option.value))"
                  />
                  <span>{{ option.label }}</span>
                </label>
              </li>
              <li v-if="filteredOptions.length === 0" class="filter-option-empty">没有匹配选项</li>
            </ul>
          </template>

          <form
            v-else-if="activeField.type === 'text' && operatorNeedsValue(activeOperator(activeField))"
            @submit.prevent="commitText(activeField)"
          >
            <Input
              :model-value="textDraft"
              placeholder="请输入"
              :aria-label="activeField.label"
              @update:model-value="textDraft = String($event)"
              @keydown.enter.prevent="commitText(activeField)"
              @blur="commitText(activeField)"
            />
          </form>

          <div
            v-else-if="isRangeNumberField(activeField)"
            class="filter-range-panel"
          >
            <div class="filter-range-header">
              <span class="filter-range-header-label">当前区间</span>
              <span class="filter-range-header-value">
                {{ rangeSliderValue[0] }}{{ activeField.range.unit ?? '' }} – {{ rangeSliderValue[1] }}{{ activeField.range.unit ?? '' }}
              </span>
            </div>

            <div class="filter-range-slider-wrap">
              <Slider
                :model-value="rangeSliderValue"
                :min="activeField.range.min"
                :max="activeField.range.max"
                :step="activeField.range.step ?? 1"
                :min-steps-between-thumbs="0"
                class="filter-range-slider"
                @update:model-value="handleRangeSliderInput(activeField, $event)"
                @value-commit="handleRangeSliderCommit(activeField, $event)"
              />
              <div
                v-if="activeField.range.ticks && activeField.range.ticks.length > 0"
                class="filter-range-ticks"
                aria-hidden="true"
              >
                <span
                  v-for="tick in activeField.range.ticks"
                  :key="tick"
                  class="filter-range-tick"
                >{{ tick }}{{ activeField.range.unit ?? '' }}</span>
              </div>
            </div>

            <div class="filter-range-inputs">
              <div class="filter-range-input-wrap">
                <Input
                  :model-value="rangeMinDraft"
                  type="number"
                  :min="activeField.range.min"
                  :max="activeField.range.max"
                  :step="activeField.range.step ?? 1"
                  inputmode="numeric"
                  class="filter-range-input"
                  :aria-label="`${activeField.label}最小值`"
                  @update:model-value="handleRangeInputChange(activeField, 'min', String($event))"
                  @keydown.enter.prevent="commitRangeNumber(activeField, 'min')"
                  @blur="commitRangeNumber(activeField, 'min')"
                />
                <span v-if="activeField.range.unit" class="filter-range-unit" aria-hidden="true">{{ activeField.range.unit }}</span>
              </div>
              <span class="filter-range-separator" aria-hidden="true">至</span>
              <div class="filter-range-input-wrap">
                <Input
                  :model-value="rangeMaxDraft"
                  type="number"
                  :min="activeField.range.min"
                  :max="activeField.range.max"
                  :step="activeField.range.step ?? 1"
                  inputmode="numeric"
                  class="filter-range-input"
                  :aria-label="`${activeField.label}最大值`"
                  @update:model-value="handleRangeInputChange(activeField, 'max', String($event))"
                  @keydown.enter.prevent="commitRangeNumber(activeField, 'max')"
                  @blur="commitRangeNumber(activeField, 'max')"
                />
                <span v-if="activeField.range.unit" class="filter-range-unit" aria-hidden="true">{{ activeField.range.unit }}</span>
              </div>
            </div>
          </div>

          <form
            v-else-if="activeField.type === 'number' && activeOperator(activeField) === 'between'"
            class="filter-between-form"
            @submit.prevent="commitNumber(activeField)"
          >
            <div class="filter-range-inputs">
              <Input
                :model-value="numberBetweenMinDraft"
                type="number"
                placeholder="最小值"
                :aria-label="`${activeField.label}最小值`"
                @update:model-value="numberBetweenMinDraft = String($event)"
                @keydown.enter.prevent="commitNumber(activeField)"
                @blur="commitNumber(activeField)"
              />
              <span class="filter-range-separator" aria-hidden="true">至</span>
              <Input
                :model-value="numberBetweenMaxDraft"
                type="number"
                placeholder="最大值"
                :aria-label="`${activeField.label}最大值`"
                @update:model-value="numberBetweenMaxDraft = String($event)"
                @keydown.enter.prevent="commitNumber(activeField)"
                @blur="commitNumber(activeField)"
              />
            </div>
          </form>

          <form
            v-else-if="activeField.type === 'number' && operatorNeedsValue(activeOperator(activeField))"
            @submit.prevent="commitNumber(activeField)"
          >
            <Input
              :model-value="numberDraft"
              type="number"
              placeholder="请输入"
              :aria-label="activeField.label"
              @update:model-value="numberDraft = String($event)"
              @keydown.enter.prevent="commitNumber(activeField)"
              @blur="commitNumber(activeField)"
            />
          </form>

          <Calendar
            v-else-if="activeField.type === 'date' && !isDatePresetOperator(activeOperator(activeField)) && operatorNeedsValue(activeOperator(activeField))"
            :model-value="activeOperator(activeField) === 'between' ? undefined : selectedDate(activeField)"
            :range="activeOperator(activeField) === 'between'"
            :range-start="activeOperator(activeField) === 'between' ? visibleRange(activeField).start : undefined"
            :range-end="activeOperator(activeField) === 'between' ? visibleRange(activeField).end : undefined"
            :placeholder="calendarPlaceholder"
            locale="zh-CN"
            @update:model-value="handleDateSelect(activeField, $event)"
            @update:placeholder="handlePlaceholderChange"
          />

          <div
            v-if="activeField.presets && activeField.presets.length > 0"
            class="filter-preset-list"
            role="group"
            :aria-label="`${activeField.label}快捷选项`"
          >
            <button
              v-for="preset in activeField.presets"
              :key="preset.label"
              type="button"
              class="filter-preset-chip"
              :class="{ 'is-active': isPresetActive(activeField, preset) }"
              @click="applyPreset(activeField, preset)"
            >
              {{ preset.label }}
            </button>
          </div>

          <p v-if="activeField.hint" class="filter-field-hint">{{ activeField.hint }}</p>
        </section>
        </div>
      </div>
      <div v-if="isGroupedMode" class="filter-grouped-footer" data-testid="list-filter-footer">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          :disabled="draftFilterCount === 0"
          @click="clearAllFilters"
        >
          清空全部
        </Button>
        <div class="filter-grouped-footer-right">
          <Button
            v-if="saveViewEnabled"
            type="button"
            variant="outline"
            size="sm"
            @click="handleSaveDraftView"
          >
            存为自定义视图
          </Button>
          <Button
            type="button"
            size="sm"
            data-testid="list-filter-apply"
            @click="applyDraftFilters"
          >
            应用筛选 ({{ draftFilterCount }})
          </Button>
        </div>
      </div>
      <div v-else-if="narrow" class="filter-mobile-footer">
        <Button
          type="button"
          variant="outline"
          class="filter-mobile-action"
          :disabled="activeFilterCount === 0"
          @click="clearAllFilters"
        >
          重置
        </Button>
        <Button
          type="button"
          class="filter-mobile-action filter-mobile-action--primary"
          @click="open = false"
        >
          完成
        </Button>
      </div>
    </component>
  </component>
</template>


<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

:global(.list-filter-popover) {
  width: max-content;
  max-width: calc(100vw - 2rem);
  padding: 0;
  overflow: visible;
}

.filter-panel-anchor {
  position: relative;
  order: -1;
  align-self: flex-start;
}

.filter-menu {
  position: relative;
  display: flex;
  align-items: flex-start;
}


.filter-field-list {
  width: 180px;
  background: transparent;
  border-radius: var(--radius-xl);
  max-height: 360px;
  margin: 0;
  padding: $space-1;
  overflow: auto;
  list-style: none;
}

.filter-field-label {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: $space-1;
}

.filter-field-count {
  margin-left: auto;
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.filter-field-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: 0 0 var(--icon-xs);
  color: hsl(var(--muted-foreground));
}

.filter-field-chevron {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: 0 0 var(--icon-xs);
  color: hsl(var(--muted-foreground));
}

.filter-field-button,
.filter-operator-button {
  display: flex;
  gap: $space-1;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  min-height: var(--control-h-md);
  padding: 0 $space-2;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--foreground));
  text-align: left;
}

.filter-field-button-active,
.filter-operator-button-active,
.filter-field-button:hover,
.filter-operator-button:hover {
  background: var(--wash-hover);
}

.filter-operator-button-active {
  color: hsl(var(--brand));
}

.filter-field-panel {
  position: absolute;
  top: var(--filter-panel-top, 0);
  right: calc(100% + #{$space-2});
  left: auto;
  width: max-content;
  min-width: var(--popover-w-sm);
  max-width: min(var(--popover-w-md), calc(100vw - 220px));
  max-height: calc(100vh - #{$space-6});
  padding: $space-3;
  overflow: auto;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  background: hsl(var(--popover));
  box-shadow: var(--shadow-2);
}

.filter-field-panel :deep(.date-picker-calendar) {
  width: 100%;
  max-width: 100%;
}

.filter-field-panel h3 {
  margin: 0 0 $space-1;
  font-size: var(--font-size-body);
  font-weight: 500;
}

.filter-operator-list {
  display: flex;
  flex-wrap: wrap;
  gap: $space-1;
  margin-bottom: $space-2;
}

.filter-operator-button {
  width: auto;
}

.filter-option-search {
  margin-bottom: $space-1;
}

.filter-option-list {
  max-height: 240px;
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}

.filter-option-row {
  display: flex;
  align-items: center;
  gap: $space-1;
  min-height: 44px;
}

.filter-option-row :deep(button) {
  width: var(--icon-sm);
  height: var(--icon-sm);
  min-width: var(--icon-sm);
  min-height: var(--icon-sm);
}

.filter-field-panel :deep(.date-picker-calendar__cell-trigger),
.filter-field-panel :deep(.date-picker-calendar__year-trigger),
.filter-field-panel :deep(.date-picker-calendar__month-trigger) {
  min-width: 0;
}

.filter-option-empty {
  color: hsl(var(--muted-foreground));
}

.filter-range-panel {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  width: 248px;
  padding-top: $space-1;
}

.filter-range-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  font-size: var(--font-size-caption);
}

.filter-range-header-label {
  color: hsl(var(--muted-foreground));
}

.filter-range-header-value {
  color: hsl(var(--foreground));
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.filter-range-slider-wrap {
  display: flex;
  flex-direction: column;
  gap: $space-1;
  padding: $space-1 0;
}

.filter-range-ticks {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.filter-range-inputs {
  display: flex;
  align-items: center;
  gap: $space-1;
}

.filter-range-input-wrap {
  position: relative;
  display: flex;
  flex: 1 1 0;
  min-width: 0;
  align-items: center;
}

.filter-range-input {
  padding-right: 26px;
  font-variant-numeric: tabular-nums;
}

.filter-range-unit {
  position: absolute;
  right: $space-2;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  pointer-events: none;
}

.filter-range-separator {
  flex: 0 0 auto;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
}

.filter-mobile-header,
.filter-mobile-footer {
  display: none;
}

@media (max-width: 767px) {
  .filter-mobile-header {
    display: flex;
    align-items: center;
    gap: $space-2;
    padding-bottom: $space-2;
    border-bottom: 1px solid hsl(var(--border));
  }

  .filter-mobile-title {
    font-size: var(--font-size-body-strong);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .filter-mobile-count {
    font-size: var(--font-size-caption);
    color: hsl(var(--brand));
    font-weight: 500;
  }

  .filter-menu {
    display: flex;
    flex-direction: column;
    gap: $space-3;
  }

  .filter-panel-anchor {
    position: static;
  }

  .filter-field-list {
    width: 100%;
    max-height: none;
    display: flex;
    flex-wrap: wrap;
    gap: $space-2;
    padding: $space-1 0;
  }

  .filter-field-item {
    width: auto;
  }

  .filter-field-button {
    min-height: 36px;
    padding: 0 $space-3;
    border-radius: 9999px;
    background: hsl(var(--muted));
    gap: $space-1;

    &.filter-field-button-active {
      background: color-mix(in srgb, hsl(var(--brand)) 12%, hsl(var(--card)));
      color: hsl(var(--brand));
    }
  }

  .filter-field-panel {
    position: static;
    width: 100%;
    max-width: none;
    max-height: 44dvh;
    overflow-y: auto;
    border: 0;
    border-radius: var(--radius-lg);
    box-shadow: none;
    background: hsl(var(--muted) / 0.45);
    padding: $space-3;
  }

  .filter-mobile-footer {
    display: grid;
    grid-template-columns: 1fr 2fr;
    gap: $space-3;
    padding-top: $space-3;
    border-top: 1px solid hsl(var(--border));
  }

  .filter-mobile-action {
    min-height: var(--touch-target);
    border-radius: var(--radius-lg);
  }
}
.filter-field-grouped-pane {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  width: 100%;
  min-width: min(var(--popover-w-sm), 100%);
  background: hsl(var(--popover));
  border-radius: var(--radius-xl) var(--radius-xl) 0 0;
  overflow: hidden;
}

.filter-field-search {
  position: relative;
  display: flex;
  align-items: center;
  padding: $space-3;
  border-bottom: 1px solid hsl(var(--border));
}

.filter-field-search-icon {
  position: absolute;
  left: calc(#{$space-3} + #{$space-2});
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  pointer-events: none;
}

.filter-field-search-input {
  padding-left: 28px;
  padding-right: 28px;
}

.filter-field-search-clear {
  position: absolute;
  right: calc(#{$space-3} + 4px);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--control-h-xs);
  height: var(--control-h-xs);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
}

.filter-field-list--grouped {
  width: 100%;
  border-radius: 0;
}

.filter-group + .filter-group {
  margin-top: $space-2;
}

.filter-group-header {
  display: flex;
  align-items: center;
  gap: $space-1;
  padding: $space-1 $space-2;
}

.filter-group-bar {
  width: 3px;
  height: 12px;
  border-radius: 2px;
  flex-shrink: 0;
}

.filter-group-label {
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
}

.filter-group-enabled {
  margin-left: auto;
  font-size: var(--font-size-caption);
  color: hsl(var(--brand));
  font-variant-numeric: tabular-nums;
}

.filter-group-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.filter-field-empty {
  padding: $space-4;
  text-align: center;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.filter-preset-list {
  display: flex;
  flex-wrap: wrap;
  gap: $space-1;
  margin-top: $space-2;
}

.filter-preset-chip {
  display: inline-flex;
  align-items: center;
  height: var(--control-h-xs);
  padding: 0 $space-2;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  cursor: pointer;
  transition: background var(--duration-base) var(--ease-standard), border-color var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &.is-active {
    border-color: hsl(var(--brand));
    background: var(--wash-selected);
    color: hsl(var(--brand));
  }
}

.filter-field-hint {
  margin: $space-2 0 0;
  font-size: var(--font-size-caption);
  line-height: 1.4;
  color: hsl(var(--muted-foreground));
}

.filter-grouped-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  padding: $space-2 $space-3;
  border-top: 1px solid hsl(var(--border));
  background: hsl(var(--popover));
  border-radius: 0 0 var(--radius-xl) var(--radius-xl);
}

.filter-grouped-footer-right {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
}
</style>
