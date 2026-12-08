<template>
  <span class="mobile-status-dot" role="status" :aria-label="label" :data-tone="tone">
    <span class="mobile-status-dot__bullet" aria-hidden="true" />
    <span class="mobile-status-dot__label">{{ label }}</span>
  </span>
</template>

<script setup lang="ts">
export type MobileStatusTone = 'neutral' | 'brand' | 'info' | 'success' | 'warning' | 'danger'

withDefaults(
  defineProps<{
    label: string
    tone?: MobileStatusTone
  }>(),
  {
    tone: 'neutral',
  }
)
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-status-dot {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
  padding: 0;
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  line-height: var(--line-height-caption);
  white-space: nowrap;
}

.mobile-status-dot__bullet {
  width: var(--mobile-dot-size, 8px);
  height: var(--mobile-dot-size, 8px);
  border-radius: var(--radius-pill);
  background-color: hsl(var(--tone-indicator, var(--status-neutral)));
  flex-shrink: 0;
}

.mobile-status-dot__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: hsl(var(--muted-foreground));
}

.mobile-status-dot[data-tone='danger'] .mobile-status-dot__label {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  font-weight: 600;
}

.mobile-status-dot[data-tone='warning'] .mobile-status-dot__label {
  color: color-mix(in srgb, hsl(var(--status-warning)) 82%, hsl(var(--foreground)));
  font-weight: 600;
}
</style>
