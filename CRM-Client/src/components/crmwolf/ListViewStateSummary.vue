<script setup lang="ts">
import { computed } from 'vue'
import { Plus, RotateCw, X } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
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
  addFilterEnabled?: boolean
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
  addFilterEnabled: true,
  showSorts: false,
  showHiddenColumns: false,
  clearScope: 'filters',
})

const hasFilters = computed(() => props.filters.length > 0)
const showSave = computed(() => props.saveViewEnabled && hasFilters.value)
const hasActiveContent = computed(() =>
  hasFilters.value || props.applying || props.applyError !== null
)

const emit = defineEmits<{
  'remove-filter': [id: string]
  'edit-filter': [field: string]
  'add-filter': []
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
</script>

<template>
  <section v-if="hasActiveContent" class="list-view-state-summary" aria-label="当前筛选条件">
    <div v-if="hasFilters" class="list-view-state-summary-card">
      <TooltipProvider :delay-duration="250">
        <div class="list-view-state-summary-filters" aria-live="polite">
          <div
            v-for="filter in filters"
            :key="filter.id"
            class="list-view-state-summary-filter"
            :title="getFilterSummaryTitle(filter)"
            :aria-label="getFilterSummaryTitle(filter)"
            role="group"
          >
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
            <Tooltip v-if="filter.removable">
              <TooltipTrigger as-child>
                <button
                  type="button"
                  class="list-view-state-summary-remove"
                  title=""
                  :aria-label="`移除筛选：${filter.fieldLabel}`"
                  @click.stop="emit('remove-filter', filter.id)"
                >
                  <X class="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </TooltipTrigger>
              <TooltipContent>移除筛选条件</TooltipContent>
            </Tooltip>
          </div>

          <Tooltip v-if="addFilterEnabled">
            <TooltipTrigger as-child>
              <button
                type="button"
                class="list-view-state-summary-add"
                aria-label="添加筛选条件"
                data-testid="list-view-state-summary-add"
                @click="emit('add-filter')"
              >
                <Plus class="h-4 w-4" aria-hidden="true" />
              </button>
            </TooltipTrigger>
            <TooltipContent>添加筛选条件</TooltipContent>
          </Tooltip>
        </div>
      </TooltipProvider>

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
  min-height: 46px;
  padding: 8px 12px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: 10px;
  box-shadow: var(--shadow-1);
}

.list-view-state-summary-filters,
.list-view-state-summary-actions,
.list-view-state-summary-feedback,
.list-view-state-summary-error {
  display: flex;
  min-width: 0;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.list-view-state-summary-filters {
  flex: 1 1 auto;
}

.list-view-state-summary-actions {
  flex-shrink: 0;
  margin-left: auto;
}

.list-view-state-summary-filter {
  display: inline-flex;
  height: 28px;
  max-width: min(360px, 100%);
  align-items: stretch;
  overflow: hidden;
  background: hsl(var(--background));
  border: 1px solid hsl(var(--border));
  border-radius: 7px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  transition: border-color 150ms ease;

  &:hover {
    border-color: hsl(var(--foreground) / 0.22);
  }
}

.list-view-state-summary-chip-body {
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

.list-view-state-summary-remove {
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

.list-view-state-summary-add {
  display: inline-flex;
  width: 28px;
  height: 28px;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  border: 0;
  border-radius: var(--radius-md);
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
    outline-offset: 2px;
  }
}

.list-view-state-summary-clear {
  height: 28px;
  padding-inline: 8px;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));

  &:hover {
    color: hsl(var(--foreground));
  }
}

.list-view-state-summary-save {
  height: 28px;
  padding-inline: 10px;
  font-size: var(--font-size-caption);
  background: hsl(var(--card));
  border-color: hsl(var(--border));
  border-radius: var(--radius-md);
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
  color: hsl(var(--status-danger));
}

@keyframes list-view-state-summary-spin {
  to { transform: rotate(360deg); }
}

@media (max-width: $bp-sm - 1) {
  .list-view-state-summary-card {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .list-view-state-summary-filters {
    width: 100%;
  }

  .list-view-state-summary-filter {
    max-width: 100%;
  }

  .list-view-state-summary-actions {
    width: 100%;
    justify-content: flex-end;
  }
}

@media (prefers-reduced-motion: reduce) {
  .list-view-state-summary-spinner {
    animation-duration: 0.01ms;
  }
}
</style>
