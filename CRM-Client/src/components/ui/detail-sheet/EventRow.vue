<script setup lang="ts">
/**
 * EventRow - 事件/跟进行（时间 + 标题 + 内容 + 操作）
 *
 * 时间列固定 12/16 muted tabular 右对齐；标题 14/20 500；内容 12/16 muted 可换行；
 * 操作（编辑/删除）放 actions 槽，悬停或聚焦显现。
 */
interface Props {
  time?: string | null | undefined
  title?: string | undefined
  content?: string | null | undefined
  class?: string | undefined
}

withDefaults(defineProps<Props>(), {
  time: undefined,
  title: undefined,
  content: undefined,
  class: undefined,
})
</script>

<template>
  <div :class="['event-row', $props.class]">
    <div v-if="time || $slots['time']" class="event-row__time">
      <slot name="time">{{ time }}</slot>
    </div>
    <div class="event-row__body">
      <div class="event-row__head">
        <slot name="title">
          <span v-if="title" class="event-row__title">{{ title }}</span>
        </slot>
        <slot name="badges" />
        <span v-if="$slots['actions']" class="event-row__acts">
          <slot name="actions" />
        </span>
      </div>
      <slot name="content">
        <p v-if="content" class="event-row__content">{{ content }}</p>
      </slot>
    </div>
  </div>
</template>

<style scoped lang="scss">
.event-row {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 6px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }
}

.event-row__time {
  flex: 0 0 88px;
  padding-top: 1px;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  text-align: right;
}

.event-row__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1 1 auto;
}

.event-row__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.event-row__title {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.event-row__content {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: 16px;
  color: hsl(var(--muted-foreground));
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.event-row__acts {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
  margin-left: auto;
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

.event-row:hover .event-row__acts :deep(button),
.event-row:hover .event-row__acts :deep(a),
.event-row:focus-within .event-row__acts :deep(button),
.event-row:focus-within .event-row__acts :deep(a) {
  opacity: 1;
}

.event-row:hover .event-row__acts :deep(button:disabled),
.event-row:focus-within .event-row__acts :deep(button:disabled) {
  opacity: var(--disabled-opacity);
}

@media (hover: none) {
  .event-row {
    &:hover {
      background: transparent;
    }
  }

  .event-row__acts :deep(button),
  .event-row__acts :deep(a) {
    opacity: 1;
  }

  .event-row__acts :deep(button:disabled) {
    opacity: var(--disabled-opacity);
  }
}
</style>
