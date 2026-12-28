<script setup lang="ts">
import { computed } from 'vue'
import { AlertCircle, RotateCw } from 'lucide-vue-next'
import type { ListSummaryResponse } from '@/api/listSummary'
import { Button } from '@/components/ui/button'
import { formatSummaryMetricValue } from '@/composables/useListSummary'
import type { MobileSummaryMetricConfig } from './listFieldCatalog'

export type { MobileSummaryMetricConfig }

interface Props {
  summaryData: ListSummaryResponse | null
  loading: boolean
  error: string | null
  metrics: readonly MobileSummaryMetricConfig[]
  total: number
  unit?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  unit: '条',
})

const emit = defineEmits<{
  retry: []
}>()

interface ResolvedMetricTile {
  key: string
  label: string
  value: string
  warning: boolean
}

const displayTotal = computed(() => props.summaryData?.total ?? props.total)

const isHidden = computed(() =>
  !props.loading
  && (props.error === null || props.error === '')
  && (props.summaryData !== null ? props.summaryData.total === 0 : props.total === 0),
)

const isSkeletonState = computed(() => props.loading && props.summaryData === null && !isErrorState.value)
const isErrorState = computed(() => props.error !== null && props.error !== '')
const isRefreshing = computed(() => props.loading && props.summaryData !== null)

const skeletonTileCount = computed(() => Math.min(Math.max(props.metrics.length, 2), 3))

const visibleTiles = computed<ResolvedMetricTile[]>(() => {
  const data = props.summaryData
  if (data === null) return []

  const tiles: ResolvedMetricTile[] = []
  for (const config of props.metrics) {
    if (config.apiKey === '__total__') {
      const tileUnit = config.unit ?? props.unit
      tiles.push({
        key: `${config.apiKey}:${config.metric}`,
        label: config.label,
        value: `${displayTotal.value} ${tileUnit}`,
        warning: config.warnWhenPositive === true && displayTotal.value > 0,
      })
      continue
    }

    if (data.hidden_columns.includes(config.apiKey)) {
      continue
    }

    const stats = data.columns[config.apiKey]
    if (stats === undefined) {
      continue
    }

    let rawValue: number | null = null
    if (config.metric === 'empty_count') {
      rawValue = stats.empty_count
    } else if (config.metric === 'filled_count') {
      rawValue = stats.filled_count
    } else if (config.metric !== 'none') {
      rawValue = stats[config.metric]
    }

    const formatted = formatSummaryMetricValue(stats, config.metric, {
      compact: config.compact ?? stats.kind === 'currency',
      unit: config.unit,
    })

    tiles.push({
      key: `${config.apiKey}:${config.metric}`,
      label: config.label,
      value: formatted === '' ? '—' : formatted,
      warning: config.warnWhenPositive === true && rawValue !== null && rawValue > 0,
    })
  }
  return tiles
})
</script>

<template>
  <section
    v-if="!isHidden"
    class="mobile-summary-bar"
    :class="{ 'is-refreshing': isRefreshing }"
    data-testid="mobile-list-summary-bar"
    aria-label="当前筛选全部结果汇总"
  >
    <!-- Loading skeleton state (fixed compact height, zero CLS) -->
    <template v-if="isSkeletonState">
      <div class="mobile-summary-bar__top" aria-busy="true">
        <span class="mobile-summary-skeleton mobile-summary-skeleton--title" aria-hidden="true" />
        <span class="mobile-summary-skeleton mobile-summary-skeleton--count" aria-hidden="true" />
      </div>
      <div
        class="mobile-summary-bar__grid"
        :style="{ gridTemplateColumns: `repeat(${skeletonTileCount}, minmax(0, 1fr))` }"
        aria-hidden="true"
      >
        <div
          v-for="idx in skeletonTileCount"
          :key="idx"
          class="mobile-summary-bar__tile"
        >
          <span class="mobile-summary-skeleton mobile-summary-skeleton--label" />
          <span class="mobile-summary-skeleton mobile-summary-skeleton--value" />
        </div>
      </div>
    </template>

    <!-- Error state -->
    <div v-else-if="isErrorState" class="mobile-summary-bar__error" role="alert">
      <div class="mobile-summary-bar__error-copy">
        <AlertCircle class="mobile-summary-bar__error-icon" aria-hidden="true" />
        <span>汇总计算失败</span>
      </div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        class="mobile-summary-bar__retry-btn"
        data-testid="mobile-summary-retry"
        @click="emit('retry')"
      >
        <RotateCw class="mobile-summary-bar__retry-icon" aria-hidden="true" />
        重试
      </Button>
    </div>

    <!-- Normal data state -->
    <template v-else>
      <div class="mobile-summary-bar__top">
        <span class="mobile-summary-bar__heading">当前筛选全部结果汇总</span>
        <strong class="mobile-summary-bar__total">共 {{ displayTotal }} {{ unit }}</strong>
      </div>
      <div
        v-if="visibleTiles.length > 0"
        class="mobile-summary-bar__grid"
        :style="{ gridTemplateColumns: `repeat(${visibleTiles.length}, minmax(0, 1fr))` }"
      >
        <div
          v-for="tile in visibleTiles"
          :key="tile.key"
          class="mobile-summary-bar__tile"
        >
          <span class="mobile-summary-bar__label">{{ tile.label }}</span>
          <strong
            class="mobile-summary-bar__value"
            :class="{ 'is-warning': tile.warning }"
          >
            {{ tile.value }}
          </strong>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-summary-bar {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding: $space-3 $space-4;
  background: hsl(var(--card));
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-1);
  transition: opacity var(--duration-base) var(--ease-standard);

  &.is-refreshing {
    opacity: 0.72;
  }
}

.mobile-summary-bar__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  min-height: 20px;
}

.mobile-summary-bar__heading {
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mobile-summary-bar__total {
  flex-shrink: 0;
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: hsl(var(--brand));
  white-space: nowrap;
}

.mobile-summary-bar__grid {
  display: grid;
  gap: $space-2;
  padding-top: $space-2;
  border-top: 1px solid var(--hairline);
}

.mobile-summary-bar__tile {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.mobile-summary-bar__label {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mobile-summary-bar__value {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: hsl(var(--foreground));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;

  &.is-warning {
    color: hsl(var(--status-warning));
  }
}

.mobile-summary-bar__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: $space-2;
  min-height: 44px;
}

.mobile-summary-bar__error-copy {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
  font-size: var(--font-size-control-sm);
  color: hsl(var(--muted-foreground));
}

.mobile-summary-bar__error-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
  flex-shrink: 0;
  color: hsl(var(--destructive));
}

.mobile-summary-bar__retry-btn {
  height: var(--control-h-sm);
  padding: 0 $space-2;
  gap: $space-1;
  flex-shrink: 0;
  font-size: var(--font-size-caption);
}

.mobile-summary-bar__retry-icon {
  width: 12px;
  height: 12px;
}

.mobile-summary-skeleton {
  display: block;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  animation: mobile-summary-pulse 1.5s var(--ease-standard) infinite;

  &--title {
    width: 128px;
    height: 14px;
  }

  &--count {
    width: 64px;
    height: 16px;
  }

  &--label {
    width: 56px;
    height: 12px;
  }

  &--value {
    width: 78px;
    height: 18px;
    margin-top: 2px;
  }
}

@keyframes mobile-summary-pulse {
  0%,
  100% {
    opacity: 0.9;
  }
  50% {
    opacity: 0.45;
  }
}

@media (prefers-reduced-motion: reduce) {
  .mobile-summary-skeleton {
    animation: none;
  }
}
</style>
