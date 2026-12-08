<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowUpDown, CalendarDays, ChevronRight, Circle, Hash, MapPin, Search, Type, UserRound, X } from 'lucide-vue-next'
import { Input } from '@/components/ui/input'
import TableToolbarButton from './TableToolbarButton.vue'
import {
  Popover,
  PopoverAnchor,
  PopoverContent,
  PopoverTrigger
} from '@/components/ui/popover'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { resolveListFieldGroupAccentToken, type ListFieldGroupMeta } from './listFieldCatalog'
import type { ListSortCondition, ListSortDirection, ListSortField, ListSortFieldType } from './listSortTypes'

const props = withDefaults(defineProps<{
  fields: ListSortField[]
  fieldGroups?: readonly ListFieldGroupMeta[] | undefined
  modelValue?: ListSortCondition[]
  open?: boolean | null
  iconOnly?: boolean
}>(), {
  fieldGroups: undefined,
  modelValue: () => [],
  open: null,
  iconOnly: true,
})

const emit = defineEmits<{
  'update:modelValue': [value: ListSortCondition[]]
  'update:open': [value: boolean]
  apply: [value: ListSortCondition[]]
  reset: []
}>()

const directionOptionsByType: Record<ListSortFieldType, { value: ListSortDirection, label: string }[]> = {
  text: [
    { value: 'asc', label: 'A-Z' },
    { value: 'desc', label: 'Z-A' }
  ],
  number: [
    { value: 'asc', label: '0-9' },
    { value: 'desc', label: '9-0' }
  ],
  enum: [
    { value: 'asc', label: '选项顺序' },
    { value: 'desc', label: '选项倒序' }
  ],
  date: [
    { value: 'asc', label: '最早-最晚' },
    { value: 'desc', label: '最晚-最早' }
  ]
}

const internalOpen = ref(false)
const open = computed({
  get: () => props.open ?? internalOpen.value,
  set: (value: boolean) => {
    internalOpen.value = value
    emit('update:open', value)
  }
})
const applied = ref<ListSortCondition[]>([])
const activeFieldKey = ref('')
const panelTop = ref(0)
const fieldListRef = ref<HTMLElement | null>(null)
let hoverTimer: ReturnType<typeof setTimeout> | undefined

const activeField = computed(() => props.fields.find((field) => field.key === activeFieldKey.value))
const activeDirections = computed(() => {
  const field = activeField.value
  return field === undefined ? [] : directionOptionsByType[field.type]
})

function normalizeSorts(sorts: ListSortCondition[]): ListSortCondition[] {
  const result: ListSortCondition[] = []
  const usedFields = new Set<string>()
  for (const sort of sorts) {
    const field = props.fields.find((item) => item.key === sort.field)
    if (field === undefined || usedFields.has(field.key)) continue
    if (sort.direction !== 'asc' && sort.direction !== 'desc') continue
    result.push({ field: field.key, direction: sort.direction })
    usedFields.add(field.key)
  }
  return result
}

function priorityOf(fieldKey: string): number | null {
  const index = applied.value.findIndex((sort) => sort.field === fieldKey)
  return index === -1 ? null : index + 1
}

function directionOf(fieldKey: string): ListSortDirection | null {
  return applied.value.find((sort) => sort.field === fieldKey)?.direction ?? null
}

function fieldIcon(type: ListSortFieldType, label: string): typeof Circle {
  if (label.includes('城市')) return MapPin
  if (label.includes('负责人') || label.includes('成员') || label.includes('创建人') || label.includes('联系人')) return UserRound
  if (type === 'enum') return Circle
  if (type === 'date') return CalendarDays
  if (type === 'number') return Hash
  return Type
}

function fieldOffset(fieldKey: string): number {
  const list = fieldListRef.value
  const item = list?.querySelector<HTMLElement>(`[data-field-key="${fieldKey.replace(/["\\]/g, '\\$&')}"]`)
  const anchor = list?.parentElement?.querySelector<HTMLElement>('.sort-panel-anchor')
  const panel = anchor?.querySelector<HTMLElement>('.sort-direction-panel')
  if (item === null || item === undefined || anchor === null || anchor === undefined) return 0
  const raw = item.getBoundingClientRect().top - anchor.getBoundingClientRect().top
  if (panel === null || panel === undefined) return raw
  const margin = 8
  const viewportBottom = window.innerHeight - margin
  const projectedBottom = anchor.getBoundingClientRect().top + raw + panel.offsetHeight
  if (projectedBottom <= viewportBottom) return raw
  return Math.max(margin - anchor.getBoundingClientRect().top, raw - (projectedBottom - viewportBottom))
}

function placePanel(): void {
  if (activeFieldKey.value === '') return
  panelTop.value = fieldOffset(activeFieldKey.value)
}

function showField(fieldKey: string): void {
  panelTop.value = fieldOffset(fieldKey)
  activeFieldKey.value = fieldKey
  void nextTick(placePanel)
}

function scheduleShow(fieldKey: string): void {
  if (hoverTimer !== undefined) clearTimeout(hoverTimer)
  hoverTimer = setTimeout(() => showField(fieldKey), 80)
}

function cancelHover(): void {
  if (hoverTimer !== undefined) clearTimeout(hoverTimer)
}


function chooseDirection(field: ListSortField, direction: ListSortDirection): void {
  const current = applied.value
  const index = current.findIndex((sort) => sort.field === field.key)
  let next: ListSortCondition[]
  if (index === -1) {
    next = [...current, { field: field.key, direction }]
  } else if (current[index]?.direction === direction) {
    next = current.filter((sort) => sort.field !== field.key)
  } else {
    next = current.map((sort) => (
      sort.field === field.key ? { field: field.key, direction } : sort
    ))
  }
  applied.value = next
  emit('update:modelValue', next)
  emit('apply', next)
}

watch(() => props.modelValue, (value) => {
  applied.value = normalizeSorts(value)
}, { immediate: true, deep: true })

const searchQuery = ref('')
const isGroupedMode = computed(() => (props.fieldGroups?.length ?? 0) > 0)

interface SortFieldGroupSection {
  key: string
  label: string
  accent: string
  fields: ListSortField[]
}

const groupedFieldSections = computed<SortFieldGroupSection[]>(() => {
  if (!isGroupedMode.value) return []
  const query = searchQuery.value.trim().toLowerCase()
  const groups = props.fieldGroups ?? []
  const groupKeySet = new Set(groups.map((group) => group.key))
  const byGroup: Record<string, ListSortField[]> = {}
  const ungrouped: ListSortField[] = []

  for (const field of props.fields) {
    if (field.group !== undefined && groupKeySet.has(field.group)) {
      const bucket = byGroup[field.group] ?? []
      bucket.push(field)
      byGroup[field.group] = bucket
    } else {
      ungrouped.push(field)
    }
  }

  const sections: SortFieldGroupSection[] = []
  for (const group of groups) {
    const groupFields = byGroup[group.key] ?? []
    if (groupFields.length === 0) continue
    const labelMatches = query !== '' && group.label.toLowerCase().includes(query)
    const matched = query === '' || labelMatches
      ? groupFields
      : groupFields.filter((field) => field.label.toLowerCase().includes(query))
    if (matched.length === 0) continue
    sections.push({
      key: group.key,
      label: group.label,
      accent: resolveListFieldGroupAccentToken(group.accent),
      fields: matched,
    })
  }

  if (ungrouped.length > 0) {
    const matchedUngrouped = query === ''
      ? ungrouped
      : ungrouped.filter((field) => field.label.toLowerCase().includes(query))
    if (matchedUngrouped.length > 0) {
      sections.push({
        key: '__ungrouped__',
        label: '其他字段',
        accent: '--muted-foreground',
        fields: matchedUngrouped,
      })
    }
  }

  return sections
})

watch(open, (isOpen) => {
  if (!isOpen) {
    activeFieldKey.value = ''
    searchQuery.value = ''
  }
})
const sortTooltip = computed(() => {
  const first = applied.value[0]
  if (first === undefined) return '排序'
  const fieldLabel = props.fields.find((field) => field.key === first.field)?.label ?? first.field
  const arrow = first.direction === 'asc' ? '↑' : '↓'
  const suffix = applied.value.length > 1 ? ` +${applied.value.length - 1}` : ''
  return `排序：${fieldLabel} ${arrow}${suffix}`
})

onBeforeUnmount(() => {
  cancelHover()
})
</script>

<template>
  <Popover v-model:open="open">
    <PopoverAnchor v-if="iconOnly" as-child>
      <span class="inline-flex">
          <Tooltip>
            <TooltipTrigger as-child>
              <PopoverTrigger as-child>
                <TableToolbarButton
                  icon-only
                  :active="applied.length > 0"
                  :count="applied.length"
                  :aria-label="sortTooltip"
                  data-testid="list-sort-trigger"
                >
                  <ArrowUpDown class="h-4 w-4" aria-hidden="true" />
                </TableToolbarButton>
              </PopoverTrigger>
            </TooltipTrigger>
            <TooltipContent>{{ sortTooltip }}</TooltipContent>
          </Tooltip>
      </span>
    </PopoverAnchor>
    <PopoverTrigger v-else as-child>
      <TableToolbarButton
        :active="applied.length > 0"
        :count="applied.length"
        :aria-label="sortTooltip"
      >
        <ArrowUpDown class="h-4 w-4" aria-hidden="true" />
        <span>排序</span>
      </TableToolbarButton>
    </PopoverTrigger>

    <PopoverContent align="end" :class="['list-sort-popover', { 'list-sort-popover--grouped': isGroupedMode }]">
      <div class="sort-menu">
        <ul v-if="!isGroupedMode" ref="fieldListRef" class="sort-field-list">
          <li
            v-for="field in fields"
            :key="field.key"
            class="sort-field-item"
            :data-field-key="field.key"
          >
            <button
              type="button"
              class="sort-field-button"
              :class="{ 'sort-field-button-active': activeFieldKey === field.key }"
              :aria-expanded="activeFieldKey === field.key"
              @mouseenter="scheduleShow(field.key)"
              @focus="showField(field.key)"
              @click.stop
            >
              <span class="sort-field-label">
                <component :is="fieldIcon(field.type, field.label)" class="sort-field-icon" aria-hidden="true" />
                <span>{{ field.label }}</span>
              </span>
              <span v-if="priorityOf(field.key) !== null" class="sort-field-priority">{{ priorityOf(field.key) }}</span>
              <ChevronRight class="sort-field-chevron" aria-hidden="true" />
            </button>
          </li>
        </ul>

        <div v-else class="sort-field-grouped-pane">
          <div class="sort-search">
            <Search class="sort-search-icon" aria-hidden="true" />
            <Input
              v-model="searchQuery"
              type="text"
              placeholder="搜索排序字段"
              aria-label="搜索排序字段"
              class="sort-search-input"
              data-testid="list-sort-search"
            />
            <button
              v-if="searchQuery.trim() !== ''"
              type="button"
              class="sort-search-clear"
              aria-label="清除搜索"
              @click="searchQuery = ''"
            >
              <X class="size-icon-sm" aria-hidden="true" />
            </button>
          </div>
          <div ref="fieldListRef" class="sort-field-list sort-field-list--grouped">
            <div v-if="groupedFieldSections.length === 0" class="sort-empty">无匹配字段</div>
            <div
              v-for="section in groupedFieldSections"
              :key="section.key"
              class="sort-group"
              :data-group-key="section.key"
            >
              <div class="sort-group-header">
                <span
                  class="sort-group-bar"
                  :style="{ backgroundColor: `hsl(var(${section.accent}))` }"
                  aria-hidden="true"
                />
                <span class="sort-group-label">{{ section.label }}</span>
              </div>
              <ul class="sort-group-list">
                <li
                  v-for="field in section.fields"
                  :key="field.key"
                  class="sort-field-item"
                  :data-field-key="field.key"
                >
                  <button
                    type="button"
                    class="sort-field-button"
                    :class="{ 'sort-field-button-active': activeFieldKey === field.key }"
                    :aria-expanded="activeFieldKey === field.key"
                    @mouseenter="scheduleShow(field.key)"
                    @focus="showField(field.key)"
                    @click.stop="showField(field.key)"
                  >
                    <span class="sort-field-label">
                      <component :is="fieldIcon(field.type, field.label)" class="sort-field-icon" aria-hidden="true" />
                      <span>{{ field.label }}</span>
                    </span>
                    <span v-if="priorityOf(field.key) !== null" class="sort-field-priority">{{ priorityOf(field.key) }}</span>
                    <ChevronRight class="sort-field-chevron" aria-hidden="true" />
                  </button>
                </li>
              </ul>
            </div>
          </div>
        </div>

        <div class="sort-panel-anchor">
          <section
            v-if="activeField"
            class="sort-direction-panel"
            :style="{ '--sort-panel-top': `${panelTop}px` }"
            :aria-label="activeField.label"
            @mouseenter="cancelHover"
          >
            <h3>{{ activeField.label }}</h3>
            <div class="sort-direction-list" role="group" :aria-label="`${activeField.label}方向`">
              <button
                v-for="option in activeDirections"
                :key="option.value"
                type="button"
                class="sort-direction-button"
                :class="{ 'sort-direction-button-active': directionOf(activeField.key) === option.value }"
                :aria-pressed="directionOf(activeField.key) === option.value"
                @click.stop="chooseDirection(activeField, option.value)"
              >
                {{ option.label }}
              </button>
            </div>
            <p v-if="activeField.hint" class="sort-field-hint">{{ activeField.hint }}</p>
          </section>
        </div>
      </div>
    </PopoverContent>
  </Popover>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

:global(.list-sort-popover) {
  width: max-content;
  max-width: calc(100vw - 2rem);
  padding: 0;
  overflow: visible;
}

.sort-menu {
  position: relative;
  display: flex;
  align-items: flex-start;
}

.sort-panel-anchor {
  position: relative;
  order: -1;
  align-self: flex-start;
}

.sort-field-list {
  width: 180px;
  background: transparent;
  border-radius: var(--radius-xl);
  max-height: 360px;
  margin: 0;
  padding: $space-1;
  overflow: auto;
  list-style: none;
}

.sort-field-label {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: $space-1;
}

.sort-field-priority {
  margin-left: auto;
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.sort-field-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: 0 0 var(--icon-xs);
  color: hsl(var(--muted-foreground));
}

.sort-field-chevron {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex: 0 0 var(--icon-xs);
  color: hsl(var(--muted-foreground));
}

.sort-field-button,
.sort-direction-button {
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

.sort-field-button-active,
.sort-direction-button-active,
.sort-field-button:hover,
.sort-direction-button:hover {
  background: var(--wash-hover);
}

.sort-direction-button-active {
  color: hsl(var(--brand));
}

.sort-direction-panel {
  position: absolute;
  top: var(--sort-panel-top, 0);
  right: calc(100% + #{$space-2});
  left: auto;
  width: max-content;
  min-width: var(--menu-min-width);
  max-width: min(var(--popover-w-md), calc(100vw - 220px));
  max-height: calc(100vh - #{$space-6});
  padding: $space-3;
  overflow: auto;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  background: hsl(var(--popover));
  box-shadow: var(--shadow-2);
}

.sort-direction-panel h3 {
  margin: 0 0 $space-1;
  font-size: var(--font-size-body);
  font-weight: 500;
}

.sort-direction-list {
  display: flex;
  flex-wrap: wrap;
  gap: $space-1;
}

.sort-direction-button {
  width: auto;
}
.sort-field-grouped-pane {
  display: flex;
  flex-direction: column;
  width: var(--popover-w-sm);
  max-width: calc(100vw - 2rem);
  background: hsl(var(--popover));
  border-radius: var(--radius-xl);
  overflow: hidden;
}

.sort-search {
  position: relative;
  display: flex;
  align-items: center;
  padding: $space-3;
  border-bottom: 1px solid hsl(var(--border));
}

.sort-search-icon {
  position: absolute;
  left: calc(#{$space-3} + #{$space-2});
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  pointer-events: none;
}

.sort-search-input {
  padding-left: 28px;
  padding-right: 28px;
}

.sort-search-clear {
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

.sort-field-list--grouped {
  width: 100%;
  border-radius: 0;
}

.sort-group + .sort-group {
  margin-top: $space-2;
}

.sort-group-header {
  display: flex;
  align-items: center;
  gap: $space-1;
  padding: $space-1 $space-2;
}

.sort-group-bar {
  width: 3px;
  height: 12px;
  border-radius: 2px;
  flex-shrink: 0;
}

.sort-group-label {
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
}

.sort-group-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.sort-empty {
  padding: $space-4;
  text-align: center;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.sort-field-hint {
  margin: $space-2 0 0;
  font-size: var(--font-size-caption);
  line-height: 1.4;
  color: hsl(var(--muted-foreground));
}
</style>
