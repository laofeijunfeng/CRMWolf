<template>
  <SidebarProvider class="app-layout" :class="appLayoutClass">
    <AppSidebar v-if="!hideSidebar" />

    <!-- Main Content -->
    <SidebarInset class="main-content" :class="mainContentClass">
      <!-- TopBar（三段式布局） -->
      <header v-if="!hideMobileTopBar" class="top-bar" :class="{ 'has-tabs': headerHasTabs }">
        <div class="top-bar-main" :class="{ 'has-mobile-left': hasMobileLeftControl }">
          <!-- 左侧：返回按钮 + TopBarTabs 或自定义按钮 -->
          <div class="header-left">
            <SidebarTrigger class="sidebar-trigger" />
            <Separator orientation="vertical" class="sidebar-trigger-separator" />
            <!-- TopBarTabs（优先显示，当页面注册了 tabs 时） -->
            <TopBarTabs
              v-if="headerHasTabs"
              class="top-bar-tabs-desktop"
              :tabs="headerTabs!"
              :active-tab="headerActiveTab"
              @change="handleTabChange"
            />
            <!-- 左侧返回/自定义按钮：桌面端仅无 tabs 时显示，移动端二级页始终可显示 -->
            <div
              class="header-left-actions"
              :class="{ 'header-left-actions--mobile-only': headerHasTabs }"
            >
              <slot name="header-left">
                <Button
                  v-if="headerStore.leftAction"
                  variant="ghost"
                  size="icon"
                  class="header-left-btn"
                  :class="{ active: headerStore.leftAction.active }"
                  :aria-label="headerStore.leftAction.ariaLabel || '操作'"
                  @click="headerStore.leftAction.handler"
                >
                  <component :is="headerStore.leftAction.icon" class="header-circle-icon" aria-hidden="true" />
                </Button>
                <!-- 默认返回按钮（移动端二级路由自动启用） -->
                <Button
                  v-else-if="headerStore.showBack || isMobileSecondaryRoute"
                  variant="ghost"
                  size="icon"
                  class="header-back-btn"
                  :class="{ 'header-back-btn--mobile-only': !headerStore.showBack }"
                  :aria-label="headerStore.backRoute ? '返回上一页' : '返回'"
                  @click="handleHeaderBack"
                >
                  <ChevronLeft class="header-circle-icon header-back-icon-mobile" aria-hidden="true" />
                  <ArrowLeft class="w-5 h-5 header-back-icon-desktop" aria-hidden="true" />
                </Button>
              </slot>
            </div>
          </div>

          <!-- 中间：页面标题 -->
          <div class="header-center">
            <Transition name="title-fade" mode="out-in">
              <h1
                class="app-page-title"
                :key="pageTitle"
                :class="{ 'title-empty': !pageTitle }"
              >
                {{ pageTitle || 'CRMWolf' }}
              </h1>
            </Transition>
          </div>

          <!-- 右侧：页面操作 + 审批中心（固定最右） -->
          <div class="header-right">
            <!-- 桌面端完整页面操作区（从 headerStore 渲染） -->
            <div v-if="visibleHeaderActions.length > 0" class="header-actions-desktop">
              <Button
                v-for="action in visibleHeaderActions"
                :key="action.id"
                :variant="mapActionTypeToVariant(action.type)"
                :disabled="isActionDisabled(action)"
                :aria-label="getActionLabel(action)"
                @click="action.handler"
              >
                <component v-if="action.icon" :is="action.icon" class="size-icon-sm" aria-hidden="true" />
                {{ action.label }}
              </Button>
            </div>

            <!-- 移动端全站搜索放大镜入口（仅 <768px 显示） -->
            <Button
              variant="ghost"
              size="icon"
              class="header-search-btn"
              aria-label="全站搜索"
              data-testid="mobile-global-search-trigger"
              @click="globalSearchStore.openModal()"
            >
              <Search class="header-circle-icon" aria-hidden="true" />
            </Button>
            <!-- 移动端 @我的讨论 入口（仅 <768px 显示，不占用底栏 5 槽） -->
            <div class="header-discussion-wrap">
              <DiscussionInboxTrigger variant="mobile-bar" />
            </div>

            <!-- 移动端保留最高优先级操作，其余进入更多菜单 -->
            <div v-if="visibleHeaderActions.length > 0" class="header-actions-mobile">
              <Button
                v-if="mobilePrimaryHeaderAction !== null"
                :variant="mapActionTypeToVariant(mobilePrimaryHeaderAction.type)"
                :disabled="isActionDisabled(mobilePrimaryHeaderAction)"
                class="header-mobile-primary"
                :class="{
                  'header-mobile-primary--icon-only': hasActionIcon(mobilePrimaryHeaderAction),
                  'header-mobile-primary--solid': mobilePrimaryHeaderAction.type === 'primary',
                }"
                :aria-label="getActionLabel(mobilePrimaryHeaderAction)"
                @click="mobilePrimaryHeaderAction.handler"
              >
                <component
                  v-if="mobilePrimaryHeaderAction.icon"
                  :is="mobilePrimaryHeaderAction.icon"
                  class="header-mobile-primary-icon"
                  aria-hidden="true"
                />
                <span class="header-mobile-primary-label">{{ mobilePrimaryHeaderAction.label }}</span>
              </Button>

              <DropdownMenu v-if="mobileOverflowHeaderActions.length > 0">
                <DropdownMenuTrigger as-child>
                  <Button
                    variant="ghost"
                    size="icon"
                    class="header-more-btn"
                    aria-label="更多操作"
                  >
                    <MoreHorizontal class="header-circle-icon" aria-hidden="true" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" side="bottom" :side-offset="8" class="header-more-menu">
                  <DropdownMenuItem
                    v-for="action in mobileOverflowHeaderActions"
                    :key="action.id"
                    :disabled="isActionDisabled(action)"
                    class="header-more-item"
                    :class="{ 'header-more-item--danger': action.type === 'danger' }"
                    :aria-label="getActionLabel(action)"
                    @select="action.handler"
                  >
                    <component v-if="action.icon" :is="action.icon" class="header-more-icon" aria-hidden="true" />
                    <span>{{ action.label }}</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>

            <!-- 分隔线（当有页面操作时） -->
            <div v-if="visibleHeaderActions.length > 0" class="header-divider"></div>

            <!-- 审批中心（固定在最右，永不移动） -->
            <ApprovalIcon class="header-approval" />
          </div>
        </div>

        <div v-if="headerHasTabs" class="top-bar-tabs-mobile-row">
          <TopBarTabs
            :tabs="headerTabs!"
            :active-tab="headerActiveTab"
            :show-custom-menu="false"
            @change="handleTabChange"
          />
        </div>
      </header>

      <PermissionStatusBanner />

      <div class="main-view" :class="mainViewClass">
        <router-view v-slot="{ Component, route: currentRoute }">
          <KeepAlive>
            <component
              :is="Component"
              v-if="currentRoute.meta['keepAlive'] === true"
              :key="getRouteViewKey(currentRoute)"
            />
          </KeepAlive>
          <component
            :is="Component"
            v-if="currentRoute.meta['keepAlive'] !== true"
            :key="getRouteViewKey(currentRoute)"
          />
        </router-view>
      </div>
    </SidebarInset>

    <MobileBottomNav v-show="!mobileBottomNavHidden" />
    <GlobalSearchModal />
    <GlobalSearchDetailHost />
    <RedactedDiscussionDialog />


  </SidebarProvider>
</template>

<script setup lang="ts">
/**
 * AppLayout - V2 导航系统改造
 * 规范依据:
 * - MASTER.md 六、导航组件规范（Sidebar/TopBar/UserInfoDropdown）
 * - UI/UX Pro Max §9 Navigation Patterns
 * - UI/UX Pro Max §2 Touch & Interaction (44×44px)
 * - UI/UX Pro Max §1 Accessibility (aria-labels, keyboard-nav)
 * - §1.5 shadcn-vue 优先原则（Button 替换 el-button）
 */
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { usePageTitleStore } from '@/stores/pageTitle'
import { useHeaderStore } from '@/stores/header'
import { useDashboardStore } from '@/stores/dashboard'
import type { HeaderAction } from '@/stores/header'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { Separator } from '@/components/ui/separator'
import {
  ArrowLeft,
  ChevronLeft,
  MoreHorizontal,
  Search,
} from 'lucide-vue-next'
import ApprovalIcon from '@/components/ApprovalIcon.vue'
import PermissionStatusBanner from '@/components/PermissionStatusBanner.vue'
import AppSidebar from '@/components/app-sidebar/AppSidebar.vue'
import MobileBottomNav from '@/components/MobileBottomNav.vue'
import { TopBarTabs } from '@/components/crmwolf'
import { logger } from '@/utils/logger'
import { watchAssistantBackgroundTurn } from '@/components/sales-assistant/assistantBackgroundTurn'
import { useMobileViewport } from '@/composables/useMobileViewport'
import GlobalSearchModal from '@/components/global-search/GlobalSearchModal.vue'
import GlobalSearchDetailHost from '@/components/global-search/GlobalSearchDetailHost.vue'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import DiscussionInboxTrigger from '@/components/discussions/DiscussionInboxTrigger.vue'
import RedactedDiscussionDialog from '@/components/discussions/RedactedDiscussionDialog.vue'
import type { RouteLocationNormalizedLoaded } from 'vue-router'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const globalSearchStore = useGlobalSearchStore()
const pageTitleStore = usePageTitleStore()
const headerStore = useHeaderStore()
const dashboardStore = useDashboardStore()
const { title: pageTitle } = storeToRefs(pageTitleStore)
// Use computed to access reactive properties from headerStore
const headerTabs = computed(() => headerStore.tabs)
const headerActiveTab = computed(() => headerStore.activeTab)
const headerHasTabs = computed(() => headerStore.hasTabs)
const mobileBottomNavHidden = computed(() => headerStore.mobileBottomNavHidden)
const MOBILE_PRIMARY_ROOT_PATHS = new Set([
  '/assistant',
  '/customer-tracking',
  '/customers',
  '/approvals',
  '/more',
])
const normalizeRoutePath = (path: string): string => {
  const trimmed = path.replace(/\/+$/, '')
  return trimmed === '' ? '/' : trimmed
}
const isMobileSecondaryRoute = computed<boolean>(() => !MOBILE_PRIMARY_ROOT_PATHS.has(normalizeRoutePath(route.path)))
const hasMobileLeftControl = computed<boolean>(() => (
  Boolean(headerStore.leftAction) || headerStore.showBack || isMobileSecondaryRoute.value
))
const visibleHeaderActions = computed<HeaderAction[]>(() => headerStore.actions.filter(action => action.visible !== false))
const mobilePrimaryHeaderAction = computed<HeaderAction | null>(() => {
  return visibleHeaderActions.value.find(action => action.type === 'primary') ?? visibleHeaderActions.value[0] ?? null
})
const mobileOverflowHeaderActions = computed<HeaderAction[]>(() => {
  const primaryAction = mobilePrimaryHeaderAction.value
  if (primaryAction === null) return visibleHeaderActions.value
  return visibleHeaderActions.value.filter(action => action.id !== primaryAction.id)
})
const isMobile = useMobileViewport()
const hideSidebar = computed<boolean>(() => (
  route.meta['hideSidebar'] === true || dashboardStore.fullscreenMode
))
const isDashboardRoute = computed<boolean>(() => route.path.startsWith('/dashboards'))
const hideMobileTopBar = computed<boolean>(() => (
  dashboardStore.fullscreenMode || (isMobile.value && isDashboardRoute.value)
))
const isFixedWorkspaceRoute = computed(() => (
  route.name === 'BusinessJourneys' && !isMobile.value
))
const appLayoutClass = computed(() => ({
  'app-layout--fixed': isFixedWorkspaceRoute.value,
}))
const isContainedChatRoute = computed(() => (
  route.name === 'SalesAssistant'
))
const mainViewClass = computed(() => ({
  'main-view--contained': isContainedChatRoute.value,
  'main-view--fixed': isFixedWorkspaceRoute.value,
  'main-view--bottom-nav-hidden': mobileBottomNavHidden.value,
}))
const mainContentClass = computed(() => ({
  'main-content--contained': isContainedChatRoute.value,
  'main-content--fixed': isFixedWorkspaceRoute.value,
}))

const getRouteViewKey = (currentRoute: RouteLocationNormalizedLoaded): string => {
  const routeName = typeof currentRoute.name === 'string' ? currentRoute.name : currentRoute.path
  const params = Object.entries(currentRoute.params)
    .map(([key, value]) => `${key}:${Array.isArray(value) ? value.join(',') : String(value)}`)
    .sort()
    .join('|')

  const teamRevision = typeof teamStore.switchRevision === 'number' ? teamStore.switchRevision : 0
  const routeKey = params === '' ? routeName : `${routeName}|${params}`
  // Recreate only the routed business view after a team switch. The app shell,
  // URL, query filters, and sidebar state stay intact; unlike router.go(0),
  // this does not reload the whole document or discard browser route context.
  return `${routeKey}|team:${teamRevision}`
}

/**
 * Map HeaderAction.type to shadcn-vue Button variant
 * HeaderAction type: primary/success/danger/default
 * Button variant: default/destructive/outline/secondary/ghost/link
 */
const mapActionTypeToVariant = (type?: 'primary' | 'success' | 'danger' | 'default'): 'default' | 'destructive' | 'outline' | 'secondary' | 'ghost' | 'link' => {
  switch (type) {
    case 'danger':
      return 'destructive'
    case 'primary':
      return 'default'
    case 'success':
      return 'secondary'
    default:
      return 'outline'
  }
}

const isActionDisabled = (action: HeaderAction): boolean => action.disabled === true

const getActionLabel = (action: HeaderAction): string => action.ariaLabel ?? action.label

const hasActionIcon = (action: HeaderAction): boolean => action.icon !== undefined

const handleHeaderBack = (): void => {
  const backRoute = headerStore.backRoute
  if (backRoute !== null && backRoute !== undefined) {
    router.push(backRoute)
    return
  }
  const historyBack = typeof window !== 'undefined'
    ? (window.history.state as { back?: string | null } | null)?.back
    : null
  if (typeof historyBack === 'string' && historyBack.length > 0) {
    router.back()
  } else if (isMobileSecondaryRoute.value) {
    router.push('/more')
  } else {
    router.back()
  }
}

/**
 * Handle ContextTabs change in TopBar
 * Updates headerStore.activeTab and emits event for page components to react
 */
const handleTabChange = (key: string): void => {
  headerStore.setActiveTab(key)
  // Emit custom event that page components can listen to via router events or direct callback
  // The page component should watch headerStore.activeTab for changes
}

const handleGlobalSearchKeydown = (event: KeyboardEvent): void => {
  if (event.isComposing || event.keyCode === 229) return
  if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    globalSearchStore.toggleModal()
    return
  }
  if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey && !event.defaultPrevented && !globalSearchStore.modalOpen) {
    if (document.querySelector('[role="dialog"], [role="alertdialog"], [data-dashboard-fullscreen]') !== null) {
      return
    }
    const target = event.target
    if (
      target instanceof HTMLElement &&
      (target.isContentEditable ||
        target.closest('input, textarea, select, [role="textbox"], [role="combobox"], [role="searchbox"]') !== null)
    ) {
      return
    }
    event.preventDefault()
    globalSearchStore.openModal()
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleGlobalSearchKeydown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', handleGlobalSearchKeydown)
})

onUnmounted(watchAssistantBackgroundTurn(router))
watch(() => teamStore.switchRevision, () => {
  dashboardStore.resetForTeamSwitch()
})

onMounted(async () => {
  if (!userStore.isLoggedIn()) {
    router.push('/login')
  } else {
    try {
      if (!userStore.userInfo) {
        await userStore.fetchUserInfo()
      }
      if (!teamStore.hasAnyTeam()) {
        await teamStore.fetchUserTeams()
      }
      if (permissionStore.loadState !== 'ready') {
        await permissionStore.fetchPermissions()
      }
    } catch (error) {
      logger.error('[AppLayout]', '初始化用户信息和权限失败', { error })
    }
  }
})
</script>

<style scoped lang="scss">
/**
 * AppLayout Styles - V2 Design Tokens
 * 规范依据: MASTER.md 二、Design Token 强制规范
 * 导入: base.css 设计令牌
 */
@use '@/styles/tokens.scss' as *;

// ==================== z-index 层级管理 ====================
// MASTER.md 5.5 + UI/UX Pro Max §5
// 详细规范：docs/LAYOUT.md - z-index 层级管理
//
// 层级关系：
// z-1000: Dialog, Dropdown (Modal 层，最高)
// z-200:  Sheet, Drawer (Drawer 层，遮挡导航)
// z-100:  Sidebar (主导航)
// z-90:   TopBar (固定导航栏)
// z-50:   Toast, Notifications (临时通知)
// z-20:   Tooltip, Popover (悬浮元素)
//
// 关键公式：
// Dialog (z-1000) > Sheet (z-200) > TopBar (z-90) > Sidebar (z-100)
$z-index-sidebar: 100;
$z-index-topbar: 90;
$z-index-context-tabs: 85;
$z-index-dropdown: 1000;  // 与 Modal 同层
$z-index-modal: 1000;     // Dialog, AlertDialog 最高层级

// ==================== App Layout ====================
.app-layout {
  display: flex;
  min-height: 100dvh;  // UI/UX Pro Max §5: Dynamic viewport height
  background: var(--canvas-ambient);

  @supports not (min-height: 100dvh) {
    min-height: 100vh;
  }
}

:global(.app-layout.app-layout--fixed) {
  height: 100svh;
  min-height: 0;
  max-height: 100svh;
  overflow: hidden;
}

@supports not (height: 100svh) {
  :global(.app-layout.app-layout--fixed) {
    height: 100vh;
    max-height: 100vh;
  }
}

// ==================== Main Content ====================
.main-content {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  background: transparent;
}

.main-content.main-content--contained {
  height: calc(100svh - 1rem);
  min-height: 0;
}

.main-content.main-content--fixed {
  height: calc(100svh - 1rem);
  min-height: 0;
  max-height: calc(100svh - 1rem);
}

@supports not (height: 100svh) {
  .main-content.main-content--contained {
    height: calc(100vh - 1rem);
  }

  .main-content.main-content--fixed {
    height: calc(100vh - 1rem);
    max-height: calc(100vh - 1rem);
  }
}

.main-view {
  display: block;
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.main-view--contained {
  display: flex;
  flex-direction: column;
  height: 100%;
  max-height: 100%;
  min-height: 0;
  overflow: hidden;
}

.main-view--fixed {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.main-view--fixed :deep(.business-journeys-page) {
  flex: 1;
  min-height: 0;
}


// ==================== Top Bar（三段式布局）====================
// MASTER.md 6.2: 高度 56px + 三段式
.top-bar {
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  height: var(--topbar-height);  // 56px
  padding: 0 $space-4;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-glass);
  backdrop-filter: blur(var(--surface-glass-blur));
  box-shadow: none;
  position: sticky;
  top: 0;
  z-index: $z-index-topbar;  // 90

  @media (min-width: $bp-sm) {  // >=768px 桌面端去全局 Header
    display: none;
  }

  @media (max-width: $bp-sm - 1) {  // <768px
    height: var(--topbar-height);
    padding: 0 var(--page-padding);

    @supports (padding-top: env(safe-area-inset-top)) {
      height: calc(var(--topbar-height) + var(--safe-top));
      padding-top: var(--safe-top);
    }

    &.has-tabs {
      height: calc(var(--topbar-height) + 48px);

      @supports (padding-top: env(safe-area-inset-top)) {
        height: calc(var(--topbar-height) + 48px + var(--safe-top));
      }
    }
  }
}

.top-bar-main {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  column-gap: $space-3;
  align-items: center;
  width: 100%;
  height: 100%;
  min-height: 0;
}

.top-bar-tabs-mobile-row {
  display: none;
}

// Header Left（返回按钮或 TopBarTabs）
.header-left {
  grid-column: 1;
  justify-self: start;
  display: flex;
  align-items: center;
  min-width: 0;
  min-height: 44px;
  gap: $space-2;

  // TopBarTabs 在 TopBar 左侧的样式调整
  .top-bar-tabs {
    max-width: 100%;
  }
}

.sidebar-trigger {
  width: 32px;
  height: 32px;
  flex-shrink: 0;
}

.sidebar-trigger-separator {
  height: 16px;
  background: hsl(var(--border));
}

// Header Center（仅显示页面标题）
.header-center {
  grid-column: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 0;
  overflow: hidden;
}

.top-bar.has-tabs .header-center {
  display: none;
}

.app-page-title {
  font-size: var(--font-size-body-strong);
  font-weight: 600;  // 600
  letter-spacing: -0.02em;
  color: hsl(var(--foreground));
  margin: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: opacity var(--duration-base) var(--ease-standard);

  &.title-empty {
    opacity: 0.6;
  }
}

// Header Right
.header-right {
  grid-column: 3;
  justify-self: end;
  display: flex;
  align-items: center;
  gap: $space-2;  // 8px
  min-width: 44px;
}

.header-actions-desktop {
  display: flex;
  align-items: center;
  gap: $space-2;
}

.header-actions-mobile {
  display: none;
  align-items: center;
  gap: $space-1;
}

// Header Buttons
.header-search-btn,
.header-discussion-wrap {
  display: none;
}

.header-back-btn,
.header-left-btn,
.header-more-btn {
  width: 44px;  // Touch target
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;

  &:focus-visible {
    outline: 2px solid hsl(var(--ring) / 0.5);
    outline-offset: 2px;
  }
}

.header-left-actions {
  display: flex;
  align-items: center;
}

.header-left-actions--mobile-only,
.header-back-btn--mobile-only,
.header-back-icon-mobile {
  display: none;
}

.header-back-icon-desktop {
  display: block;
}

.header-circle-icon {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
}

.header-mobile-primary {
  min-width: 44px;
  max-width: 128px;
  height: 40px;
}

.header-mobile-primary-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
}

.header-mobile-primary-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-more-menu {
  min-width: 160px;
}

.header-more-item {
  min-height: 44px;
  gap: $space-2;
}

.header-more-item--danger {
  color: color-mix(in srgb, hsl(var(--status-danger)) var(--status-fg-mix), hsl(var(--foreground)));
}

.header-more-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
}

.header-divider {
  width: 1px;
  height: 24px;
  background: hsl(var(--border));
  margin: 0 $space-2;  // 0 8px
}

.header-approval {
  flex-shrink: 0;
}

// Title transition
.title-fade-enter-active,
.title-fade-leave-active {
  transition: opacity var(--duration-base) var(--ease-standard);
}

.title-fade-enter-from,
.title-fade-leave-to {
  opacity: 0;
}

// ==================== Mobile Responsive ====================
// MASTER.md 10.1 + UI/UX Pro Max §5
@media (max-width: $bp-sm - 1) {  // <768px
  .main-content {
    height: 100dvh;
    overflow: hidden;

    @supports not (height: 100dvh) {
      height: 100vh;
    }
  }

  .main-content.main-content--contained {
    height: 100dvh;

    @supports not (height: 100dvh) {
      height: 100vh;
    }
  }

  .main-content.main-content--fixed {
    height: 100dvh;
    max-height: 100dvh;

    @supports not (height: 100dvh) {
      height: 100vh;
      max-height: 100vh;
    }
  }

  .top-bar {
    background: color-mix(in srgb, hsl(var(--background)) 92%, transparent);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    border-bottom-color: transparent;
  }

  .top-bar-main {
    grid-template-columns: minmax(0, 1fr) auto;
    column-gap: $space-2;
    height: var(--topbar-height);
    flex-shrink: 0;

    &:not(.has-mobile-left) {
      .header-left {
        display: none;
      }

      .header-center {
        grid-column: 1;
        justify-content: flex-start;
        padding: 0;
      }

      .header-right {
        grid-column: 2;
      }

      .app-page-title {
        font-size: var(--font-size-display);
        line-height: var(--line-height-display);
        font-weight: 700;
        letter-spacing: -0.02em;
      }
    }

    &.has-mobile-left {
      grid-template-columns: 44px minmax(0, 1fr) minmax(44px, auto);
      column-gap: $space-2;
    }
  }
  .header-left {
    flex: 0 0 44px;
    min-width: 44px;
    gap: 0;
  }

  .header-left-actions--mobile-only {
    display: flex;
  }

  .header-back-btn--mobile-only {
    display: inline-flex;
  }

  .header-back-icon-mobile {
    display: block;
  }

  .header-back-icon-desktop {
    display: none;
  }

  .header-back-btn,
  .header-left-btn,
  .header-search-btn,
  .header-more-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    position: relative;
    width: 38px;
    height: 38px;
    min-width: 38px;
    min-height: 38px;
    padding: 0;
    border-radius: 9999px;
    border: 1px solid hsl(var(--border) / 0.72);
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);

    &::after {
      content: '';
      position: absolute;
      inset: -3px;
    }

    &:active {
      transform: scale(var(--press-scale));
    }
  }

  .header-discussion-wrap {
    display: inline-flex;
    align-items: center;
  }

  .header-circle-icon {
    width: 18px;
    height: 18px;
    stroke-width: 2;
  }

  .sidebar-trigger,
  .sidebar-trigger-separator,
  .header-approval {
    display: none;
  }

  .main-view {
    background: hsl(var(--background));
    padding-bottom: var(--mobile-dock-clearance);
  }

  .main-view.main-view--contained {
    padding-bottom: 0;
  }

  .main-view.main-view--fixed {
    padding-bottom: var(--mobile-dock-clearance);
  }

  .main-view.main-view--bottom-nav-hidden,
  .main-view.main-view--contained.main-view--bottom-nav-hidden,
  .main-view.main-view--fixed.main-view--bottom-nav-hidden {
    padding-bottom: 0;
  }
  .top-bar-tabs-desktop {
    display: none;
  }

  .top-bar.has-tabs .header-center {
    display: flex;
  }

  .header-center {
    min-width: 0;
    padding: 0 $space-2;
  }

  .app-page-title {
    font-size: var(--font-size-title);
    line-height: 24px;
    letter-spacing: 0;
  }

  .header-right {
    flex-shrink: 0;
    gap: $space-1;
  }

  .header-actions-desktop {
    display: none;
  }

  .header-actions-mobile {
    display: flex;
  }

  .header-mobile-primary {
    padding: 0 $space-2;
  }

  .header-mobile-primary--icon-only {
    position: relative;
    width: 38px;
    height: 38px;
    min-width: 38px;
    min-height: 38px;
    padding: 0;
    border-radius: 9999px;
    border: 1px solid hsl(var(--border) / 0.72);
    background: hsl(var(--card));
    color: hsl(var(--foreground));
    box-shadow: var(--shadow-1);

    &::after {
      content: '';
      position: absolute;
      inset: -3px;
    }

    .header-mobile-primary-icon {
      width: 18px;
      height: 18px;
      stroke-width: 2.15;
    }

    &:active {
      transform: scale(var(--press-scale));
    }

    &.header-mobile-primary--solid {
      border-color: transparent;
      background: hsl(var(--primary));
      color: hsl(var(--primary-foreground));
      box-shadow: var(--shadow-2);
    }
  }

  .header-mobile-primary--icon-only .header-mobile-primary-label {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    white-space: nowrap;
    border: 0;
  }

  .header-divider {
    display: none;
  }

  .top-bar-tabs-mobile-row {
    display: flex;
    width: 100%;
    height: 48px;
    padding: 2px 0 6px;
    align-items: center;
    overflow-x: auto;
    overflow-y: hidden;
    overscroll-behavior-x: contain;
    scrollbar-width: none;

    &::-webkit-scrollbar {
      display: none;
    }

    .top-bar-tabs {
      min-width: max-content;
    }
  }
}

// ==================== Reduced Motion ====================
</style>
