<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Eye, EyeOff, GripVertical, Lock, Settings2, User, Users } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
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

const props = withDefaults(defineProps<{
  columns: ColumnConfigOption[]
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
const normalizedActiveCount = computed(() => props.activeCount ?? 0)
const columnConfigTooltip = computed(() => {
  const label = props.viewConfigTriggerLabel || '字段配置'
  return normalizedActiveCount.value > 0
    ? `${label}（已隐藏 ${normalizedActiveCount.value} 列）`
    : label
})
const isActive = computed(() => props.active || normalizedActiveCount.value > 0)
const normalizedViewConfigPanelTitle = computed(() => props.viewConfigPanelTitle ?? '字段配置')

function cloneColumns(columns: ColumnConfigOption[]): ColumnConfigOption[] {
  return columns.map((column) => ({ ...column }))
}

function publishChange(): void {
  emit('change', cloneColumns(localColumns.value))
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
  publishChange()
}

function updateVisible(columnKey: string, visible: boolean): void {
  localColumns.value = localColumns.value.map((column) => (
    column.key === columnKey ? { ...column, visible } : column
  ))
  publishChange()
}

function handleSave(): void {
  emit('save', selectedScope.value)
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

    <PopoverContent align="end" class="column-config-popover">
      <TableToolbarBuilderPanel
        :title="normalizedViewConfigPanelTitle"
        @close="open = false"
      >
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

        <template #footer>
          <Button type="button" variant="ghost" size="sm" @click="emit('reset', selectedScope)">
            恢复默认
          </Button>
          <Button type="button" size="sm" :disabled="saving" @click="handleSave">
            {{ saving ? '保存中' : '保存' }}
          </Button>
        </template>
      </TableToolbarBuilderPanel>
    </PopoverContent>
  </Popover>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

:global(.column-config-popover) {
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
</style>
