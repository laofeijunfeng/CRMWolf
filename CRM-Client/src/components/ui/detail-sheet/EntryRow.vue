<script setup lang="ts">
/**
 * EntryRow - 入口行（v2 纸面抽屉）
 *
 * 图标底块（32px；`tone` 给对象类型上语气色，当路标用）+ 名称（14/600）+ 一句摘要（14 muted，单行截断）+ 行尾「＋」（28px）+ 箭头。
 * 整行可点时 role=button、Enter/Space 触发；空行（无摘要）整行可点 = 添加。
 * 无权限时不传 addable，不留空位。
 * 悬停底（`--wash-hover`）是直边带子，行不画圆角：和上下发丝线同宽对齐，四角不留缺口。
 *
 * 原地展开模式（`expandable` + `#records` 插槽；不可展开时插槽不渲染）：入口行下面还有一串记录（≥ 2 份）时，
 * 点行在行下原地展开记录行（不是下拉浮层）：入口行底部一条发丝线，记录行与入口行同宽同列同底色；
 * 展开时摘要换成数量（`countLabel`），箭头转 90°。展开块随内容撑开（≤ 200ms，只动高度），
 * 收起时里面的内容不可聚焦；展开状态由宿主持有（`expanded` / `toggle`）。
 */
import { ref, type Component } from 'vue'
import { ChevronRight, Plus } from 'lucide-vue-next'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { DetailTone } from './detailTone'

// 根是「行 + 展开块」的包裹层：宿主给的属性（data-list-card-row-id、aria-*）要落在可点的行上，不是包裹层
defineOptions({ inheritAttrs: false })

interface Props {
  icon?: Component | undefined
  label: string
  summary?: string | null | undefined
  /** 行尾 28px「＋」；无权限时不传 */
  addable?: boolean | undefined
  /** 「＋」的悬停提示与无障碍名称，如「添加联系人」 */
  addLabel?: string | undefined
  /** 整行可点（点了发 `click`） */
  interactive?: boolean | undefined
  highlighted?: boolean | undefined
  /**
   * columns（默认）：名称列固定起点（图 66 客户信息），摘要紧跟其后；
   * flow：名称占一半、摘要从行的中线开始（图 70 业务旅程，名称很长时用）
   */
  layout?: 'columns' | 'flow' | undefined
  /** 无障碍名称；缺省读「名称，摘要」 */
  ariaLabel?: string | undefined
  class?: string | undefined
  /** 图标底块的语气（对象类型路标）；不传 = 中性灰底块 */
  tone?: DetailTone | undefined
  /** 行下有 `#records`：点行切换展开（发 `toggle`），箭头朝右 ↔ 朝下，带 aria-expanded */
  expandable?: boolean | undefined
  expanded?: boolean | undefined
  /** 展开时替换摘要的数量文案，如「2 份」 */
  countLabel?: string | undefined
  /** 记录超过 8 行：展开块内部滚动（最多 8 行高），不把右栏拉长 */
  recordsScrollable?: boolean | undefined
  /**
   * 行尾露出「＋」而不露箭头：整行点了就是添加（还没有记录、点了弹添加框）——
   * 箭头表示「进下一级」，整行是添加时不画箭头，只留可点的行 + 「＋」
   */
  addOnly?: boolean | undefined
}

const props = withDefaults(defineProps<Props>(), {
  icon: undefined,
  summary: undefined,
  addable: false,
  addLabel: undefined,
  interactive: false,
  highlighted: false,
  layout: 'columns',
  ariaLabel: undefined,
  class: undefined,
  tone: undefined,
  expandable: false,
  expanded: false,
  countLabel: undefined,
  recordsScrollable: false,
  addOnly: false,
})

const emit = defineEmits<{
  click: []
  add: []
  toggle: []
}>()

const isNestedInteractive = (target: EventTarget | null, currentTarget: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  const nested = target.closest('button, a, input, select, textarea, [role="button"], [role="link"]')
  return nested !== null && nested !== currentTarget
}

const rowRef = ref<HTMLElement | null>(null)

const isInteractive = (): boolean => props.interactive || props.expandable

// 焦点在展开块里按 Esc：先收起展开块，焦点回到入口行
const collapseFromRecords = (event: KeyboardEvent): void => {
  if (!props.expandable || !props.expanded) return
  if (event.defaultPrevented) return
  event.preventDefault()
  event.stopPropagation()
  emit('toggle')
  rowRef.value?.focus()
}
// 展开时读到的也是数量（与看到的一致）
const shownSummary = (): string => (props.expandable && props.expanded && props.countLabel !== undefined ? props.countLabel : (props.summary ?? ''))

const activate = (): void => {
  if (props.expandable) {
    emit('toggle')
    return
  }
  emit('click')
}

const handleClick = (event: MouseEvent): void => {
  if (!isInteractive()) return
  if (isNestedInteractive(event.target, event.currentTarget)) return
  activate()
}

const handleKeydown = (event: KeyboardEvent): void => {
  if (!isInteractive()) return
  if (isNestedInteractive(event.target, event.currentTarget)) return
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    activate()
  }
  // 收起时 ↓ 直接展开
  if (props.expandable && !props.expanded && event.key === 'ArrowDown') {
    event.preventDefault()
    emit('toggle')
  }
}
</script>

<template>
  <div class="entry-wrap">
    <div
      ref="rowRef"
      v-bind="$attrs"
      :class="cn('entry', props.layout === 'flow' && 'entry--flow', { 'is-interactive': isInteractive(), 'is-highlighted': props.highlighted, 'is-expanded': props.expandable && props.expanded }, props.class)"
      :role="isInteractive() ? 'button' : undefined"
      :tabindex="isInteractive() ? 0 : undefined"
      :aria-label="isInteractive() ? (props.ariaLabel ?? (shownSummary() !== '' ? `${props.label}，${shownSummary()}` : props.label)) : undefined"
      :aria-expanded="props.expandable ? (props.expanded ? 'true' : 'false') : undefined"
      :aria-current="props.highlighted ? 'true' : undefined"
      @click="handleClick"
      @keydown="handleKeydown"
    >
      <span class="entry__icon" :data-tone="props.tone" aria-hidden="true">
        <component :is="props.icon" v-if="props.icon" />
      </span>
      <span class="entry__label">{{ props.label }}</span>
      <span v-if="props.expandable && props.expanded && props.countLabel !== undefined" class="entry__summary">{{ props.countLabel }}</span>
      <span v-else class="entry__summary">
        <slot name="summary">{{ props.summary ?? '' }}</slot>
      </span>
      <span class="entry__acts">
        <slot name="actions" />
        <Tooltip v-if="props.addable">
          <TooltipTrigger as-child>
            <button
              type="button"
              class="entry__add"
              :aria-label="props.addLabel ?? '添加'"
              @click.stop="emit('add')"
            >
              <Plus aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>{{ props.addLabel ?? '添加' }}</TooltipContent>
        </Tooltip>
        <ChevronRight v-if="isInteractive() && !props.addOnly" class="entry__chev" aria-hidden="true" />
      </span>
    </div>
    <!-- 原地展开块：始终挂载（高度 0fr ↔ 1fr 才有过渡），收起时 inert 不可聚焦 -->
    <div v-if="props.expandable && $slots['records']" class="entry__expander" :class="{ 'is-open': props.expanded }">
      <div
        class="entry__expander-inner"
        :inert="!props.expanded"
        :aria-hidden="props.expanded ? undefined : 'true'"
        @keydown.esc="collapseFromRecords"
      >
        <div class="entry__records" :class="{ 'is-scrollable': recordsScrollable }">
          <slot name="records" />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.entry-wrap {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-top: 1px solid var(--hairline);

  &:first-of-type {
    border-top: 0;
  }
}

.entry {
  display: grid;
  // 名称列 60px 起（图 66 / 72：4 字以内对齐，更长的名称把摘要往后推）；操作列固定为「＋ 28 + 间距 4 + 箭头 16」
  grid-template-columns: 32px minmax(60px, max-content) minmax(0, 1fr) 48px;
  align-items: center;
  gap: 12px;
  min-height: 52px;
  padding: 0 8px;
  transition: background-color var(--duration-base) var(--ease-standard);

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

  &.is-expanded .entry__chev {
    rotate: 90deg;
  }

  &--flow {
    grid-template-columns: 32px minmax(0, 1fr) minmax(0, 1fr) 48px;
  }
}

.entry__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));

  // 语气片：底 12%、图形 62%（`--tone` 由 base.css 的 [data-tone] 派生）；neutral 沿用上面的灰底块
  &[data-tone]:not([data-tone='neutral']) {
    background: color-mix(in srgb, hsl(var(--tone)) var(--status-bg-mix), transparent);
    color: color-mix(in srgb, hsl(var(--tone)) var(--status-fg-mix), hsl(var(--foreground)));
  }

  svg {
    width: var(--icon-sm);
    height: var(--icon-sm);
  }
}

.entry__label {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.entry__summary {
  min-width: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-body);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.entry__acts {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  width: 100%;
}

.entry__add {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--control-h-sm);
  height: var(--control-h-sm);
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);

  svg {
    width: var(--icon-sm);
    height: var(--icon-sm);
  }

  &:hover,
  &:focus-visible {
    background: var(--wash-hover);
    border-color: hsl(var(--foreground) / 0.18);
    color: hsl(var(--foreground));
  }
}

.entry__chev {
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  flex: none;
  transition: rotate var(--duration-overlay) var(--ease-standard);
}

// 原地展开块：入口行底部一条发丝线，下面直接平铺记录行；高度 0fr ↔ 1fr，只动高度（≤ 200ms）
.entry__expander {
  display: grid;
  grid-template-rows: 0fr;
  border-top: 1px solid transparent;
  transition: grid-template-rows var(--duration-overlay) var(--ease-standard);

  &.is-open {
    grid-template-rows: 1fr;
    border-top-color: var(--hairline);
  }
}

.entry__expander-inner {
  min-height: 0;
  overflow: hidden;
}

.entry__records {
  display: flex;
  flex-direction: column;

  // 最多 8 行：超过在展开块内滚动
  &.is-scrollable {
    max-height: calc(var(--entry-record-h) * 8);
    overflow-y: auto;
  }
}
</style>
