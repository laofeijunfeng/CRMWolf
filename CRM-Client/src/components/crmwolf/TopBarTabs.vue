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
import { computed } from 'vue'
import type { TabItem } from '@/stores/header'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import { ArrowLeftToLine, MoreVertical, Pencil, Trash2 } from 'lucide-vue-next'

// ==================== Types ====================
interface Props {
  /** Tab 列表 */
  tabs: TabItem[]
  /** 当前激活的 Tab */
  activeTab: string
  /** 是否展示自定义视图操作菜单（移动端仅展示名称，操作留给桌面端） */
  showCustomMenu?: boolean
  /** 额外 class */
  class?: string
}

const props = withDefaults(defineProps<Props>(), {
  showCustomMenu: true,
})

const emit = defineEmits<{
  'update:activeTab': [value: string]
  'change': [value: string]
}>()

// ==================== Computed ====================
const activeTabKey = computed(() => props.activeTab)

// ==================== Methods ====================
function isCustomView(tab: TabItem): boolean {
  return tab.viewKind === 'custom' || tab.isCustomView === true
}

function handleTabChange(key: string): void {
  if (key === activeTabKey.value) return
  emit('update:activeTab', key)
  emit('change', key)
}

function hasBadge(badge: number | string | undefined): boolean {
  return badge !== undefined && badge !== '' && badge !== 0
}

function hasCustomMenu(tab: TabItem): boolean {
  return props.showCustomMenu && isCustomView(tab)
}

function handleRename(tab: TabItem): void {
  tab.onRename?.()
}

function handleMoveToFirst(tab: TabItem): void {
  tab.onMoveToFirst?.()
}

function handleDelete(tab: TabItem): void {
  tab.onDelete?.()
}
</script>

<template>
  <Tabs
    :model-value="activeTabKey"
    :class="cn('top-bar-tabs', props.class)"
    @update:model-value="handleTabChange"
  >
    <TabsList class="tabs-list-underline">
      <div
        v-for="tab in tabs"
        :key="tab.key"
        class="tabs-item"
        :class="{
          'tabs-item--custom': hasCustomMenu(tab),
        }"
      >
        <TabsTrigger
          :value="tab.key"
          :disabled="tab.disabled ?? false"
          class="tabs-trigger-underline"
        >
          <span class="tab-trigger-content">
            {{ tab.label }}
            <Badge
              v-if="hasBadge(tab.badge)"
              variant="destructive"
              class="ml-1 tab-badge"
            >
              {{ tab.badge }}
            </Badge>
          </span>
        </TabsTrigger>

        <DropdownMenu v-if="hasCustomMenu(tab)">
          <DropdownMenuTrigger as-child>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              class="tab-menu-trigger"
              aria-label="视图操作"
              @click.stop
            >
              <MoreVertical class="w-4 h-4" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" side="bottom" :side-offset="6" class="tab-menu-content">
            <DropdownMenuItem class="tab-menu-item" @select="handleMoveToFirst(tab)">
              <ArrowLeftToLine aria-hidden="true" />
              <span>移到最前</span>
            </DropdownMenuItem>
            <DropdownMenuItem class="tab-menu-item" @select="handleRename(tab)">
              <Pencil aria-hidden="true" />
              <span>重命名</span>
            </DropdownMenuItem>
            <DropdownMenuItem class="tab-menu-item tab-menu-item--danger" @select="handleDelete(tab)">
              <Trash2 aria-hidden="true" />
              <span>删除</span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </TabsList>
  </Tabs>
</template>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

// ==================== Tabs 容器 ====================
.top-bar-tabs {
  height: 40px;  // 适配 TopBar 56px
  display: flex;
  align-items: center;
  min-width: 0;
}

// ==================== TabsList 容器样式（Underline 模式 - 扁平）====================
// MASTER.md §5.5: Underline Tabs - 无容器背景
.tabs-list-underline {
  // ========== 移除容器背景（扁平）==========
  background: transparent;  // 无灰色背景

  // ========== 容器布局 ==========
  height: 40px;
  display: flex;
  align-items: center;
  gap: $space-1;  // 4px（紧凑）
  min-width: 0;

  // 移除圆角容器
  border-radius: 0;

  // 移除内边距
  padding: 0;

  // 移动端 Touch Target 合规
  @media (max-width: $bp-md - 1) {
    height: 44px;  // Touch Target minimum
    gap: $space-2;  // 8px（移动端稍大）
    min-width: max-content;
  }
}

.tabs-item {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  border-radius: var(--radius-md);
}

.tabs-item--custom {
  padding-right: 2px;
}

.tab-menu-trigger {
  width: 28px;
  height: 28px;
  min-height: 28px;
  margin-left: -4px;
  color: hsl(var(--brand));
}

@media (max-width: $bp-sm - 1) {
  .tabs-item--custom {
    padding-right: 0;
  }

  .tab-menu-trigger {
    display: none;
  }
}

:global(.tab-menu-item--danger) {
  color: hsl(var(--destructive));
}

.tab-trigger-content {
  display: inline-flex;
  align-items: center;
  gap: $space-2;
  min-width: 0;
  white-space: nowrap;
}

// ==================== TabsTrigger Item 样式（Underline 模式）====================
// 用户需求：轻量扁平样式
.tabs-trigger-underline {
  // ========== 视觉高度 ==========
  height: 32px;

  // Touch Target（移动端合规）
  min-height: 44px;

  // ========== 圆角（轻度）==========
  border-radius: var(--radius-md);  // 6px

  // ========== 内边距 ==========
  padding: $space-1 $space-2;  // 4px 8px（紧凑）

  // ========== 字体 ==========
  font-size: var(--font-size-body);  // 14px，与 SidebarMenuButton text-sm 一致
  font-weight: 500;  // 500，与 SidebarMenuButton font-medium 一致

  // ========== 颜色（default）==========
  color: hsl(var(--sidebar-foreground));

  // ========== 过渡动画 ==========
  transition: all all var(--duration-base) var(--ease-standard);  // 150ms ease

  // ========== Hover 状态（用户需求 2）==========
  // 鼠标 hover 时显示浅 blue 背景（非激活态）
  &:hover:not([data-state="active"]):not(:disabled) {
    background: hsl(var(--accent));
    color: hsl(var(--accent-foreground));
  }

  // ========== Active 状态（用户需求 1）==========
  // 选中时文字显示系统主题色
  &[data-state="active"] {
    // 文字主色
    color: hsl(var(--brand));

    // 字重加粗
    font-weight: 600;  // 600

    // 移除白色背景（扁平）
    background: transparent;

    // 移除阴影（扁平）
    box-shadow: none;

    // Hover 时保持激活态样式
    &:hover {
      background: transparent;
      color: hsl(var(--brand));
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

      &:hover {
        background: hsl(var(--primary));
        color: hsl(var(--primary-foreground));
      }
    }
  }
}

// ==================== Reduced Motion（MASTER.md §8.3）====================
@media (prefers-reduced-motion: reduce) {
  .tabs-trigger-underline {
    transition-duration: 0.01ms;  // 0.01ms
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
