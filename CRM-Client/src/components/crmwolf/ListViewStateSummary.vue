<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronDown, RotateCw, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { FeedbackError } from '@/types/feedback'
import type { FilterSummaryItem, SortSummaryItem } from './listViewState'

const props = withDefaults(defineProps<{
  filters: FilterSummaryItem[]
  sorts?: SortSummaryItem[]
  hiddenColumnCount?: number
  applying?: boolean
  applyError?: FeedbackError | null
  saveViewEnabled?: boolean
  saveViewLoading?: boolean
  showSorts?: boolean
  showHiddenColumns?: boolean
  clearScope?: 'all' | 'filters' | 'filters-and-sorts'
}>(), {
  sorts: () => [],
  hiddenColumnCount: 0,
  applying: false,
  applyError: null,
  saveViewEnabled: false,
  saveViewLoading: false,
  showSorts: false,
  showHiddenColumns: false,
  clearScope: 'filters',
})

const FILTER_GAP = 6
const OVERFLOW_BTN_RESERVE = 64

const filtersContainerRef = ref<HTMLElement | null>(null)
const measureRef = ref<HTMLElement | null>(null)
const visibleFilterCount = ref<number | null>(null)
const overflowOpen = ref(false)
let resizeObserver: ResizeObserver | null = null

const hasFilters = computed(() => props.filters.length > 0)
const hasHiddenColumnsNotice = computed(() => props.showHiddenColumns && props.hiddenColumnCount > 0)
const showSave = computed(() => props.saveViewEnabled && hasFilters.value)
const hasActiveContent = computed(() =>
  hasFilters.value || hasHiddenColumnsNotice.value || props.applying || props.applyError !== null
)

const visibleFilters = computed(() => {
  if (visibleFilterCount.value === null) return props.filters
  return props.filters.slice(0, visibleFilterCount.value)
})

const overflowFilters = computed(() => {
  if (visibleFilterCount.value === null) return []
  return props.filters.slice(visibleFilterCount.value)
})

const emit = defineEmits<{
  'remove-filter': [id: string]
  'edit-filter': [field: string]
  'clear-filters': []
  'save-view': []
  'retry-view-apply': []
}>()

function getFilterSummaryTitle(filter: FilterSummaryItem): string {
  if (filter.plainValue === true && filter.valueLabel !== undefined && filter.valueLabel !== '') {
    return `${filter.fieldLabel} ${filter.valueLabel}`
  }
  return filter.valueLabel !== undefined && filter.valueLabel !== ''
    ? `${filter.fieldLabel} ${filter.operatorLabel} “${filter.valueLabel}”`
    : `${filter.fieldLabel} ${filter.operatorLabel}`
}

function handleEditOverflowFilter(field: string): void {
  overflowOpen.value = false
  emit('edit-filter', field)
}

function recalculateVisibleFilters(): void {
  const containerEl = filtersContainerRef.value
  const measureEl = measureRef.value
  if (!containerEl || !measureEl || props.filters.length === 0) {
    visibleFilterCount.value = null
    overflowOpen.value = false
    return
  }

  const containerWidth = containerEl.clientWidth
  if (containerWidth <= 0) {
    visibleFilterCount.value = null
    return
  }

  const itemEls = Array.from(measureEl.children) as HTMLElement[]
  if (itemEls.length !== props.filters.length) {
    visibleFilterCount.value = null
    return
  }

  const itemWidths = itemEls.map((el) => Math.ceil(el.getBoundingClientRect().width || el.offsetWidth))
  if (itemWidths.every((w) => w <= 0)) {
    visibleFilterCount.value = null
    return
  }

  const totalWidth = itemWidths.reduce(
    (sum, width, idx) => sum + width + (idx > 0 ? FILTER_GAP : 0),
    0
  )

  if (totalWidth <= containerWidth) {
    visibleFilterCount.value = null
    overflowOpen.value = false
    return
  }

  const budget = Math.max(0, containerWidth - OVERFLOW_BTN_RESERVE - FILTER_GAP)
  let used = 0
  let count = 0
  for (const width of itemWidths) {
    const nextUsed = used + (count > 0 ? FILTER_GAP : 0) + width
    if (count > 0 && nextUsed > budget) break
    used = nextUsed
    count += 1
    if (used > budget) break
  }

  visibleFilterCount.value = Math.max(1, count)
}

function setupResizeObserver(): void {
  resizeObserver?.disconnect()
  resizeObserver = null
  if (typeof ResizeObserver === 'undefined' || !filtersContainerRef.value) return
  resizeObserver = new ResizeObserver(() => {
    recalculateVisibleFilters()
  })
  resizeObserver.observe(filtersContainerRef.value)
}

onMounted(() => {
  void nextTick(() => {
    setupResizeObserver()
    recalculateVisibleFilters()
  })
})

watch(
  () => props.filters,
  () => {
    void nextTick(() => {
      setupResizeObserver()
      recalculateVisibleFilters()
    })
  },
  { deep: true }
)

watch(
  () => overflowFilters.value.length,
  (count) => {
    if (count === 0) {
      overflowOpen.value = false
    }
  }
)

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <section v-if="hasActiveContent" class="list-view-state-summary" aria-label="当前筛选条件">
    <div v-if="hasFilters" class="list-view-state-summary-card">
      <div ref="filtersContainerRef" class="list-view-state-summary-filters" aria-live="polite">
        <div ref="measureRef" class="list-view-state-summary-measure" aria-hidden="true">
          <div
            v-for="filter in filters"
            :key="`measure-${filter.id}`"
            class="list-view-state-summary-measure-item"
          >
            <span class="list-view-state-summary-measure-body">
              <span class="list-view-state-summary-field">{{ filter.fieldLabel }}</span>
              <span v-if="!filter.plainValue" class="list-view-state-summary-operator">{{ filter.operatorLabel }}</span>
              <span v-if="filter.valueLabel" class="list-view-state-summary-value">{{ filter.valueLabel }}</span>
            </span>
            <span v-if="filter.removable" class="list-view-state-summary-measure-remove">
              <X class="h-3.5 w-3.5" aria-hidden="true" />
            </span>
          </div>
        </div>

        <div
          v-for="filter in visibleFilters"
          :key="filter.id"
          class="list-view-state-summary-filter"
          :aria-label="getFilterSummaryTitle(filter)"
          role="group"
        >
          <Tooltip>
            <TooltipTrigger as-child>
              <button
                type="button"
                class="list-view-state-summary-chip-body"
                :aria-label="`编辑筛选：${getFilterSummaryTitle(filter)}`"
                @click="emit('edit-filter', filter.field)"
              >
                <span class="list-view-state-summary-field">{{ filter.fieldLabel }}</span>
                <span v-if="!filter.plainValue" class="list-view-state-summary-operator">{{ filter.operatorLabel }}</span>
                <span v-if="filter.valueLabel" class="list-view-state-summary-value">{{ filter.valueLabel }}</span>
              </button>
            </TooltipTrigger>
            <TooltipContent>{{ getFilterSummaryTitle(filter) }}</TooltipContent>
          </Tooltip>
          <Tooltip v-if="filter.removable">
            <TooltipTrigger as-child>
              <button
                type="button"
                class="list-view-state-summary-remove"
                :aria-label="`移除筛选：${filter.fieldLabel}`"
                @click.stop="emit('remove-filter', filter.id)"
              >
                <X class="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </TooltipTrigger>
            <TooltipContent>移除筛选条件</TooltipContent>
          </Tooltip>
        </div>

        <Popover v-if="overflowFilters.length > 0" :open="overflowOpen" @update:open="overflowOpen = $event">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="list-view-state-summary-overflow-trigger"
              data-testid="list-view-state-summary-overflow-trigger"
              :aria-label="`更多筛选条件（${overflowFilters.length} 项）`"
            >
              <span>+{{ overflowFilters.length }}</span>
              <ChevronDown class="h-3 w-3" aria-hidden="true" />
            </button>
          </PopoverTrigger>
          <PopoverContent
            align="start"
            :side-offset="8"
            class="list-view-state-summary-overflow-popover"
          >
            <div class="list-view-state-summary-overflow-header">
              更多筛选条件（{{ overflowFilters.length }}）
            </div>
            <div class="list-view-state-summary-overflow-list">
              <div
                v-for="filter in overflowFilters"
                :key="filter.id"
                class="list-view-state-summary-filter list-view-state-summary-filter--popover"
                :aria-label="getFilterSummaryTitle(filter)"
                role="group"
              >
                <button
                  type="button"
                  class="list-view-state-summary-chip-body"
                  :aria-label="`编辑筛选：${getFilterSummaryTitle(filter)}`"
                  @click="handleEditOverflowFilter(filter.field)"
                >
                  <span class="list-view-state-summary-field">{{ filter.fieldLabel }}</span>
                  <span v-if="!filter.plainValue" class="list-view-state-summary-operator">{{ filter.operatorLabel }}</span>
                  <span v-if="filter.valueLabel" class="list-view-state-summary-value">{{ filter.valueLabel }}</span>
                </button>
                <button
                  v-if="filter.removable"
                  type="button"
                  class="list-view-state-summary-remove"
                  :aria-label="`移除筛选：${filter.fieldLabel}`"
                  @click.stop="emit('remove-filter', filter.id)"
                >
                  <X class="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          </PopoverContent>
        </Popover>
      </div>
      <div class="list-view-state-summary-actions">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          class="list-view-state-summary-clear"
          @click="emit('clear-filters')"
        >
          清除
        </Button>
        <Button
          v-if="showSave"
          type="button"
          variant="outline"
          size="sm"
          class="list-view-state-summary-save"
          :disabled="saveViewLoading"
          @click="emit('save-view')"
        >
          另存为视图
        </Button>
      </div>
    </div>
    <div v-if="hasHiddenColumnsNotice" class="list-view-state-summary-hidden-caption">
      已隐藏 {{ hiddenColumnCount }} 列
    </div>

    <div v-if="applying || applyError" class="list-view-state-summary-feedback">
      <span v-if="applying" class="list-view-state-summary-applying" aria-live="polite">
        <span class="list-view-state-summary-spinner" aria-hidden="true" />
        正在应用视图…
      </span>
      <div v-else-if="applyError" class="list-view-state-summary-error" role="alert">
        <span>{{ applyError.description || applyError.title || '视图应用失败' }}</span>
        <Button
          v-if="applyError.retryable !== false"
          type="button"
          variant="outline"
          size="sm"
          @click="emit('retry-view-apply')"
        >
          <RotateCw class="h-3.5 w-3.5" aria-hidden="true" />
          重试
        </Button>
      </div>
    </div>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.list-view-state-summary {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: $space-1;
  margin-bottom: 12px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  flex-shrink: 0;
}

.list-view-state-summary-card {
  display: flex;
  min-width: 0;
  height: 40px;
  min-height: 40px;
  padding: 0 8px 0 10px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: nowrap;
  gap: 8px;
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  -webkit-backdrop-filter: blur(var(--surface-glass-blur));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  box-shadow: var(--shadow-1);
}

.list-view-state-summary-filters,
.list-view-state-summary-actions,
.list-view-state-summary-feedback,
.list-view-state-summary-error {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
}

.list-view-state-summary-filters {
  position: relative;
  flex: 1 1 auto;
  flex-wrap: nowrap;
  overflow: hidden;
}

.list-view-state-summary-measure {
  position: absolute;
  top: 0;
  left: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 0;
  overflow: hidden;
  visibility: hidden;
  pointer-events: none;
  white-space: nowrap;
}

.list-view-state-summary-actions {
  flex-shrink: 0;
  margin-left: auto;
}

.list-view-state-summary-hidden-caption {
  padding: 0 4px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 16px;
}

.list-view-state-summary-filter,
.list-view-state-summary-measure-item {
  display: inline-flex;
  height: 26px;
  max-width: min(320px, 100%);
  flex-shrink: 0;
  align-items: stretch;
  overflow: hidden;
  background: hsl(var(--card));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  transition: border-color 150ms ease;

  &:hover {
    border-color: hsl(var(--foreground) / 0.22);
  }
}

.list-view-state-summary-overflow-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  height: 26px;
  padding: 0 9px;
  flex-shrink: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 150ms ease, border-color 150ms ease;

  &:hover {
    border-color: hsl(var(--foreground) / 0.22);
    background: var(--wash-hover);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

:global(.list-view-state-summary-overflow-popover) {
  width: var(--popover-w-md);
  max-width: calc(100vw - 2rem);
  padding: $space-3;
  border-radius: var(--radius-xl);
  border: 1px solid var(--hairline);
  background: hsl(var(--popover));
  box-shadow: var(--shadow-2);
}

:global(.list-view-state-summary-overflow-header) {
  padding: 2px 4px 8px;
  margin-bottom: 8px;
  border-bottom: 1px solid hsl(var(--border));
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

:global(.list-view-state-summary-overflow-list) {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.list-view-state-summary-chip-body,
.list-view-state-summary-measure-body {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: -2px;
  }
}

.list-view-state-summary-field {
  display: inline-flex;
  height: 100%;
  align-items: center;
  padding: 0 8px;
  background: hsl(var(--muted));
  border-right: 1px solid hsl(var(--border));
  color: hsl(var(--muted-foreground));
  font-weight: 500;
  flex-shrink: 0;
}

.list-view-state-summary-operator {
  padding: 0 4px 0 7px;
  color: hsl(var(--muted-foreground));
  flex-shrink: 0;
}

.list-view-state-summary-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  padding: 0 7px 0 3px;
  color: hsl(var(--foreground));
  font-weight: 500;
}

.list-view-state-summary-remove,
.list-view-state-summary-measure-remove {
  display: inline-flex;
  width: 24px;
  height: 100%;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  border: 0;
  border-left: 1px solid hsl(var(--border) / 0.6);
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
  transition: background-color 150ms ease, color 150ms ease;

  &:hover,
  &:focus-visible {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: -2px;
  }
}

.list-view-state-summary-clear {
  height: 26px;
  padding-inline: 8px;
  border-radius: var(--radius-pill);
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));

  &:hover {
    color: hsl(var(--foreground));
  }
}

.list-view-state-summary-save {
  height: 26px;
  padding-inline: 10px;
  font-size: var(--font-size-caption);
  background: hsl(var(--card));
  border-color: var(--hairline);
  border-radius: var(--radius-pill);
  color: hsl(var(--foreground));
}

.list-view-state-summary-feedback {
  padding: 4px 2px 0;
  color: hsl(var(--muted-foreground));
}

.list-view-state-summary-applying {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.list-view-state-summary-spinner {
  width: 12px;
  height: 12px;
  border: 2px solid hsl(var(--border));
  border-top-color: hsl(var(--brand));
  border-radius: 50%;
  animation: list-view-state-summary-spin 700ms linear infinite;
}

.list-view-state-summary-error {
  width: 100%;
  justify-content: space-between;
  gap: $space-2;
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

@keyframes list-view-state-summary-spin {
  to { transform: rotate(360deg); }
}

@media (max-width: $bp-sm - 1) {
  .list-view-state-summary {
    display: none;
  }

  .list-view-state-summary:has(.list-view-state-summary-feedback) {
    display: flex;
    padding: $space-1 0;
    border-bottom: none;
    background: transparent;
  }

  .list-view-state-summary-main {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .list-view-state-summary-spinner {
    animation-duration: 0.01ms;
  }
}
</style>
