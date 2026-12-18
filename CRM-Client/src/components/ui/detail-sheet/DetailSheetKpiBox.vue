<script setup lang="ts">
/**
 * DetailSheetKpiBox - 纸面抽屉顶栏 KPI（无盒子）
 *
 * 值 32/36 650 tabular、负字距；标签 12/16 muted；顶部对齐、右缘留 40px 给关闭按钮区。
 */
import { cn } from '@/lib/utils'

interface Props {
  label: string
  value?: string | number | null | undefined
  tone?: 'default' | 'brand' | 'warning' | 'success' | 'danger' | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  value: undefined,
  tone: 'default',
  class: undefined,
})
</script>

<template>
  <div :class="cn('flex shrink-0 flex-col items-end gap-0 self-start', props.class)">
    <span class="text-caption leading-4 text-muted-foreground">{{ label }}</span>
    <div
      class="text-kpi tabular-nums"
      :data-tone="props.tone !== 'default' ? props.tone : undefined"
    >
      <slot>{{ value !== undefined && value !== null && value !== '' ? value : '-' }}</slot>
    </div>
  </div>
</template>

<style scoped lang="scss">
// tone 由 base.css [data-tone] 提供；这里让 KPI 值按 tone 着色
.text-kpi[data-tone] {
  color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
}
</style>
