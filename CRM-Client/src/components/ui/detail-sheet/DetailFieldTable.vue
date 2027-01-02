<script setup lang="ts">
/**
 * DetailFieldTable - 字段表（基本信息 / 合同信息 / 档案这类「标签 + 值」的属性）
 *
 * 两列键值表：标签灰字、固定列宽；值 text-body 前景色，长值换行不截断（公司名、地址都看得全）。
 * 桌面在白卡里通栏：行高 40px、左右 16px，行间发丝线顶到卡边；容器窄于 560px 收成一列。
 * 值为空显示 `-`（灰）；每项可按 key 提供具名插槽自定义值（头像、可复制编号、徽标）；`wide` 项独占一行，
 * 落单的一项也自动占满整行，免得右半边空着、分隔线断在中间。
 */
import { computed } from 'vue'
import type { SpecTableItem } from './specTable'

export type { SpecTableItem }

interface Props {
  items: SpecTableItem[]
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  class: undefined,
})

/** 每项是否占满整行：标了 wide，或轮到左列而右边没有可配对的项 */
const fullRow = computed<boolean[]>(() => {
  let atLeft = true
  return props.items.map((item, index) => {
    const next = props.items[index + 1]
    const full = item.wide === true || (atLeft && (next === undefined || next.wide === true))
    atLeft = full ? true : !atLeft
    return full
  })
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
    <div class="fields__grid">
      <div
        v-for="(item, index) in items"
        :key="item.key ?? index"
        :class="['fields__row', fullRow[index] && 'fields__row--wide']"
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
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// 外层是容器查询的参照：并排右栏两列，再窄收成一列
.fields {
  min-width: 0;
  overflow: hidden;
  container-type: inline-size;
}

.fields__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  // 每行顶上一条发丝线；整表上移 1px，第一行的线落到裁切区外
  margin-top: -1px;
}

.fields__row {
  display: grid;
  grid-template-columns: 104px minmax(0, 1fr);
  column-gap: $space-4;
  align-items: start;
  min-width: 0;
  min-height: 40px;
  padding: 9px $space-4;
  border-top: 1px solid var(--hairline);
}

.fields__row--wide {
  grid-column: 1 / -1;
}

.fields__label {
  font-size: var(--font-size-control-sm);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

.fields__value {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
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
  .fields__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

// < 768px：外面没有白卡的通栏边，行不带左右内边距
@media (max-width: $bp-sm - 1) {
  .fields__row {
    grid-template-columns: 96px minmax(0, 1fr);
    min-height: 34px;
    padding: 7px 0;
  }

  .fields__label {
    font-size: var(--font-size-caption);
  }
}
</style>
