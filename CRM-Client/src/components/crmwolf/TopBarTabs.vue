<script setup lang="ts">
/**
 * TopBarTabs - TopBar 列表页筛选导航
 *
 * 基于 shadcn-vue Tabs 组件实现 Underline 模式（MASTER.md §5.5）
 * 用途：列表页筛选 tabs（全部客户/公海客户等）
 *
 * 设计规范（Underline 模式 - 轻量扁平）：
 * - 无容器背景（扁平）
 * - Active：主色文字 + 加粗
 * - Hover：浅 blue 背景（非激活态）
 * - Touch Target：44px（移动端合规）
 * - Badge：支持显示待办数量（红色徽标）
 * - 参考 shadcn-vue 官网顶部导航样式
 */
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { TabItem } from '@/stores/header'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Popover,
  PopoverAnchor,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import {
  Bookmark,
  Check,
  ChevronDown,
  Copy,
  Layers,
  ListPlus,
  MoreHorizontal,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  Trash2,
  Users,
} from 'lucide-vue-next'
import type { CustomViewTemplate } from '@/composables/useCustomFilterViews'
import type { ListFilterField } from './listFilterTypes'
import {
  buildFilterSummaryItems,
  DATA_TABLE_FILTER_FIELDS_KEY,
  type FilterSummaryItem,
} from './listViewState'

export type { CustomViewTemplate }

// ==================== Types ====================
interface Props {
  /** Tab 列表 */
  tabs: TabItem[]
  /** 当前激活的 Tab */
  activeTab: string
  /** 是否展示自定义视图操作菜单、溢出折叠与新建按钮（移动端仅展示名称，操作留给桌面端） */
  showCustomMenu?: boolean
  /** 是否展示 Tab 悬停筛选摘要与行内操作菜单（看板等自带筛选/目录管理的页面可关闭，仍保留溢出折叠与新建按钮） */
  showTabPopover?: boolean
  /** 是否展示无外框新建自定义视图按钮（ListPlus） */
  canAddView?: boolean
  /** 可选推荐模板（非空时，点击「+」展开空白视图 + 推荐模板下拉菜单） */
  viewTemplates?: CustomViewTemplate[] | undefined
  /** 可选筛选字段定义（未传时自动从 DataTable 注入） */
  filterFields?: ListFilterField[] | undefined
  /** 新建自定义视图按钮文案（默认「新增自定义视图」，看板可覆盖为「新建看板」） */
  addViewLabel?: string
  /** 新建按钮图标（默认 list-plus） */
  addViewIcon?: 'list-plus' | 'plus'
  /** 新建按钮测试定位标识 */
  addViewTestId?: string | undefined
  /** 模板下拉中空白项标题 */
  blankViewTitle?: string
  /** 模板下拉中空白项说明 */
  blankViewDescription?: string
  /** 额外 class */
  class?: string | undefined
}

const props = withDefaults(defineProps<Props>(), {
  showCustomMenu: true,
  showTabPopover: true,
  canAddView: false,
  viewTemplates: undefined,
  filterFields: undefined,
  addViewLabel: '新增自定义视图',
  addViewIcon: 'list-plus',
  addViewTestId: undefined,
  blankViewTitle: '空白视图',
  blankViewDescription: '从空白筛选条件开始创建',
  class: '',
})

const emit = defineEmits<{
  'update:activeTab': [value: string]
  'change': [value: string]
  'add-view': []
  'add-view-template': [template: CustomViewTemplate]
}>()
const injectedFilterFields = inject(DATA_TABLE_FILTER_FIELDS_KEY, null)

// ==================== State ====================
const hoveredTabKey = ref<string | null>(null)
const menuOpenTabKey = ref<string | null>(null)
const overflowOpen = ref(false)
const overflowMenuTabKey = ref<string | null>(null)
const shellRef = ref<HTMLElement | null>(null)
const measureRef = ref<HTMLElement | null>(null)
const trailingRef = ref<HTMLElement | null>(null)
const visibleTabCount = ref<number | null>(null)

let openTimer: ReturnType<typeof setTimeout> | null = null
let closeTimer: ReturnType<typeof setTimeout> | null = null
let resizeObserver: ResizeObserver | null = null

const TAB_LIST_GAP = 6
const SHELL_GAP = 4
const ADD_VIEW_BTN_WIDTH = 32
const OVERFLOW_BTN_RESERVE = 68
const DIVIDER_FALLBACK_WIDTH = 9
// ==================== Computed ====================
const activeTabKey = computed(() => props.activeTab)
const resolvedFilterFields = computed<ListFilterField[]>(() =>
  props.filterFields ?? injectedFilterFields?.value ?? []
)
const showAddViewButton = computed(() => props.showCustomMenu && props.canAddView)
const hasViewTemplates = computed(() => (props.viewTemplates?.length ?? 0) > 0)
const visibleTabs = computed<TabItem[]>(() => {
  if (!props.showCustomMenu || visibleTabCount.value === null || visibleTabCount.value >= props.tabs.length) {
    return props.tabs
  }
  return props.tabs.slice(0, visibleTabCount.value)
})
const overflowTabs = computed<TabItem[]>(() => {
  if (!props.showCustomMenu || visibleTabCount.value === null || visibleTabCount.value >= props.tabs.length) {
    return []
  }
  return props.tabs.slice(visibleTabCount.value)
})
const hasActiveOverflowTab = computed(() =>
  overflowTabs.value.some((tab) => tab.key === activeTabKey.value)
)
// ==================== Methods ====================
type NormalizedTabScope = 'built-in' | 'team' | 'personal'

function isCustomView(tab: TabItem): boolean {
  return (
    tab.viewKind === 'custom'
    || tab.isCustomView === true
    || tab.viewScope === 'team'
    || tab.viewScope === 'personal'
  )
}

function getTabScope(tab: TabItem): NormalizedTabScope {
  if (tab.viewScope !== undefined) return tab.viewScope
  return isCustomView(tab) ? 'personal' : 'built-in'
}

function isTeamView(tab: TabItem): boolean {
  return getTabScope(tab) === 'team'
}

function shouldShowDividerBefore(tabs: readonly TabItem[], index: number): boolean {
  if (index <= 0) return false
  const prev = tabs[index - 1]
  const curr = tabs[index]
  if (prev === undefined || curr === undefined) return false
  return curr.dividerBefore === true || getTabScope(prev) !== getTabScope(curr)
}

function handleTabChange(key: string): void {
  if (key === activeTabKey.value) return
  emit('update:activeTab', key)
  emit('change', key)
}

function hasBadge(tab: TabItem): boolean {
  if (tab.badge === undefined || tab.badge === '') return false
  if (tab.badgeTone === 'muted') return true
  return tab.badge !== 0
}

function hasCustomMenu(tab: TabItem): boolean {
  return props.showCustomMenu && props.showTabPopover && isCustomView(tab)
}
function getTabFilterSummary(tab: TabItem): FilterSummaryItem[] {
  if (tab.filterSummary !== undefined) return tab.filterSummary
  if (tab.filterConditions !== undefined && tab.filterConditions.length > 0 && resolvedFilterFields.value.length > 0) {
    return buildFilterSummaryItems(tab.filterConditions, resolvedFilterFields.value)
  }
  return []
}

function shouldShowPopover(tab: TabItem): boolean {
  if (!props.showCustomMenu || !props.showTabPopover) return false
  if (isCustomView(tab)) return true
  return getTabFilterSummary(tab).length > 0
}

function clearHoverTimers(): void {
  if (openTimer !== null) {
    clearTimeout(openTimer)
    openTimer = null
  }
  if (closeTimer !== null) {
    clearTimeout(closeTimer)
    closeTimer = null
  }
}

function scheduleOpen(tabKey: string): void {
  if (closeTimer !== null) {
    clearTimeout(closeTimer)
    closeTimer = null
  }
  if (hoveredTabKey.value === tabKey) return
  if (openTimer !== null) {
    clearTimeout(openTimer)
    openTimer = null
  }
  if (hoveredTabKey.value !== null && menuOpenTabKey.value === null) {
    hoveredTabKey.value = tabKey
    return
  }
  openTimer = setTimeout(() => {
    hoveredTabKey.value = tabKey
    openTimer = null
  }, 160)
}

function scheduleClose(tabKey: string): void {
  if (openTimer !== null) {
    clearTimeout(openTimer)
    openTimer = null
  }
  if (menuOpenTabKey.value === tabKey) return
  if (closeTimer !== null) {
    clearTimeout(closeTimer)
  }
  closeTimer = setTimeout(() => {
    if (hoveredTabKey.value === tabKey && menuOpenTabKey.value !== tabKey) {
      hoveredTabKey.value = null
    }
    closeTimer = null
  }, 150)
}

function keepOpen(tabKey: string): void {
  clearHoverTimers()
  hoveredTabKey.value = tabKey
}

function isPopoverOpen(tabKey: string): boolean {
  return hoveredTabKey.value === tabKey || menuOpenTabKey.value === tabKey
}

function handlePopoverOpenChange(tabKey: string, open: boolean): void {
  if (open) return
  if (menuOpenTabKey.value === tabKey) return
  if (hoveredTabKey.value === tabKey) {
    hoveredTabKey.value = null
  }
}

function handleMenuOpenChange(tabKey: string, open: boolean): void {
  if (open) {
    clearHoverTimers()
    menuOpenTabKey.value = tabKey
    hoveredTabKey.value = tabKey
    return
  }
  if (menuOpenTabKey.value === tabKey) {
    menuOpenTabKey.value = null
  }
}

function closeTabOverlays(): void {
  clearHoverTimers()
  menuOpenTabKey.value = null
  hoveredTabKey.value = null
  overflowMenuTabKey.value = null
  overflowOpen.value = false
}

function handleUpdateFromCurrent(tab: TabItem): void {
  closeTabOverlays()
  tab.onUpdateFromCurrent?.()
}

function handleRename(tab: TabItem): void {
  closeTabOverlays()
  tab.onRename?.()
}

function handleMoveToFirst(tab: TabItem): void {
  closeTabOverlays()
  tab.onMoveToFirst?.()
}

function handleDuplicate(tab: TabItem): void {
  closeTabOverlays()
  tab.onDuplicate?.()
}

function handleDelete(tab: TabItem): void {
  closeTabOverlays()
  tab.onDelete?.()
}
function handleOverflowSelect(tab: TabItem): void {
  if (tab.disabled === true) return
  overflowMenuTabKey.value = null
  overflowOpen.value = false
  handleTabChange(tab.key)
}

function handleOverflowOpenChange(open: boolean): void {
  if (!open && overflowMenuTabKey.value !== null) return
  overflowOpen.value = open
  if (!open) {
    overflowMenuTabKey.value = null
  }
}

function handleOverflowMenuOpenChange(tabKey: string, open: boolean): void {
  if (open) {
    overflowMenuTabKey.value = tabKey
    return
  }
  if (overflowMenuTabKey.value === tabKey) {
    overflowMenuTabKey.value = null
  }
}

function getMeasuredWidth(el: HTMLElement): number {
  return Math.ceil(el.getBoundingClientRect().width || el.offsetWidth)
}

function getMeasuredDividerOuterWidth(el: HTMLElement | undefined): number {
  if (!el) return DIVIDER_FALLBACK_WIDTH
  const rectWidth = getMeasuredWidth(el)
  if (rectWidth <= 0) return DIVIDER_FALLBACK_WIDTH
  if (typeof window !== 'undefined' && typeof window.getComputedStyle === 'function') {
    const style = window.getComputedStyle(el)
    const marginLeft = Number.parseFloat(style.marginLeft) || 0
    const marginRight = Number.parseFloat(style.marginRight) || 0
    return Math.ceil(rectWidth + marginLeft + marginRight)
  }
  return rectWidth
}

function recalculateVisibleTabs(): void {
  if (!props.showCustomMenu) {
    visibleTabCount.value = null
    return
  }
  const shellEl = shellRef.value
  const measureEl = measureRef.value
  if (!shellEl || !measureEl || props.tabs.length === 0) {
    visibleTabCount.value = null
    return
  }

  const containerWidth = shellEl.clientWidth
  if (containerWidth <= 0) {
    visibleTabCount.value = null
    return
  }

  const tabEls = Array.from(measureEl.querySelectorAll<HTMLElement>('.tabs-measure-item'))
  if (tabEls.length !== props.tabs.length) {
    visibleTabCount.value = null
    return
  }

  const itemWidths = tabEls.map((el) => getMeasuredWidth(el))
  if (itemWidths.every((w) => w <= 0)) {
    visibleTabCount.value = null
    return
  }

  const dividerEls = Array.from(measureEl.querySelectorAll<HTMLElement>('.top-bar-tabs-divider'))
  let dividerCursor = 0
  const dividerWidths = props.tabs.map((_, idx) => {
    if (!shouldShowDividerBefore(props.tabs, idx)) return 0
    const dividerEl = dividerEls[dividerCursor]
    dividerCursor += 1
    return getMeasuredDividerOuterWidth(dividerEl)
  })

  const addReserve = showAddViewButton.value ? ADD_VIEW_BTN_WIDTH + SHELL_GAP : 0
  const trailingWidth = trailingRef.value ? getMeasuredWidth(trailingRef.value) : 0
  const trailingReserve = trailingWidth > 0 ? trailingWidth + SHELL_GAP : 0
  const fixedReserve = addReserve + trailingReserve
  const totalTabsWidth = itemWidths.reduce((sum, width, idx) => {
    if (idx === 0) return width
    const dividerWidth = dividerWidths[idx] ?? 0
    const separatorWidth = dividerWidth > 0 ? TAB_LIST_GAP + dividerWidth + TAB_LIST_GAP : TAB_LIST_GAP
    return sum + separatorWidth + width
  }, 0)

  if (totalTabsWidth <= containerWidth - fixedReserve) {
    visibleTabCount.value = null
    overflowOpen.value = false
    overflowMenuTabKey.value = null
    return
  }

  const overflowReserve = OVERFLOW_BTN_RESERVE + SHELL_GAP
  const budget = Math.max(0, containerWidth - fixedReserve - overflowReserve)
  let used = 0
  let count = 0
  for (let idx = 0; idx < itemWidths.length; idx += 1) {
    const width = itemWidths[idx] ?? 0
    const dividerWidth = dividerWidths[idx] ?? 0
    const separatorWidth = count === 0
      ? 0
      : dividerWidth > 0
        ? TAB_LIST_GAP + dividerWidth + TAB_LIST_GAP
        : TAB_LIST_GAP
    const nextUsed = used + separatorWidth + width
    if (count > 0 && nextUsed > budget) break
    used = nextUsed
    count += 1
    if (used > budget) break
  }

  visibleTabCount.value = Math.max(1, count)
}
onMounted(() => {
  void nextTick(() => {
    recalculateVisibleTabs()
    const shellEl = shellRef.value
    if (shellEl && typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => {
        recalculateVisibleTabs()
      })
      resizeObserver.observe(shellEl)
    }
  })
})

watch(
  () => [props.tabs, props.showCustomMenu, props.canAddView] as const,
  () => {
    void nextTick(recalculateVisibleTabs)
  },
  { deep: false }
)

onBeforeUnmount(() => {
  clearHoverTimers()
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <div ref="shellRef" :class="cn('top-bar-tabs-shell', props.class)">
    <div
      v-if="showCustomMenu"
      ref="measureRef"
      class="tabs-measure-strip"
      aria-hidden="true"
    >
      <template v-for="(tab, index) in tabs" :key="`measure:${tab.key}`">
        <span
          v-if="shouldShowDividerBefore(tabs, index)"
          class="top-bar-tabs-divider"
          aria-hidden="true"
        />
        <span class="tabs-measure-item">
          <span class="tab-trigger-content">
            <Users
              v-if="isTeamView(tab)"
              class="top-bar-tab-team-icon"
              aria-hidden="true"
            />
            <Bookmark
              v-else-if="isCustomView(tab)"
              class="tab-custom-icon"
              aria-hidden="true"
            />
            {{ tab.label }}
            <span v-if="hasBadge(tab)" :class="tab.badgeTone === 'muted' ? 'text-caption font-normal tabular-nums opacity-70' : 'tab-badge ml-1'">{{ tab.badge }}</span>
          </span>
        </span>
      </template>
    </div>

    <div class="tabs-scroll-viewport">
      <Tabs
        :model-value="activeTabKey"
        class="top-bar-tabs"
        @update:model-value="handleTabChange"
      >
        <TabsList class="tabs-list-underline">
          <template v-for="(tab, index) in visibleTabs" :key="tab.key">
            <span
              v-if="shouldShowDividerBefore(visibleTabs, index)"
              class="top-bar-tabs-divider"
              aria-hidden="true"
            />
            <div
              class="tabs-item"
              @mouseenter="shouldShowPopover(tab) && scheduleOpen(tab.key)"
              @mouseleave="shouldShowPopover(tab) && scheduleClose(tab.key)"
            >
              <Popover
                v-if="shouldShowPopover(tab)"
                :open="isPopoverOpen(tab.key)"
                @update:open="(open) => handlePopoverOpenChange(tab.key, open)"
              >
                <PopoverAnchor as-child>
                  <TabsTrigger
                    :value="tab.key"
                    :disabled="tab.disabled ?? false"
                    :data-testid="tab.testId"
                    class="tabs-trigger-underline"
                  >
                    <span class="tab-trigger-content">
                      <Users
                        v-if="isTeamView(tab)"
                        class="top-bar-tab-team-icon"
                        aria-hidden="true"
                      />
                      <Bookmark
                        v-else-if="isCustomView(tab)"
                        class="tab-custom-icon"
                        aria-hidden="true"
                      />
                      {{ tab.label }}
                      <span
                        v-if="hasBadge(tab) && tab.badgeTone === 'muted'"
                        class="text-caption font-normal tabular-nums opacity-70"
                      >
                        {{ tab.badge }}
                      </span>
                      <Badge
                        v-else-if="hasBadge(tab)"
                        variant="destructive"
                        class="ml-1 tab-badge"
                      >
                        {{ tab.badge }}
                      </Badge>
                    </span>
                  </TabsTrigger>
                </PopoverAnchor>

                <PopoverContent
                  side="bottom"
                  align="start"
                  :side-offset="8"
                  class="tab-view-popover"
                  @open-auto-focus.prevent
                  @mouseenter="keepOpen(tab.key)"
                  @mouseleave="scheduleClose(tab.key)"
                >
                  <div class="tab-popover-header">
                    <div class="tab-popover-title">
                      <span class="tab-popover-title-text">{{ tab.label }}</span>
                      <span
                        v-if="isTeamView(tab)"
                        class="tab-popover-badge tab-popover-badge--team"
                      >
                        团队共享
                      </span>
                      <span
                        v-else-if="isCustomView(tab)"
                        class="tab-popover-badge"
                      >
                        自定义
                      </span>
                    </div>

                    <DropdownMenu
                      v-if="hasCustomMenu(tab)"
                      :open="menuOpenTabKey === tab.key"
                      @update:open="(open) => handleMenuOpenChange(tab.key, open)"
                    >
                      <Tooltip>
                        <TooltipTrigger as-child>
                          <DropdownMenuTrigger as-child>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon"
                              class="tab-popover-more"
                              aria-label="视图操作"
                              @click.stop
                            >
                              <MoreHorizontal class="size-4" aria-hidden="true" />
                            </Button>
                          </DropdownMenuTrigger>
                        </TooltipTrigger>
                        <TooltipContent side="top">视图操作</TooltipContent>
                      </Tooltip>
                      <DropdownMenuContent
                        align="start"
                        side="right"
                        :side-offset="6"
                        class="tab-menu-content"
                      >
                        <template v-if="isTeamView(tab)">
                          <template v-if="tab.canManageTeamView === true">
                            <DropdownMenuItem
                              v-if="tab.onUpdateFromCurrent"
                              class="tab-menu-item"
                              @select="handleUpdateFromCurrent(tab)"
                            >
                              <RefreshCw class="size-3.5" aria-hidden="true" />
                              <span>用当前条件更新团队视图</span>
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              v-if="tab.onRename"
                              class="tab-menu-item"
                              @select="handleRename(tab)"
                            >
                              <Pencil class="size-3.5" aria-hidden="true" />
                              <span>重命名团队视图</span>
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              v-if="tab.onMoveToFirst"
                              class="tab-menu-item"
                              @select="handleMoveToFirst(tab)"
                            >
                              <Pin class="size-3.5" aria-hidden="true" />
                              <span>置顶到团队视图首位</span>
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              v-if="tab.onDuplicate"
                              class="tab-menu-item"
                              @select="handleDuplicate(tab)"
                            >
                              <Copy class="size-3.5" aria-hidden="true" />
                              <span>复制为我的视图</span>
                            </DropdownMenuItem>
                            <DropdownMenuSeparator
                              v-if="tab.onDelete && (tab.onUpdateFromCurrent || tab.onRename || tab.onMoveToFirst || tab.onDuplicate)"
                            />
                            <DropdownMenuItem
                              v-if="tab.onDelete"
                              class="tab-menu-item tab-menu-item--danger"
                              @select="handleDelete(tab)"
                            >
                              <Trash2 class="size-3.5" aria-hidden="true" />
                              <span>删除团队视图</span>
                            </DropdownMenuItem>
                          </template>
                          <DropdownMenuItem
                            v-else-if="tab.onDuplicate"
                            class="tab-menu-item"
                            @select="handleDuplicate(tab)"
                          >
                            <Copy class="size-3.5" aria-hidden="true" />
                            <span>复制为我的视图</span>
                          </DropdownMenuItem>
                        </template>
                        <template v-else>
                          <DropdownMenuItem
                            v-if="tab.onRename"
                            class="tab-menu-item"
                            @select="handleRename(tab)"
                          >
                            <Pencil class="size-3.5" aria-hidden="true" />
                            <span>重命名</span>
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            v-if="tab.onMoveToFirst"
                            class="tab-menu-item"
                            @select="handleMoveToFirst(tab)"
                          >
                            <Pin class="size-3.5" aria-hidden="true" />
                            <span>置顶</span>
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            v-if="tab.onDuplicate"
                            class="tab-menu-item"
                            @select="handleDuplicate(tab)"
                          >
                            <Copy class="size-3.5" aria-hidden="true" />
                            <span>复制</span>
                          </DropdownMenuItem>
                          <DropdownMenuSeparator
                            v-if="tab.onDelete && (tab.onRename || tab.onMoveToFirst || tab.onDuplicate)"
                          />
                          <DropdownMenuItem
                            v-if="tab.onDelete"
                            class="tab-menu-item tab-menu-item--danger"
                            @select="handleDelete(tab)"
                          >
                            <Trash2 class="size-3.5" aria-hidden="true" />
                            <span>删除</span>
                          </DropdownMenuItem>
                        </template>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>

                  <template v-if="getTabFilterSummary(tab).length > 0">
                    <div class="tab-popover-label">
                      当前筛选条件（{{ getTabFilterSummary(tab).length }} 项）
                    </div>
                    <div class="tab-popover-conditions">
                      <div
                        v-for="item in getTabFilterSummary(tab)"
                        :key="item.id"
                        class="tab-popover-condition"
                      >
                        <span class="tab-popover-condition-field">{{ item.fieldLabel }}</span>
                        <span v-if="item.operatorLabel" class="tab-popover-condition-op">{{ item.operatorLabel }}</span>
                        <span v-if="item.valueLabel" class="tab-popover-condition-value">{{ item.valueLabel }}</span>
                      </div>
                    </div>
                  </template>
                  <div v-else class="tab-popover-empty">
                    <div class="tab-popover-empty-title">无筛选</div>
                    <div class="tab-popover-empty-desc">
                      {{ isTeamView(tab) ? '该团队视图暂未设置默认筛选条件' : '点击右侧筛选图标配置条件并自动保存' }}
                    </div>
                  </div>
                </PopoverContent>
              </Popover>

              <TabsTrigger
                v-else
                :value="tab.key"
                :disabled="tab.disabled ?? false"
                :data-testid="tab.testId"
                class="tabs-trigger-underline"
              >
                <span class="tab-trigger-content">
                  <Users
                    v-if="isTeamView(tab)"
                    class="top-bar-tab-team-icon"
                    aria-hidden="true"
                  />
                  <Bookmark
                    v-else-if="showCustomMenu && isCustomView(tab)"
                    class="tab-custom-icon"
                    aria-hidden="true"
                  />
                  {{ tab.label }}
                  <span
                    v-if="hasBadge(tab) && tab.badgeTone === 'muted'"
                    class="text-caption font-normal tabular-nums opacity-70"
                  >
                    {{ tab.badge }}
                  </span>
                  <Badge
                    v-else-if="hasBadge(tab)"
                    variant="destructive"
                    class="ml-1 tab-badge"
                  >
                    {{ tab.badge }}
                  </Badge>
                </span>
              </TabsTrigger>
            </div>
          </template>
        </TabsList>
      </Tabs>
    </div>

    <Popover
      v-if="overflowTabs.length > 0"
      :open="overflowOpen"
      @update:open="handleOverflowOpenChange"
    >
      <PopoverTrigger as-child>
        <button
          type="button"
          class="tabs-overflow-trigger"
          :class="{ 'tabs-overflow-trigger--active': hasActiveOverflowTab }"
          :aria-label="`展开更多视图（还有 ${overflowTabs.length} 个）`"
        >
          <span>+{{ overflowTabs.length }}</span>
          <ChevronDown class="size-3.5" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="end"
        :side-offset="8"
        class="tabs-overflow-popover"
      >
        <div class="tabs-overflow-header">
          {{ overflowTabs.length }} 个更多视图
        </div>
        <div class="tabs-overflow-list" role="listbox" aria-label="更多视图列表">
          <div
            v-for="tab in overflowTabs"
            :key="tab.key"
            class="tabs-overflow-item"
            :class="{
              'tabs-overflow-item--active': tab.key === activeTabKey,
              'tabs-overflow-item--disabled': tab.disabled,
            }"
          >
            <button
              type="button"
              class="tabs-overflow-item-main"
              :disabled="tab.disabled ?? false"
              @click="handleOverflowSelect(tab)"
            >
              <Users
                v-if="isTeamView(tab)"
                class="tabs-overflow-item-icon tabs-overflow-item-icon--team"
                aria-hidden="true"
              />
              <Bookmark
                v-else-if="isCustomView(tab)"
                class="tabs-overflow-item-icon tabs-overflow-item-icon--custom"
                aria-hidden="true"
              />
              <Layers
                v-else
                class="tabs-overflow-item-icon size-3.5"
                aria-hidden="true"
              />
              <span class="tabs-overflow-item-label">{{ tab.label }}</span>
              <span v-if="isTeamView(tab)" class="tabs-overflow-item-badge">团队共享</span>
              <span
                v-if="hasBadge(tab) && tab.badgeTone === 'muted'"
                class="shrink-0 text-caption font-normal tabular-nums text-muted-foreground"
              >
                {{ tab.badge }}
              </span>
              <Badge
                v-else-if="hasBadge(tab)"
                variant="destructive"
                class="tab-badge"
              >
                {{ tab.badge }}
              </Badge>
              <Check
                v-if="tab.key === activeTabKey"
                class="tabs-overflow-item-check size-3.5"
                aria-hidden="true"
              />
            </button>

            <DropdownMenu
              v-if="hasCustomMenu(tab)"
              :open="overflowMenuTabKey === tab.key"
              @update:open="(open) => handleOverflowMenuOpenChange(tab.key, open)"
            >
              <Tooltip>
                <TooltipTrigger as-child>
                  <DropdownMenuTrigger as-child>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      class="tabs-overflow-item-more"
                      aria-label="视图操作"
                      @click.stop
                    >
                      <MoreHorizontal class="size-3.5" aria-hidden="true" />
                    </Button>
                  </DropdownMenuTrigger>
                </TooltipTrigger>
                <TooltipContent side="top">视图操作</TooltipContent>
              </Tooltip>
              <DropdownMenuContent
                align="start"
                side="right"
                :side-offset="6"
                class="tab-menu-content"
              >
                <template v-if="isTeamView(tab)">
                  <template v-if="tab.canManageTeamView === true">
                    <DropdownMenuItem
                      v-if="tab.onUpdateFromCurrent"
                      class="tab-menu-item"
                      @select="handleUpdateFromCurrent(tab)"
                    >
                      <RefreshCw class="size-3.5" aria-hidden="true" />
                      <span>用当前条件更新团队视图</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      v-if="tab.onRename"
                      class="tab-menu-item"
                      @select="handleRename(tab)"
                    >
                      <Pencil class="size-3.5" aria-hidden="true" />
                      <span>重命名团队视图</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      v-if="tab.onMoveToFirst"
                      class="tab-menu-item"
                      @select="handleMoveToFirst(tab)"
                    >
                      <Pin class="size-3.5" aria-hidden="true" />
                      <span>置顶到团队视图首位</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      v-if="tab.onDuplicate"
                      class="tab-menu-item"
                      @select="handleDuplicate(tab)"
                    >
                      <Copy class="size-3.5" aria-hidden="true" />
                      <span>复制为我的视图</span>
                    </DropdownMenuItem>
                    <DropdownMenuSeparator
                      v-if="tab.onDelete && (tab.onUpdateFromCurrent || tab.onRename || tab.onMoveToFirst || tab.onDuplicate)"
                    />
                    <DropdownMenuItem
                      v-if="tab.onDelete"
                      class="tab-menu-item tab-menu-item--danger"
                      @select="handleDelete(tab)"
                    >
                      <Trash2 class="size-3.5" aria-hidden="true" />
                      <span>删除团队视图</span>
                    </DropdownMenuItem>
                  </template>
                  <DropdownMenuItem
                    v-else-if="tab.onDuplicate"
                    class="tab-menu-item"
                    @select="handleDuplicate(tab)"
                  >
                    <Copy class="size-3.5" aria-hidden="true" />
                    <span>复制为我的视图</span>
                  </DropdownMenuItem>
                </template>
                <template v-else>
                  <DropdownMenuItem
                    v-if="tab.onRename"
                    class="tab-menu-item"
                    @select="handleRename(tab)"
                  >
                    <Pencil class="size-3.5" aria-hidden="true" />
                    <span>重命名</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    v-if="tab.onMoveToFirst"
                    class="tab-menu-item"
                    @select="handleMoveToFirst(tab)"
                  >
                    <Pin class="size-3.5" aria-hidden="true" />
                    <span>置顶</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    v-if="tab.onDuplicate"
                    class="tab-menu-item"
                    @select="handleDuplicate(tab)"
                  >
                    <Copy class="size-3.5" aria-hidden="true" />
                    <span>复制</span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator
                    v-if="tab.onDelete && (tab.onRename || tab.onMoveToFirst || tab.onDuplicate)"
                  />
                  <DropdownMenuItem
                    v-if="tab.onDelete"
                    class="tab-menu-item tab-menu-item--danger"
                    @select="handleDelete(tab)"
                  >
                    <Trash2 class="size-3.5" aria-hidden="true" />
                    <span>删除</span>
                  </DropdownMenuItem>
                </template>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      </PopoverContent>
    </Popover>
    <DropdownMenu v-if="showAddViewButton && hasViewTemplates">
      <Tooltip>
        <TooltipTrigger as-child>
          <DropdownMenuTrigger as-child>
            <button
              type="button"
              class="tabs-add-view-btn"
              :aria-label="props.addViewLabel"
              :data-testid="props.addViewTestId"
            >
              <Plus v-if="props.addViewIcon === 'plus'" class="size-4" aria-hidden="true" />
              <ListPlus v-else class="size-4" aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
        </TooltipTrigger>
        <TooltipContent>{{ props.addViewLabel }}</TooltipContent>
      </Tooltip>
      <DropdownMenuContent
        align="start"
        side="bottom"
        :side-offset="8"
        class="tab-template-menu-content"
      >
        <DropdownMenuItem
          class="tab-template-menu-item"
          @select="emit('add-view')"
        >
          <Plus class="tab-template-menu-icon size-4" aria-hidden="true" />
          <div class="tab-template-menu-text">
            <span class="tab-template-menu-title">{{ props.blankViewTitle }}</span>
            <span class="tab-template-menu-desc">{{ props.blankViewDescription }}</span>
          </div>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel class="tab-template-menu-label">推荐模板</DropdownMenuLabel>
        <DropdownMenuItem
          v-for="template in viewTemplates"
          :key="template.key"
          class="tab-template-menu-item"
          @select="emit('add-view-template', template)"
        >
          <Bookmark class="tab-template-menu-icon tab-template-menu-icon--template size-4" aria-hidden="true" />
          <div class="tab-template-menu-text">
            <span class="tab-template-menu-title">{{ template.name }}</span>
            <span class="tab-template-menu-desc">{{ template.description }}</span>
          </div>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
    <Tooltip v-else-if="showAddViewButton">
      <TooltipTrigger as-child>
        <button
          type="button"
          class="tabs-add-view-btn"
          :aria-label="props.addViewLabel"
          :data-testid="props.addViewTestId"
          @click="emit('add-view')"
        >
          <Plus v-if="props.addViewIcon === 'plus'" class="size-4" aria-hidden="true" />
          <ListPlus v-else class="size-4" aria-hidden="true" />
        </button>
      </TooltipTrigger>
      <TooltipContent>{{ props.addViewLabel }}</TooltipContent>
    </Tooltip>
    <div
      v-if="$slots['trailing']"
      ref="trailingRef"
      class="inline-flex shrink-0 items-center gap-space-1"
    >
      <slot name="trailing" />
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// ==================== Tabs 容器 ====================
.top-bar-tabs-shell {
  position: relative;
  display: flex;
  align-items: center;
  gap: 4px;
  width: 100%;
  min-width: 0;
  max-width: 100%;
  height: 32px;

  @media (max-width: $bp-md - 1) {
    height: 44px;
    gap: 0;
  }
}

.tabs-measure-strip {
  position: absolute;
  top: 0;
  left: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 0;
  overflow: hidden;
  visibility: hidden;
  pointer-events: none;
  white-space: nowrap;
}

.tabs-measure-item {
  display: inline-flex;
  align-items: center;
  height: 26px;
  padding: 0 12px;
  border: 1px solid transparent;
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  flex-shrink: 0;
}

.tabs-scroll-viewport {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;

  @media (max-width: $bp-md - 1) {
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
    -ms-overflow-style: none;

    &::-webkit-scrollbar {
      display: none;
    }
  }
}

.tabs-overflow-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 32px;
  padding: 0 10px;
  flex-shrink: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  -webkit-backdrop-filter: blur(var(--surface-glass-blur));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  white-space: nowrap;
  box-shadow: var(--shadow-1);
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard),
    box-shadow var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-2);
  }

  &--active {
    background: hsl(var(--card));
    border-color: hsl(var(--brand) / 0.25);
    color: hsl(var(--brand));
    box-shadow: var(--shadow-1);

    &:hover {
      background: hsl(var(--card));
      box-shadow: var(--shadow-2);
    }
  }

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }

  @media (max-width: $bp-md - 1) {
    display: none;
  }
}

:global(.tabs-overflow-popover) {
  width: var(--popover-w-sm);
  max-width: calc(100vw - 2rem);
  padding: $space-3;
  border-radius: var(--radius-xl);
  border: 1px solid var(--hairline);
  background: hsl(var(--popover));
  box-shadow: var(--shadow-2);
}

:global(.tabs-overflow-header) {
  padding: 6px 10px 8px;
  margin-bottom: 4px;
  border-bottom: 1px solid hsl(var(--border));
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

:global(.tabs-overflow-list) {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 320px;
  overflow-y: auto;
}

:global(.tabs-overflow-item) {
  display: flex;
  align-items: center;
  gap: 4px;
  border-radius: var(--radius-md);
  transition: background-color var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--muted) / 0.7);
  }
}

:global(.tabs-overflow-item--active) {
  background: hsl(var(--muted));
}

:global(.tabs-overflow-item--disabled) {
  opacity: var(--disabled-opacity);
  pointer-events: none;
}

:global(.tabs-overflow-item-main) {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
  padding: 0 8px;
  border: 0;
  background: transparent;
  color: hsl(var(--foreground));
  font-size: var(--font-size-body);
  text-align: left;
  cursor: pointer;
}

:global(.tabs-overflow-item-icon) {
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
}

:global(.tabs-overflow-item-icon--custom) {
  width: 13px;
  height: 13px;
  margin-inline: 0.5px;
  stroke-width: 1.75;
}

:global(.tabs-overflow-item-icon--team) {
  width: 13px;
  height: 13px;
  margin-inline: 0.5px;
  stroke-width: 1.75;
  color: hsl(var(--brand));
}

:global(.tabs-overflow-item-badge) {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, hsl(var(--brand)) 10%, transparent);
  color: hsl(var(--brand));
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 1.3;
}

:global(.tabs-overflow-item--active .tabs-overflow-item-icon) {
  color: hsl(var(--foreground));
}

:global(.tabs-overflow-item-label) {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

:global(.tabs-overflow-item-check) {
  flex-shrink: 0;
  color: hsl(var(--brand));
}

:global(.tabs-overflow-item-more) {
  width: 26px;
  height: 26px;
  min-height: 26px;
  margin-right: 4px;
  flex-shrink: 0;
  border-radius: var(--radius-sm);
  color: hsl(var(--muted-foreground));

  &:hover {
    background: hsl(var(--background));
    color: hsl(var(--foreground));
  }
}
.tabs-add-view-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-pill);
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  -webkit-backdrop-filter: blur(var(--surface-glass-blur));
  color: hsl(var(--muted-foreground));
  box-shadow: var(--shadow-1);
  cursor: pointer;
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard),
    box-shadow var(--duration-base) var(--ease-standard);

  &:hover {
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-2);
  }
  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }

  @media (max-width: $bp-md - 1) {
    display: none;
  }
}

.top-bar-tabs {
  height: 32px;
  display: flex;
  align-items: center;
  min-width: max-content;
}

.tabs-list-underline {
  background: var(--surface-segmented);
  height: 32px;
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: max-content;
  border-radius: var(--radius-pill);
  padding: 3px;
  @media (max-width: $bp-md - 1) {
    height: 44px;  // Touch Target minimum
    gap: $space-2;  // 8px（移动端稍大）
    min-width: max-content;
    background: transparent;
    padding: 0;
  }
}

.tabs-item {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  border-radius: var(--radius-md);
}

.top-bar-tabs-divider {
  display: inline-block;
  width: 1px;
  height: 14px;
  margin: 0 4px;
  flex-shrink: 0;
  background: hsl(var(--border));
  align-self: center;
}

@media (max-width: $bp-sm - 1) {
  .top-bar-tabs-shell {
    height: 40px;
  }
}

@media (max-width: $bp-md - 1) {
  .tab-custom-icon {
    display: none;
  }
}

:global(.tab-view-popover) {
  width: var(--popover-w-sm);
  max-width: calc(100vw - 2rem);
  padding: $space-3;
  border-radius: var(--radius-xl);
  border: 1px solid var(--hairline);
  background: hsl(var(--popover));
  box-shadow: var(--shadow-2);
}

:global(.tab-popover-header) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

:global(.tab-popover-title) {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: var(--font-size-body);
  font-weight: 600;
  color: hsl(var(--foreground));
}

:global(.tab-popover-title-text) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

:global(.tab-popover-badge) {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
}

:global(.tab-popover-badge--team) {
  background: color-mix(in srgb, hsl(var(--brand)) 10%, transparent);
  color: hsl(var(--brand));
}

:global(.tab-popover-more) {
  width: 28px;
  height: 28px;
  min-height: 28px;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  color: hsl(var(--muted-foreground));

  &:hover {
    background: hsl(var(--muted));
    color: hsl(var(--foreground));
  }
}

:global(.tab-popover-label) {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  margin-bottom: 6px;
}

:global(.tab-popover-conditions) {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

:global(.tab-popover-condition) {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px;
  padding: 7px 10px;
  border-radius: var(--radius-md);
  border: 1px solid hsl(var(--border));
  background: hsl(var(--background));
  font-size: var(--font-size-caption);
  line-height: 1.4;
  color: hsl(var(--foreground));
}

:global(.tab-popover-condition-field) {
  color: hsl(var(--muted-foreground));
}

:global(.tab-popover-condition-op) {
  color: hsl(var(--muted-foreground));
  opacity: 0.85;
}

:global(.tab-popover-condition-value) {
  font-weight: 500;
  color: hsl(var(--foreground));
}

:global(.tab-popover-empty) {
  padding: 16px 12px;
  border: 1px dashed hsl(var(--border));
  border-radius: var(--radius-md);
  background: hsl(var(--background));
  text-align: center;
}

:global(.tab-popover-empty-title) {
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
  margin-bottom: 4px;
}

:global(.tab-popover-empty-desc) {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  opacity: 0.85;
}

:global(.tab-menu-content) {
  min-width: 176px;
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-2);
}

:global(.tab-menu-item--danger) {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

:global(.tab-template-menu-content) {
  min-width: 264px;
  max-width: 320px;
  padding: 6px;
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-2);
}

:global(.tab-template-menu-label) {
  padding: 6px 8px 4px;
  font-size: var(--font-size-caption);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
}

:global(.tab-template-menu-item) {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px;
  border-radius: var(--radius-md);
}

:global(.tab-template-menu-icon) {
  margin-top: 2px;
  flex-shrink: 0;
  color: hsl(var(--muted-foreground));
}

:global(.tab-template-menu-item[data-highlighted] .tab-template-menu-icon--template) {
  color: hsl(var(--primary));
}

:global(.tab-template-menu-text) {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

:global(.tab-template-menu-title) {
  font-size: var(--font-size-body);
  font-weight: 500;
  line-height: 1.35;
  color: hsl(var(--foreground));
}

:global(.tab-template-menu-desc) {
  font-size: var(--font-size-caption);
  line-height: 1.35;
  color: hsl(var(--muted-foreground));
}
.tab-trigger-content {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
  white-space: nowrap;
}

.tab-custom-icon {
  width: 13px;
  height: 13px;
  flex-shrink: 0;
  color: currentColor;
  stroke-width: 1.75;
  transition: color var(--duration-base) var(--ease-standard);
}

.top-bar-tab-team-icon {
  width: 13px;
  height: 13px;
  flex-shrink: 0;
  color: hsl(var(--brand));
  stroke-width: 1.75;
  transition: color var(--duration-base) var(--ease-standard);
}

// ==================== TabsTrigger Item 样式（Underline 模式）====================
// 用户需求：轻量扁平样式
.tabs-trigger-underline {
  height: 26px;
  min-height: 26px;
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  padding: 0 12px;
  background: transparent;
  font-size: var(--font-size-control-sm);
  font-weight: 500;
  color: hsl(var(--muted-foreground));
  transition: background-color var(--duration-base) var(--ease-standard),
    color var(--duration-base) var(--ease-standard),
    border-color var(--duration-base) var(--ease-standard),
    box-shadow var(--duration-base) var(--ease-standard);

  &:hover:not([data-state="active"]):not(:disabled) {
    background: transparent;
    color: hsl(var(--foreground));
  }

  &[data-state="active"] {
    background: hsl(var(--card));
    border-color: var(--hairline);
    color: hsl(var(--foreground));
    font-weight: 600;
    box-shadow: var(--shadow-1);

    &:hover {
      background: hsl(var(--card));
      color: hsl(var(--foreground));
    }
  }

  // ========== Disabled 状态（MASTER.md §11.1）==========
  &:disabled {
    opacity: var(--disabled-opacity);  // 0.5
    cursor: not-allowed;
    pointer-events: none;
  }

  // ========== Focus 状态（MASTER.md §8.2）==========
  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;  // 2px
  }

  // ========== 移动端 Touch Target 合规（UI/UX Pro Max §2）==========
  @media (max-width: $bp-md - 1) {
    height: 44px;
    min-height: 44px;
    flex-shrink: 0;

    font-size: var(--font-size-body);  // 14px，与移动端 SidebarMenuButton 一致

    // 内边距增大
    padding: 8px 16px;
  }
}

@media (max-width: $bp-sm - 1) {
  .top-bar-tabs {
    height: 40px;
  }

  .tabs-list-underline {
    height: 40px;
    gap: $space-2;
  }

  .tabs-trigger-underline {
    height: 38px;
    min-height: 38px;
    padding: 0 $space-4;
    border-radius: 9999px;
    background: hsl(var(--card));
    color: hsl(var(--muted-foreground));
    font-size: var(--font-size-control-sm);
    font-weight: 500;
    box-shadow: var(--shadow-1);

    &:hover:not([data-state="active"]):not(:disabled) {
      background: hsl(var(--card));
      color: hsl(var(--foreground));
    }

    &[data-state="active"] {
      background: hsl(var(--primary));
      color: hsl(var(--primary-foreground));
      font-weight: 600;
      box-shadow: var(--shadow-2);

      .top-bar-tab-team-icon {
        color: currentColor;
      }

      &:hover {
        background: hsl(var(--primary));
        color: hsl(var(--primary-foreground));
      }
    }
  }
}

// ==================== Badge 徽标样式 ====================
.tab-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  font-size: var(--font-size-caption);
  font-weight: 600;  // 600
  border-radius: 9999px;  // 50%
}
</style>
