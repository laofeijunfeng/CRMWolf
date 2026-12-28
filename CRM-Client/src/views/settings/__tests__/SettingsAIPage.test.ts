import { afterEach, describe, expect, it, vi, type Mock } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import SettingsAIPage from '@/views/settings/SettingsAIPage.vue'
import { aiConfigApi, type AssistantCapabilityResult } from '@/api/aiConfig'
import { useTeamStore } from '@/stores/team'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'
import type { TeamResponse } from '@/api/team'
import type { UserResponse } from '@/schemas/auth'

vi.mock('@/api/aiConfig', () => ({
  aiConfigApi: {
    getConfig: vi.fn(),
    saveConfig: vi.fn(),
    testConnectionSSE: vi.fn(),
    testAssistantCapability: vi.fn(),
  },
}))

vi.mock('vue-router', () => ({
  useRoute: (): { meta: { title: string } } => ({ meta: { title: 'AI 配置' } }),
  useRouter: (): { push: Mock } => ({ push: vi.fn() }),
  onBeforeRouteLeave: (): void => undefined,
}))

const teamFixture: TeamResponse = {
  id: 1,
  name: '演示',
  code: 'DEMO',
  owner_id: '12',
  created_at: '2026-01-01T00:00:00Z',
}

const ownerFixture: UserResponse = {
  id: 12,
  name: '所有者',
  email: 'owner@example.com',
  mobile: null,
  avatar_url: null,
  employee_no: null,
  region: null,
  status: 'active',
  created_at: null,
  updated_at: null,
  roles: null,
}

const passthrough = { template: '<div><slot /></div>' }

const existingConfig = {
  id: 1,
  api_host: 'https://api.deepseek.com/v1',
  api_key_masked: 'sk-xxxxx****',
  model_name: 'deepseek-chat',
  temperature: 0.1,
  max_tokens: 1024,
  updated_at: '2026-01-01T00:00:00Z',
  structured_output_mode: 'json_object' as const,
  thinking_policy: 'compatible' as const,
  assistant_verification_state: 'UNVERIFIED' as const,
  assistant_verified_at: null,
}

const setupOwner = (): Pinia => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const teamStore = useTeamStore()
  const permissionStore = usePermissionStore()
  const userStore = useUserStore()
  permissionStore.loadState = 'ready'
  teamStore.currentTeam = teamFixture
  userStore.userInfo = ownerFixture
  permissionStore.permissions = [
    { id: 1, code: 'ai:manage', name: 'ai:manage', resource: 'ai', action: 'manage' },
  ]
  return pinia
}

const setupPendingNonOwner = (): Pinia => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const teamStore = useTeamStore()
  const permissionStore = usePermissionStore()
  const userStore = useUserStore()
  permissionStore.loadState = 'loading'
  permissionStore.permissions = []
  teamStore.currentTeam = teamFixture
  userStore.userInfo = {
    ...ownerFixture,
    id: 99,
    name: '成员',
    email: 'member@example.com',
  }
  return pinia
}


const mountPage = (): VueWrapper => {
  return mount(SettingsAIPage, {
    global: {
      plugins: [setupOwner()],
      stubs: {
        Card: passthrough,
        CardHeader: passthrough,
        CardTitle: passthrough,
        CardDescription: passthrough,
        CardContent: passthrough,
        Select: passthrough,
        SelectTrigger: true,
        SelectValue: true,
        SelectContent: true,
        SelectItem: true,
        Alert: passthrough,
        AlertDescription: passthrough,
        Skeleton: true,
      },
    },
  })
}

const waitForLoadedForm = async (wrapper: VueWrapper): Promise<void> => {
  await vi.waitFor(() => {
    const host = wrapper.find('input[placeholder="如 https://api.deepseek.com/v1"]')
    const model = wrapper.find('input[placeholder="如 deepseek-chat"]')
    expect(host.exists()).toBe(true)
    expect(model.exists()).toBe(true)
    expect((host.element as HTMLInputElement).value).toBe('https://api.deepseek.com/v1')
    expect((model.element as HTMLInputElement).value).toBe('deepseek-chat')
  })
}

describe('SettingsAIPage', () => {
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('renders a full-width AI form with a password key field and bottom save', async () => {
    vi.mocked(aiConfigApi.getConfig).mockResolvedValue({
      code: 0,
      message: 'ok',
      data: existingConfig,
    })

    const wrapper = mountPage()

    await vi.waitFor(() => expect(wrapper.find('.settings-form-actions').exists()).toBe(true))
    expect(wrapper.text()).toContain('服务配置')
    expect(wrapper.text()).toContain('连接测试')
    expect(wrapper.text()).toContain('保存配置')
    expect(wrapper.text()).not.toContain('配置说明')
    expect(wrapper.text()).not.toContain('结构化输出协议')
    expect(wrapper.find('#ai-structured-output-mode').exists()).toBe(false)
    expect(wrapper.find('[data-assistant-verification-badge]').text()).toContain('待验证')
    expect(wrapper.find('[data-assistant-thinking-policy]').text()).toContain('默认兼容模式')
    expect(wrapper.find('input[type="password"]').exists()).toBe(true)

    const saveButton = wrapper.findAll('button').find((button) => button.text().includes('保存配置'))
    expect(saveButton).toBeDefined()
    expect(saveButton?.element.parentElement?.classList.contains('settings-form-actions')).toBe(true)
    wrapper.unmount()
  })

  it('submits existing host and model with an empty api_key to keep the original secret', async () => {
    vi.mocked(aiConfigApi.getConfig).mockResolvedValue({
      code: 0,
      message: 'ok',
      data: existingConfig,
    })
    vi.mocked(aiConfigApi.saveConfig).mockResolvedValue({
      code: 0,
      message: 'ok',
      data: existingConfig,
    })

    const wrapper = mountPage()
    await waitForLoadedForm(wrapper)

    expect((wrapper.get('input[type="password"]').element as HTMLInputElement).value).toBe('')

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(aiConfigApi.saveConfig).toHaveBeenCalledWith({
        api_host: 'https://api.deepseek.com/v1',
        api_key: '',
        model_name: 'deepseek-chat',
      })
    })

    wrapper.unmount()
  })

  it('still rejects a newly typed api_key shorter than 8 characters', async () => {
    vi.mocked(aiConfigApi.getConfig).mockResolvedValue({
      code: 0,
      message: 'ok',
      data: existingConfig,
    })

    const wrapper = mountPage()
    await waitForLoadedForm(wrapper)

    const keyInput = wrapper.get('input[type="password"]')
    await keyInput.setValue('short')
    expect((keyInput.element as HTMLInputElement).value).toBe('short')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(aiConfigApi.saveConfig).not.toHaveBeenCalled()

    wrapper.unmount()
  })

  it('fetches AI config after hasAccess becomes true', async () => {
    vi.mocked(aiConfigApi.getConfig).mockResolvedValue({
      code: 0,
      message: 'ok',
      data: existingConfig,
    })

    const pinia = setupPendingNonOwner()
    const wrapper = mount(SettingsAIPage, {
      global: {
        plugins: [pinia],
        stubs: {
          Card: passthrough,
          CardHeader: passthrough,
          CardTitle: passthrough,
          CardDescription: passthrough,
          CardContent: passthrough,
          Select: passthrough,
          SelectTrigger: true,
          SelectValue: true,
          SelectContent: true,
          SelectItem: true,
          Alert: passthrough,
          AlertDescription: passthrough,
          Skeleton: true,
        },
      },
    })
    await flushPromises()
    expect(aiConfigApi.getConfig).not.toHaveBeenCalled()

    const permissionStore = usePermissionStore()
    permissionStore.permissions = [{
      id: 1,
      code: 'ai:manage',
      name: 'ai:manage',
      resource: 'ai',
      action: 'manage',
      scope: null,
      description: null,
    }]
    permissionStore.loadState = 'ready'
    await vi.waitFor(() => expect(aiConfigApi.getConfig).toHaveBeenCalledTimes(1))
    wrapper.unmount()
  })

  it('shows verified disable_thinking and compatible states, disables verify on unsaved edits, and prevents double clicks', async () => {
    const deferred: { resolve: ((value: AssistantCapabilityResult) => void) | null } = { resolve: null }
    vi.mocked(aiConfigApi.getConfig)
      .mockResolvedValueOnce({ code: 0, message: 'ok', data: existingConfig })
      .mockResolvedValueOnce({
        code: 0,
        message: 'ok',
        data: {
          ...existingConfig,
          thinking_policy: 'disable_thinking',
          assistant_verification_state: 'VERIFIED',
          assistant_verified_at: '2026-12-28T14:20:00Z',
        },
      })
    vi.mocked(aiConfigApi.testAssistantCapability).mockImplementation(
      () => new Promise<AssistantCapabilityResult>((resolve) => { deferred.resolve = resolve }),
    )
    const wrapper = mountPage()
    await waitForLoadedForm(wrapper)

    // Unsaved edit disables verify button.
    const modelInput = wrapper.get('input[placeholder="如 deepseek-chat"]')
    await modelInput.setValue('gpt-4o')
    const verifyBtn = (): DOMWrapper<HTMLButtonElement> => {
      const found = wrapper.findAll('button').find((b) => b.text().includes('验证销售助手能力'))
      if (found === undefined) throw new Error('Expected verify button')
      return found
    }
    expect(verifyBtn().attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('配置已修改，请先保存')

    // Revert to saved value -> verify button enabled and double-click guarded.
    await modelInput.setValue('deepseek-chat')
    expect(verifyBtn().attributes('disabled')).toBeUndefined()
    await verifyBtn().trigger('click')
    await verifyBtn().trigger('click')
    expect(aiConfigApi.testAssistantCapability).toHaveBeenCalledTimes(1)
    deferred.resolve?.({
      success: true,
      stage: 'COMPLETE',
      code: null,
      message: '销售助手能力验证通过：探测到当前模型支持关闭深度思考，已自动开启提速。本次验证未写入 CRM。',
      output_mode: 'json_object',
      thinking_policy: 'disable_thinking',
      verified_at: '2026-12-28T14:20:00Z',
    })
    await vi.waitFor(() => {
      expect(wrapper.find('[data-assistant-verification-badge]').text()).toContain('已验证')
    })
    expect(wrapper.find('[data-assistant-thinking-policy]').text()).toContain('已自动关闭思考以提速')
    wrapper.unmount()
  })

  it('shows verified compatible policy and localized failure state on auth/concurrent errors', async () => {
    vi.mocked(aiConfigApi.getConfig)
      .mockResolvedValueOnce({
        code: 0,
        message: 'ok',
        data: {
          ...existingConfig,
          thinking_policy: 'compatible',
          assistant_verification_state: 'VERIFIED',
          assistant_verified_at: '2026-12-28T14:25:00Z',
        },
      })
      .mockResolvedValueOnce({
        code: 0,
        message: 'ok',
        data: { ...existingConfig, thinking_policy: 'compatible', assistant_verification_state: 'UNVERIFIED', assistant_verified_at: null },
      })
    vi.mocked(aiConfigApi.testAssistantCapability).mockResolvedValue({
      success: false,
      stage: 'SAVE_VERIFICATION',
      code: 'CONFIGURATION_CHANGED',
      message: '验证期间配置已变化，未保存验证结果，请针对当前配置重新验证。',
      output_mode: 'json_object',
      thinking_policy: null,
      verified_at: null,
    })

    const wrapper = mountPage()
    await waitForLoadedForm(wrapper)
    expect(wrapper.find('[data-assistant-verification-badge]').text()).toContain('已验证')
    expect(wrapper.find('[data-assistant-thinking-policy]').text()).toContain('当前模型不支持关闭思考，已自动保持兼容模式')

    const verifyBtn = wrapper.findAll('button').find((b) => b.text().includes('验证销售助手能力'))
    if (verifyBtn === undefined) throw new Error('Expected verify button')
    await verifyBtn.trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-assistant-verification-badge]').text()).toContain('未通过')
    })
    const resultText = wrapper.find('[data-assistant-verification-result]').text()
    expect(resultText).toContain('验证期间配置已变化')
    expect(resultText).toContain('原因：配置已变化')
    expect(resultText).not.toContain('CONFIGURATION_CHANGED')
    wrapper.unmount()
  })
})
