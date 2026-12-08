<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ChevronDown,
  ChevronRight,
  Eye,
  EyeOff,
  GripVertical,
  Lock,
  Search,
  Settings2,
  User,
  Users,
  X,
} from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import TableToolbarButton from './TableToolbarButton.vue'
import TableToolbarBuilderPanel from './TableToolbarBuilderPanel.vue'
import type { ViewPreferenceScope } from '@/api/viewPreference'
import type { ColumnConfigOption } from './columnConfigTypes'
import { resolveListFieldGroupAccentToken, type ListFieldGroupMeta } from './listFieldCatalog'

const props = withDefaults(defineProps<{
  columns: ColumnConfigOption[]
  fieldGroups?: readonly ListFieldGroupMeta[] | undefined
  active?: boolean
  activeCount?: number
  saving?: boolean
  loading?: boolean
  scope?: ViewPreferenceScope
  scopeEditable?: boolean
  open?: boolean | null
  iconOnly?: boolean
  viewConfigTriggerLabel?: string
  viewConfigPanelTitle?: string
}>(), {
  fieldGroups: undefined,
  active: false,
  activeCount: 0,
  saving: false,
  loading: false,
  scope: 'personal',
  scopeEditable: true,
  open: null,
  iconOnly: true,
  viewConfigTriggerLabel: '字段配置',
  viewConfigPanelTitle: '字段配置',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  change: [value: ColumnConfigOption[]]
  save: [scope: ViewPreferenceScope]
  reset: [scope: ViewPreferenceScope]
}>()

const internalOpen = ref(false)
const open = computed({
  get: () => props.open ?? internalOpen.value,
  set: (value: boolean) => {
    internalOpen.value = value
    emit('update:open', value)
  }
})
const localColumns = ref<ColumnConfigOption[]>([])
const dragKey = ref<string | null>(null)
const selectedScope = ref<ViewPreferenceScope>(props.scope)
const activeView = ref<'shown' | 'grouped'>('shown')
const searchQuery = ref('')
const expandedGroups = ref<Record<string, boolean>>({})

const isGroupedMode = computed(() => (props.fieldGroups?.length ?? 0) > 0)
const groupMetaByKey = computed(() => {
  const result: Record<string, ListFieldGroupMeta> = {}
  for (const group of props.fieldGroups ?? []) {
    result[group.key] = group
  }
  return result
})

const normalizedActiveCount = computed(() => props.activeCount ?? 0)
const columnConfigTooltip = computed(() => {
  const label = props.viewConfigTriggerLabel || '字段配置'
  if (normalizedActiveCount.value <= 0) return label
  return isGroupedMode.value
    ? `${label}（已修改 ${normalizedActiveCount.value} 项）`
    : `${label}（已隐藏 ${normalizedActiveCount.value} 列）`
})
const isActive = computed(() => props.active || normalizedActiveCount.value > 0)
const normalizedViewConfigPanelTitle = computed(() => props.viewConfigPanelTitle ?? '字段配置')

const visibleColumns = computed(() => localColumns.value.filter((column) => column.visible))
const totalColumnCount = computed(() => localColumns.value.length)

interface ColumnGroupSection {
  key: string
  label: string
  accent: string
  columns: ColumnConfigOption[]
  visibleCount: number
  totalCount: number
}

const groupedSections = computed<ColumnGroupSection[]>(() => {
  if (!isGroupedMode.value) return []
  const query = searchQuery.value.trim().toLowerCase()
  const groups = props.fieldGroups ?? []
  const byGroup: Record<string, ColumnConfigOption[]> = {}
  const ungrouped: ColumnConfigOption[] = []

  for (const column of localColumns.value) {
    if (column.group !== undefined && groupMetaByKey.value[column.group] !== undefined) {
      const bucket = byGroup[column.group] ?? []
      bucket.push(column)
      byGroup[column.group] = bucket
    } else {
      ungrouped.push(column)
    }
  }

  const sections: ColumnGroupSection[] = []
  for (const group of groups) {
    const allCols = byGroup[group.key] ?? []
    if (allCols.length === 0) continue
    const labelMatches = query !== '' && group.label.toLowerCase().includes(query)
    const matchedCols = query === '' || labelMatches
      ? allCols
      : allCols.filter((col) => col.title.toLowerCase().includes(query))
    if (matchedCols.length === 0) continue
    sections.push({
      key: group.key,
      label: group.label,
      accent: resolveListFieldGroupAccentToken(group.accent),
      columns: matchedCols,
      visibleCount: allCols.filter((col) => col.visible).length,
      totalCount: allCols.length,
    })
  }

  if (ungrouped.length > 0) {
    const matchedUngrouped = query === ''
      ? ungrouped
      : ungrouped.filter((col) => col.title.toLowerCase().includes(query))
    if (matchedUngrouped.length > 0) {
      sections.push({
        key: '__ungrouped__',
        label: '其他字段',
        accent: '--muted-foreground',
        columns: matchedUngrouped,
        visibleCount: ungrouped.filter((col) => col.visible).length,
        totalCount: ungrouped.length,
      })
    }
  }

  return sections
})

function groupAccentFor(column: ColumnConfigOption): string {
  if (column.group === undefined) return '--muted-foreground'
  return resolveListFieldGroupAccentToken(groupMetaByKey.value[column.group]?.accent)
}

function isGroupExpanded(groupKey: string): boolean {
  if (searchQuery.value.trim() !== '') return true
  return expandedGroups.value[groupKey] !== false
}

function toggleGroupExpanded(groupKey: string): void {
  expandedGroups.value = {
    ...expandedGroups.value,
    [groupKey]: !isGroupExpanded(groupKey),
  }
}

function cloneColumns(columns: ColumnConfigOption[]): ColumnConfigOption[] {
  return columns.map((column) => ({ ...column }))
}

function publishChange(): void {
  emit('change', cloneColumns(localColumns.value))
}

function appendBeforeTrailingLocked(columns: ColumnConfigOption[], target: ColumnConfigOption): ColumnConfigOption[] {
  const withoutTarget = columns.filter((col) => col.key !== target.key)
  let insertAt = withoutTarget.length
  while (insertAt > 0 && withoutTarget[insertAt - 1]?.configurable === false) {
    insertAt -= 1
  }
  withoutTarget.splice(insertAt, 0, target)
  return withoutTarget
}

function handleDragStart(column: ColumnConfigOption): void {
  if (column.configurable !== true) return
  dragKey.value = column.key
}

function handleDrop(targetKey: string): void {
  if (dragKey.value === null || dragKey.value === targetKey) return

  const targetColumn = localColumns.value.find((column) => column.key === targetKey)
  if (targetColumn == null || targetColumn.configurable !== true) return

  const fromIndex = localColumns.value.findIndex((column) => column.key === dragKey.value)
  const toIndex = localColumns.value.findIndex((column) => column.key === targetKey)
  if (fromIndex < 0 || toIndex < 0) return

  const nextColumns = [...localColumns.value]
  const [moved] = nextColumns.splice(fromIndex, 1)
  if (!moved) return
  nextColumns.splice(toIndex, 0, moved)

  localColumns.value = nextColumns
  dragKey.value = null
  if (!isGroupedMode.value) {
    publishChange()
  }
}

function updateVisible(columnKey: string, visible: boolean): void {
  if (isGroupedMode.value && visible) {
    const existing = localColumns.value.find((column) => column.key === columnKey)
    if (existing !== undefined && !existing.visible) {
      localColumns.value = appendBeforeTrailingLocked(localColumns.value, { ...existing, visible: true })
      return
    }
  }
  localColumns.value = localColumns.value.map((column) => (
    column.key === columnKey ? { ...column, visible } : column
  ))
  if (!isGroupedMode.value) {
    publishChange()
  }
}

function setGroupVisibility(groupKey: string, visible: boolean): void {
  let next = [...localColumns.value]
  const groupColumns = next.filter((col) => col.group === groupKey && col.hideable)
  if (visible) {
    for (const col of groupColumns) {
      if (!col.visible) {
        next = appendBeforeTrailingLocked(next, { ...col, visible: true })
      }
    }
  } else {
    const keysToHide = new Set(groupColumns.map((col) => col.key))
    next = next.map((col) => (keysToHide.has(col.key) ? { ...col, visible: false } : col))
  }
  localColumns.value = next
}

function handleCancel(): void {
  localColumns.value = cloneColumns(props.columns)
  open.value = false
}

function handleSave(): void {
  if (isGroupedMode.value) {
    publishChange()
  }
  emit('save', selectedScope.value)
  if (isGroupedMode.value) {
    open.value = false
  }
}

function handleReset(): void {
  emit('reset', selectedScope.value)
  if (isGroupedMode.value) {
    open.value = false
  }
}

function resetExpandedState(): void {
  const initial: Record<string, boolean> = {}
  for (const group of props.fieldGroups ?? []) {
    initial[group.key] = group.defaultExpanded !== false
  }
  expandedGroups.value = initial
}

watch(
  () => props.columns,
  (columns) => {
    localColumns.value = cloneColumns(columns)
  },
  { immediate: true, deep: true }
)

watch(() => props.scope, (scope) => {
  selectedScope.value = scope
})

watch(open, (isOpen) => {
  if (!isGroupedMode.value) return
  if (isOpen) {
    localColumns.value = cloneColumns(props.columns)
    searchQuery.value = ''
    resetExpandedState()
  } else {
    localColumns.value = cloneColumns(props.columns)
  }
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
                  :active="isActive"
                  :count="normalizedActiveCount"
                  :aria-label="columnConfigTooltip"
                  data-testid="column-config-trigger"
                >
                  <Settings2 class="size-icon-sm" aria-hidden="true" />
                </TableToolbarButton>
              </PopoverTrigger>
            </TooltipTrigger>
            <TooltipContent>{{ columnConfigTooltip }}</TooltipContent>
          </Tooltip>
      </span>
    </PopoverAnchor>
    <PopoverTrigger v-else as-child>
      <TableToolbarButton
        :active="isActive"
        :count="normalizedActiveCount"
        :aria-label="columnConfigTooltip"
      >
        <Settings2 class="size-icon-sm" aria-hidden="true" />
        <span>{{ viewConfigTriggerLabel }}</span>
      </TableToolbarButton>
    </PopoverTrigger>

    <PopoverContent align="end" :class="['column-config-popover', { 'column-config-popover--grouped': isGroupedMode }]">
      <TableToolbarBuilderPanel
        :title="normalizedViewConfigPanelTitle"
        @close="isGroupedMode ? handleCancel() : (open = false)"
      >
        <template v-if="!isGroupedMode">
          <div v-if="scopeEditable" class="column-config-scope" role="radiogroup" aria-label="保存范围">
            <Button
              type="button"
              size="sm"
              :variant="selectedScope === 'personal' ? 'default' : 'outline'"
              @click="selectedScope = 'personal'"
            >
              <User class="size-icon-sm" aria-hidden="true" />
              <span>仅自己</span>
            </Button>
            <Button
              type="button"
              size="sm"
              :variant="selectedScope === 'team' ? 'default' : 'outline'"
              @click="selectedScope = 'team'"
            >
              <Users class="size-icon-sm" aria-hidden="true" />
              <span>同步团队</span>
            </Button>
          </div>

          <ScrollArea class="column-config-list-scroll">
            <div v-if="loading" class="column-config-state">正在读取配置</div>
            <div v-else class="column-config-list">
              <div
                v-for="column in localColumns"
                :key="column.key"
                class="column-config-row"
                :class="{ 'is-locked': !column.configurable, 'is-hidden': !column.visible }"
                :draggable="column.configurable"
                @dragstart="handleDragStart(column)"
                @dragover.prevent
                @drop="handleDrop(column.key)"
                @dragend="dragKey = null"
              >
                <GripVertical v-if="column.configurable" class="column-config-drag-icon" aria-hidden="true" />
                <Lock v-else class="column-config-lock-icon" aria-hidden="true" />

                <span class="column-config-row-title">{{ column.title }}</span>

                <Tooltip v-if="column.hideable">
                  <TooltipTrigger as-child>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      class="column-config-visibility-button"
                      :aria-pressed="column.visible"
                      :aria-label="column.visible ? `隐藏${column.title}` : `显示${column.title}`"
                      @click="updateVisible(column.key, !column.visible)"
                    >
                      <Eye v-if="column.visible" class="size-icon-sm" aria-hidden="true" />
                      <EyeOff v-else class="size-icon-sm" aria-hidden="true" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>{{ column.visible ? '隐藏该列' : '显示该列' }}</TooltipContent>
                </Tooltip>
                <Lock v-else class="column-config-lock-icon" aria-hidden="true" />
              </div>
            </div>
          </ScrollArea>
        </template>

        <template v-else>
          <div class="column-config-tabs" role="tablist" aria-label="字段配置视图">
            <button
              type="button"
              role="tab"
              class="column-config-tab"
              :class="{ 'is-active': activeView === 'shown' }"
              :aria-selected="activeView === 'shown'"
              data-testid="column-config-tab-shown"
              @click="activeView = 'shown'"
            >
              已显示列 {{ visibleColumns.length }}
            </button>
            <button
              type="button"
              role="tab"
              class="column-config-tab"
              :class="{ 'is-active': activeView === 'grouped' }"
              :aria-selected="activeView === 'grouped'"
              data-testid="column-config-tab-grouped"
              @click="activeView = 'grouped'"
            >
              按维度分组 {{ visibleColumns.length }}/{{ totalColumnCount }}
            </button>
          </div>

          <template v-if="activeView === 'shown'">
            <ScrollArea class="column-config-list-scroll">
              <div v-if="loading" class="column-config-state">正在读取配置</div>
              <div v-else class="column-config-list">
                <div
                  v-for="column in visibleColumns"
                  :key="column.key"
                  class="column-config-row column-config-row--shown"
                  :class="{ 'is-locked': !column.configurable }"
                  :draggable="column.configurable"
                  @dragstart="handleDragStart(column)"
                  @dragover.prevent
                  @drop="handleDrop(column.key)"
                  @dragend="dragKey = null"
                >
                  <button
                    v-if="column.configurable"
                    type="button"
                    class="column-config-drag-handle"
                    :aria-label="`拖拽排序${column.title}`"
                  >
                    <GripVertical class="size-icon-sm" aria-hidden="true" />
                  </button>
                  <span v-else class="column-config-lock-slot">
                    <Lock class="column-config-lock-icon" aria-hidden="true" />
                  </span>

                  <span
                    class="column-config-group-dot"
                    :style="{ backgroundColor: `hsl(var(${groupAccentFor(column)}))` }"
                    aria-hidden="true"
                  />

                  <span class="column-config-row-title">{{ column.title }}</span>

                  <Tooltip v-if="column.hideable">
                    <TooltipTrigger as-child>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        class="column-config-visibility-button"
                        :aria-label="`隐藏${column.title}`"
                        @click="updateVisible(column.key, false)"
                      >
                        <EyeOff class="size-icon-sm" aria-hidden="true" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>隐藏该列</TooltipContent>
                  </Tooltip>
                  <span v-else class="column-config-lock-slot">
                    <Lock class="column-config-lock-icon" aria-hidden="true" />
                  </span>
                </div>
              </div>
            </ScrollArea>
          </template>

          <template v-else>
            <div class="column-config-search">
              <Search class="column-config-search-icon" aria-hidden="true" />
              <Input
                v-model="searchQuery"
                type="text"
                placeholder="搜索字段或维度"
                class="column-config-search-input"
                data-testid="column-config-search"
              />
              <button
                v-if="searchQuery.trim() !== ''"
                type="button"
                class="column-config-search-clear"
                aria-label="清除搜索"
                @click="searchQuery = ''"
              >
                <X class="size-icon-sm" aria-hidden="true" />
              </button>
            </div>

            <ScrollArea class="column-config-list-scroll">
              <div v-if="loading" class="column-config-state">正在读取配置</div>
              <div v-else-if="groupedSections.length === 0" class="column-config-state">无匹配字段</div>
              <div v-else class="column-config-groups">
                <section
                  v-for="section in groupedSections"
                  :key="section.key"
                  class="column-config-group"
                  :data-group-key="section.key"
                >
                  <div class="column-config-group-header">
                    <button
                      type="button"
                      class="column-config-group-toggle"
                      :aria-expanded="isGroupExpanded(section.key)"
                      @click="toggleGroupExpanded(section.key)"
                    >
                      <ChevronDown v-if="isGroupExpanded(section.key)" class="size-icon-sm" aria-hidden="true" />
                      <ChevronRight v-else class="size-icon-sm" aria-hidden="true" />
                      <span
                        class="column-config-group-bar"
                        :style="{ backgroundColor: `hsl(var(${section.accent}))` }"
                        aria-hidden="true"
                      />
                      <span class="column-config-group-label">{{ section.label }}</span>
                      <span class="column-config-group-count">
                        {{ section.visibleCount }}/{{ section.totalCount }}
                      </span>
                    </button>
                    <div v-if="section.key !== '__ungrouped__'" class="column-config-group-actions">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        @click="setGroupVisibility(section.key, true)"
                      >
                        全选本组
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        @click="setGroupVisibility(section.key, false)"
                      >
                        清空本组
                      </Button>
                    </div>
                  </div>
                  <div v-if="isGroupExpanded(section.key)" class="column-config-group-body">
                    <label
                      v-for="column in section.columns"
                      :key="column.key"
                      class="column-config-check-row"
                      :class="{ 'is-locked': !column.hideable }"
                    >
                      <Checkbox
                        :model-value="column.visible"
                        :disabled="!column.hideable"
                        @update:model-value="updateVisible(column.key, Boolean($event))"
                      />
                      <span class="column-config-row-title">{{ column.title }}</span>
                      <Lock v-if="!column.hideable" class="column-config-lock-icon" aria-hidden="true" />
                    </label>
                  </div>
                </section>
              </div>
            </ScrollArea>
          </template>
        </template>

        <template #footer>
          <div v-if="isGroupedMode" class="column-config-grouped-footer">
            <div v-if="scopeEditable" class="column-config-scope" role="radiogroup" aria-label="保存范围">
              <Button
                type="button"
                size="sm"
                :variant="selectedScope === 'personal' ? 'default' : 'outline'"
                @click="selectedScope = 'personal'"
              >
                <User class="size-icon-sm" aria-hidden="true" />
                <span>仅自己</span>
              </Button>
              <Button
                type="button"
                size="sm"
                :variant="selectedScope === 'team' ? 'default' : 'outline'"
                @click="selectedScope = 'team'"
              >
                <Users class="size-icon-sm" aria-hidden="true" />
                <span>同步团队</span>
              </Button>
            </div>
            <div class="column-config-footer-actions">
              <Button type="button" variant="ghost" size="sm" @click="handleReset">
                恢复默认
              </Button>
              <div class="column-config-footer-right">
                <Button
                  v-if="activeView === 'shown'"
                  type="button"
                  variant="outline"
                  size="sm"
                  @click="handleCancel"
                >
                  取消
                </Button>
                <Button type="button" size="sm" :disabled="saving" @click="handleSave">
                  {{ saving ? '保存中…' : (activeView === 'shown' ? '保存' : '保存配置') }}
                </Button>
              </div>
            </div>
          </div>
          <template v-else>
            <Button type="button" variant="ghost" size="sm" @click="handleReset">
              恢复默认
            </Button>
            <Button type="button" size="sm" :disabled="saving" @click="handleSave">
              {{ saving ? '保存中' : '保存' }}
            </Button>
          </template>
        </template>
      </TableToolbarBuilderPanel>
    </PopoverContent>
  </Popover>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

:global(.column-config-popover) {
  width: var(--popover-w-sm);
  max-width: calc(100vw - 2rem);
  padding: 0;
}

.column-config-scope {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: $space-2;
}


.column-config-list-scroll {
  height: 320px;
}

.column-config-state {
  padding: $space-6;
  font-size: var(--font-size-body);
  color: hsl(var(--muted-foreground));
  text-align: center;
}

.column-config-row {
  display: grid;
  grid-template-columns: var(--control-h-sm) minmax(0, 1fr) var(--control-h-sm);
  align-items: center;
  gap: $space-2;
  min-height: var(--control-h-md);
  padding: 0 $space-2;
  border-radius: var(--radius-md);
  color: hsl(var(--foreground));
  cursor: grab;
  transition: background var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &.is-locked {
    cursor: default;
    color: hsl(var(--muted-foreground));
  }

  &.is-hidden {
    color: hsl(var(--muted-foreground));
  }
}

.column-config-drag-icon,
.column-config-lock-icon {
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  justify-self: center;
}

.column-config-visibility-button {
  justify-self: center;
  color: hsl(var(--muted-foreground));

  &:hover {
    color: hsl(var(--foreground));
  }
}

.column-config-row.is-hidden .column-config-visibility-button {
  color: hsl(var(--muted-foreground));
}

.column-config-row-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-body);
}

:global(.column-config-popover--grouped) {
  width: var(--popover-w-md);
}

.column-config-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: $space-1;
  padding: 2px;
  background: hsl(var(--muted));
  border-radius: var(--radius-md);
}

.column-config-tab {
  height: var(--control-h-sm);
  padding: 0 $space-2;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  cursor: pointer;
  transition: background var(--duration-base) var(--ease-standard), color var(--duration-base) var(--ease-standard);

  &.is-active {
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);
  }
}

.column-config-row--shown {
  grid-template-columns: var(--control-h-sm) 8px minmax(0, 1fr) var(--control-h-sm);
}

.column-config-drag-handle,
.column-config-lock-slot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--control-h-sm);
  height: var(--control-h-sm);
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--muted-foreground));
}

.column-config-drag-handle {
  cursor: grab;
  border-radius: var(--radius-sm);

  &:hover {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }
}

.column-config-group-dot {
  width: 6px;
  height: 6px;
  border-radius: 9999px;
  justify-self: center;
}

.column-config-search {
  position: relative;
  display: flex;
  align-items: center;
}

.column-config-search-icon {
  position: absolute;
  left: $space-2;
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  pointer-events: none;
}

.column-config-search-input {
  padding-left: 28px;
  padding-right: 28px;
}

.column-config-search-clear {
  position: absolute;
  right: 4px;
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

  &:hover {
    color: hsl(var(--foreground));
  }
}

.column-config-groups {
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.column-config-group {
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius-md);
  overflow: hidden;
}

.column-config-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-1;
  min-height: 36px;
  padding: 0 $space-2;
  background: hsl(var(--muted) / 0.5);
}

.column-config-group-toggle {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  min-width: 0;
  flex: 1 1 auto;
  height: 32px;
  padding: 0;
  border: 0;
  background: transparent;
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  cursor: pointer;
}

.column-config-group-bar {
  width: 3px;
  height: 14px;
  border-radius: 2px;
  flex-shrink: 0;
}

.column-config-group-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.column-config-group-count {
  color: hsl(var(--muted-foreground));
  font-weight: 400;
  font-variant-numeric: tabular-nums;
}

.column-config-group-actions {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}

.column-config-group-body {
  display: flex;
  flex-direction: column;
  padding: $space-1;
}

.column-config-check-row {
  display: flex;
  align-items: center;
  gap: $space-2;
  min-height: 36px;
  padding: 0 $space-2;
  border-radius: var(--radius-sm);
  cursor: pointer;

  &:hover {
    background: var(--wash-hover);
  }

  &.is-locked {
    cursor: default;
    color: hsl(var(--muted-foreground));
  }
}

.column-config-grouped-footer {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  width: 100%;
}

.column-config-footer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
}

.column-config-footer-right {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
}
</style>
