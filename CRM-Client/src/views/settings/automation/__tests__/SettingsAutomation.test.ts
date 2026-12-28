import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory, type Router } from 'vue-router'
import automationApi from '@/api/automation'
import { getStatusPresentation } from '@/utils/statusPresentation'
import SettingsAutomationListPage from '../SettingsAutomationListPage.vue'
import SettingsAutomationDetailPage from '../SettingsAutomationDetailPage.vue'
import AutomationConfirmationPage from '../AutomationConfirmationPage.vue'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'

vi.mock('@/api/automation', () => ({
  default: {
    list: vi.fn(),
    get: vi.fn(),
    listRuns: vi.fn(),
    recipients: vi.fn(),
    getConfirmation: vi.fn(),
    confirmCard: vi.fn(),
    cancelCard: vi.fn(),
    editConfirmation: vi.fn(),
    pause: vi.fn(),
    resume: vi.fn(),
    publish: vi.fn(),
    dryRun: vi.fn(),
    remove: vi.fn(),
  },
}))

const createTestRouter = (): Router =>
  createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/assistant', component: { template: '<div />' } },
      { path: '/settings/automation', component: SettingsAutomationListPage },
      { path: '/settings/automation/new', component: { template: '<div />' } },
      { path: '/settings/automation/:id', component: SettingsAutomationDetailPage },
      { path: '/settings/automation/:id/edit', component: { template: '<div />' } },
      { path: '/settings/automation/:id/runs/:runId', component: { template: '<div />' } },
      { path: '/settings/roles', component: { template: '<div />' } },
      { path: '/automation-confirm/:publicId', component: AutomationConfirmationPage },
    ],
  })

describe('automation frontend contracts', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('registers Chinese labels and semantic tones for all automation status domains', () => {
    expect(getStatusPresentation('automation', 'published')).toEqual({ label: '已发布', tone: 'success' })
    expect(getStatusPresentation('automation', 'draft')).toEqual({ label: '草稿', tone: 'neutral' })
    expect(getStatusPresentation('automation', 'paused')).toEqual({ label: '已暂停', tone: 'warning' })
    expect(getStatusPresentation('automationRun', 'WAITING_CONFIRMATION')).toEqual({ label: '等待确认', tone: 'info' })
    expect(getStatusPresentation('automationConfirmation', 'EXPIRED')).toEqual({ label: '已过期', tone: 'warning' })
  })

  it('renders DataTable with TopBarTabs, migration banner, and Switch without !min-h-0', async () => {
    const teamStore = useTeamStore()
    teamStore.currentTeam = { id: 101, name: '测试团队', role: 'admin', is_owner: false } as never
    const permStore = usePermissionStore()
    permStore.permissions = ['automation:read', 'automation:create', 'automation:edit', 'automation:publish'].map(
      (code, idx) => ({ id: idx + 1, code, name: code, resource: 'automation', action: code.split(':')[1] ?? 'read' }),
    )
    permStore.loadState = 'ready'

    vi.mocked(automationApi.list).mockResolvedValue([
      {
        id: 1,
        public_id: 'aut_demo1',
        code: 'AUT-0001',
        name: '商机阶段停留提醒',
        sentence: '每天 09:00 检查停留商机并生成跟进草稿',
        kind: 'agent',
        template_key: 'opportunity_stage_stagnant',
        status: 'published',
        enabled: true,
        owner: { id: '1', name: '管理员' },
        created_by: { id: '1', name: '管理员' },
        trigger_kind: 'schedule',
        current_version: 1,
        draft_revision: 1,
        has_unpublished_changes: false,
        pause_reason: null,
        last_run: null,
        created_time: '2026-12-25T09:00:00Z',
        updated_time: '2026-12-25T09:00:00Z',
      },
    ])

    const router = createTestRouter()
    await router.push('/settings/automation?migrated=1')
    await router.isReady()

    const wrapper = mount(SettingsAutomationListPage, {
      global: { plugins: [router] },
    })
    await flushPromises()

    expect(wrapper.find('h1').exists()).toBe(false)
    expect(wrapper.text()).toContain('原「提醒规则」已升级并迁移至「自动化」')
    expect(wrapper.text()).toContain('助手型流程')
    expect(wrapper.text()).toContain('联动规则')
    expect(wrapper.text()).toContain('商机阶段停留提醒')

    const switches = wrapper.findAll('[role="switch"]')
    expect(switches.length).toBeGreaterThan(0)
    for (const sw of switches) {
      expect(sw.attributes('class') ?? '').not.toContain('!min-h-0')
      expect(sw.attributes('class') ?? '').not.toContain('!min-w-0')
    }

    const linkageTab = wrapper.findAll('[role="tab"]').find((btn) => btn.text().includes('联动规则'))
    if (!linkageTab) throw new Error('expected linkage tab')
    await linkageTab.trigger('mousedown', { button: 0 })
    await linkageTab.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('联动规则将在后续版本提供')
  })

  it('does not flash unauthorized while permissions are pending and renders retry action on failure', async () => {
    const teamStore = useTeamStore()
    teamStore.currentTeam = { id: 101, name: '测试团队', role: 'member', is_owner: false } as never
    const permStore = usePermissionStore()
    permStore.permissions = []
    permStore.loadState = 'loading'

    const router = createTestRouter()
    await router.push('/settings/automation/aut_demo1')
    await router.isReady()

    const detailWrapper = mount(SettingsAutomationDetailPage, {
      global: { plugins: [router] },
    })
    await flushPromises()

    expect(detailWrapper.text()).not.toContain('无权访问自动化')

    permStore.loadState = 'error'
    await flushPromises()
    expect(detailWrapper.text()).toContain('重试权限同步')

    permStore.permissions = [
      { id: 1, code: 'automation:read', name: 'automation:read', resource: 'automation', action: 'read' },
    ]
    permStore.loadState = 'ready'
    vi.mocked(automationApi.get).mockRejectedValueOnce(new Error('network down'))
    vi.mocked(automationApi.recipients).mockResolvedValue({ users: [], roles: [] })
    vi.mocked(automationApi.listRuns).mockResolvedValue({ items: [], total_formal_runs: 0 })

    const retryWrapper = mount(SettingsAutomationDetailPage, {
      global: { plugins: [router] },
    })
    await flushPromises()
    expect(retryWrapper.text()).toContain('重新加载')
  })

  it('allows standalone confirmation page to render without automation:read permission and uses DateField in edit mode', async () => {
    const permStore = usePermissionStore()
    permStore.permissions = []
    permStore.loadState = 'ready'

    vi.mocked(automationApi.getConfirmation).mockResolvedValue({
      public_id: 'acf_demo1',
      automation_public_id: 'aut_demo1',
      automation_name: '商机阶段停留提醒',
      run_public_id: 'run_demo1',
      write_key: 'follow_up_task',
      action_label: '新建跟进任务',
      target_type: 'customer',
      target_id: 501,
      target_public_id: 'cus_501',
      target_name: '华东电力',
      status: 'PENDING',
      version: 1,
      payload: { title: '回访确认方案', due_at: '2026-12-28' },
      evidence: [{ title: '商机停留记录', detail: '方案确认阶段已停留 5 天' }],
      confirmer_tokens: ['owner'],
      confirmer_users: [{ id: '2', name: '王销售' }],
      expires_at: '2027-01-01T00:00:00Z',
      confirmed_by: null,
      confirmed_at: null,
      receipt: null,
      error_message: null,
      can_confirm: true,
      denial_reason: null,
      created_time: '2026-12-25T09:00:00Z',
    })

    const router = createTestRouter()
    await router.push('/automation-confirm/acf_demo1')
    await router.isReady()

    const wrapper = mount(AutomationConfirmationPage, {
      global: { plugins: [router] },
    })
    await flushPromises()

    expect(wrapper.find('main').exists()).toBe(false)
    expect(wrapper.find('h1').exists()).toBe(false)
    expect(wrapper.text()).toContain('自动化写入确认')
    expect(wrapper.text()).toContain('华东电力')
    expect(wrapper.text()).toContain('回访确认方案')
    expect(wrapper.text()).toContain('确认写入')

    const editBtn = wrapper.findAll('button').find((btn) => btn.text().includes('修改内容'))
    if (!editBtn) throw new Error('expected edit button')
    await editBtn.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('保存修改')
    expect(wrapper.findAll('button').some((btn) => btn.text().includes('确认写入'))).toBe(false)
    expect(wrapper.text()).toContain('2026/12/28')
  })

  it('renders retry button in ErrorState #action when confirmation page fails to load', async () => {
    const permStore = usePermissionStore()
    permStore.permissions = []
    permStore.loadState = 'ready'

    vi.mocked(automationApi.getConfirmation).mockRejectedValueOnce(new Error('timeout'))

    const router = createTestRouter()
    await router.push('/automation-confirm/acf_fail')
    await router.isReady()

    const wrapper = mount(AutomationConfirmationPage, {
      global: { plugins: [router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('重新加载')
  })
})
