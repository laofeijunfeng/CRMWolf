<script setup lang="ts">
import { computed } from 'vue'
import { formatCurrency } from '@/utils/format'

type AmountTone = 'default' | 'primary' | 'success' | 'warning' | 'danger' | 'muted'
type AmountSize = 'sm' | 'md' | 'lg' | 'xl'

interface Props {
  value: number | string | null | undefined
  tone?: AmountTone
  size?: AmountSize
  placeholder?: string
}

const props = withDefaults(defineProps<Props>(), {
  tone: 'default',
  size: 'md',
  placeholder: '-'
})

const isEmpty = computed(() => props.value === null || props.value === undefined || props.value === '')
const displayValue = computed(() => (isEmpty.value ? props.placeholder : formatCurrency(props.value)))
</script>

<template>
  <span
    class="amount-text"
    :class="[
      `amount-text--${tone}`,
      `amount-text--${size}`,
      { 'amount-text--empty': isEmpty }
    ]"
  >
    {{ displayValue }}
  </span>
</template>

<style scoped lang="scss">

.amount-text {
  display: inline-flex;
  align-items: baseline;
  justify-content: flex-end;
  max-width: 100%;
  font-family: var(--font-mono);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.35;
  white-space: nowrap;
}

.amount-text--sm {
  font-size: var(--font-size-caption);
}

.amount-text--md {
  font-size: var(--font-size-body);
}

.amount-text--lg {
  font-size: var(--font-size-title);
}

.amount-text--xl {
  font-size: var(--font-size-display);
}

.amount-text--default {
  color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
}

.amount-text--primary {
  color: hsl(var(--brand));
}

.amount-text--success {
  color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
}

.amount-text--warning {
  color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
}

.amount-text--danger {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.amount-text--muted,
.amount-text--empty {
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}
</style>
