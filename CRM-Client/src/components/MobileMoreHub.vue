<template>
  <div class="mobile-more-page">
    <!-- 用户与团队摘要卡片 -->
    <Button
      type="button"
      variant="ghost"
      class="more-profile-card press-feedback"
      aria-label="个人账户设置"
      @click="go('/settings/account')"
    >
      <Avatar class="more-profile-avatar" shape="square">
        <AvatarImage
          v-if="avatarUrl !== ''"
          :src="avatarUrl"
          :alt="`${displayName}的头像`"
        />
        <AvatarFallback class="more-profile-avatar-fallback">
          {{ userInitial }}
        </AvatarFallback>
      </Avatar>
      <span class="more-profile-info">
        <span class="more-profile-name">{{ displayName }}</span>
        <span class="more-profile-meta">
          <span>{{ currentTeamName }}</span>
          <span v-if="userInfo?.email" class="more-profile-sep">·</span>
          <span v-if="userInfo?.email" class="truncate">{{ userInfo.email }}</span>
        </span>
      </span>
      <ChevronRight class="more-chevron" aria-hidden="true" />
    </Button>

    <!-- 分组功能入口 -->
    <section
      v-for="group in visibleGroups"
      :key="group.title"
      class="more-group"
    >
      <h2 class="more-group-title">{{ group.title }}</h2>
      <div class="more-group-card">
        <Button
          v-for="item in group.items"
          :key="item.to"
          type="button"
          variant="ghost"
          class="more-row press-feedback"
          @click="go(item.to)"
        >
          <span class="more-row-icon" :data-tone="item.tone">
            <component :is="item.icon" class="more-icon-svg" aria-hidden="true" />
          </span>
          <span class="more-row-body">
            <span class="more-row-label">{{ item.label }}</span>
            <span v-if="item.subtitle" class="more-row-sub">{{ item.subtitle }}</span>
          </span>
          <span v-if="item.desktopOnly" class="more-desktop-badge">
            <Monitor class="more-desktop-icon" aria-hidden="true" />
            桌面端
          </span>
          <ChevronRight class="more-chevron" aria-hidden="true" />
        </Button>
      </div>
    </section>

    <!-- 退出登录 -->
    <section class="more-group">
      <div class="more-group-card">
        <Button
          type="button"
          variant="ghost"
          class="more-row more-row--danger press-feedback"
          @click="handleLogout"
        >
          <span class="more-row-icon" data-tone="danger">
            <LogOut class="more-icon-svg" aria-hidden="true" />
          </span>
          <span class="more-row-body">
            <span class="more-row-label">退出登录</span>
          </span>
        </Button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue'
import type { Component } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import {
  BarChart3,
  ChevronRight,
  FileText,
  Flag,
  GitBranch,
  LogOut,
  Monitor,
  Receipt,
  Settings,
  Stamp,
  TrendingUp,
  UserCog,
  Wallet,
} from 'lucide-vue-next'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { canAccessBusinessPath } from '@/businessNavigation'
import { useHeaderStore } from '@/stores/header'
import { usePageTitleStore } from '@/stores/pageTitle'

interface MoreItem {
  label: string
  subtitle?: string
  to: string
  icon: Component
  tone: 'info' | 'success' | 'warning' | 'danger' | 'neutral'
  desktopOnly?: boolean
  visible?: boolean
}

interface MoreGroup {
  title: string
  items: MoreItem[]
}

const router = useRouter()
const userStore = useUserStore()
const teamStore = useTeamStore()
const permissionStore = usePermissionStore()
const headerStore = useHeaderStore()
const pageTitleStore = usePageTitleStore()

const { userInfo } = storeToRefs(userStore)
const { currentTeam } = storeToRefs(teamStore)

const displayName = computed<string>(() => {
  const name = userInfo.value?.name
  if (name !== undefined && name !== null && name !== '') return name
  const email = userInfo.value?.email
  if (email !== undefined && email !== null && email !== '') return email
  return '当前用户'
})

const userInitial = computed<string>(() => {
  const name = displayName.value.trim()
  return name ? name.slice(0, 1).toUpperCase() : 'U'
})

const avatarUrl = computed<string>(() => {
  return userInfo.value?.avatar_url ?? ''
})

const currentTeamName = computed<string>(() => {
  const teamName = currentTeam.value?.name
  return teamName !== undefined && teamName !== null && teamName !== '' ? teamName : '个人空间'
})

const canViewSalesDashboard = computed<boolean>(() => {
  return (
    permissionStore.loadState === 'ready' &&
    permissionStore.hasAnyPermission([
      'sales_dashboard:view:own',
      'sales_dashboard:view:team',
      'sales_dashboard:view:all',
    ])
  )
})

const canViewBusinessJourneys = computed<boolean>(() => {
  return (
    permissionStore.loadState !== 'ready' ||
    permissionStore.hasAnyPermission([
      'opportunity:view:own',
      'opportunity:view:all',
      'contract:view:own',
      'contract:view:all',
    ])
  )
})

const allGroups = computed<MoreGroup[]>(() => [
  {
    title: '销售管线',
    items: [
      {
        label: '线索管理',
        subtitle: '线索跟进、公海领取与转化',
        to: '/leads',
        icon: Flag,
        tone: 'info',
      },
      {
        label: '商机管理',
        subtitle: '销售阶段推进与金额预测',
        to: '/opportunities',
        icon: TrendingUp,
        tone: 'warning',
      },
      {
        label: '业务旅程',
        subtitle: '端到端成交节点与健康度',
        to: '/business-journeys',
        icon: GitBranch,
        tone: 'success',
        visible: canViewBusinessJourneys.value,
      },
    ],
  },
  {
    title: '合同与财务',
    items: [
      {
        label: '合同管理',
        subtitle: '签约状态、回款进度与授权',
        to: '/contracts',
        icon: FileText,
        tone: 'info',
      },
      {
        label: '回款计划',
        subtitle: '分期回款追踪与快捷登记',
        to: '/payments/plans',
        icon: Wallet,
        tone: 'warning',
      },
      {
        label: '回款记录',
        subtitle: '实收流水与到账核销',
        to: '/payments/records',
        icon: Receipt,
        tone: 'success',
      },
      {
        label: '发票管理',
        subtitle: '开票申请、电子发票与税号',
        to: '/invoices',
        icon: Stamp,
        tone: 'neutral',
      },
    ],
  },
  {
    title: '洞察与设置',
    items: [
      {
        label: '销售看板',
        subtitle: '业绩趋势与核心指标总览',
        to: '/sales-dashboard',
        icon: BarChart3,
        tone: 'info',
        visible: canViewSalesDashboard.value,
      },
      {
        label: '个人账户',
        subtitle: '资料信息、安全与密码',
        to: '/settings/account',
        icon: UserCog,
        tone: 'neutral',
      },
      {
        label: '系统与团队设置',
        subtitle: '角色权限、审批流、产品与集成',
        to: '/settings/team',
        icon: Settings,
        tone: 'neutral',
        desktopOnly: true,
      },
    ],
  },
])

const visibleGroups = computed<MoreGroup[]>(() => {
  return allGroups.value
    .map(group => ({
      ...group,
      items: group.items.filter(item => (
        item.visible !== false
        && canAccessBusinessPath(item.to, codes => permissionStore.hasAnyPermission(codes))
      )),
    }))
    .filter(group => group.items.length > 0)
})

const go = (path: string): void => {
  void router.push(path)
}

const handleLogout = (): void => {
  userStore.logout()
  void router.push('/login')
}

onMounted(() => {
  headerStore.clear()
  pageTitleStore.setTitle('更多')
})
</script>

<style scoped lang="scss">
@use '@/styles/tokens.scss' as *;

.mobile-more-page {
  display: flex;
  flex-direction: column;
  gap: $space-4;
  max-width: 720px;
  margin: 0 auto;
  padding: $space-4 var(--page-padding) $space-6;
}

.more-profile-card {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: $space-3;
  width: 100%;
  height: auto;
  padding: $space-4;
  border-radius: var(--mobile-hero-radius, var(--radius-lg));
  background: var(--mobile-hero-gradient, hsl(var(--card)));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  text-align: left;
  white-space: normal;
  cursor: pointer;
}

.more-profile-avatar {
  width: var(--touch-target);
  height: var(--touch-target);
  border-radius: var(--radius-lg);
  flex-shrink: 0;
  font-size: var(--font-size-title);
  font-weight: 600;
  color: hsl(var(--brand));
  background: color-mix(in srgb, hsl(var(--brand)) 12%, hsl(var(--card)));
}

.more-profile-avatar-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
}

.more-profile-info {
  display: block;
  flex: 1;
  min-width: 0;
}

.more-profile-name {
  display: block;
  font-size: var(--font-size-subtitle);
  font-weight: 600;
  color: hsl(var(--foreground));
  line-height: var(--line-height-subtitle);
}

.more-profile-meta {
  display: flex;
  align-items: center;
  gap: $space-1;
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  min-width: 0;
}

.more-profile-sep {
  flex-shrink: 0;
}

.more-group {
  display: flex;
  flex-direction: column;
  gap: $space-2;
}

.more-group-title {
  margin: 0;
  padding: 0 $space-2;
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: hsl(var(--muted-foreground));
  letter-spacing: 0.02em;
}

.more-group-card {
  display: flex;
  flex-direction: column;
  border-radius: var(--mobile-card-radius, var(--radius-lg));
  background: hsl(var(--card));
  box-shadow: var(--mobile-card-shadow, var(--shadow-1));
  overflow: hidden;
}

.more-row {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: $space-3;
  width: 100%;
  height: auto;
  min-height: 54px;
  padding: $space-3 $space-4;
  border: none;
  border-radius: 0;
  background: transparent;
  text-align: left;
  white-space: normal;
  cursor: pointer;
  position: relative;
  & + &::before {
    content: '';
    position: absolute;
    top: 0;
    left: calc($space-4 + var(--mobile-avatar-size, 34px) + $space-3);
    right: $space-4;
    height: 1px;
    background: color-mix(in srgb, hsl(var(--border)) 65%, transparent);
  }

  &--danger .more-row-label {
    color: hsl(var(--status-danger));
  }
}

.more-row-icon {
  width: var(--mobile-avatar-size, 34px);
  height: var(--mobile-avatar-size, 34px);
  border-radius: var(--radius-lg);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.more-icon-svg {
  width: var(--icon-lg);
  height: var(--icon-lg);
}

.more-row-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.more-row-label {
  font-size: var(--font-size-body);
  font-weight: 500;
  color: hsl(var(--foreground));
  line-height: var(--line-height-body);
}

.more-row-sub {
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
  line-height: var(--line-height-caption);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.more-desktop-badge {
  display: inline-flex;
  align-items: center;
  gap: $space-1;
  padding: 2px $space-2;
  border-radius: 9999px;
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-size: var(--font-size-caption);
  font-weight: 500;
  flex-shrink: 0;
}

.more-desktop-icon {
  width: var(--icon-xs);
  height: var(--icon-xs);
}

.more-chevron {
  width: var(--icon-sm);
  height: var(--icon-sm);
  color: hsl(var(--muted-foreground));
  flex-shrink: 0;
}
</style>
