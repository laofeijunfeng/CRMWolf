<script setup lang="ts">
/**
 * PlanRow - 计划/重开/冲红行（编号 + 名称 + 日期 + 金额 + 状态）
 *
 * 五列网格：24px 圆形序号 / 名称（14/20 500 截断）/ 日期 / 金额（右对齐 tabular）/ 状态。
 * 各列可走具名插槽替换，操作放 actions 槽。
 */
interface Props {
  no?: string | number | undefined
  name?: string | undefined
  date?: string | null | undefined
  amount?: string | null | undefined
  status?: string | null | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  no: undefined,
  name: undefined,
  date: undefined,
  amount: undefined,
  status: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['plan-row', $props.class]">
    <slot name="no">
      <span v-if="no !== undefined" class="plan-row__no">{{ no }}</span>
    </slot>
    <slot name="name">
      <span class="plan-row__name">{{ name }}</span>
    </slot>
    <slot name="date">
      <span class="plan-row__date">{{ date ?? '-' }}</span>
    </slot>
    <slot name="amount">
      <span class="plan-row__amt">{{ amount ?? '-' }}</span>
    </slot>
    <slot name="status">
      <span class="plan-row__st">{{ status ?? '-' }}</span>
    </slot>
    <div v-if="$slots['actions']" class="plan-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.plan-row {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto 96px 56px auto;
  align-items: center;
  gap: 12px;
  min-height: 40px;
  padding: 2px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }
}

.plan-row__no {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--wash-hover);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 16px;
  font-weight: 600;
}

.plan-row__name {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.plan-row__date {
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.plan-row__amt {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  text-align: right;
  white-space: nowrap;
}

.plan-row__st {
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  text-align: right;
  white-space: nowrap;
}

.plan-row__acts {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
  margin-right: -6px;

  :deep(button),
  :deep(a) {
    width: 28px;
    height: 28px;
    border: 0;
    border-radius: var(--radius-md);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    padding: 0;
    background: transparent;
    color: hsl(var(--muted-foreground));
    opacity: 0;
    cursor: pointer;
    transition:
      background-color var(--duration-base) var(--ease-standard),
      color var(--duration-base) var(--ease-standard),
      opacity var(--duration-base) var(--ease-standard);

    &:hover,
    &:focus-visible {
      background: var(--wash-hover);
      color: hsl(var(--foreground));
    }

    &:focus-visible {
      outline: 2px solid hsl(var(--ring) / 0.5);
      outline-offset: 2px;
    }

    &:disabled {
      cursor: not-allowed;
      pointer-events: none;
    }
  }
}

.plan-row:hover .plan-row__acts :deep(button),
.plan-row:hover .plan-row__acts :deep(a),
.plan-row:focus-within .plan-row__acts :deep(button),
.plan-row:focus-within .plan-row__acts :deep(a) {
  opacity: 1;
}

.plan-row:hover .plan-row__acts :deep(button:disabled),
.plan-row:focus-within .plan-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .plan-row {
    &:hover {
      background: transparent;
    }
  }

  .plan-row__acts :deep(button),
  .plan-row__acts :deep(a) {
    opacity: 1;
  }

  .plan-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>
