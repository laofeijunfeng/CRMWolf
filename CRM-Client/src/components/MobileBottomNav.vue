<template>
  <nav class="mobile-bottom-nav" aria-label="移动端主导航">
    <div class="mobile-bottom-nav__dock">
      <Button
        v-for="item in navItems"
        :key="item.key"
        type="button"
        variant="ghost"
        class="mobile-bottom-nav__item press-feedback"
        :class="{ 'is-active': item.active }"
        :aria-current="item.active ? 'page' : undefined"
        :aria-label="item.label"
        @click="handleNavigate(item.to)"
      >
        <span class="mobile-bottom-nav__icon-wrap">
          <component :is="item.icon" class="mobile-bottom-nav__icon" aria-hidden="true" />
          <span
            v-if="item.badge > 0"
            class="mobile-bottom-nav__badge"
            :class="{ 'mobile-bottom-nav__badge--brand': item.badgeTone === 'brand' }"
            :data-tone="item.badgeTone"
            :aria-label="`${item.badge} 条待处理`"
          >
            {{ item.badge > 99 ? '99+' : item.badge }}
          </span>
        </span>
        <span class="mobile-bottom-nav__label">{{ item.label }}</span>
      </Button>
    </div>
  </nav>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch } from 'vue'
import type { Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { LayoutGrid } from 'lucide-vue-next'
import { BUSINESS_NAV_ICONS } from '@/utils/entityIcons'
import { Button } from '@/components/ui/button'
import { useApprovalStore } from '@/stores/approval'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { canShowBusinessNavItem } from '@/businessNavigation'

interface MobileNavItem {
  key: string
  label: string
  to: string
  icon: Component
  badge: number
  badgeTone?: 'brand' | 'danger'
  active: boolean
}

const PRIMARY_TAB_PREFIXES = ['/assistant', '/customer-tracking', '/customers', '/approvals']

const route = useRoute()
const router = useRouter()
const approvalStore = useApprovalStore()
const followUpStore = useFollowUpConfirmationStore()
const assistantPendingStore = useAssistantPendingStore()
const permissionStore = usePermissionStore()
const teamStore = useTeamStore()

const { pendingCount: approvalPendingCount } = storeToRefs(approvalStore)
const { urgentCount: urgentTodoCount } = storeToRefs(followUpStore)
const { pendingTotal: assistantPendingTotal } = storeToRefs(assistantPendingStore)

const isPrimaryRoute = (path: string, prefix: string): boolean => {
  if (prefix === '/customers') {
    return path === '/customers' || path.startsWith('/customers/')
  }
  return path === prefix || path.startsWith(`${prefix}/`)
}

const isMoreActive = computed<boolean>(() => {
  const path = route.path
  if (path === '/more' || path.startsWith('/more/')) return true
  return !PRIMARY_TAB_PREFIXES.some(prefix => isPrimaryRoute(path, prefix))
})

const allNavItems = computed<MobileNavItem[]>(() => [
  {
    key: 'assistant',
    label: '助手',
    to: '/assistant',
    icon: BUSINESS_NAV_ICONS['/assistant'],
    badge: assistantPendingTotal.value,
    badgeTone: 'brand',
    active: isPrimaryRoute(route.path, '/assistant'),
  },
  {
    key: 'tracking',
    label: '待办',
    to: '/customer-tracking',
    icon: BUSINESS_NAV_ICONS['/customer-tracking'],
    badge: urgentTodoCount.value,
    badgeTone: 'danger',
    active: isPrimaryRoute(route.path, '/customer-tracking'),
  },
  {
    key: 'customers',
    label: '客户',
    to: '/customers',
    icon: BUSINESS_NAV_ICONS['/customers'],
    badge: 0,
    active: isPrimaryRoute(route.path, '/customers'),
  },
  {
    key: 'approvals',
    label: '审批',
    to: '/approvals',
    icon: BUSINESS_NAV_ICONS['/approvals'],
    badge: approvalPendingCount.value,
    badgeTone: 'danger',
    active: isPrimaryRoute(route.path, '/approvals'),
  },
  {
    key: 'more',
    label: '更多',
    to: '/more',
    icon: LayoutGrid,
    badge: 0,
    active: isMoreActive.value,
  },
])

/** 权限就绪前仅保留「更多」，避免无权 Tab 闪现。 */
const navItems = computed<MobileNavItem[]>(() => {
  const ready = permissionStore.loadState === 'ready'
  const hasAnyPermission = (codes: string[]): boolean => permissionStore.hasAnyPermission(codes)
  return allNavItems.value.filter(item =>
    item.key === 'more' || (ready && canShowBusinessNavItem(item.to, hasAnyPermission)),
  )
})

const handleNavigate = (to: string): void => {
  if (route.path === to) return
  void router.push(to)
}

const refreshNavBadges = (): void => {
  void followUpStore.fetchUrgentSummary().catch(() => undefined)
  void assistantPendingStore.fetchSummary()
  if (permissionStore.loadState === 'ready' || permissionStore.loadState === 'idle') {
    void approvalStore.fetchPendingCount()
  }
}

const handleVisibilityChange = (): void => {
  if (document.visibilityState === 'visible') {
    refreshNavBadges()
  }
}

watch(() => teamStore.switchRevision, () => {
  refreshNavBadges()
})

onMounted(() => {
  refreshNavBadges()
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onUnmounted(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-bottom-nav {
  display: none;
}

@media (max-width: $bp-sm - 1) {
  .mobile-bottom-nav {
    display: block;
    position: fixed;
    left: var(--page-padding);
    right: var(--page-padding);
    bottom: calc($space-2 + var(--safe-bottom));
    z-index: 95;
    pointer-events: none;
  }

  .mobile-bottom-nav__dock {
    pointer-events: auto;
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, 1fr);
    align-items: center;
    height: var(--mobile-dock-height);
    padding: $space-1 $space-1;
    border-radius: var(--mobile-dock-radius);
    background: var(--mobile-dock-bg);
    border: 1px solid var(--mobile-dock-border);
    box-shadow: var(--mobile-dock-shadow);
    backdrop-filter: blur(var(--surface-glass-blur));
    -webkit-backdrop-filter: blur(var(--surface-glass-blur));
  }

  .mobile-bottom-nav__item {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
    height: 100%;
    min-height: var(--touch-target);
    min-width: 0;
    border: none;
    padding: 0;
    border-radius: calc(var(--mobile-dock-radius) - $space-1);
    background: transparent;
    color: hsl(var(--muted-foreground));
    transition: color var(--duration-base) var(--ease-standard),
      background-color var(--duration-base) var(--ease-standard);
    -webkit-tap-highlight-color: transparent;

    &.is-active {
      color: hsl(var(--foreground));
      background: hsl(var(--muted));
      font-weight: 600;
    }
  }

  .mobile-bottom-nav__icon-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: var(--icon-lg);
    height: var(--icon-lg);
  }

  .mobile-bottom-nav__icon {
    width: var(--icon-lg);
    height: var(--icon-lg);
    stroke-width: 2;
  }

  .mobile-bottom-nav__badge {
    position: absolute;
    top: -5px;
    right: -10px;
    min-width: 16px;
    height: 16px;
    padding: 0 $space-1;
    border-radius: var(--radius-pill);
    background: hsl(var(--status-danger));
    color: hsl(var(--destructive-foreground));
    font-size: var(--font-size-caption);
    font-weight: 600;
    line-height: 16px;
    text-align: center;
    font-variant-numeric: tabular-nums;
  }

  .mobile-bottom-nav__badge--brand {
    background: color-mix(in srgb, hsl(var(--brand)) 16%, hsl(var(--card)));
    color: hsl(var(--brand));
    border: 1px solid color-mix(in srgb, hsl(var(--brand)) 28%, transparent);
    line-height: 14px;
  }

  .mobile-bottom-nav__label {
    font-size: var(--font-size-caption);
    line-height: var(--line-height-caption);
    font-weight: 500;
    white-space: nowrap;
  }
}
</style>
