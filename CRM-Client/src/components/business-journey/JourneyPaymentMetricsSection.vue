<script setup lang="ts">
import { computed } from 'vue'
import { AmountText } from '@/components/crmwolf'
import { Progress } from '@/components/ui/progress'
import { resolveJourneyPaymentMetrics, type JourneyPaymentMetricsSource } from './businessJourneyMetrics'

interface Props {
  source: JourneyPaymentMetricsSource
  /** 无障碍标签前缀，通常是旅程名称。 */
  labelPrefix?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  labelPrefix: undefined,
})

const metrics = computed(() => resolveJourneyPaymentMetrics(props.source))
const progressLabel = computed<string>(() => `${props.labelPrefix ?? ''} 回款进度`.trim())
</script>

<template>
  <div
    class="journey-payment-metrics"
    role="group"
    :aria-label="progressLabel"
    data-testid="journey-payment-metrics"
  >
    <div class="journey-payment-metrics__cells">
      <div class="journey-payment-metrics__cell">
        <span class="journey-payment-metrics__label">合同金额</span>
        <AmountText :value="metrics.contractAmount" />
      </div>
      <div class="journey-payment-metrics__cell">
        <span class="journey-payment-metrics__label">待回款金额</span>
        <AmountText :value="metrics.remainingAmount" />
      </div>
    </div>
    <div class="journey-payment-metrics__progress">
      <span class="journey-payment-metrics__label">回款进度</span>
      <template v-if="metrics.paymentProgress !== null">
        <Progress
          :model-value="metrics.paymentProgress"
          indicator-class="bg-primary"
          class="h-1.5 min-w-0 flex-1"
          :aria-label="progressLabel"
        />
        <span class="shrink-0 tabular-nums text-xs text-muted-foreground">
          {{ metrics.paymentProgress }}%
        </span>
      </template>
      <span v-else class="text-body text-muted-foreground">-</span>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.journey-payment-metrics {
  display: flex;
  flex-direction: column;
  gap: $space-2;
  padding-top: $space-2;
  border-top: 1px solid hsl(var(--border) / 0.5);
}

.journey-payment-metrics__cells {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: $space-2;
}

.journey-payment-metrics__cell {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.journey-payment-metrics__label {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.journey-payment-metrics__progress {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: $space-2;
}
</style>
