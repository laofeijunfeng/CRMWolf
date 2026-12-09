<script setup lang="ts">
import type { VNode } from 'vue'
import { Skeleton } from '@/components/ui/skeleton'
import RefreshProgressBar from '../RefreshProgressBar.vue'

export type ChartPageState = 'loading' | 'error' | 'empty' | 'ready'

withDefaults(defineProps<{
  state: ChartPageState
  ariaLabel?: string | undefined
  refreshing?: boolean
  loadingLabel?: string
}>(), {
  ariaLabel: undefined,
  refreshing: false,
  loadingLabel: '正在加载图表…',
})

defineSlots<{
  loading?: (props: { state: ChartPageState }) => VNode[]
  error?: (props: { state: ChartPageState }) => VNode[]
  empty?: (props: { state: ChartPageState }) => VNode[]
  summary?: () => VNode[]
  refreshing?: () => VNode[]
  'inline-error'?: () => VNode[]
  ready?: () => VNode[]
  default?: () => VNode[]
  overlays?: () => VNode[]
}>()
</script>

<template>
  <section class="chart-page-shell" :aria-label="ariaLabel">
    <slot v-if="state === 'loading'" name="loading" :state="state">
      <div class="chart-page-shell__skeleton" role="status" :aria-label="loadingLabel">
        <div class="chart-page-shell__skeleton-heading">
          <Skeleton class="h-6 w-44" />
        </div>
        <div class="chart-page-shell__skeleton-grid">
          <div v-for="i in 4" :key="i" class="chart-page-shell__skeleton-card">
            <Skeleton class="h-4 w-28" />
            <Skeleton class="h-44 w-full" />
          </div>
        </div>
      </div>
    </slot>
    <slot v-else-if="state === 'error'" name="error" :state="state" />
    <slot v-else-if="state === 'empty'" name="empty" :state="state" />
    <template v-else>
      <RefreshProgressBar :active="Boolean(refreshing)" label="正在刷新图表…" />
      <slot name="summary" />
      <slot name="refreshing" />
      <slot name="inline-error" />
      <slot name="ready"><slot /></slot>
    </template>
    <slot name="overlays" />
  </section>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.chart-page-shell {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  gap: $space-3;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  padding: $space-3;
}

.chart-page-shell__skeleton {
  display: flex;
  flex-direction: column;
  gap: $space-3;
}

.chart-page-shell__skeleton-heading {
  display: flex;
  align-items: center;
}

.chart-page-shell__skeleton-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-3;
}

.chart-page-shell__skeleton-card {
  display: flex;
  flex-direction: column;
  gap: $space-3;
  padding: $space-4;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-lg);
  background: hsl(var(--card));
}

@media (max-width: $bp-md - 1) {
  .chart-page-shell__skeleton-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
