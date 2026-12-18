<template>
  <SettingsSidebar v-if="isSettingsContext" />

  <Sidebar v-else collapsible="icon" variant="inset">
    <SidebarHeader>
      <SidebarMenu>
        <SidebarMenuItem>
          <div class="flex items-center gap-1 group-data-[collapsible=icon]:flex-col group-data-[collapsible=icon]:gap-1">
            <SidebarMenuButton size="lg" class="cursor-default flex-1 min-w-0">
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
import { computed, onBeforeUnmount, onMounted, watch, type Component } from 'vue'
import { storeToRefs } from 'pinia'
import { useRoute, useRouter } from 'vue-router'
import {
  BarChart3,
  Building2,
  ClipboardCheck,
  FileText,
  Flag,
  GitBranch,
  ListChecks,
  Receipt,
  Stamp,
  TrendingUp,
  Sparkles,
  Wallet
} from 'lucide-vue-next'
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
  SALES_DASHBOARD_PATH,
  visibleBusinessNavGroups,
  type BusinessNavPath,
} from '@/businessNavigation'
import { useApprovalStore } from '@/stores/approval'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { logger } from '@/utils/logger'
import NavMain, { type NavMainGroup } from './NavMain.vue'
import NavUser from './NavUser.vue'
import SettingsSidebar from './SettingsSidebar.vue'

const router = useRouter()
const route = useRoute()
const permissionStore = usePermissionStore()
const isSettingsContext = computed(() => route.meta['settingsContext'] !== false && route.path.startsWith('/settings'))
const approvalStore = useApprovalStore()
const { pendingCount: pendingApprovalCount } = storeToRefs(approvalStore)
const confirmationStore = useFollowUpConfirmationStore()
const { pendingCount: pendingConfirmationCount } = storeToRefs(confirmationStore)
const { fetchPendingCount } = confirmationStore
const assistantPendingStore = useAssistantPendingStore()
const { pendingTotal: pendingAssistantTotal } = storeToRefs(assistantPendingStore)
const { fetchSummary: fetchAssistantPendingSummary } = assistantPendingStore

const pendingConfirmationBadge = computed<number | string | undefined>(() => {
  if (pendingConfirmationCount.value <= 0) return undefined
  return pendingConfirmationCount.value > 99 ? '99+' : pendingConfirmationCount.value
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
      fetchPendingCount().catch((error: unknown) => {
        logger.warn('[AppSidebar]', '待确认追踪数量加载失败', { error })
      }),
      // 助手待处理汇总自己吞错，角标三处（侧栏、底栏、助手页）同源。
      fetchAssistantPendingSummary(),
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

const NAV_ICONS: Readonly<Record<BusinessNavPath, Component>> = {
  '/assistant': Sparkles,
  '/leads': Flag,
  '/customers': Building2,
  '/customer-tracking': ListChecks,
  [BUSINESS_JOURNEYS_PATH]: GitBranch,
  [APPROVALS_PATH]: ClipboardCheck,
  '/opportunities': TrendingUp,
  '/contracts': FileText,
  '/payments/plans': Wallet,
  '/payments/records': Receipt,
  '/invoices': Stamp,
  [SALES_DASHBOARD_PATH]: BarChart3,
}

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
      icon: NAV_ICONS[item.path],
      active: item.path === '/opportunities'
        ? currentPath.value === item.path
        : currentPath.value.startsWith(item.path),
      ...(item.path === '/customer-tracking' && pendingConfirmationBadge.value !== undefined
        ? {
            badge: pendingConfirmationBadge.value,
            badgeDescription: `待确认 ${pendingConfirmationBadge.value} 条`,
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
