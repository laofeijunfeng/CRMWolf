<script setup lang="ts">
/**
 * FileRow - 附件行（图标 + 文件名 + 元信息 + 操作）
 *
 * 名称 14/20 500 截断，元信息 12/16 muted tabular，行尾操作按钮。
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
  <div :class="['file-row', $props.class]">
    <span v-if="$slots['icon']" class="file-row__icon">
      <slot name="icon" />
    </span>
    <span class="file-row__name" :class="{ 'file-row__name--custom': $slots['name'] }">
      <slot name="name">{{ name }}</slot>
    </span>
    <span v-if="$slots['meta'] || meta" class="file-row__meta">
      <slot name="meta">{{ meta }}</slot>
    </span>
    <div v-if="$slots['actions']" class="file-row__acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.file-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 40px;
  padding: 2px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }
}

.file-row__icon {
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

.file-row__name {
  flex: 1 1 auto;
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;

  // 自定义名称内容（如名称 + 次行说明）由宿主自己排版，不强制单行省略
  &--custom {
    overflow: visible;
    text-overflow: clip;
    white-space: normal;
  }
}

.file-row__meta {
  flex: none;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.file-row__acts {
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

.file-row:hover .file-row__acts :deep(button),
.file-row:hover .file-row__acts :deep(a),
.file-row:focus-within .file-row__acts :deep(button),
.file-row:focus-within .file-row__acts :deep(a) {
  opacity: 1;
}

.file-row:hover .file-row__acts :deep(button:disabled),
.file-row:focus-within .file-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .file-row {
    &:hover {
      background: transparent;
    }
  }

  .file-row__acts :deep(button),
  .file-row__acts :deep(a) {
    opacity: 1;
  }

  .file-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>
