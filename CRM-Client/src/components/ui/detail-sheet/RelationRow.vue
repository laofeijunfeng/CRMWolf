<script setup lang="ts">
/**
 * RelationRow - 关联客户行（方向 chip + 名称 + 元信息 + 操作）
 *
 * 方向 chip 22px 圆角胶囊（--wash-hover 底），名称 14/20 500 带外链图标，
 * 元信息右对齐 12/16 muted（可放状态点/有效期），操作悬停/聚焦显现。
 */
interface Props {
  name?: string | undefined
  meta?: string | null | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  name: undefined,
  meta: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['relation-row', $props.class]">
    <span v-if="$slots['direction']" class="relation-row__dir">
      <slot name="direction" />
    </span>
    <slot name="name">
      <span class="relation-row__name">{{ name }}</span>
    </slot>
    <slot name="meta">
      <span v-if="meta" class="relation-row__meta">{{ meta }}</span>
    </slot>
    <div v-if="$slots['actions']" class="relation-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.relation-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
  padding: 4px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }
}

.relation-row__dir {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  height: 22px;
  flex: none;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  background: var(--wash-hover);
  font-size: var(--font-size-caption);
  line-height: 16px;
  font-weight: 500;
  white-space: nowrap;

  :deep(svg) {
    width: 12px;
    height: 12px;
  }
}

.relation-row__name {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;

  :deep(svg) {
    width: 12px;
    height: 12px;
    flex: none;
    color: hsl(var(--muted-foreground));
  }
}

.relation-row__meta {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.relation-row__acts {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
  margin-right: -6px;

  :deep(button),
  :deep(a) {
    width: 28px;
    height: 28px;
    padding: 0;
    border: 0;
    border-radius: var(--radius-md);
    display: inline-flex;
    align-items: center;
    justify-content: center;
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

.relation-row:hover .relation-row__acts :deep(button),
.relation-row:hover .relation-row__acts :deep(a),
.relation-row:focus-within .relation-row__acts :deep(button),
.relation-row:focus-within .relation-row__acts :deep(a) {
  opacity: 1;
}

.relation-row:hover .relation-row__acts :deep(button:disabled),
.relation-row:focus-within .relation-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .relation-row {
    &:hover {
      background: transparent;
    }
  }

  .relation-row__acts :deep(button),
  .relation-row__acts :deep(a) {
    opacity: 1;
  }

  .relation-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>
