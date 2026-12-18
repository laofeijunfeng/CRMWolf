<script setup lang="ts" generic="T extends { id: string | number }">
/**
 * DetailRowList - 纸面抽屉里的行列表
 *
 * 继承 ListCard 的 DOM 契约（.list-card*、[data-list-card-row-id]、[data-highlighted]、
 * role/tabindex、加载/空态/移动端皮肤），但桌面端不叠卡片：无边框、无圆角、发丝线分隔，
 * 行高压缩到 40px 级别，支持折叠（默认 4 行 + 「还有 N 个」）。
 *
 * 层级约束：ui 层不能引用 crmwolf 组件，行操作菜单、骨架、空态全部用 ui 原语；
 * 移动端行首头像走 #itemAvatar 插槽（由调用方传 MobileMonogram）。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { MoreHorizontal } from 'lucide-vue-next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { getDetailRowActionLabel, type DetailRowAction } from './detailRowActions'

interface Props {
  /** 标题；density='compact' 时作为 aria-label */
  title?: string | undefined
  items: T[]
  emptyText?: string | undefined
  loading?: boolean | undefined
  /** 行是否可点击；函数形式允许混合 */
  rowInteractive?: boolean | ((item: T) => boolean) | undefined
  highlightedItemId?: string | number | null | undefined
  density?: 'default' | 'compact' | undefined
  /** 折叠阈值；false 关闭折叠（如线索跟进需全量展示并滚动到底） */
  collapse?: number | false | undefined
  /** 移动端「···」菜单的行操作 */
  rowActions?: ((item: T) => DetailRowAction[]) | undefined
  /** 行型原语（EntityRow / PersonRow…）经 #itemMain 放入时开启：行型自带内边距与悬停态，列表只提供结构（桌面） */
  plainRows?: boolean | undefined
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  rowActions: undefined,
  title: undefined,
  emptyText: '暂无数据',
  loading: false,
  rowInteractive: false,
  highlightedItemId: null,
  density: 'default',
  collapse: 4,
  class: undefined,
})

const emit = defineEmits<{
  'row-click': [item: T]
}>()

const expanded = ref(false)

// 折叠是桌面纸面抽屉的收口规则；手机沿用旧 ListCard 的全量展示。
const NARROW_QUERY = '(max-width: 767px)'
const narrowViewport = ref<boolean>(
  typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(NARROW_QUERY).matches : false,
)
let narrowMedia: MediaQueryList | undefined
if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
  narrowMedia = window.matchMedia(NARROW_QUERY)
  const onNarrowChange = (event: MediaQueryListEvent): void => {
    narrowViewport.value = event.matches
  }
  narrowMedia.addEventListener('change', onNarrowChange)
  onBeforeUnmount(() => narrowMedia?.removeEventListener('change', onNarrowChange))
}

const collapseLimit = computed<number | false>(() => (narrowViewport.value ? false : props.collapse))

const visibleItems = computed<T[]>(() => {
  if (collapseLimit.value === false || expanded.value) return props.items
  if (props.items.length <= collapseLimit.value) return props.items
  return props.items.slice(0, collapseLimit.value)
})

const hiddenCount = computed<number>(() => props.items.length - visibleItems.value.length)

const isRowInteractive = (item: T): boolean =>
  typeof props.rowInteractive === 'function' ? props.rowInteractive(item) : props.rowInteractive

const isInitialLoading = computed<boolean>(() => props.loading && props.items.length === 0)
const isRefreshing = computed<boolean>(() => props.loading && props.items.length > 0)

// 与 crmwolf/RefreshProgressBar 一致：刷新超过 280ms 才显示进度条，避免快请求闪烁。
const REFRESH_DELAY_MS = 280
const refreshVisible = ref(false)
let refreshTimer: ReturnType<typeof setTimeout> | undefined
watch(isRefreshing, (refreshing) => {
  if (refreshTimer !== undefined) clearTimeout(refreshTimer)
  refreshTimer = undefined
  if (refreshing) {
    refreshTimer = setTimeout(() => {
      refreshVisible.value = true
    }, REFRESH_DELAY_MS)
  } else {
    refreshVisible.value = false
  }
})
onBeforeUnmount(() => {
  if (refreshTimer !== undefined) clearTimeout(refreshTimer)
})

const mobileRowActions = computed<Map<string | number, DetailRowAction[]> | null>(() => {
  const resolve = props.rowActions
  if (resolve === undefined) return null
  return new Map(
    props.items.map((item) => [item.id, resolve(item).filter((action) => action.visible !== false)]),
  )
})

const isNestedInteractiveElement = (target: EventTarget | null, currentTarget: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) return false
  if (target === currentTarget) return false
  const nested = target.closest('button, a, input, select, textarea, [role="button"], [role="link"]')
  return nested !== null && nested !== currentTarget
}

const handleRowClick = (event: MouseEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isRowInteractive(item)) emit('row-click', item)
}

const handleRowKeydown = (event: KeyboardEvent, item: T): void => {
  if (isNestedInteractiveElement(event.target, event.currentTarget)) return
  if (isRowInteractive(item) && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault()
    emit('row-click', item)
  }
}

const runRowAction = (event: Event, action: DetailRowAction, item: T): void => {
  if (action.disabled === true) {
    event.preventDefault()
    return
  }
  action.handler(item as unknown as Record<string, unknown>)
}

</script>

<template>
  <div
    :class="cn('list-card', density === 'compact' && 'list-card--compact', $slots['itemAvatar'] && 'list-card--with-avatar', rowActions && 'list-card--row-menu', plainRows && 'list-card--plain-rows', props.class)"
    :aria-busy="loading"
    :aria-label="density === 'compact' ? title : undefined"
  >
    <div v-if="density !== 'compact' && (title !== undefined || $slots['headerActions'] || $slots['titleHelp'])" class="list-card-header">
      <div class="list-card-title-group">
        <h3 v-if="title !== undefined" class="list-card-title">{{ title }}</h3>
        <slot v-if="$slots['titleHelp']" name="titleHelp" />
        <span v-if="!isInitialLoading && items.length > 0" class="list-card-count" aria-hidden="true">{{ items.length }}</span>
      </div>
      <div v-if="$slots['headerActions']" class="list-card-actions">
        <slot name="headerActions" />
      </div>
    </div>

    <div class="list-card-content">
      <div v-if="refreshVisible" class="list-card-refresh" aria-hidden="true" />
      <span v-if="refreshVisible" class="sr-only" role="status" aria-live="polite">正在刷新…</span>

      <div v-if="isInitialLoading" class="list-card-loading" aria-label="加载中">
        <Skeleton class="mb-3 h-5 w-1/3 rounded-sm" />
        <Skeleton v-for="i in 3" :key="i" class="mb-2 h-10 w-full rounded-sm last:mb-0" />
      </div>

      <div v-else-if="items.length === 0" class="list-card-empty">
        <slot name="empty">
          <Empty density="compact" class="list-card-empty-state w-full" role="status">
            <EmptyHeader>
              <EmptyTitle>{{ emptyText }}</EmptyTitle>
            </EmptyHeader>
          </Empty>
        </slot>
      </div>

      <div v-else class="list-card-list" role="list">
        <div
          v-for="item in visibleItems"
          :key="item.id"
          class="list-card-item"
          :class="{
            'is-interactive': isRowInteractive(item),
            'is-highlighted': highlightedItemId === item.id,
          }"
          :data-list-card-row-id="item.id"
          :data-highlighted="highlightedItemId === item.id ? 'true' : undefined"
          :role="isRowInteractive(item) ? 'button' : undefined"
          :tabindex="isRowInteractive(item) ? 0 : undefined"
          @click="handleRowClick($event, item)"
          @keydown="handleRowKeydown($event, item)"
        >
          <div v-if="$slots['itemAvatar']" class="list-card-item-avatar">
            <slot name="itemAvatar" :item="item" />
          </div>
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
                  :key="`${action.id ?? action.label}-${actionIndex}`"
                >
                  <DropdownMenuSeparator v-if="action.separator" />
                  <DropdownMenuItem
                    class="min-h-touch-target"
                    :class="{ 'text-danger': action.destructive === true || action.risk === 'destructive' }"
                    :disabled="action.disabled === true"
                    :aria-label="getDetailRowActionLabel(action)"
                    @select="runRowAction($event, action, item)"
                  >
                    <component :is="action.icon" v-if="action.icon" aria-hidden="true" />
                    <span class="flex min-w-0 flex-col">
                      <span>{{ action.label }}</span>
                      <span v-if="action.disabled === true && Boolean(action.disabledReason?.trim())" class="text-caption text-muted-foreground">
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
      <button
        v-if="hiddenCount > 0"
        type="button"
        class="list-card-more"
        @click="expanded = true"
      >
        还有 {{ hiddenCount }} 个
      </button>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.list-card {
  display: flex;
  flex-direction: column;
  height: auto;
  min-width: 0;
  background: transparent;
  border: 0;
  border-radius: 0;
}

.list-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 0 $space-2;
  border-bottom: 1px solid var(--hairline);
}

.list-card-title-group {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.list-card-title {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: var(--line-height-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

.list-card-count,
.list-card-item-avatar,
.list-card-item-menu {
  display: none;
}

.list-card-actions {
  display: flex;
  align-items: center;
  gap: $space-1;
}

.list-card-content {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
}

.list-card-refresh {
  position: sticky;
  top: 0;
  z-index: 2;
  pointer-events: none;
  height: 2px;
  margin-bottom: -2px;
  overflow: hidden;
  background: color-mix(in srgb, hsl(var(--brand)) 15%, transparent);

  &::after {
    content: '';
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 40%;
    background: hsl(var(--brand));
    animation: list-card-refresh-slide 1.2s var(--ease-standard) infinite;
  }
}

@keyframes list-card-refresh-slide {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(250%);
  }
}

.list-card-loading {
  padding: $space-3 $space-4;
}

.list-card-empty {
  display: flex;
  align-items: center;
  justify-content: center;
}

.list-card-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.list-card-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto auto;
  align-items: center;
  gap: $space-2;
  min-height: 40px;
  padding: 2px 8px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
  }

  &:focus-visible {
    outline: 2px solid color-mix(in srgb, hsl(var(--ring)) 50%, transparent);
    outline-offset: 2px;
  }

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
  line-height: var(--line-height-caption);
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
  gap: 4px;
  flex-shrink: 0;
  opacity: 0;
  transition: opacity var(--duration-base) var(--ease-standard);
}

.list-card-item:hover .list-card-item-actions,
.list-card-item:focus-within .list-card-item-actions {
  opacity: 1;
}

@media (hover: none) {
  .list-card-item-actions {
    opacity: 1;
  }
}

.list-card-more {
  align-self: flex-start;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  line-height: 20px;
  cursor: pointer;
  transition:
    background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard);

  &:hover {
    background: var(--wash-hover);
    color: hsl(var(--foreground));
  }
}

.list-card--compact {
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
    min-height: 36px;
    padding: 0 $space-3;
    color: hsl(var(--foreground));
    font-size: var(--font-size-body);
    font-weight: 500;
    line-height: var(--line-height-body);
  }
}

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


// 桌面空态收成一行说明（移动端保持旧卡片的居中紧凑空态）。
@media (min-width: $bp-sm) {
  .list-card-empty-state {
    min-height: 24px;
    align-items: center;
    justify-content: flex-start;
    padding: 0 8px;
    text-align: left;
  }
}
// 行型原语经 #itemMain 放入时：行型自带内边距、圆角与悬停态，列表外壳退成纯结构（折叠 / 状态 / 语义）。
@media (min-width: $bp-sm) {
  .list-card--plain-rows .list-card-item {
    grid-template-columns: minmax(0, 1fr);
    padding: 0;
    background: transparent;

    &.is-highlighted {
      border-radius: var(--radius-md);
      background: var(--wash-hover);
    }
  }

  .list-card--plain-rows .list-card-item-actions {
    grid-column: 1 / -1;
  }
}

// ==================== 移动端（<768px）：复刻旧 ListCard 卡片皮肤 ====================
// 旧 ListCard 根是 crmwolf/Card（白卡 + 发丝边 + shadow-1），这里在手机上还原同样的外壳、
// 标题档位、元信息换行与 44px 触控下限；桌面保持纸面（透明、发丝线）。
@media (max-width: $bp-sm - 1) {
  .list-card {
    background: hsl(var(--card));
    border: 1px solid var(--hairline);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-1);
  }

  .list-card-title {
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    font-weight: 600;
    color: hsl(var(--foreground));
  }

  .list-card-list {
    gap: 0;
  }

  .list-card-header {
    min-height: 52px;
    padding: $space-2 $space-4;
    gap: $space-2;
  }

  .list-card-item {
    row-gap: 6px;
    column-gap: $space-2;
    padding: $space-3 $space-4;
  }

  .list-card-item-main,
  .list-card-item-meta {
    grid-column: 1 / -1;
  }

  .list-card-item-meta {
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
    opacity: 1;
  }

  .list-card-item-actions button {
    min-height: var(--touch-target);
    min-width: var(--touch-target);
  }
}

// v5 子面板皮肤（不影响 compact）
@media (max-width: $bp-sm - 1) {
  .list-card--compact .list-card-item {
    min-height: var(--touch-target);
  }

  .list-card:not(.list-card--compact) {
    overflow: hidden;
    border-color: hsl(var(--border) / 0.55);
    border-radius: var(--mobile-panel-radius);

    .list-card-header {
      min-height: 0;
      padding: 11px $space-4 6px;
      border-bottom: none;
    }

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
      border-radius: var(--radius-pill);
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
      min-height: 0;
      padding: 10px $space-3 10px $space-4;
      border-radius: 0;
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

.list-card-item-actions button[disabled] {
  opacity: var(--disabled-opacity);
  cursor: not-allowed;
}
</style>
