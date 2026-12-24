<script setup lang="ts" generic="T extends { id: string | number }">
/**
 * PaperList - 纸面清单（v2 右栏）
 *
 * 一行列名（36px，12/600 muted）+ 按同样列对齐的行（56px），发丝线分隔，不用 DataTable。
 * 列宽由 columns[].width 给出 CSS 轨道；行内容经 #row 作用域插槽放入。
 * 行与列名同一列起点、同宽；分隔线是直线（伪元素，不跟圆角走）；行不带圆角，
 * 悬停底是一条平直的带子（圆角 + 横线会在四个角露出缺口，出血会让线比底色短一截）。
 * 整行可点（interactive）时 role=button；行内操作由调用方放在 #row 里，用 `.plist__acts` 悬停或聚焦才出现。
 * 可展开的清单（授权的申请记录）：给 `expandedId` + `#row-expand`，展开块在行下原地撑开（只动高度），收起时不可聚焦。
 *
 * 单元格常用样式（调用方在 #row 里直接用类名）：`.plist__ava` 28px 首字圆、`.plist__stack` 两行、
 * `.plist__sub` 次行、`.plist__chip` 胶囊、`.plist__status` 按语义色的状态文字（data-tone）、`.plist__acts` 行内操作、
 * `.plist__clip` 单行省略的长值、`.plist__wrap` / `.plist__name--wrap` 换行不截断（任何长度都看得全）。
 */
import { computed, useSlots } from 'vue'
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
  /** 正在展开的行（配合 #row-expand）；同一时间只展开一行 */
  expandedId?: string | number | null | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  interactive: false,
  highlightedItemId: null,
  rowAriaLabel: undefined,
  emptyText: '还没有',
  expandedId: null,
  class: undefined,
})

const emit = defineEmits<{
  'row-click': [item: T]
}>()

const slots = useSlots()
const isExpandable = computed<boolean>(() => slots['row-expand'] !== undefined)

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
      <div v-for="item in items" :key="item.id" class="plist__item">
        <div
          class="plist__row"
          :class="{ 'is-interactive': isInteractive(item), 'is-highlighted': highlightedItemId === item.id, 'is-expanded': expandedId === item.id }"
          :style="{ gridTemplateColumns: tracks }"
          :role="isInteractive(item) ? 'button' : undefined"
          :tabindex="isInteractive(item) ? 0 : undefined"
          :aria-label="isInteractive(item) ? (rowAriaLabel?.(item) ?? undefined) : undefined"
          :aria-current="highlightedItemId === item.id ? 'true' : undefined"
          :aria-expanded="isExpandable && isInteractive(item) ? expandedId === item.id : undefined"
          :data-paper-row-id="item.id"
          @click="handleRowClick($event, item)"
          @keydown="handleRowKeydown($event, item)"
        >
          <slot name="row" :item="item" />
        </div>
        <div v-if="isExpandable" class="plist__expander" :class="{ 'is-open': expandedId === item.id }">
          <div class="plist__expander-inner" :inert="expandedId !== item.id" :aria-hidden="expandedId === item.id ? undefined : 'true'">
            <!-- 原地展开块（如授权的申请记录）：只在这一行展开时渲染内容 -->
            <slot v-if="expandedId === item.id" name="row-expand" :item="item" />
          </div>
        </div>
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

// 列名行不加左右内边距：和行内文字同一列起点（行自己出血 8px 再补回 8px）
.plist__head {
  display: grid;
  align-items: center;
  column-gap: 16px;
  height: 36px;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 600;
  letter-spacing: 0.01em;
  color: hsl(var(--muted-foreground));
}

.plist__hcell {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.plist__empty {
  padding: $space-4 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
}

// 行：56px；和列名行同宽（不缩进、不出血），分隔线是直线、与行同宽。
// 行不带圆角：悬停底是一条平直的带子，上下边就是发丝线（圆角 + 横线会在四个角露出缺口）
.plist__row {
  position: relative;
  display: grid;
  align-items: center;
  column-gap: 16px;
  min-height: 56px;
  padding: 0;
  transition: background-color var(--duration-base) var(--ease-standard);

  &::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 1px;
    background: var(--hairline);
    pointer-events: none;
  }

  &:hover {
    background: var(--wash-hover);
  }

  &.is-interactive {
    cursor: pointer;

    &:focus-visible {
      outline: 2px solid hsl(var(--brand));
      outline-offset: -2px;
    }
  }

  &.is-highlighted {
    background: var(--wash-selected);
  }
}

// 原地展开块：高度 0fr ↔ 1fr（只动高度），收起时 inert
.plist__expander {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows var(--duration-overlay) var(--ease-standard);

  &.is-open {
    grid-template-rows: 1fr;
  }
}

.plist__expander-inner {
  min-height: 0;
  overflow: hidden;
}

// ---- 单元格常用样式：调用方在 #row 里直接用类名 ----

// 28px 首字圆 + 两行（名称 14/500，次行 12 muted）
.plist :deep(.plist__stack) {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.plist :deep(.plist__who) {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.plist :deep(.plist__ava) {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--wash-hover);
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 600;
}

.plist :deep(.plist__name) {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 500;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

// 可点的名称（跳到那个客户）：品牌色
.plist :deep(button.plist__name) {
  color: hsl(var(--brand));
  cursor: pointer;

  &:hover {
    text-decoration: underline;
  }
}

.plist :deep(.plist__sub),
.plist :deep(.plist__text) {
  min-width: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.plist :deep(.plist__text) {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
}

// 可复制的长值（账号、地址、电话）：单行，放不下就省略号，不换行撑高行（点一下复制的是完整值）
.plist :deep(.plist__clip) {
  display: block;
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

// 必须看得全的值（企业抬头名称、税号）：放不下就换行，任何长度都不截断
.plist :deep(.plist__wrap) {
  display: block;
  min-width: 0;
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
}

.plist :deep(.plist__name--wrap) {
  white-space: normal;
  overflow: visible;
  overflow-wrap: anywhere;
}

.plist :deep(.plist__chips) {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
}

.plist :deep(.plist__chip) {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  background: var(--wash-hover);
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  font-weight: 500;
  white-space: nowrap;
}

// 带语义色的正文（倒计时等）：data-tone = success / warning / danger / info
.plist :deep(.plist__text[data-tone='success']),
.plist :deep(.plist__text[data-tone='warning']),
.plist :deep(.plist__text[data-tone='danger']),
.plist :deep(.plist__text[data-tone='info']) {
  font-weight: 500;
}

// 状态文字：按语义色，不用徽标
.plist :deep(.plist__status) {
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

@mixin tone-colors {
  &[data-tone='success'] {
    color: color-mix(in srgb, hsl(var(--status-success)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='warning'] {
    color: color-mix(in srgb, hsl(var(--status-warning)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='danger'] {
    color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  &[data-tone='info'] {
    color: color-mix(in srgb, hsl(var(--status-info)) var(--status-fg-mix), hsl(var(--foreground)));
  }
}

.plist :deep(.plist__status),
.plist :deep(.plist__text) {
  @include tone-colors;
}

// 展开行的箭头转半圈
.plist :deep(.plist__row.is-expanded .plist__chev) {
  rotate: 180deg;
}

// 行内操作：行悬停或内部任一元素聚焦才出现；无悬停设备常显
.plist :deep(.plist__acts) {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 2px;
  opacity: 0;
  transition: opacity var(--duration-base) var(--ease-standard);
}

.plist :deep(.plist__row:hover .plist__acts),
.plist :deep(.plist__row:focus-within .plist__acts),
.plist :deep(.plist__row.is-expanded .plist__acts) {
  opacity: 1;
}

@media (hover: none) {
  .plist :deep(.plist__acts) {
    opacity: 1;
  }
}

</style>
