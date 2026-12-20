<script setup lang="ts" generic="T extends { id: string | number }">
/**
 * PaperList - 纸面清单（v2 右栏）
 *
 * 一行列名（32px，12/600 muted）+ 按同样列对齐的行（56px），发丝线分隔，不用 DataTable。
 * 列宽由 columns[].width 给出 CSS 轨道；行内容经 #row 作用域插槽放入。
 * 整行可点（interactive）时 role=button；行内操作由调用方放在 #row 里，悬停或聚焦才出现。
 */
import { computed } from 'vue'
import { cn } from '@/lib/utils'
import type { PaperColumn } from './paperList'

interface Props {
  columns: PaperColumn[]
  items: T[]
  /** 行是否可点；函数形式允许混合 */
  interactive?: boolean | ((item: T) => boolean) | undefined
  highlightedItemId?: string | number | null | undefined
  /** 行的无障碍名称 */
  rowAriaLabel?: ((item: T) => string) | undefined
  emptyText?: string | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  interactive: false,
  highlightedItemId: null,
  rowAriaLabel: undefined,
  emptyText: '还没有',
  class: undefined,
})

const emit = defineEmits<{
  'row-click': [item: T]
}>()

const tracks = computed<string>(() => props.columns.map((column) => column.width).join(' '))

const isInteractive = (item: T): boolean =>
  typeof props.interactive === 'function' ? props.interactive(item) : props.interactive

const isNestedInteractiveElement = (target: EventTarget | null, currentTarget: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  const nested = target.closest('button, a, input, select, textarea, [role="button"], [role="link"]')
  return nested !== null && nested !== currentTarget
}

const handleRowClick = (event: MouseEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isInteractive(item)) emit('row-click', item)
}

const handleRowKeydown = (event: KeyboardEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isInteractive(item) && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault()
    emit('row-click', item)
  }
}
</script>

<template>
  <div :class="cn('plist', props.class)">
    <div class="plist__head" aria-hidden="true" :style="{ gridTemplateColumns: tracks }">
      <span v-for="column in columns" :key="column.key" class="plist__hcell">{{ column.label }}</span>
    </div>

    <div v-if="items.length === 0" class="plist__empty" role="status">{{ emptyText }}</div>

    <div v-else class="plist__body">
      <div
        v-for="item in items"
        :key="item.id"
        class="plist__row"
        :class="{ 'is-interactive': isInteractive(item), 'is-highlighted': highlightedItemId === item.id }"
        :style="{ gridTemplateColumns: tracks }"
        :role="isInteractive(item) ? 'button' : undefined"
        :tabindex="isInteractive(item) ? 0 : undefined"
        :aria-label="isInteractive(item) ? (rowAriaLabel?.(item) ?? undefined) : undefined"
        :aria-current="highlightedItemId === item.id ? 'true' : undefined"
        :data-paper-row-id="item.id"
        @click="handleRowClick($event, item)"
        @keydown="handleRowKeydown($event, item)"
      >
        <slot name="row" :item="item" />
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.plist {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.plist__head {
  display: grid;
  align-items: center;
  column-gap: 16px;
  height: 36px;
  padding: 0 8px;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
}

.plist__hcell {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.plist__empty {
  padding: $space-4 8px;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

.plist__row {
  display: grid;
  align-items: center;
  column-gap: 16px;
  min-height: 56px;
  padding: 8px;
  border-bottom: 1px solid var(--hairline);
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:last-of-type {
    border-bottom: 0;
  }

  &.is-interactive {
    cursor: pointer;

    &:hover {
      background: var(--wash-hover);
    }

    &:focus-visible {
      outline: 2px solid hsl(var(--brand));
      outline-offset: -2px;
    }
  }

  &.is-highlighted {
    background: var(--wash-selected);
  }
}
</style>
