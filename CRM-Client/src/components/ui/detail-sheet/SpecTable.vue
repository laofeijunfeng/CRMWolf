<script setup lang="ts">
/**
 * SpecTable - 规格表（基本信息 / 商品明细）
 *
 * 默认单列：每行 64px 标签（12/20 muted）+ 14/20 500 值（可换行）；
 * columns=3 走三列网格，wide 项占满整行（商品明细 / 档案）。
 * 值为空显示 `-`；每项可按 key 提供具名插槽自定义值（如可复制税号、链接）。
 */
import type { SpecTableItem } from './specTable'

export type { SpecTableItem }

interface Props {
  items: SpecTableItem[]
  columns?: 1 | 3 | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  columns: 1,
  class: undefined,
})

const displayValue = (item: SpecTableItem): string | number => {
  if (item.value === undefined || item.value === null || item.value === '') return '-'
  return item.value
}

const slotName = (item: SpecTableItem, index: number): string => (item.key !== undefined ? `value-${item.key}` : `value-${index}`)
</script>

<template>
  <div :class="[columns === 3 ? 'spec-grid' : 'spec-list', props.class]">
    <div
      v-for="(item, index) in items"
      :key="item.key ?? index"
      :class="[columns === 3 ? 'spec-cell' : 'spec-row', item.wide && 'spec-wide']"
    >
      <span class="spec-label">{{ item.label }}</span>
      <span class="spec-value" :class="{ 'font-mono': item.mono }">
        <slot :name="slotName(item, index)">{{ displayValue(item) }}</slot>
      </span>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.spec-list {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.spec-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-height: 28px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

.spec-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  column-gap: 24px;
  row-gap: 0;
}

.spec-cell {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-height: 28px;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

.spec-wide {
  grid-column: 1 / -1;
}

.spec-label {
  flex: 0 0 64px;
  font-size: var(--font-size-caption);
  line-height: 20px;
  color: hsl(var(--muted-foreground));
}

.spec-value {
  min-width: 0;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.font-mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

@media (max-width: $bp-sm - 1) {
  .spec-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
