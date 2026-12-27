import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { createPinia } from 'pinia'
import type { TeamResponse } from '@/api/team'

interface UserInfoMock { id: number; name: string; avatar_url?: string }

const route = vi.hoisted<{ path: string; name?: string; meta: Record<string, unknown>; params: Record<string, unknown>; query: Record<string, unknown> }>(() => ({ path: '/customers', name: 'Customers', meta: {}, params: {}, query: {} }))
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), go: vi.fn(), back: vi.fn() }))
const userStore = vi.hoisted<{ userInfo: UserInfoMock | null; isLoggedIn: ReturnType<typeof vi.fn>; fetchUserInfo: ReturnType<typeof vi.fn>; logout: ReturnType<typeof vi.fn> }>(() => ({
  userInfo: null,
  isLoggedIn: vi.fn(() => true),
  fetchUserInfo: vi.fn(),
  logout: vi.fn(),
}))
const teamStore = vi.hoisted<{ currentTeam: TeamResponse | null; teams: TeamResponse[]; hasAnyTeam: ReturnType<typeof vi.fn>; fetchUserTeams: ReturnType<typeof vi.fn>; switchTeam: ReturnType<typeof vi.fn> }>(() => ({
  currentTeam: null,
  teams: [],
  hasAnyTeam: vi.fn(() => true),
  fetchUserTeams: vi.fn(),
  switchTeam: vi.fn(),
}))
const permissionStore = vi.hoisted(() => ({
  initialized: true,
  loadState: 'ready',
  fetchPermissions: vi.fn(),
  hasAnyPermission: vi.fn(() => true),
}))

const confirmationApiMocks = vi.hoisted(() => ({
  getPendingCount: vi.fn().mockResolvedValue(0),
  list: vi.fn(),
  resolve: vi.fn(),
}))

vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => router }))
vi.mock('@/stores/user', () => ({ useUserStore: () => userStore }))
vi.mock('@/stores/team', () => ({ useTeamStore: () => teamStore }))
vi.mock('@/stores/permissions', () => ({ usePermissionStore: () => permissionStore }))
vi.mock('@/api/followUpTask', () => ({ followUpConfirmationApi: confirmationApiMocks }))
vi.mock('@/stores/pageTitle', () => ({ usePageTitleStore: () => ({ title: ref(''), tabs: [], activeTab: '', hasTabs: false }) }))
vi.mock('@/stores/header', () => ({ useHeaderStore: () => ({ tabs: [], activeTab: '', hasTabs: false, leftAction: null, showBack: false, backRoute: null, actions: [], hasActions: false, setActiveTab: vi.fn() }) }))
vi.mock('@/utils/logger', () => ({ logger: { error: vi.fn(), warn: vi.fn() } }))
vi.mock('@/utils/confirmDialog', () => ({ confirmLogout: vi.fn() }))

import AppLayout from '@/AppLayout.vue'

describe('AppLayout user menu', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    vi.clearAllMocks()
    route.path = '/customers'
    route.name = 'Customers'
    userStore.userInfo = { id: 1, name: '王小明' }
    teamStore.currentTeam = null
    teamStore.teams = []
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    document.body.innerHTML = ''
  })

  it('opens the account menu by click, not hover', async () => {
    wrapper = mount(AppLayout, {
      global: {
        plugins: [createPinia()],
        stubs: {
          ApprovalIcon: true,
          TopBarTabs: true,
          'router-view': true,
        },
      },
    })

    if (wrapper === null) throw new Error('AppLayout 未挂载')
    const trigger = wrapper.get('button[aria-label="用户设置"]')
    await trigger.trigger('mouseenter')
    expect(document.body.querySelector('[role="menuitem"][aria-label="系统设置"]')).toBeNull()

    await trigger.trigger('click')
    expect(document.body.querySelector('[role="menuitem"][aria-label="系统设置"]')).not.toBeNull()

    const accountItem = document.body.querySelector('[role="menuitem"][aria-label="系统设置"]') as HTMLElement
    accountItem.click()
    expect(router.push).toHaveBeenCalledWith('/settings/account')
  })

  const stubViewport = (mobile: boolean): void => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === '(max-width: 767px)' ? mobile : false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(() => false),
    }))
  }

  it('disables fixed workspace overflow lock on mobile BusinessJourneys while preserving desktop and keeping DataDashboards scrollable', () => {
    route.path = '/business-journeys'
    route.name = 'BusinessJourneys'
    stubViewport(true)

    wrapper = mount(AppLayout, {
      global: {
        plugins: [createPinia()],
        stubs: {
          ApprovalIcon: true,
          TopBarTabs: true,
          'router-view': true,
        },
      },
    })

    expect(wrapper.find('.app-layout--fixed').exists()).toBe(false)
    expect(wrapper.find('.main-content--fixed').exists()).toBe(false)
    expect(wrapper.find('.main-view--fixed').exists()).toBe(false)
    wrapper.unmount()

    stubViewport(false)
    wrapper = mount(AppLayout, {
      global: {
        plugins: [createPinia()],
        stubs: {
          ApprovalIcon: true,
          TopBarTabs: true,
          'router-view': true,
        },
      },
    })

    expect(wrapper.find('.app-layout--fixed').exists()).toBe(true)
    expect(wrapper.find('.main-content--fixed').exists()).toBe(true)
    expect(wrapper.find('.main-view--fixed').exists()).toBe(true)
    wrapper.unmount()

    route.path = '/dashboards'
    route.name = 'DataDashboards'
    stubViewport(true)
    wrapper = mount(AppLayout, {
      global: {
        plugins: [createPinia()],
        stubs: {
          ApprovalIcon: true,
          TopBarTabs: true,
          'router-view': true,
        },
      },
    })

    expect(wrapper.find('.main-view--fixed').exists()).toBe(false)
    wrapper.unmount()

    stubViewport(false)
    wrapper = mount(AppLayout, {
      global: {
        plugins: [createPinia()],
        stubs: {
          ApprovalIcon: true,
          TopBarTabs: true,
          'router-view': true,
        },
      },
    })

    expect(wrapper.find('.main-view--fixed').exists()).toBe(false)
  })
})
