import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { getSafeAuthReturnPath, isAuthenticationPath, isTeamInvitePath } from '@/utils/authRecovery'

const mocks = vi.hoisted(() => ({
  getUserTeams: vi.fn(),
  switchTeam: vi.fn(),
  refreshPermissions: vi.fn(),
}))

vi.mock('@/api/team', () => ({
  teamApi: {
    getUserTeams: mocks.getUserTeams,
    switchTeam: mocks.switchTeam,
  },
}))

vi.mock('@/stores/permissions', () => ({
  usePermissionStore: (): {
    loadState: string
    refreshPermissions: typeof mocks.refreshPermissions
    fetchPermissions: Mock
    hasAnyPermission: () => boolean
    clearPermissions: Mock
  } => ({
    loadState: 'ready',
    refreshPermissions: mocks.refreshPermissions,
    fetchPermissions: vi.fn(),
    hasAnyPermission: (): boolean => true,
    clearPermissions: vi.fn(),
  }),
}))
vi.mock('@/AppLayout.vue', () => ({ default: { template: '<div><router-view /></div>' } }))
vi.mock('@/views/Login.vue', () => ({ default: { template: '<div>Login</div>' } }))
vi.mock('@/views/SalesAssistant.vue', () => ({ default: { template: '<div>Assistant</div>' } }))
vi.mock('@/views/NotFound.vue', () => ({ default: { template: '<div>NotFound</div>' } }))

import router from '@/router'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

describe('root team invite code route and authRecovery guards', () => {
  beforeEach(async () => {
    setActivePinia(createPinia())
    localStorage.clear()
    sessionStorage.clear()
    mocks.getUserTeams.mockReset()
    mocks.switchTeam.mockReset()
    mocks.refreshPermissions.mockReset()
    mocks.refreshPermissions.mockResolvedValue(undefined)
    await router.replace('/login')
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('matches root uppercase team invite codes without shadowing static or unknown lowercase routes', () => {
    expect(router.resolve('/AB12CD34').name).toBe('TeamLogin')
    expect(router.resolve('/AB12CD34').params['code']).toBe('AB12CD34')
    expect(router.resolve('/DEFAULT').name).toBe('TeamLogin')
    expect(router.resolve('/DEMO').name).toBe('TeamLogin')

    // Existing routes remain intact
    expect(router.resolve('/login').name).toBe('Login')
    expect(router.resolve('/invite/AB12CD34').name).toBe('InviteLogin')
    expect(router.resolve('/customers').name).toBe('Customers')
    expect(router.resolve('/settings').name).toBe('Settings')
    expect(router.resolve('/invoices').name).toBe('Invoices')
    expect(router.resolve('/approvals').name).toBe('ApprovalCenter')

    // Unknown lowercase and nested paths must still hit NotFound
    expect(router.resolve('/unknown').name).toBe('NotFound')
    expect(router.resolve('/nonexistent').name).toBe('NotFound')
    expect(router.resolve('/settings/unknown').name).toBe('NotFound')
  })

  it('treats root team invite paths as authentication paths and rejects them as return paths', () => {
    expect(isTeamInvitePath('/AB12CD34')).toBe(true)
    expect(isTeamInvitePath('/DEFAULT')).toBe(true)
    expect(isTeamInvitePath('/unknown')).toBe(false)
    expect(isTeamInvitePath('/invite/AB12CD34')).toBe(false)

    expect(isAuthenticationPath('/login')).toBe(true)
    expect(isAuthenticationPath('/AB12CD34')).toBe(true)
    expect(isAuthenticationPath('/invite/AB12CD34')).toBe(true)
    expect(isAuthenticationPath('/auth/feishu/callback')).toBe(true)
    expect(isAuthenticationPath('/customers')).toBe(false)

    expect(getSafeAuthReturnPath('/AB12CD34')).toBeNull()
    expect(getSafeAuthReturnPath('/AB12CD34?redirect=/customers')).toBeNull()
    expect(getSafeAuthReturnPath('/auth/feishu/callback?code=1&state=2')).toBeNull()
    expect(getSafeAuthReturnPath('/customers?tab=all')).toBe('/customers?tab=all')
  })

  it('allows unauthenticated access to root team invite login without redirecting to /login', async () => {
    await router.push('/AB12CD34')

    expect(router.currentRoute.value.name).toBe('TeamLogin')
    expect(router.currentRoute.value.params['code']).toBe('AB12CD34')
  })

  it('switches team and redirects directly to app when an already-logged-in member opens their team invite URL', async () => {
    const userStore = useUserStore()
    userStore.setToken('valid-token')
    const teamA = { id: 1, name: '华北团队', code: 'NORTH123', owner_id: '1', created_at: '2026-01-01T00:00:00Z' }
    const teamB = { id: 2, name: '华东团队', code: 'EAST5678', owner_id: '1', created_at: '2026-01-01T00:00:00Z' }
    mocks.getUserTeams.mockResolvedValue({ teams: [teamA, teamB], current_team_id: 1 })
    mocks.switchTeam.mockResolvedValue({ message: '已切换', team_id: 2 })

    await router.push('/EAST5678')

    expect(mocks.switchTeam).toHaveBeenCalledWith(2)
    expect(useTeamStore().currentTeam?.id).toBe(2)
    expect(router.currentRoute.value.path).toBe('/assistant')
  })

  it('keeps an already-logged-in user on TeamLogin when they are not yet a member of that invite code team', async () => {
    const userStore = useUserStore()
    userStore.setToken('valid-token')
    const teamA = { id: 1, name: '华北团队', code: 'NORTH123', owner_id: '1', created_at: '2026-01-01T00:00:00Z' }
    mocks.getUserTeams.mockResolvedValue({ teams: [teamA], current_team_id: 1 })

    await router.push('/OTHER999')

    expect(mocks.switchTeam).not.toHaveBeenCalled()
    expect(router.currentRoute.value.name).toBe('TeamLogin')
    expect(router.currentRoute.value.params['code']).toBe('OTHER999')
  })
})
