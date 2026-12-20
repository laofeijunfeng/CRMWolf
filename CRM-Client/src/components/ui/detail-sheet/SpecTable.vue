<script setup lang="ts">
/**
 * SpecTable - 规格表 / 字段网格（基本信息、合同信息、商品明细、档案）
 * 默认单列：每行 64px 标签（12/20 muted）+ 14/20 500 值（可换行）；
 * columns=4 是 v2 的字段网格：宽时 4 列，参照祖先容器 <900px 收成 3 列，<520px 单列；wide 项独占一行。
 * columns=3 走三列网格（商品明细），wide 项占满整行。
 * 值为空显示 `-`；每项可按 key 提供具名插槽自定义值（如可复制税号、链接）。
 */
import type { SpecTableItem } from './specTable'

export type { SpecTableItem }

interface Props {
  items: SpecTableItem[]
  columns?: 1 | 3 | 4 | undefined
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
  <div :class="[columns === 3 ? 'spec-grid' : columns === 4 ? 'spec-grid-4' : 'spec-list', props.class]">
    <div
      v-for="(item, index) in items"
      :key="item.key ?? index"
      :class="[columns === 3 ? 'spec-cell' : columns === 4 ? 'spec-field' : 'spec-row', item.wide && 'spec-wide']"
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
  gap: 10px;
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

// 容器查询的参照是祖先（抽屉外壳或并排卡），不是自己：宽 4 列，<900 三列，<520 单列
.spec-grid-4 {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  column-gap: 24px;
  row-gap: 0;
}

.spec-field {
  display: grid;
  grid-template-columns: 76px minmax(0, 1fr);
  column-gap: 10px;
  align-items: center;
  min-height: 28px;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

.spec-field .spec-label {
  font-weight: 400;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  white-space: nowrap;
}

.spec-field .spec-value {
  font-variant-numeric: tabular-nums;  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@container (max-width: 899px) {
  .spec-grid-4 {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@container (max-width: 519px) {
  .spec-grid-4 {
    grid-template-columns: minmax(0, 1fr);
  }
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
  flex: 0 0 76px;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
}

.spec-value {
  min-width: 0;
  font-weight: 400;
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
