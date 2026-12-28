<script setup lang="ts">
/**
 * EnvRow - 部署环境行（图标 + 名称 + IP + 标记 + 操作）
 *
 * 行高 36px；IP 等宽右对齐；标记列 28px 右对齐；
 * 操作悬停/聚焦显现（无 hover 设备常显）。
 */
interface Props {
  name?: string | undefined
  ip?: string | null | undefined
  flag?: string | null | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  name: undefined,
  ip: undefined,
  flag: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['env-row', $props.class]">
    <span v-if="$slots['icon']" class="env-row__icon">
      <slot name="icon" />
    </span>
    <slot name="name">
      <span class="env-row__name">{{ name }}</span>
    </slot>
    <slot name="ip">
      <span class="env-row__ip">{{ ip ?? '-' }}</span>
    </slot>
    <span class="env-row__flag">
      <slot name="flag">{{ flag }}</slot>
    </span>
    <div v-if="$slots['actions']" class="env-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.env-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 36px;
  padding: 4px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }
}

.env-row__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  color: hsl(var(--muted-foreground));

  :deep(svg) {
    width: var(--icon-sm);
    height: var(--icon-sm);
  }
}

.env-row__name {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.env-row__ip {
  margin-left: auto;
  flex: none;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  white-space: nowrap;
}

.env-row__flag {
  flex: none;
  width: 28px;
  text-align: right;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.env-row__acts {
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

.env-row:hover .env-row__acts :deep(button),
.env-row:hover .env-row__acts :deep(a),
.env-row:focus-within .env-row__acts :deep(button),
.env-row:focus-within .env-row__acts :deep(a) {
  opacity: 1;
}

.env-row:hover .env-row__acts :deep(button:disabled),
.env-row:focus-within .env-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .env-row {
    &:hover {
      background: transparent;
    }
  }

  .env-row__acts :deep(button),
  .env-row__acts :deep(a) {
    opacity: 1;
  }

  .env-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>
