<template>
  <SettingsSidebar v-if="isSettingsContext" />

  <Sidebar v-else collapsible="icon" variant="inset">
    <SidebarHeader>
      <SidebarMenu>
        <SidebarMenuItem>
          <div class="flex items-center gap-1 group-data-[collapsible=icon]:flex-col group-data-[collapsible=icon]:gap-1">
            <SidebarMenuButton size="lg" class="cursor-default flex-1 min-w-0 group-data-[collapsible=icon]:flex-none">
              <div class="flex aspect-square size-8 items-center justify-center overflow-hidden rounded-lg bg-card">
                <img src="/logo.png" alt="CRMWolf Logo" class="size-8 object-contain" />
              </div>
              <div class="grid flex-1 text-left text-sm leading-tight group-data-[collapsible=icon]:hidden">
                <span class="truncate font-semibold">CRMWolf</span>
                <span class="truncate text-xs text-muted-foreground">Sales CRM</span>
              </div>
            </SidebarMenuButton>
            <SidebarTrigger class="size-7 shrink-0 rounded-md text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground" />
          </div>
        </SidebarMenuItem>
      </SidebarMenu>
      <SidebarMenu class="mt-space-2">
        <SidebarMenuItem>
          <div class="flex items-center gap-1.5 group-data-[collapsible=icon]:flex-col group-data-[collapsible=icon]:gap-1">
            <SidebarMenuButton
              :tooltip="`全站搜索 ${searchShortcutLabel}`"
              class="sidebar-search-btn h-control flex-1 min-w-0 border border-border bg-card text-muted-foreground shadow-1 hover:border-brand/40 hover:bg-card hover:text-foreground group-data-[collapsible=icon]:flex-none group-data-[collapsible=icon]:!size-control group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:!p-0"
              aria-label="全站快捷搜索"
              data-testid="sidebar-global-search-trigger"
              @click="openGlobalSearch"
            >
              <Search class="size-4 shrink-0" aria-hidden="true" />
              <span class="flex-1 truncate text-left text-control-sm group-data-[collapsible=icon]:hidden">
                搜索…
              </span>
              <Kbd class="sidebar-search-kbd group-data-[collapsible=icon]:hidden">
                {{ searchShortcutLabel }}
              </Kbd>
            </SidebarMenuButton>
            <DiscussionInboxTrigger variant="sidebar" />
          </div>
        </SidebarMenuItem>
      </SidebarMenu>
    </SidebarHeader>

    <SidebarContent>
      <NavMain :groups="navGroups" @navigate="handleMenuClick" />
    </SidebarContent>

    <SidebarFooter>
      <NavUser />
    </SidebarFooter>
    <SidebarRail />
  </Sidebar>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import { Search } from 'lucide-vue-next'
import { Kbd } from '@/components/ui/kbd'
import { BUSINESS_NAV_ICONS } from '@/utils/entityIcons'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
} from '@/components/ui/sidebar'
import { usePermissionStore } from '@/stores/permissions'
import {
  APPROVAL_ENTRY_PERMISSIONS,
  APPROVALS_PATH,
  BUSINESS_JOURNEYS_PATH,
  visibleBusinessNavGroups,
} from '@/businessNavigation'
import { useApprovalStore } from '@/stores/approval'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { useInternalDiscussionInboxStore } from '@/stores/internalDiscussionInbox'
import DiscussionInboxTrigger from '@/components/discussions/DiscussionInboxTrigger.vue'
import { logger } from '@/utils/logger'
import NavMain, { type NavMainGroup } from './NavMain.vue'
import NavUser from './NavUser.vue'
import SettingsSidebar from './SettingsSidebar.vue'

const router = useRouter()
const route = useRoute()
const permissionStore = usePermissionStore()
const globalSearchStore = useGlobalSearchStore()
const searchShortcutLabel =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent)
    ? '⌘K'
    : 'Ctrl K'

function openGlobalSearch(): void {
  globalSearchStore.openModal()
}
const isSettingsContext = computed(() => route.meta['settingsContext'] !== false && route.path.startsWith('/settings'))
const approvalStore = useApprovalStore()
const { pendingCount: pendingApprovalCount } = storeToRefs(approvalStore)
const confirmationStore = useFollowUpConfirmationStore()
const { urgentCount: urgentTodoCount } = storeToRefs(confirmationStore)
const { fetchUrgentSummary } = confirmationStore
const assistantPendingStore = useAssistantPendingStore()
const { pendingTotal: pendingAssistantTotal } = storeToRefs(assistantPendingStore)
const { fetchSummary: fetchAssistantPendingSummary } = assistantPendingStore
const discussionInboxStore = useInternalDiscussionInboxStore()

const urgentTodoBadge = computed<number | string | undefined>(() => {
  if (urgentTodoCount.value <= 0) return undefined
  return urgentTodoCount.value > 99 ? '99+' : urgentTodoCount.value
})

const pendingAssistantBadge = computed<number | string | undefined>(() => {
  if (pendingAssistantTotal.value <= 0) return undefined
  return pendingAssistantTotal.value > 99 ? '99+' : pendingAssistantTotal.value
})

const pendingApprovalBadge = computed<number | string | undefined>(() => {
  if (pendingApprovalCount.value <= 0) return undefined
  return pendingApprovalCount.value > 99 ? '99+' : pendingApprovalCount.value
})

const canAccessApprovalCenter = computed(() =>
  permissionStore.loadState === 'ready' &&
  permissionStore.hasAnyPermission([...APPROVAL_ENTRY_PERMISSIONS]),
)

const confirmationRefreshIntervalMs = 45_000
let confirmationRefreshTimer: number | undefined
let confirmationRefreshInFlight = false

async function refreshPendingConfirmationCount(): Promise<void> {
  if (confirmationRefreshInFlight) return
  confirmationRefreshInFlight = true
  try {
    const tasks: Promise<unknown>[] = [
      fetchUrgentSummary().catch((error: unknown) => {
        logger.warn('[AppSidebar]', '待办急项数量加载失败', { error })
      }),
      // 助手待处理汇总自己吞错，角标三处（侧栏、底栏、助手页）同源。
      fetchAssistantPendingSummary(),
      discussionInboxStore.fetchUnreadCount(),
    ]
    if (canAccessApprovalCenter.value) {
      tasks.push(approvalStore.fetchPendingCount())
    }
    await Promise.allSettled(tasks)
  } finally {
    confirmationRefreshInFlight = false
  }
}

watch(canAccessApprovalCenter, (canAccess) => {
  if (canAccess) {
    void approvalStore.fetchPendingCount()
  }
})

function handleWindowFocus(): void {
  void refreshPendingConfirmationCount()
}

function handleVisibilityChange(): void {
  if (document.visibilityState === 'visible') {
    void refreshPendingConfirmationCount()
  }
}

const currentPath = computed(() => {
  const path = route.path
  if (path.startsWith('/leads/public')) return '/leads/public'
  if (path.startsWith('/leads/') && path.match(/\/leads\/\d+/)) return '/leads'
  if (path.startsWith('/opportunities/')) return '/opportunities'
  return path
})


// 权限加载完成前保留业务旅程入口，避免首屏闪烁；其余入口按已加载权限判定。
const navGroups = computed<NavMainGroup[]>(() => {
  const permissionsSettling = permissionStore.loadState === 'idle' || permissionStore.loadState === 'loading'
  return visibleBusinessNavGroups(
    codes => permissionStore.hasAnyPermission(codes),
    path => permissionsSettling && path === BUSINESS_JOURNEYS_PATH,
  ).map(group => ({
    label: group.label,
    items: group.items.map(item => ({
      label: item.label,
      path: item.path,
      icon: BUSINESS_NAV_ICONS[item.path],
      active: item.path === '/opportunities'
        ? currentPath.value === item.path
        : currentPath.value.startsWith(item.path),
      ...(item.path === '/customer-tracking' && urgentTodoBadge.value !== undefined
        ? {
            badge: urgentTodoBadge.value,
            badgeDescription: `急项 ${urgentTodoBadge.value} 条`,
            badgeTone: 'danger' as const,
          }
        : {}),
      ...(item.path === '/assistant' && pendingAssistantBadge.value !== undefined
        ? {
            badge: pendingAssistantBadge.value,
            badgeDescription: `待处理 ${pendingAssistantBadge.value} 条`,
          }
        : {}),
      ...(item.path === APPROVALS_PATH && pendingApprovalBadge.value !== undefined
        ? {
            badge: pendingApprovalBadge.value,
            badgeDescription: `待审批 ${pendingApprovalBadge.value} 条`,
            badgeTone: 'danger' as const,
          }
        : {}),
    })),
  }))
})

const handleMenuClick = (path: string): void => {
  router.push(path)
}

onMounted(() => {
  void refreshPendingConfirmationCount()
  confirmationRefreshTimer = window.setInterval(() => {
    void refreshPendingConfirmationCount()
  }, confirmationRefreshIntervalMs)
  window.addEventListener('focus', handleWindowFocus)
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  if (confirmationRefreshTimer !== undefined) {
    window.clearInterval(confirmationRefreshTimer)
  }
  window.removeEventListener('focus', handleWindowFocus)
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>
