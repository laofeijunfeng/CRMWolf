<script setup lang="ts" generic="T extends { id: string | number }">
/**
 * ListCard - 统一列表卡片组件
 *
 * 用于 Sheet、侧栏等受限空间的同类型列表项展示
 * 符合 list-card.md 规范 + accessibility.md 无障碍规范
 *
 * 技术栈：shadcn-vue + base.css 设计令牌
 * 无障碍：WCAG AA 级别（焦点、对比度、aria-label）
 */
import { computed } from 'vue'
import { MoreHorizontal } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import MobileMonogram from './MobileMonogram.vue'
import RefreshProgressBar from './RefreshProgressBar.vue'
import type { ActionConfig } from './tableRowActionTypes'
import { getTableRowActionKey, getTableRowActionLabel, isDestructiveTableRowAction } from './tableRowActionGroups'

interface Props {
  /** 标题 */
  title: string
  /** 列表数据 */
  items: T[]
  /** 空状态提示文本 */
  emptyText?: string
  /** 加载状态 */
  loading?: boolean
  /** 行是否可点击；传函数时按行判断（可打开与不可打开的行混排） */
  rowInteractive?: boolean | ((item: T) => boolean)
  /** 需要高亮并可被外层恢复焦点的行 ID */
  highlightedItemId?: string | number | null | undefined
  /** compact：受限内容区的紧凑态，行高按列表单行，不渲染标题栏 */
  density?: 'default' | 'compact'
  /** 移动端（<768px）行首单字头像的来源文本；不传则不渲染头像 */
  avatarText?: ((item: T) => string | null | undefined) | undefined
  /** 移动端（<768px）行操作收口为单个「···」菜单；传入后移动端隐藏 itemActions 插槽 */
  rowActions?: ((item: T) => ActionConfig[]) | undefined
}

const props = withDefaults(defineProps<Props>(), {
  emptyText: '暂无数据',
  loading: false,
  rowInteractive: false,
  highlightedItemId: null,
  density: 'default',
  avatarText: undefined,
  rowActions: undefined
})

const emit = defineEmits<{
  'row-click': [item: T]
}>()

const handleRowClick = (event: MouseEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isRowInteractive(item)) {
    emit('row-click', item)
  }
}

const mobileRowActions = computed<Map<T['id'], ActionConfig[]> | null>(() => {
  const resolve = props.rowActions
  if (resolve === undefined) return null
  return new Map(props.items.map((item) => [
    item.id,
    resolve(item).filter((action) => action.visible !== false)
  ]))
})

const cardClass = computed<string>(() => {
  const classes = ['list-card']
  if (props.density === 'compact') classes.push('list-card--compact')
  if (props.avatarText !== undefined) classes.push('list-card--with-avatar')
  if (props.rowActions !== undefined) classes.push('list-card--row-menu')
  return classes.join(' ')
})
const isInitialLoading = computed<boolean>(() => props.loading && props.items.length === 0)
const isRefreshing = computed<boolean>(() => props.loading && props.items.length > 0)

const hasDisabledReason = (action: ActionConfig): boolean =>
  action.disabled === true && Boolean(action.disabledReason?.trim())

const runRowAction = (event: Event, action: ActionConfig, item: T): void => {
  if (action.disabled === true) {
    event.preventDefault()
    return
  }
  action.handler(item as unknown as Record<string, unknown>)
}

const isRowInteractive = (item: T): boolean => (
  typeof props.rowInteractive === 'function' ? props.rowInteractive(item) : props.rowInteractive
)

const isNestedInteractiveElement = (target: EventTarget | null, currentTarget: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  const nestedInteractive = target.closest('button, a, input, select, textarea, [role="button"], [role="link"]')
  return nestedInteractive !== null && nestedInteractive !== currentTarget
}

const handleRowKeydown = (event: KeyboardEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isRowInteractive(item) && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault()
    emit('row-click', item)
  }
}
</script>

<template>
  <Card
    :class="cardClass"
    :aria-busy="loading"
    :aria-label="density === 'compact' ? title : undefined"
  >
    <!-- Header -->
    <div v-if="density !== 'compact'" class="list-card-header">
      <div class="list-card-title-group">
        <h3 class="list-card-title">{{ title }}</h3>
        <slot v-if="$slots['titleHelp']" name="titleHelp" />
        <span v-if="!isInitialLoading && items.length > 0" class="list-card-count" aria-hidden="true">{{ items.length }}</span>
      </div>
      <div v-if="$slots['headerActions']" class="list-card-actions">
        <slot name="headerActions" />
      </div>
    </div>

    <!-- Content -->
    <div class="list-card-content">
      <RefreshProgressBar :active="isRefreshing" label="正在刷新…" />
      <!-- Loading State (Skeleton) -->
      <div v-if="isInitialLoading" class="list-card-loading" aria-label="加载中">
        <div class="skeleton-header" />
        <div v-for="i in 3" :key="i" class="skeleton-item" />
      </div>

      <!-- Empty State -->
      <div v-else-if="items.length === 0" class="list-card-empty">
        <slot name="empty">
          <Empty density="compact" class="list-card-empty-state w-full" role="status">
            <EmptyHeader>
              <EmptyTitle>{{ emptyText }}</EmptyTitle>
            </EmptyHeader>
          </Empty>
        </slot>
      </div>

      <!-- List Items -->
      <div v-else class="list-card-list" role="list">
        <div
          v-for="item in items"
          :key="item.id"
          class="list-card-item"
          :class="{
            'is-interactive': isRowInteractive(item),
            'is-highlighted': highlightedItemId === item.id
          }"
          :data-list-card-row-id="item.id"
          :data-highlighted="highlightedItemId === item.id ? 'true' : undefined"
          :role="isRowInteractive(item) ? 'button' : undefined"
          :tabindex="isRowInteractive(item) ? 0 : undefined"
          @click="handleRowClick($event, item)"
          @keydown="handleRowKeydown($event, item)"
        >
          <MobileMonogram v-if="avatarText" class="list-card-item-avatar" :name="avatarText(item)" />
          <div class="list-card-item-main">
            <slot name="itemMain" :item="item" />
          </div>
          <div v-if="$slots['itemMeta']" class="list-card-item-meta">
            <slot name="itemMeta" :item="item" />
          </div>
          <div v-if="$slots['itemBadges']" class="list-card-item-badges">
            <slot name="itemBadges" :item="item" />
          </div>
          <div v-if="$slots['itemActions']" class="list-card-item-actions">
            <slot name="itemActions" :item="item" />
          </div>
          <div v-if="(mobileRowActions?.get(item.id) ?? []).length > 0" class="list-card-item-menu">
            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <Button
                  variant="ghost"
                  size="icon"
                  type="button"
                  class="list-card-item-menu-trigger"
                  aria-label="更多操作"
                  @click.stop
                >
                  <MoreHorizontal aria-hidden="true" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" class="max-w-72">
                <template
                  v-for="(action, actionIndex) in mobileRowActions?.get(item.id) ?? []"
                  :key="getTableRowActionKey(action, actionIndex)"
                >
                  <DropdownMenuSeparator v-if="action.separator" />
                  <DropdownMenuItem
                    class="min-h-touch-target"
                    :class="{ 'text-danger': isDestructiveTableRowAction(action) }"
                    :disabled="action.disabled === true"
                    :aria-label="getTableRowActionLabel(action)"
                    @select="runRowAction($event, action, item)"
                  >
                    <component :is="action.icon" v-if="action.icon" aria-hidden="true" />
                    <span class="flex min-w-0 flex-col">
                      <span>{{ action.label }}</span>
                      <span v-if="hasDisabledReason(action)" class="text-caption text-muted-foreground">
                        {{ action.disabledReason }}
                      </span>
                    </span>
                  </DropdownMenuItem>
                </template>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      </div>
    </div>
  </Card>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// ==================== Card Container ====================
.list-card {
  display: flex;
  flex-direction: column;
  height: auto;
  background: hsl(var(--card));
  border-radius: var(--radius-lg);
  border: 1px solid var(--hairline);
}

// ==================== Header ====================
.list-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: $space-3 $space-4;
  border-bottom: 1px solid hsl(var(--border));
}

.list-card-title-group {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.list-card-count,
.list-card-item-avatar,
.list-card-item-menu {
  display: none;
}

.list-card-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  color: hsl(var(--foreground));
  margin: 0; // Reset default margin
}

.list-card-actions {
  display: flex;
  align-items: center;
  gap: $space-1;
}

// ==================== Content ====================
.list-card-content {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
}

// ==================== Loading State ====================
.list-card-loading {
  padding: $space-3 $space-4;
}

.skeleton-header {
  height: 20px;
  background: linear-gradient(
    90deg,
    hsl(var(--muted)) 25%,
    var(--wash-hover) 50%,
    hsl(var(--muted)) 75%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.5s ease-in-out infinite;
  border-radius: var(--radius-sm);
  margin-bottom: $space-3;
}

.skeleton-item {
  height: var(--touch-target); // 44px
  background: linear-gradient(
    90deg,
    hsl(var(--muted)) 25%,
    var(--wash-hover) 50%,
    hsl(var(--muted)) 75%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.5s ease-in-out infinite;
  border-radius: var(--radius-sm);
  margin-bottom: $space-2;

  &:last-child {
    margin-bottom: 0;
  }
}

@keyframes skeleton-shimmer {
  0% {
    background-position: 200% 0;
  }
  100% {
    background-position: -200% 0;
  }
}

// ==================== Empty State ====================
.list-card-empty {
  display: flex;
  align-items: center;
  justify-content: center;
}

// ==================== List Items ====================
.list-card-list {
  display: flex;
  flex-direction: column;
}

.list-card-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto auto;
  align-items: center;
  gap: $space-3;
  min-height: 68px;
  padding: $space-3 $space-4;
  border-bottom: 1px solid hsl(var(--border));
  transition: background var(--duration-base) var(--ease-standard);

  &:last-child {
    border-bottom: none;
  }

  &:hover {
    background: var(--wash-hover);
  }

  // Keyboard focus state (accessibility.md requirement)
  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }

  // Interactive row cursor
  &.is-interactive {
    cursor: pointer;
  }

  &.is-highlighted {
    background: var(--wash-hover);
  }
}

.list-card-item-main {
  min-width: 0;
}

.list-card-item-meta {
  min-width: 0;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.list-card-item-badges {
  display: flex;
  align-items: center;
  gap: $space-1;
  min-width: 0;
  flex-shrink: 0;
  white-space: nowrap;
}

.list-card-item-actions {
  display: flex;
  align-items: center;
  gap: $space-1; // Must be >=8px - touch spacing compliance
  flex-shrink: 0;

  // Ensure all buttons meet touch target size
  button {
    min-height: var(--touch-target);
    min-width: var(--touch-target);
  }
}

// ==================== 紧凑态：受限内容区的列表单行 ====================
.list-card--compact {
  box-shadow: none;

  .list-card-empty {
    justify-content: flex-start;
  }

  .list-card-empty-state {
    min-height: 36px;
    align-items: flex-start;
    padding: $space-2 $space-3;
    text-align: left;
  }

  .list-card-item {
    gap: $space-2;
    min-height: 36px; // 列表单行行高
    padding: 0 $space-3;
    color: hsl(var(--foreground));
    font-size: var(--font-size-body);
    font-weight: 500;
    line-height: var(--line-height-body);
  }
}

@media (max-width: 767px) {
  .list-card--compact .list-card-item {
    min-height: var(--touch-target);
  }
}

// ==================== Responsive ====================
@media (max-width: $bp-md - 1) {
  .list-card-header,
  .list-card-item {
    padding-left: $space-3;
    padding-right: $space-3;
  }

  .list-card-item {
    grid-template-columns: minmax(0, 1fr) auto;
  }

  .list-card-item-meta,
  .list-card-item-badges {
    grid-column: 1 / -1;
  }
}

@media (max-width: $bp-sm - 1) {
  .list-card-header {
    min-height: 52px;
    padding: $space-2 $space-4;
    gap: $space-2;
  }

  .list-card-item {
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    row-gap: 6px;
    column-gap: $space-2;
    min-height: 0;
    padding: $space-3 $space-4;
  }

  .list-card-item-main {
    grid-column: 1 / -1;
  }

  .list-card-item-meta {
    grid-column: 1 / -1;
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }

  .list-card-item-badges {
    grid-column: 1 / 2;
    flex-wrap: wrap;
    white-space: normal;
  }

  .list-card-item-actions {
    grid-column: 2 / 3;
    flex-direction: row;
    flex-wrap: nowrap;
    justify-content: flex-end;
    gap: 4px;
  }
}

// ==================== 移动端 v5 子面板皮肤（不影响 compact） ====================
@media (max-width: $bp-sm - 1) {
  .list-card:not(.list-card--compact) {
    overflow: hidden;
    border-color: hsl(var(--border) / 0.55);
    border-radius: var(--mobile-panel-radius);

    .list-card-header {
      min-height: 0;
      padding: 11px $space-4 6px;
      border-bottom: none;
    }

    // 创建入口统一由详情抽屉顶栏「+」承担
    .list-card-actions {
      display: none;
    }

    .list-card-count {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 18px;
      height: 18px;
      padding: 0 5px;
      border-radius: 9999px;
      background: hsl(var(--muted));
      color: hsl(var(--muted-foreground));
      font-size: var(--font-size-caption);
      font-weight: 600;
      line-height: 1;
    }

    .list-card-item {
      --list-card-divider-inset: #{$space-4};

      position: relative;
      grid-template-columns: minmax(0, 1fr) auto;
      row-gap: 0;
      column-gap: 10px;
      padding: 10px $space-3 10px $space-4;
      border-bottom: none;
    }

    .list-card-item + .list-card-item::before {
      content: '';
      position: absolute;
      top: 0;
      left: var(--list-card-divider-inset);
      right: $space-4;
      height: 1px;
      background: hsl(var(--border) / 0.7);
    }

    .list-card-item-main,
    .list-card-item-meta,
    .list-card-item-badges {
      grid-column: 1;
    }

    .list-card-item-meta,
    .list-card-item-badges {
      margin-top: 4px;
    }

    .list-card-item-actions,
    .list-card-item-menu {
      grid-column: 2;
      grid-row: 1 / span 3;
      align-self: center;
    }
  }

  .list-card--with-avatar:not(.list-card--compact) {
    .list-card-item {
      // 16px 行内边距 + 32px 头像 + 8px 间距
      --list-card-divider-inset: 56px;

      grid-template-columns: 32px minmax(0, 1fr) auto;
      column-gap: $space-2;
    }

    .list-card-item .list-card-item-avatar {
      --mobile-avatar-size: 32px;

      display: inline-flex;
      grid-column: 1;
      grid-row: 1 / span 3;
      align-self: center;
      border-radius: 10px;
      font-size: var(--font-size-caption);
    }

    .list-card-item-main,
    .list-card-item-meta,
    .list-card-item-badges {
      grid-column: 2;
    }

    .list-card-item-actions,
    .list-card-item-menu {
      grid-column: 3;
    }
  }

  .list-card--row-menu:not(.list-card--compact) {
    .list-card-item-actions {
      display: none;
    }

    .list-card-item-menu {
      display: flex;
    }

    .list-card-item-menu .list-card-item-menu-trigger {
      width: var(--touch-target);
      height: var(--touch-target);
      margin: -8px -8px -8px 0;
      color: hsl(var(--muted-foreground));
    }
  }
}

// ==================== Disabled State ====================
.list-card-item-actions button[disabled] {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
</style>
