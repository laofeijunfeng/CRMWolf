import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import type * as ErrorHandlerModule from '@/utils/errorHandler'

const routeState = reactive({
  path: '/login',
  params: {} as Record<string, unknown>,
  query: {} as Record<string, unknown>,
})

const mocks = vi.hoisted(() => ({
  router: { replace: vi.fn(), push: vi.fn() },
  getInviteOptions: vi.fn(),
  getFeishuLoginUrl: vi.fn(),
  loginWithPassword: vi.fn(),
  getUserRoles: vi.fn(),
  setToken: vi.fn(),
  setUserInfo: vi.fn(),
  fetchUserTeams: vi.fn(),
  switchTeam: vi.fn(),
  hasTeam: vi.fn(),
  teamState: {
    teams: [] as { id: number; name: string; code: string }[],
    currentTeam: null as { id: number; name: string; code: string } | null,
  },
  consumeAuthReturnPath: vi.fn(),
  createAuthReturnQuery: vi.fn(),
  getSafeAuthReturnPath: vi.fn(),
  rememberOAuthReturnPath: vi.fn(),
  handleApiError: vi.fn(),
  toastSuccess: vi.fn(),
  locationAssign: vi.fn(),
}))

vi.mock('vue-router', () => ({
  RouterLink: { template: '<a><slot /></a>' },
  useRoute: (): typeof routeState => routeState,
  useRouter: (): typeof mocks.router => mocks.router,
}))

vi.mock('@/api/oauth', () => ({
  oauthApi: {
    getInviteOptions: mocks.getInviteOptions,
    getFeishuLoginUrl: mocks.getFeishuLoginUrl,
  },
}))

vi.mock('@/api/auth', () => ({
  authApi: {
    loginWithPassword: mocks.loginWithPassword,
    getUserRoles: mocks.getUserRoles,
  },
}))
vi.mock('@/stores/user', () => ({
  useUserStore: (): {
    setToken: typeof mocks.setToken
    setUserInfo: typeof mocks.setUserInfo
  } => ({
    setToken: mocks.setToken,
    setUserInfo: mocks.setUserInfo,
  }),
}))

vi.mock('@/stores/team', () => ({
  useTeamStore: (): {
    readonly teams: { id: number; name: string; code: string }[]
    readonly currentTeam: { id: number; name: string; code: string } | null
    fetchUserTeams: typeof mocks.fetchUserTeams
    switchTeam: typeof mocks.switchTeam
    hasTeam: typeof mocks.hasTeam
  } => ({
    get teams(): { id: number; name: string; code: string }[] {
      return mocks.teamState.teams
    },
    get currentTeam(): { id: number; name: string; code: string } | null {
      return mocks.teamState.currentTeam
    },
    fetchUserTeams: mocks.fetchUserTeams,
    switchTeam: mocks.switchTeam,
    hasTeam: mocks.hasTeam,
  }),
}))
vi.mock('@/utils/authRecovery', () => ({
  consumeAuthReturnPath: mocks.consumeAuthReturnPath,
  createAuthReturnQuery: mocks.createAuthReturnQuery,
  getSafeAuthReturnPath: mocks.getSafeAuthReturnPath,
  rememberOAuthReturnPath: mocks.rememberOAuthReturnPath,
}))

vi.mock('@/utils/errorHandler', async (importOriginal) => {
  const actual = await importOriginal<typeof ErrorHandlerModule>()
  return {
    ...actual,
    handleApiError: mocks.handleApiError,
  }
})

vi.mock('vue-sonner', () => ({
  toast: { success: mocks.toastSuccess },
}))

import Login from '@/views/Login.vue'

// The SFC wrapper's generated instance type is intentionally inferred by Vue Test Utils.
// eslint-disable-next-line @typescript-eslint/explicit-function-return-type
const mountLogin = () => mount(Login, {
  global: {
    stubs: {
      AuthShell: {
        props: ['title', 'description'],
        template: '<main><h1>{{ title }}</h1><p class="shell-desc">{{ description }}</p><slot /><slot name="footer" /></main>',
      },
      InputField: {
        props: ['id', 'modelValue', 'label', 'type', 'disabled', 'error'],
        emits: ['update:modelValue'],
        template: '<input :id="id" :type="type" :value="modelValue" :disabled="disabled" @input="$emit(\'update:modelValue\', $event.target.value)" />',
      },
      Button: {
        props: ['type', 'variant', 'disabled'],
        emits: ['click'],
        template: '<button :type="type || \'button\'" :data-variant="variant || \'default\'" :disabled="disabled" @click="$emit(\'click\', $event)"><slot /></button>',
      },
      Alert: {
        props: ['variant'],
        template: '<div role="alert" :data-variant="variant"><slot /></div>',
      },
      AlertDescription: {
        template: '<div><slot /></div>',
      },
      Loader2: { template: '<span />' },
      LogIn: { template: '<span />' },
    },
  },
})

describe('Login view with optional root team invite code', () => {
  beforeEach(() => {
    routeState.path = '/login'
    routeState.params = {}
    routeState.query = {}
    mocks.router.replace.mockReset()
    mocks.router.push.mockReset()
    mocks.getInviteOptions.mockReset()
    mocks.getFeishuLoginUrl.mockReset()
    mocks.loginWithPassword.mockReset()
    mocks.getUserRoles.mockReset()
    mocks.setToken.mockReset()
    mocks.setUserInfo.mockReset()
    mocks.fetchUserTeams.mockReset()
    mocks.switchTeam.mockReset()
    mocks.hasTeam.mockReset()
    mocks.teamState.teams = []
    mocks.teamState.currentTeam = null
    mocks.consumeAuthReturnPath.mockReset()
    mocks.createAuthReturnQuery.mockReset()
    mocks.getSafeAuthReturnPath.mockReset()
    mocks.rememberOAuthReturnPath.mockReset()
    mocks.handleApiError.mockReset()
    mocks.toastSuccess.mockReset()
    mocks.locationAssign.mockReset()

    mocks.consumeAuthReturnPath.mockReturnValue(null)
    mocks.createAuthReturnQuery.mockImplementation((path: string | null) => path === null ? {} : { redirect: path })
    mocks.getSafeAuthReturnPath.mockImplementation((val: unknown) => typeof val === 'string' && val.startsWith('/') ? val : null)
    mocks.getUserRoles.mockResolvedValue([])
    mocks.fetchUserTeams.mockResolvedValue([])
    mocks.hasTeam.mockReturnValue(true)

    vi.stubGlobal('location', {
      ...window.location,
      assign: mocks.locationAssign,
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it('keeps normal /login password-only without querying invite options or rendering Feishu login', async () => {
    const wrapper = mountLogin()
    await flushPromises()

    expect(mocks.getInviteOptions).not.toHaveBeenCalled()
    expect(wrapper.find('.shell-desc').text()).toBe('使用邮箱和密码进入系统')
    expect(wrapper.text()).not.toContain('飞书登录')
    expect(wrapper.find('button[type="submit"]').attributes('data-variant')).toBe('default')
  })

  it('shows team name and launches Feishu OAuth when opened via a valid team invite code', async () => {
    routeState.path = '/AB12CD34'
    routeState.params = { code: 'AB12CD34' }
    routeState.query = { redirect: '/approvals' }
    mocks.getInviteOptions.mockResolvedValue({
      team_name: '华东销售团队',
      code: 'AB12CD34',
      feishu_login_enabled: true,
    })
    mocks.getFeishuLoginUrl.mockResolvedValue({
      auth_url: 'https://accounts.feishu.cn/open-apis/authen/v1/authorize?client_id=cli_123',
    })

    const wrapper = mountLogin()
    await flushPromises()

    expect(mocks.getInviteOptions).toHaveBeenCalledWith('AB12CD34')
    expect(wrapper.find('.shell-desc').text()).toContain('华东销售团队')
    const feishuButton = wrapper.findAll('button').find(btn => btn.text().includes('飞书登录'))
    expect(feishuButton).toBeDefined()
    expect(wrapper.find('button[type="submit"]').attributes('data-variant')).toBe('outline')
    if (feishuButton === undefined) throw new Error('Expected Feishu login button')

    await feishuButton.trigger('click')
    await flushPromises()
    expect(mocks.rememberOAuthReturnPath).toHaveBeenCalledWith('/approvals')
    expect(mocks.getFeishuLoginUrl).toHaveBeenCalledWith('AB12CD34')
    expect(mocks.locationAssign).toHaveBeenCalledWith(
      'https://accounts.feishu.cn/open-apis/authen/v1/authorize?client_id=cli_123',
    )
  })

  it('shows an info notice without Feishu button when the team has Feishu login disabled', async () => {
    routeState.path = '/TEAM0002'
    routeState.params = { code: 'TEAM0002' }
    mocks.getInviteOptions.mockResolvedValue({
      team_name: '华南团队',
      code: 'TEAM0002',
      feishu_login_enabled: false,
    })

    const wrapper = mountLogin()
    await flushPromises()

    expect(wrapper.find('[role="alert"]').text()).toContain('当前团队未开启飞书登录')
    expect(wrapper.findAll('button').some(btn => btn.text().includes('飞书登录'))).toBe(false)
    expect(wrapper.find('button[type="submit"]').attributes('data-variant')).toBe('default')
  })

  it('shows an error alert and keeps password login usable when the team invite code is invalid', async () => {
    routeState.path = '/INVALID9'
    routeState.params = { code: 'INVALID9' }
    mocks.getInviteOptions.mockRejectedValue({
      response: { status: 404, data: { detail: '邀请链接不存在或已失效' } },
    })

    const wrapper = mountLogin()
    await flushPromises()

    expect(wrapper.find('[role="alert"]').attributes('data-variant')).toBe('destructive')
    expect(wrapper.find('[role="alert"]').text()).toContain('未找到对应团队或邀请码已失效')
    expect(wrapper.find('button[type="submit"]').exists()).toBe(true)
  })

  it('switches to the matching team after password login from a team invite URL', async () => {
    routeState.path = '/EAST5678'
    routeState.params = { code: 'EAST5678' }
    mocks.getInviteOptions.mockResolvedValue({
      team_name: '华东团队',
      code: 'EAST5678',
      feishu_login_enabled: true,
    })
    mocks.loginWithPassword.mockResolvedValue({
      access_token: 'pw-token',
      user: { id: 1, name: '销售', email: 'sales@example.com' },
    })
    mocks.fetchUserTeams.mockImplementation(async () => {
      mocks.teamState.teams = [
        { id: 1, name: '华北团队', code: 'NORTH123' },
        { id: 2, name: '华东团队', code: 'EAST5678' },
      ]
      mocks.teamState.currentTeam = mocks.teamState.teams[0] ?? null
      return mocks.teamState.teams
    })
    mocks.switchTeam.mockResolvedValue(undefined)

    const wrapper = mountLogin()
    await flushPromises()

    await wrapper.get('#login-email').setValue('sales@example.com')
    await wrapper.get('#login-password').setValue('secret123')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(mocks.switchTeam).toHaveBeenCalledWith(2)
    expect(mocks.router.replace).toHaveBeenCalledWith('/assistant')
  })
})
