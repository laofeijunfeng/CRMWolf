import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { canAccessBusinessPath, getBusinessRouteAccess } from '@/businessNavigation'
import { toast } from 'vue-sonner'
import { createAuthReturnQuery, getSafeAuthReturnPath, TEAM_INVITE_CODE_ROUTE_PATTERN } from '@/utils/authRecovery'

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    redirect: '/assistant'
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/Login.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: '/signup',
    name: 'Signup',
    component: () => import('@/views/Signup.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: '/invite/:code',
    name: 'InviteLogin',
    component: () => import('@/views/InviteLogin.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: `/:code(${TEAM_INVITE_CODE_ROUTE_PATTERN})`,
    name: 'TeamLogin',
    sensitive: true,
    component: () => import('@/views/Login.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: '/auth/feishu/callback',
    name: 'FeishuCallback',
    component: () => import('@/views/FeishuCallback.vue'),
    meta: { requiresAuth: false }
  },
  {
    path: '/onboarding',
    name: 'Onboarding',
    component: () => import('@/views/Onboarding.vue'),
    meta: { requiresAuth: true, requiresTeam: false }
  },
  {
    path: '/onboarding/create-team',
    name: 'TeamCreate',
    component: () => import('@/views/TeamCreate.vue'),
    meta: { requiresAuth: true, requiresTeam: false }
  },
  {
    path: '/onboarding/join-team',
    name: 'TeamJoin',
    component: () => import('@/views/TeamJoin.vue'),
    meta: { requiresAuth: true, requiresTeam: false }
  },
  {
    path: '/team-unavailable',
    name: 'TeamUnavailable',
    component: () => import('@/views/TeamUnavailable.vue'),
    meta: { requiresAuth: true, requiresTeam: false }
  },
  {
    path: '/',
    component: () => import('@/AppLayout.vue'),
    meta: { requiresAuth: true },
    children: [
      {
        path: 'sales-dashboard',
        name: 'SalesDashboardRedirect',
        redirect: '/dashboards'
      },
      {
        path: 'dashboards',
        name: 'DataDashboards',
        component: () => import('@/views/DataDashboards.vue'),
        meta: { requiresAuth: true, title: '数据看板' }
      },
      {
        path: 'dashboards/directory',
        name: 'DataDashboardDirectory',
        component: () => import('@/views/DataDashboards.vue'),
        meta: { requiresAuth: true, title: '全部看板', dashboardMode: 'directory' }
      },
      {
        path: 'dashboards/:boardId',
        name: 'DataDashboardDetail',
        component: () => import('@/views/DataDashboards.vue'),
        meta: { requiresAuth: true, title: '数据看板' }
      },
      {
        path: 'dashboards/:boardId/charts/new',
        name: 'DashboardChartCreate',
        component: () => import('@/views/DashboardChartEditor.vue'),
        meta: { requiresAuth: true, title: '新建图表', hideSidebar: true }
      },
      {
        path: 'dashboards/:boardId/charts/:widgetId/edit',
        name: 'DashboardChartEdit',
        component: () => import('@/views/DashboardChartEditor.vue'),
        meta: { requiresAuth: true, title: '编辑图表', hideSidebar: true }
      },
      {
        path: 'business-journeys',
        name: 'BusinessJourneys',
        component: () => import('@/views/BusinessJourneys.vue'),
        meta: { requiresAuth: true, title: '业务旅程' }
      },
      {
        path: 'assistant',
        name: 'SalesAssistant',
        component: () => import('@/views/SalesAssistant.vue'),
        meta: { requiresAuth: true, title: '销售助手', keepAlive: true }
      },
      {
        path: 'follow-up-confirmations',
        redirect: '/customer-tracking'
      },
      {
        path: 'leads',
        name: 'Leads',
        component: () => import('@/views/Leads.vue'),
        meta: { requiresAuth: true, title: '线索管理' }
      },
      {
        path: 'customers',
        name: 'Customers',
        component: () => import('@/views/Customers.vue'),
        meta: { requiresAuth: true, title: '客户管理' }
      },
      {
        path: 'customer-tracking',
        name: 'CustomerTracking',
        component: () => import('@/views/CustomerTracking.vue'),
        meta: { requiresAuth: true, title: '待办中心' }
      },
      {
        path: 'campaigns',
        name: 'CampaignLists',
        component: () => import('@/views/CampaignLists.vue'),
        meta: { requiresAuth: true, title: '专题清单' }
      },
      {
        path: 'public-customers',
        name: 'PublicCustomers',
        redirect: '/customers'
      },
      {
        path: 'opportunities',
        name: 'Opportunities',
        component: () => import('@/views/Opportunities.vue'),
        meta: { requiresAuth: true, title: '商机管理' }
      },
      {
        path: 'contracts',
        name: 'Contracts',
        component: () => import('@/views/Contracts.vue'),
        meta: { requiresAuth: true, title: '合同管理' }
      },
      {
        path: 'contracts/:contractId/payment-plans/create',
        name: 'PaymentPlanCreate',
        redirect: '/contracts'
      },
      {
        path: 'sales-funnel',
        name: 'SalesFunnel',
        redirect: '/opportunities'
      },
      {
        path: 'roles',
        name: 'Roles',
        redirect: '/settings/roles'
      },
      {
        path: 'approval-flows',
        name: 'ApprovalFlows',
        redirect: '/settings/approval-flows'
      },
      {
        path: 'approval-flows/create',
        name: 'ApprovalFlowCreate',
        redirect: '/settings/approval-flows?action=create'
      },
      {
        path: 'approval-flows/:id/edit',
        name: 'ApprovalFlowEdit',
        redirect: to => ({
          path: '/settings/approval-flows',
          query: { action: 'edit', id: String(to.params['id']) }
        })
      },
      {
        path: 'payments',
        redirect: '/payments/plans'
      },
      {
        path: 'payments/plans',
        name: 'PaymentPlans',
        component: () => import('@/views/PaymentPlans.vue'),
        meta: { requiresAuth: true, title: '回款计划' }
      },
      {
        path: 'payments/records',
        name: 'PaymentRecords',
        component: () => import('@/views/PaymentRecords.vue'),
        meta: { requiresAuth: true, title: '回款管理' }
      },
      {
        path: 'payments/plans/:id',
        name: 'PaymentPlanDetail',
        redirect: to => ({
          path: '/payments/plans',
          query: { planId: String(to.params['id']) }
        })
      },
      {
        path: 'invoices',
        name: 'Invoices',
        component: () => import('@/views/Invoices.vue'),
        meta: { requiresAuth: true, title: '发票管理' }
      },
      {
        path: 'procurement-methods',
        name: 'ProcurementMethods',
        redirect: '/settings/procurement-methods'
      },
      {
        path: 'procurement-methods/create',
        name: 'ProcurementMethodCreate',
        redirect: '/settings/procurement-methods?action=create'
      },
      {
        path: 'procurement-methods/:id/edit',
        name: 'ProcurementMethodEdit',
        redirect: to => ({
          path: '/settings/procurement-methods',
          query: { action: 'edit', id: String(to.params['id']) }
        })
      },
      {
        path: 'procurement-methods/:methodId/stages',
        name: 'ProcurementStageTemplates',
        redirect: to => ({
          path: '/settings/procurement-methods',
          query: { methodId: String(to.params['methodId']) }
        })
      },
      {
        path: 'more',
        name: 'MobileMore',
        component: () => import('@/views/MobileMore.vue'),
        meta: { requiresAuth: true, title: '更多' }
      },
      {
        path: 'settings',
        name: 'Settings',
        redirect: '/settings/account'
      },
      {
        path: 'settings/account',
        name: 'SettingsAccount',
        component: () => import('@/views/AccountSettings.vue'),
        meta: { requiresAuth: true, title: '账户设置' }
      },
      {
        path: 'settings/team',
        name: 'SettingsTeam',
        component: () => import('@/views/TeamSettings.vue'),
        meta: { requiresAuth: true, title: '团队信息与安全', settingsKey: 'team' }
      },
      {
        path: 'settings/acquisition-sources',
        name: 'SettingsAcquisitionSources',
        component: () => import('@/views/settings/SettingsAcquisitionSourcesPage.vue'),
        meta: { requiresAuth: true, title: '获客来源', settingsKey: 'acquisition-sources' },
      },
      {
        path: 'settings/approval-flows',
        name: 'SettingsApprovalFlows',
        component: () => import('@/views/settings/SettingsApprovalFlowsPage.vue'),
        meta: { requiresAuth: true, title: '审批流程管理', settingsKey: 'approval-flows' },
      },
      {
        path: 'settings/automation',
        name: 'SettingsAutomation',
        component: () => import('@/views/settings/automation/SettingsAutomationListPage.vue'),
        meta: { requiresAuth: true, title: '自动化', settingsKey: 'automation' },
      },
      {
        path: 'settings/automation/new',
        name: 'SettingsAutomationTemplates',
        component: () => import('@/views/settings/automation/SettingsAutomationTemplatesPage.vue'),
        meta: { requiresAuth: true, title: '选择自动化模板', settingsKey: 'automation' },
      },
      {
        path: 'settings/automation/new/edit',
        name: 'SettingsAutomationCreate',
        component: () => import('@/views/settings/automation/SettingsAutomationEditorPage.vue'),
        meta: { requiresAuth: true, title: '新建自动化', settingsKey: 'automation' },
      },
      {
        path: 'settings/automation/:id',
        name: 'SettingsAutomationDetail',
        component: () => import('@/views/settings/automation/SettingsAutomationDetailPage.vue'),
        meta: { requiresAuth: true, title: '自动化详情', settingsKey: 'automation' },
      },
      {
        path: 'settings/automation/:id/edit',
        name: 'SettingsAutomationEdit',
        component: () => import('@/views/settings/automation/SettingsAutomationEditorPage.vue'),
        meta: { requiresAuth: true, title: '编辑自动化', settingsKey: 'automation' },
      },
      {
        path: 'settings/automation/:id/runs/:runId',
        name: 'SettingsAutomationRunDetail',
        component: () => import('@/views/settings/automation/SettingsAutomationRunPage.vue'),
        meta: { requiresAuth: true, title: '运行详情', settingsKey: 'automation' },
      },
      {
        path: 'settings/reminder-rules',
        name: 'SettingsReminderRulesLegacy',
        redirect: '/settings/automation?migrated=1',
      },
      {
        path: 'automation-confirm/:publicId',
        name: 'AutomationConfirmationStandalone',
        component: () => import('@/views/settings/automation/AutomationConfirmationPage.vue'),
        meta: { requiresAuth: true, title: '自动化写入确认', settingsContext: false },
      },
      {
        path: 'discussions/open/:publicId',
        name: 'DiscussionDeepLink',
        component: () => import('@/views/DiscussionDeepLinkView.vue'),
        meta: { requiresAuth: true, title: '内部讨论', settingsContext: false },
      },
      {
        path: 'settings/members',
        name: 'SettingsMembers',
        component: () => import('@/views/settings/SettingsMembersPage.vue'),
        meta: { requiresAuth: true, title: '团队成员', settingsKey: 'members' },
      },
      {
        path: 'settings/roles',
        name: 'SettingsRoles',
        component: () => import('@/views/settings/SettingsRolesPage.vue'),
        meta: { requiresAuth: true, title: '角色管理', settingsKey: 'roles' },
      },
      {
        path: 'settings/procurement-methods',
        name: 'SettingsProcurementMethods',
        component: () => import('@/views/settings/SettingsProcurementMethodsPage.vue'),
        meta: { requiresAuth: true, title: '采购方式管理', settingsKey: 'procurement' },
      },
      {
        path: 'settings/procurement-methods/:methodId/stages',
        name: 'SettingsProcurementStages',
        component: () => import('@/views/ProcurementStagesSettings.vue'),
        meta: { requiresAuth: true, title: '采购阶段模板', settingsKey: 'procurement' }
      },
      {
        path: 'settings/procurement',
        name: 'SettingsProcurementLegacy',
        redirect: '/settings/procurement-methods'
      },
      {
        path: 'settings/procurement/stages/:methodId',
        name: 'SettingsProcurementStagesLegacy',
        redirect: to => ({
          path: `/settings/procurement-methods/${String(to.params['methodId'])}/stages`
        })
      },
      {
        path: 'settings/products',
        name: 'SettingsProducts',
        component: () => import('@/views/settings/SettingsProductsPage.vue'),
        meta: { requiresAuth: true, title: '产品管理', settingsKey: 'products' },
      },
      {
        path: 'settings/ai',
        name: 'SettingsAI',
        component: () => import('@/views/settings/SettingsAIPage.vue'),
        meta: { requiresAuth: true, title: 'AI 配置', settingsKey: 'ai' }
      },
      {
        path: 'settings/metric-requests',
        name: 'SettingsMetricRequests',
        component: () => import('@/views/settings/SettingsMetricRequestsPage.vue'),
        meta: { requiresAuth: true, title: '指标登记申请', settingsKey: 'metric-requests' },
      },
      {
        path: 'settings/uncovered-questions',
        name: 'SettingsUncoveredQuestions',
        component: () => import('@/views/settings/SettingsUncoveredQuestionsPage.vue'),
        meta: { requiresAuth: true, title: '待补问题闭环', settingsKey: 'uncovered-questions' },
      },
      {
        path: 'settings/notifications',
        name: 'SettingsNotifications',
        component: () => import('@/views/settings/SettingsNotificationsPage.vue'),
        meta: { requiresAuth: true, title: '通知配置', settingsKey: 'notifications' }
      },
      {
        path: 'settings/integrations',
        name: 'SettingsIntegrations',
        component: () => import('@/views/settings/SettingsIntegrationsPage.vue'),
        meta: { requiresAuth: true, title: '第三方集成', settingsKey: 'integrations' }
      },
      {
        path: 'system-config',
        name: 'SystemConfig',
        redirect: '/settings/account'
      },
      {
        path: 'account',
        name: 'AccountSettings',
        redirect: '/settings/account'
      },
      {
        path: 'ai-config',
        name: 'AIConfig',
        redirect: '/settings/ai'
      },
      {
        path: 'notification-config',
        name: 'NotificationConfig',
        redirect: '/settings/notifications'
      },
      {
        path: 'team-members',
        name: 'TeamMembers',
        redirect: '/settings/members'
      },
      // 审批中心（Phase C / Task C3）：取代自写按钮的
      // FinanceInvoiceApprovals / FinancePaymentConfirmations，INVOICE 与 PAYMENT
      // 合一指向 ApprovalCenter，business_type 筛选分流。
      //
      // 审批入口优化（2026-07-03）：路由改为 /approvals（不是 /finance/approvals）
      {
        path: 'approvals',
        name: 'ApprovalCenter',
        component: () => import('@/views/ApprovalCenter.vue'),
        meta: { requiresAuth: true, title: '审批中心' }
      },
      // 向后兼容旧深链：finance/invoice-approvals、finance/payment-confirmations
      // 重定向到统一审批中心。
      {
        path: 'finance/approvals',
        redirect: '/approvals'
      },
      {
        path: 'finance/invoice-approvals',
        redirect: '/approvals'
      },
      {
        path: 'finance/payment-confirmations',
        redirect: '/approvals'
      },
      {
        path: ':pathMatch(.*)*',
        name: 'NotFound',
        component: () => import('@/views/NotFound.vue'),
        meta: { requiresAuth: true, title: '找不到页面', settingsContext: false }
      }
    ]
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach(async (to, _from, next) => {
  const userStore = useUserStore()
  const teamStore = useTeamStore()
  const requiresAuth = to.meta['requiresAuth'] !== false
  const requiresTeam = to.meta['requiresTeam'] !== false

  if (requiresAuth && !userStore.isLoggedIn()) {
    next({ name: 'Login', query: createAuthReturnQuery(to.fullPath) })
    return
  }

  if (to.path === '/login' && userStore.isLoggedIn()) {
    const returnPath = getSafeAuthReturnPath(to.query['redirect']) ?? '/assistant'
    next(returnPath)
    return
  }

  if (to.name === 'TeamLogin' && userStore.isLoggedIn()) {
    const inviteCode = typeof to.params['code'] === 'string' ? to.params['code'].trim() : ''
    if (inviteCode.length > 0) {
      if (!teamStore.hasAnyTeam()) {
        try {
          await teamStore.fetchUserTeams()
        } catch {
          // Keep TeamLogin accessible if session/team lookup fails.
        }
      }
      const matchedTeam = teamStore.teams.find(team => team.code === inviteCode)
      if (matchedTeam !== undefined) {
        if (teamStore.currentTeam?.id !== matchedTeam.id) {
          try {
            await teamStore.switchTeam(matchedTeam.id)
          } catch {
            // Keep TeamLogin accessible rather than redirecting into the wrong team.
          }
        }
        if (teamStore.currentTeam?.id === matchedTeam.id) {
          const returnPath = getSafeAuthReturnPath(to.query['redirect']) ?? '/assistant'
          next(returnPath)
          return
        }
      }
    }
  }

  if (requiresAuth && requiresTeam && userStore.isLoggedIn() && !teamStore.hasTeam()) {
    try {
      await teamStore.fetchUserTeams()
    } catch {
      next({ name: 'TeamUnavailable', query: createAuthReturnQuery(to.fullPath) })
      return
    }

    if (!teamStore.hasTeam()) {
      next({ name: 'Onboarding', query: createAuthReturnQuery(to.fullPath) })
      return
    }
  }

  if (requiresAuth && getBusinessRouteAccess(to.path) !== undefined) {
    const permissionStore = usePermissionStore()
    if (permissionStore.loadState !== 'ready') {
      try {
        await permissionStore.fetchPermissions()
      } catch {
        // The store is now in its error state; the check below fails closed.
      }
    }
    if (!canAccessBusinessPath(to.path, codes => permissionStore.hasAnyPermission(codes))) {
      toast.error(permissionStore.loadState === 'error' ? '权限加载失败，请刷新后重试' : '没有访问该页面的权限')
      next('/assistant')
      return
    }
  }

  next()
})

export default router
