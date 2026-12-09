<script setup lang="ts">
import { computed } from 'vue'
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle
} from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import RefreshProgressBar from './RefreshProgressBar.vue'

type MetricTone = 'positive' | 'negative' | 'neutral'

interface Props {
  title?: string
  value?: string | number | null
  description?: string
  footer?: string
  subfooter?: string
  badge?: string
  tone?: MetricTone
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  title: '',
  value: null,
  description: '',
  footer: '',
  subfooter: '',
  badge: '',
  tone: 'neutral',
  loading: false
})

const hasValue = computed<boolean>(() => props.value !== null && props.value !== undefined && props.value !== '')
const isInitialLoading = computed<boolean>(() => props.loading && !hasValue.value)
const isRefreshing = computed<boolean>(() => props.loading && hasValue.value)
</script>

<template>
  <Card class="metric-card" :data-trend="tone" :aria-busy="loading ? 'true' : undefined">
    <RefreshProgressBar :active="isRefreshing" :label="title ? `正在刷新${title}…` : '正在刷新指标…'" />
    <CardHeader class="metric-card__header">
      <div class="metric-card__topline">
        <span v-if="isInitialLoading && !title" class="metric-card__skeleton metric-card__skeleton--label animate-pulse" aria-hidden="true"></span>
        <CardDescription v-else class="metric-card__label">{{ title }}</CardDescription>
        <Badge v-if="badge && !isInitialLoading" variant="outline" class="metric-card__badge">
          {{ badge }}
        </Badge>
      </div>

      <CardTitle class="metric-card__value">
        <span v-if="isInitialLoading" class="metric-card__skeleton metric-card__skeleton--value animate-pulse"></span>
        <slot v-else name="value">{{ value ?? '-' }}</slot>
      </CardTitle>

      <div class="metric-card__description">
        <span v-if="isInitialLoading" class="metric-card__skeleton animate-pulse"></span>
        <slot v-else name="description">
          <span v-if="description">{{ description }}</span>
        </slot>
      </div>
    </CardHeader>

    <div v-if="!isInitialLoading && $slots['viz']" class="metric-card__viz">
      <slot name="viz" />
    </div>

    <CardFooter class="metric-card__footer">
      <div class="metric-card__footer-inner">
        <span v-if="isInitialLoading" class="metric-card__skeleton metric-card__skeleton--short animate-pulse"></span>
        <slot v-else name="footer">
          <strong v-if="footer" class="metric-card__footer-title">{{ footer }}</strong>
        </slot>

        <slot v-if="!isInitialLoading" name="subfooter">
          <span v-if="subfooter" class="metric-card__footer-note">{{ subfooter }}</span>
        </slot>
      </div>
    </CardFooter>
  </Card>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.metric-card {
  position: relative;
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  background: hsl(var(--card));
  box-shadow: var(--shadow-1);
  transition: box-shadow var(--duration-base) var(--ease-standard);
}

.metric-card:hover {
  box-shadow: var(--shadow-2);
}

.metric-card[data-trend='positive'] {
  --metric-tone: var(--status-success);
  --metric-tone-indicator: var(--status-success-indicator);
}

.metric-card[data-trend='negative'] {
  --metric-tone: var(--status-danger);
  --metric-tone-indicator: var(--status-danger-indicator);
}

.metric-card__header {
  position: relative;
  gap: $space-2;
  min-height: 84px;
  padding: $space-4 $space-4 $space-2;
}

.metric-card__topline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 24px;
  gap: $space-3;
}

.metric-card__label {
  min-width: 0;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1.4;
}

.metric-card__badge {
  flex: 0 0 auto;
  max-width: 48%;
  height: 24px;
  padding: 0 $space-2;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  border-color: hsl(var(--foreground) / 0.12);
  border-radius: 9999px;
  color: hsl(var(--card-foreground));
  background: hsl(var(--background) / 0.72);
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 22px;
  box-shadow: none;
}

// 语气文字按 token-values 约定混入前景，不直接用状态基色
.metric-card:is([data-trend='positive'], [data-trend='negative']) .metric-card__badge {
  color: color-mix(in srgb, hsl(var(--metric-tone)) var(--status-fg-mix), hsl(var(--foreground)));
  background: color-mix(in srgb, hsl(var(--metric-tone)) var(--status-bg-mix), transparent);
  border-color: color-mix(in srgb, hsl(var(--metric-tone-indicator)) var(--status-border-mix), transparent);
}

.metric-card__value {
  min-width: 0;
  color: hsl(var(--foreground));
  font-family: var(--font-sans);
  font-size: var(--font-size-kpi);
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  line-height: var(--line-height-kpi);
  letter-spacing: -0.04em;
  word-break: break-word;
}

.metric-card__description {
  display: flex;
  align-items: center;
  min-width: 0;
  min-height: 20px;
  color: hsl(var(--card-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.4;
}

.metric-card__viz {
  position: relative;
  padding: 0 $space-4 $space-3;
}

.metric-card__footer {
  position: relative;
  align-items: flex-start;
  padding: 0 $space-4 $space-4;
}

.metric-card__footer-inner {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 3px;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 1.45;
}

.metric-card__footer-title {
  min-width: 0;
  color: hsl(var(--foreground));
  font-weight: 600;
}

.metric-card__footer-note {
  min-width: 0;
  color: hsl(var(--muted-foreground));
}

.metric-card__skeleton {
  display: block;
  width: 72%;
  height: 12px;
  background: hsl(var(--muted));
  border-radius: var(--radius-sm);
}

.metric-card__skeleton--value {
  width: 48%;
  height: 34px;
}

.metric-card__skeleton--short {
  width: 46%;
}

.metric-card__skeleton--label {
  width: 38%;
  height: 14px;
}

@media (max-width: $bp-sm - 1) {
  .metric-card {
    border: none;
    border-radius: var(--mobile-card-radius);
    background: hsl(var(--card));
    box-shadow: var(--mobile-card-shadow);
  }

  .metric-card__header {
    min-height: 80px;
    padding: $space-3 $space-3 $space-2;
  }

  .metric-card__value {
    font-size: var(--font-size-title);
  }

  .metric-card__viz {
    padding: 0 $space-3 $space-2;
  }

  .metric-card__footer {
    padding: $space-2 $space-3 $space-3;
  }
}
</style>
