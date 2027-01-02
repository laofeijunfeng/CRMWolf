<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, RotateCw } from 'lucide-vue-next'
import type { ColumnSummaryStats, ListSummaryResponse } from '@/api/listSummary'
import type { SummaryMetric } from '@/api/viewPreference'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  formatSummaryMetricValue,
  getAvailableSummaryMetrics,
  SUMMARY_METRIC_LABELS,
  SUMMARY_METRIC_PREFIXES,
} from '@/composables/useListSummary'
import type { DataTableColumn, DataTableColumnSummary } from './listFieldCatalog'

interface Props {
  columns: readonly DataTableColumn[]
  selectable: boolean
  hasDesktopRowActions: boolean
  showLeftShadow: boolean
  showRightShadow: boolean
  isOverflowing?: boolean | undefined
  getFixedOffset: (col: DataTableColumn) => string | undefined
  summaryData: ListSummaryResponse | null
  loading: boolean
  error: string | null
  summaryPreferences: Record<string, SummaryMetric>
  total: number
  unit?: string | undefined
  selectedRows?: readonly Record<string, unknown>[] | undefined
}

const props = withDefaults(defineProps<Props>(), {
  isOverflowing: false,
  unit: '条',
  selectedRows: () => [],
})

const emit = defineEmits<{
  'select-metric': [columnKey: string, metric: SummaryMetric]
  retry: []
}>()

const openPopoverKey = ref<string | null>(null)

const isErrorState = computed(() => props.error !== null && props.error !== '')
const isSkeletonState = computed(() => props.loading && props.summaryData === null && !isErrorState.value)
const isRefreshing = computed(() => props.loading && props.summaryData !== null)
const displayTotal = computed(() => props.summaryData?.total ?? props.total)
const selectedRowCount = computed(() => props.selectedRows?.length ?? 0)
const isSelectionMode = computed(() => selectedRowCount.value > 0)

function extractSelectedCellValue(row: Record<string, unknown>, col: DataTableColumn, summary: DataTableColumnSummary): unknown {
  if (row[col.key] !== undefined) return row[col.key]
  if (summary.apiKey !== col.key && row[summary.apiKey] !== undefined) return row[summary.apiKey]
  return null
}

function computeSelectedColumnStats(
  rows: readonly Record<string, unknown>[],
  col: DataTableColumn,
  summary: DataTableColumnSummary,
): ColumnSummaryStats {
  const kind = summary.kind
  if (kind === 'currency' || kind === 'number' || kind === 'percent') {
    let sum = 0
    let min = Number.POSITIVE_INFINITY
    let max = Number.NEGATIVE_INFINITY
    let filled = 0
    let empty = 0
    for (const row of rows) {
      const raw = extractSelectedCellValue(row, col, summary)
      const num =
        typeof raw === 'number'
          ? raw
          : typeof raw === 'string' && raw.trim() !== ''
            ? Number(raw)
            : Number.NaN
      if (Number.isFinite(num)) {
        sum += num
        if (num < min) min = num
        if (num > max) max = num
        filled += 1
      } else {
        empty += 1
      }
    }
    return {
      kind,
      sum: filled > 0 ? sum : null,
      avg: filled > 0 ? sum / filled : null,
      max: filled > 0 ? max : null,
      min: filled > 0 ? min : null,
      empty_count: empty,
      filled_count: filled,
    }
  }
  let filled = 0
  let empty = 0
  for (const row of rows) {
    const raw = extractSelectedCellValue(row, col, summary)
    const hasValue = raw !== null && raw !== undefined && String(raw).trim() !== ''
    if (hasValue) filled += 1
    else empty += 1
  }
  return {
    kind,
    sum: null,
    avg: null,
    max: null,
    min: null,
    empty_count: empty,
    filled_count: filled,
  }
}
const errorColspan = computed(() => Math.max(props.columns.length, 1))
const errorStickyLeft = computed(() => (props.selectable ? '40px' : '0px'))

/** 未填 / 已填数的是记录条数，跟列表自己的量词走；列单位（如「人」）只用于数值 */
function metricUnit(metric: SummaryMetric, summary: DataTableColumnSummary): string | undefined {
  return metric === 'empty_count' || metric === 'filled_count' ? props.unit : summary.unit
}

function handlePopoverOpenChange(columnKey: string, open: boolean): void {
  if (open) {
    openPopoverKey.value = columnKey
    return
  }
  if (openPopoverKey.value === columnKey) {
    openPopoverKey.value = null
  }
}

function handleSelectMetric(columnKey: string, metric: SummaryMetric): void {
  openPopoverKey.value = null
  emit('select-metric', columnKey, metric)
}

interface ResolvedMetricOption {
  metric: SummaryMetric
  label: string
  formattedValue: string
}

interface ResolvedSummaryColumn {
  col: DataTableColumn
  index: number
  summary: DataTableColumnSummary | undefined
  stats: ColumnSummaryStats | null
  selectedStats: ColumnSummaryStats | null
  activeMetric: SummaryMetric
  activePrefix: string
  activeFormattedValue: string
  selectedFormattedValue: string
  currencyHighlight: boolean
  selectionHighlight: boolean
  warningHighlight: boolean
  options: ResolvedMetricOption[]
}

const resolvedColumns = computed<ResolvedSummaryColumn[]>(() =>
  props.columns.map((col, index) => {
    const summary = col.summary
    const isHiddenByPerm =
      summary !== undefined
      && props.summaryData !== null
      && props.summaryData.hidden_columns.includes(summary.apiKey)
    const stats =
      summary !== undefined && props.summaryData !== null && !isHiddenByPerm
        ? (props.summaryData.columns[summary.apiKey] ?? null)
        : null

    if (summary === undefined || stats === null) {
      return {
        col,
        index,
        summary,
        stats: null,
        selectedStats: null,
        activeMetric: 'none',
        activePrefix: '',
        activeFormattedValue: '',
        selectedFormattedValue: '',
        currencyHighlight: false,
        selectionHighlight: false,
        warningHighlight: false,
        options: [],
      }
    }

    const selectedStats = isSelectionMode.value
      ? computeSelectedColumnStats(props.selectedRows, col, summary)
      : null

    const activeMetric =
      props.summaryPreferences[col.key]
      ?? props.summaryPreferences[summary.apiKey]
      ?? summary.defaultMetric

    const effectiveStats = selectedStats ?? stats
    const activeRawValue: number | null =
      activeMetric === 'none'
        ? null
        : activeMetric === 'empty_count'
          ? effectiveStats.empty_count
          : activeMetric === 'filled_count'
            ? effectiveStats.filled_count
            : effectiveStats[activeMetric]
    const hasNonZeroValue = activeRawValue !== null && activeRawValue !== 0

    const currencyHighlight =
      summary.kind === 'currency'
      && activeMetric !== 'none'
      && activeMetric !== 'empty_count'
      && activeMetric !== 'filled_count'
      && hasNonZeroValue

    const selectionHighlight = isSelectionMode.value && activeMetric !== 'none' && hasNonZeroValue

    const warningHighlight =
      activeMetric === 'empty_count'
      && effectiveStats.empty_count > 0
      && summary.warnWhenEmpty !== false

    const options = getAvailableSummaryMetrics(stats.kind)
      .filter((metric) => metric !== 'none')
      .map((metric) => ({
        metric,
        label: SUMMARY_METRIC_LABELS[metric],
        formattedValue: formatSummaryMetricValue(stats, metric, { unit: metricUnit(metric, summary) }),
      }))

    return {
      col,
      index,
      summary,
      stats,
      selectedStats,
      activeMetric,
      activePrefix: SUMMARY_METRIC_PREFIXES[activeMetric],
      activeFormattedValue: formatSummaryMetricValue(stats, activeMetric, { unit: metricUnit(activeMetric, summary) }),
      selectedFormattedValue: selectedStats
        ? formatSummaryMetricValue(selectedStats, activeMetric, { unit: metricUnit(activeMetric, summary) })
        : '',
      currencyHighlight,
      selectionHighlight,
      warningHighlight,
      options,
    }
  }),
)

function getAlignClass(align?: 'left' | 'center' | 'right'): string {
  switch (align) {
    case 'center':
      return 'text-center'
    case 'right':
      return 'text-right'
    default:
      return 'text-left'
  }
}

function getPopoverAlign(align?: 'left' | 'center' | 'right'): 'start' | 'center' | 'end' {
  switch (align) {
    case 'right':
      return 'end'
    case 'left':
      return 'start'
    default:
      return 'center'
  }
}

function getCellClasses(col: DataTableColumn, index: number): string[] {
  const classes = [getAlignClass(col.align)]
  if (index === 0) {
    classes.push('data-table-summary-cell--first', 'fixed-left')
    if (props.selectable) classes.push('!pl-space-2')
    if (props.showLeftShadow) classes.push('has-shadow')
    else if (props.isOverflowing) classes.push('is-overflow-edge')
    return classes
  }
  if (col.fixed === 'left') {
    classes.push('fixed-left')
    if (props.showLeftShadow) classes.push('has-shadow')
    else if (props.isOverflowing) classes.push('is-overflow-edge')
  } else if (col.fixed === 'right') {
    classes.push('fixed-right')
    if (props.showRightShadow) classes.push('has-shadow')
  }
  return classes
}

function getCellStyle(col: DataTableColumn, index: number): Record<string, string | number> {
  if (index === 0) {
    const offset = props.getFixedOffset(col)
    return {
      position: 'sticky',
      left: offset !== undefined && offset !== '' ? offset : (props.selectable ? '40px' : '0px'),
      zIndex: 32,
    }
  }
  if (col.fixed === 'left') {
    const offset = props.getFixedOffset(col)
    if (offset !== undefined && offset !== '') {
      return {
        position: 'sticky',
        left: offset,
        zIndex: 32,
      }
    }
  }
  if (col.fixed === 'right') {
    const offset = props.getFixedOffset(col)
    if (offset !== undefined && offset !== '') {
      return {
        position: 'sticky',
        right: offset,
        zIndex: 32,
      }
    }
  }
  return {}
}
</script>

<template>
  <tfoot
    class="data-table-summary-footer"
    :class="{ 'is-refreshing': isRefreshing, 'is-selection-mode': isSelectionMode }"
    data-testid="data-table-summary-row"
  >
    <!-- Loading skeleton state (zero CLS, fixed 44px height) -->
    <tr v-if="isSkeletonState" class="data-table-summary-tr" aria-busy="true">
      <td
        v-if="selectable"
        class="data-table-summary-cell data-table-summary-selection-cell !w-[40px] !min-w-[40px] !max-w-[40px] !pl-space-4 !pr-space-1"
        aria-hidden="true"
      />
      <td
        v-for="(col, index) in columns"
        :key="col.key"
        class="data-table-summary-cell"
        :class="getCellClasses(col, index)"
        :style="getCellStyle(col, index)"
      >
        <div
          v-if="index === 0"
          class="summary-skeleton summary-skeleton--label"
          aria-hidden="true"
        />
        <div
          v-else-if="col.summary !== undefined"
          class="summary-skeleton summary-skeleton--value"
          :class="{
            'summary-skeleton--right': col.align === 'right',
            'summary-skeleton--center': col.align === 'center',
          }"
          aria-hidden="true"
        />
        <span v-else class="summary-dash" aria-hidden="true">—</span>
      </td>
      <td
        v-if="hasDesktopRowActions"
        class="data-table-summary-cell data-table-summary-actions-cell"
        :class="{ 'has-shadow': showRightShadow }"
        aria-hidden="true"
      />
    </tr>

    <!-- Error state -->
    <tr v-else-if="isErrorState" class="data-table-summary-tr" role="alert">
      <td
        v-if="selectable"
        class="data-table-summary-cell data-table-summary-selection-cell !w-[40px] !min-w-[40px] !max-w-[40px] !pl-space-4 !pr-space-1"
        aria-hidden="true"
      />
      <td
        :colspan="errorColspan"
        class="data-table-summary-cell data-table-summary-cell--error"
        :class="{ '!pl-space-2': selectable }"
      >
        <div class="summary-error-banner" :style="{ left: errorStickyLeft }">
          <AlertCircle class="summary-error-icon" aria-hidden="true" />
          <span class="summary-error-text">汇总计算失败</span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            class="summary-retry-btn"
            data-testid="data-table-summary-retry"
            @click="emit('retry')"
          >
            <RotateCw class="summary-retry-icon" aria-hidden="true" />
            重试
          </Button>
        </div>
      </td>
      <td
        v-if="hasDesktopRowActions"
        class="data-table-summary-cell data-table-summary-actions-cell"
        :class="{ 'has-shadow': showRightShadow }"
        aria-hidden="true"
      />
    </tr>

    <!-- Normal data state -->
    <tr v-else class="data-table-summary-tr">
      <td
        v-if="selectable"
        class="data-table-summary-cell data-table-summary-selection-cell !w-[40px] !min-w-[40px] !max-w-[40px] !pl-space-4 !pr-space-1"
        aria-hidden="true"
      />
      <td
        v-for="item in resolvedColumns"
        :key="item.col.key"
        class="data-table-summary-cell"
        :class="getCellClasses(item.col, item.index)"
        :style="getCellStyle(item.col, item.index)"
      >
        <!-- First visible column: dataset scope badge / selected subtotal badge (4A) -->
        <div v-if="item.index === 0" class="summary-first-cell">
          <template v-if="isSelectionMode">
            <span
              class="inline-flex h-control-xs items-center rounded-pill bg-brand/15 px-space-2 text-caption font-semibold tabular-nums text-brand"
              data-testid="data-table-selected-subtotal-badge"
            >
              已选小计
            </span>
            <span class="summary-page-hint">
              · 全量 {{ displayTotal }} {{ unit }}
            </span>
          </template>
          <template v-else>
            <span class="summary-brand-dot" aria-hidden="true" />
            <strong class="summary-total-label">全部 {{ displayTotal }} {{ unit }}汇总</strong>
          </template>
        </div>

        <!-- Subsequent columns -->
        <template v-else>
          <span
            v-if="item.summary === undefined || item.stats === null"
            class="summary-dash"
            aria-hidden="true"
          >—</span>

          <Popover
            v-else
            :open="openPopoverKey === item.col.key"
            @update:open="handlePopoverOpenChange(item.col.key, $event)"
          >
            <TooltipProvider
              v-if="isSelectionMode && item.activeMetric !== 'none'"
              :delay-duration="150"
            >
              <Tooltip>
                <TooltipTrigger as-child>
                  <PopoverTrigger as-child>
                    <button
                      type="button"
                      class="summary-metric-trigger"
                      :class="{
                        '!text-brand': item.selectionHighlight && !item.warningHighlight,
                        'summary-metric-trigger--currency': item.currencyHighlight,
                        'summary-metric-trigger--warning': item.warningHighlight,
                        'is-open': openPopoverKey === item.col.key,
                      }"
                      :data-testid="`summary-cell-${item.col.key}`"
                      :aria-label="`${item.col.title}已选小计与全量对照`"
                    >
                      <span class="summary-metric-prefix" :class="{ '!text-brand/85': item.selectionHighlight && !item.warningHighlight }">{{ item.activePrefix }}</span>
                      <span class="summary-metric-value !font-semibold" :class="{ '!text-brand': item.selectionHighlight && !item.warningHighlight }">{{ item.selectedFormattedValue }}</span>
                      <ChevronDown class="summary-metric-chevron" aria-hidden="true" />
                    </button>
                  </PopoverTrigger>
                </TooltipTrigger>
                <TooltipContent side="top" class="flex flex-col gap-0.5 tabular-nums">
                  <div>已选 {{ selectedRowCount }} {{ unit }}（{{ item.activePrefix }}）：{{ item.selectedFormattedValue }}</div>
                  <div>全量 {{ displayTotal }} {{ unit }}（{{ item.activePrefix }}）：{{ item.activeFormattedValue }}</div>
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <PopoverTrigger v-else as-child>
              <button
                type="button"
                class="summary-metric-trigger"
                :class="{
                  'summary-metric-trigger--none': item.activeMetric === 'none',
                  'summary-metric-trigger--currency': item.currencyHighlight,
                  'summary-metric-trigger--warning': item.warningHighlight,
                  'is-open': openPopoverKey === item.col.key,
                }"
                :data-testid="`summary-cell-${item.col.key}`"
                :aria-label="`${item.col.title}汇总设置`"
              >
                <template v-if="item.activeMetric === 'none'">
                  <span class="summary-metric-none-dash">—</span>
                  <ChevronDown
                    class="summary-metric-chevron summary-metric-chevron--subtle"
                    aria-hidden="true"
                  />
                </template>
                <template v-else>
                  <span class="summary-metric-prefix">{{ item.activePrefix }}</span>
                  <span class="summary-metric-value">{{ item.activeFormattedValue }}</span>
                  <ChevronDown class="summary-metric-chevron" aria-hidden="true" />
                </template>
              </button>
            </PopoverTrigger>
            <PopoverContent
              side="top"
              :align="getPopoverAlign(item.col.align)"
              :side-offset="8"
              class="data-table-summary-popover"
              :data-testid="`summary-popover-${item.col.key}`"
            >
              <div class="summary-popover-header">
                {{ item.col.title }} · 全量统计方式
              </div>
              <div class="summary-popover-list" role="menu">
                <button
                  v-for="option in item.options"
                  :key="option.metric"
                  type="button"
                  role="menuitemradio"
                  :aria-checked="item.activeMetric === option.metric"
                  class="summary-popover-option"
                  :class="{ 'is-active': item.activeMetric === option.metric }"
                  :data-testid="`summary-option-${item.col.key}-${option.metric}`"
                  @click="handleSelectMetric(item.col.key, option.metric)"
                >
                  <span class="summary-popover-option-label">{{ option.label }}</span>
                  <span class="summary-popover-option-value">{{ option.formattedValue }}</span>
                </button>
              </div>
              <div class="summary-popover-divider" role="separator" />
              <button
                type="button"
                role="menuitemradio"
                :aria-checked="item.activeMetric === 'none'"
                class="summary-popover-option summary-popover-option--none"
                :class="{ 'is-active': item.activeMetric === 'none' }"
                :data-testid="`summary-option-${item.col.key}-none`"
                @click="handleSelectMetric(item.col.key, 'none')"
              >
                <span class="summary-popover-option-label">{{ SUMMARY_METRIC_LABELS.none }}</span>
              </button>
            </PopoverContent>
          </Popover>
        </template>
      </td>
      <td
        v-if="hasDesktopRowActions"
        class="data-table-summary-cell data-table-summary-actions-cell"
        :class="{ 'has-shadow': showRightShadow }"
        aria-hidden="true"
      />
    </tr>
  </tfoot>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

:global(.data-table-summary-popover) {
  width: 248px;
  max-width: calc(100vw - 2rem);
  padding: $space-1;
  background: hsl(var(--popover));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-2);
}

.data-table-summary-footer {
  transition: opacity var(--duration-base) var(--ease-standard);
  &.is-refreshing {
    opacity: 0.72;
  }

  &.is-selection-mode {
    .data-table-summary-cell, .data-table-summary-cell.fixed-left, .data-table-summary-cell.fixed-right,
    .data-table-summary-selection-cell, .data-table-summary-actions-cell {
      background: color-mix(in srgb, hsl(var(--brand)) 6%, hsl(var(--card)));
      border-color: color-mix(in srgb, hsl(var(--brand)) 28%, var(--hairline));
    }
  }
}

.data-table-summary-tr {
  height: 44px;
}

.data-table-summary-cell {
  height: 44px;
  padding: 0 6px;
  vertical-align: middle;
  white-space: nowrap;
  background: hsl(var(--card));
  color: hsl(var(--foreground));
  font-size: var(--font-size-control-sm);
  border-top: 1px solid var(--hairline);
  border-bottom: 1px solid var(--hairline);
  box-shadow: 0 -4px 12px color-mix(in srgb, hsl(var(--foreground)) 4%, transparent);

  &:first-child {
    padding-left: $space-4;
    padding-right: $space-4;
    border-left: 1px solid var(--hairline);
    border-top-left-radius: var(--radius-lg);
    border-bottom-left-radius: var(--radius-lg);
  }

  &:last-child {
    padding-left: $space-4;
    padding-right: $space-4;
    border-right: 1px solid var(--hairline);
    border-top-right-radius: var(--radius-lg);
    border-bottom-right-radius: var(--radius-lg);
  }
  &.text-center {
    text-align: center;
  }

  &.text-right {
    text-align: right;
  }

  &.fixed-left,
  &.fixed-right {
    background: hsl(var(--card));
  }

  &.fixed-left.is-overflow-edge { box-shadow: 0 -4px 12px color-mix(in srgb, hsl(var(--foreground)) 4%, transparent), 1px 0 0 var(--hairline); }
  &.fixed-left.has-shadow { box-shadow: 0 -4px 12px color-mix(in srgb, hsl(var(--foreground)) 4%, transparent), 1px 0 0 hsl(var(--border)), 10px 0 16px -6px hsl(var(--foreground) / 0.12); }
  &.fixed-right.has-shadow { box-shadow: 0 -4px 12px color-mix(in srgb, hsl(var(--foreground)) 4%, transparent), -1px 0 0 hsl(var(--border)), -10px 0 16px -6px hsl(var(--foreground) / 0.12); }
}

.data-table-summary-selection-cell {
  position: sticky;
  left: 0;
  z-index: 32;
  width: 40px;
  min-width: 40px;
  padding-left: $space-4;
  padding-right: $space-1;
}

.data-table-summary-actions-cell {
  position: sticky;
  right: 0;
  z-index: 32;
  width: var(--data-table-actions-width);
  min-width: var(--data-table-actions-width);
  max-width: var(--data-table-actions-width);
  text-align: right;
  background: hsl(var(--card));

  &.has-shadow { box-shadow: 0 -4px 12px color-mix(in srgb, hsl(var(--foreground)) 4%, transparent), -1px 0 0 hsl(var(--border)), -10px 0 16px -6px hsl(var(--foreground) / 0.12); }
}

.data-table-summary-cell--error {
  text-align: left;
  overflow: visible;
}

.summary-first-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
  font-variant-numeric: tabular-nums;
}

.summary-brand-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-pill);
  background: hsl(var(--brand));
  flex-shrink: 0;
}

.summary-total-label {
  font-size: var(--font-size-control-sm);
  font-weight: 600;
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
}

.summary-page-hint {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.summary-dash {
  color: hsl(var(--muted-foreground));
  opacity: 0.55;
  user-select: none;
}


.summary-metric-trigger {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  max-width: 100%;
  height: var(--control-h-sm);
  padding: 0 6px;
  overflow: hidden;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: hsl(var(--foreground));
  font-size: var(--font-size-control-sm);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);

  &:hover,
  &.is-open {
    background: var(--wash-hover);
    border-color: var(--hairline);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }

  &--currency {
    background: color-mix(in srgb, hsl(var(--brand)) 10%, transparent);
    border-color: color-mix(in srgb, hsl(var(--brand)) 20%, transparent);
    color: hsl(var(--brand));

    .summary-metric-prefix {
      color: hsl(var(--brand));
      opacity: 0.85;
    }

    .summary-metric-value {
      color: hsl(var(--brand));
      font-weight: 600;
    }

    .summary-metric-chevron {
      color: hsl(var(--brand));
    }

    &:hover,
    &.is-open {
      background: color-mix(in srgb, hsl(var(--brand)) 15%, transparent);
      border-color: color-mix(in srgb, hsl(var(--brand)) 30%, transparent);
    }
  }

  &--warning {
    .summary-metric-prefix,
    .summary-metric-value {
      color: hsl(var(--status-warning));
      font-weight: 600;
    }

    .summary-metric-chevron {
      color: hsl(var(--status-warning));
    }
  }

  &--none {
    color: hsl(var(--muted-foreground));

    .summary-metric-chevron--subtle {
      opacity: 0;
      transition: opacity var(--duration-base) var(--ease-standard);
    }

    &:hover .summary-metric-chevron--subtle,
    &:focus-visible .summary-metric-chevron--subtle,
    &.is-open .summary-metric-chevron--subtle {
      opacity: 0.8;
    }
  }
}

.summary-metric-prefix {
  flex-shrink: 0;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}

.summary-metric-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--font-size-control-sm);
  font-weight: 600;
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
}

.summary-metric-none-dash {
  color: hsl(var(--muted-foreground));
  opacity: 0.6;
}

.summary-metric-chevron {
  width: 12px;
  height: 12px;
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
  opacity: 0.75;
}

.summary-popover-header {
  padding: 6px $space-2;
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
  border-bottom: 1px solid var(--hairline);
  margin-bottom: $space-1;
}

.summary-popover-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.summary-popover-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-3;
  width: 100%;
  min-height: 32px;
  padding: 6px $space-2;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: hsl(var(--foreground));
  font-size: var(--font-size-control-sm);
  text-align: left;
  cursor: pointer;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: -2px;
  }

  &.is-active {
    background: color-mix(in srgb, hsl(var(--brand)) 10%, transparent);
    color: hsl(var(--brand));
    font-weight: 600;

    .summary-popover-option-value {
      color: hsl(var(--brand));
    }
  }

  &--none {
    color: hsl(var(--muted-foreground));
  }
}

.summary-popover-option-label {
  flex-shrink: 0;
}

.summary-popover-option-value {
  margin-left: auto;
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  font-weight: 500;
}

.summary-popover-divider {
  height: 1px;
  margin: $space-1 0;
  background: var(--hairline);
}

.summary-error-banner {
  position: sticky;
  display: inline-flex;
  align-items: center;
  gap: $space-2;
}

.summary-error-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
  color: hsl(var(--destructive));
}

.summary-error-text {
  font-size: var(--font-size-control-sm);
  color: hsl(var(--muted-foreground));
}

.summary-retry-btn {
  height: var(--control-h-sm);
  padding: 0 $space-2;
  gap: $space-1;
  font-size: var(--font-size-caption);
}

.summary-retry-icon {
  width: 12px;
  height: 12px;
}

.summary-skeleton {
  height: 16px;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  animation: summary-pulse 1.5s var(--ease-standard) infinite;

  &--label {
    width: 136px;
  }

  &--value {
    width: 76px;
  }

  &--right {
    margin-left: auto;
  }

  &--center {
    margin-inline: auto;
  }
}

@keyframes summary-pulse {
  0%,
  100% {
    opacity: 0.9;
  }
  50% {
    opacity: 0.45;
  }
}

@media (prefers-reduced-motion: reduce) {
  .summary-skeleton {
    animation: none;
  }
}

@media (max-width: $bp-sm - 1) {
  .data-table-summary-actions-cell {
    display: none;
  }
}
</style>
