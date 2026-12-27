<script setup lang="ts">
/**
 * DetailFieldTable - 字段表（基本信息 / 合同信息 / 档案这类「标签 + 值」的属性）
 *
 * 两列键值表：标签 text-caption 灰、固定列宽；值 text-body 前景色，长值换行不截断
 * （时间、公司名、地址都看得全）；行高 34px，行间发丝线。容器窄于 560px 收成一列。
 * 值为空显示 `-`（灰）；每项可按 key 提供具名插槽自定义值（头像、可复制编号、徽标）；`wide` 项独占一行。
 */
import type { SpecTableItem } from './specTable'

export type { SpecTableItem }

interface Props {
  items: SpecTableItem[]
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})

const isEmpty = (item: SpecTableItem): boolean => item.value === undefined || item.value === null || item.value === ''

const displayValue = (item: SpecTableItem): string | number => {
  if (item.value === undefined || item.value === null || item.value === '') return '-'
  return item.value
}

const slotName = (item: SpecTableItem, index: number): string => (item.key !== undefined ? `value-${item.key}` : `value-${index}`)
</script>

<template>
  <div :class="['fields', props.class]">
    <div
      v-for="(item, index) in items"
      :key="item.key ?? index"
      :class="['fields__row', item.wide && 'fields__row--wide']"
    >
      <span class="fields__label">{{ item.label }}</span>
      <span
        class="fields__value"
        :class="{ 'font-mono': item.mono, 'is-empty': isEmpty(item) && !$slots[slotName(item, index)] }"
      >
        <slot :name="slotName(item, index)">{{ displayValue(item) }}</slot>
      </span>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 自己就是容器查询的参照：并排右栏（约 660）两列，再窄收成一列
.fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: $space-6;
  container-type: inline-size;
}

.fields__row {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  column-gap: $space-4;
  align-items: start;
  min-width: 0;
  min-height: 34px;
  padding: 7px 0;
}

// 第一行的两项不画线，其余行顶上一条发丝线（纸面表格的规格）
.fields__row:nth-child(n+3) {
  border-top: 1px solid var(--hairline);
}

.fields__row--wide {
  grid-column: 1 / -1;
}

.fields__label {
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  font-weight: 400;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.fields__value {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 400;
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;

  &.is-empty {
    color: hsl(var(--muted-foreground));
  }
}

.font-mono {
  font-family: var(--font-mono);
}

@container (max-width: 559px) {
  .fields {
    grid-template-columns: minmax(0, 1fr);
  }

  .fields__row {
    grid-template-columns: 96px minmax(0, 1fr);
  }

  .fields__row:nth-child(2) {
    border-top: 1px solid var(--hairline);
  }
}
</style>
