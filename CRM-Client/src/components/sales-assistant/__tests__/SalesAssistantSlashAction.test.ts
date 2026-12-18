import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApiModule from '@/api/assistant'
import type * as AssistantSettingsModule from '@/api/assistantSettings'
import type * as AssistantConversationsModule from '@/api/assistantConversations'

const openConversation = vi.hoisted(() => vi.fn())
const conversationText = vi.hoisted(() => vi.fn())
const pendingDrafts = vi.hoisted(() => vi.fn())
const capabilities = vi.hoisted(() => vi.fn())
const pendingSummary = vi.hoisted(() => vi.fn())
const listSavedQuestions = vi.hoisted(() => vi.fn())

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation,
    conversationText,
    pendingDrafts,
    capabilities,
    getConversation: vi.fn(),
    resumeConversation: vi.fn(),
  },
  submitInputStream: vi.fn(),
}))
// The conversation frame (top bar, `/` menu, pending line) reads these; nothing here needs the network.
vi.mock('@/api/assistantConversations', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantConversationsModule>()
  return { assistantConversationsApi: { ...actual.assistantConversationsApi, pendingSummary } }
})
vi.mock('@/api/assistantSettings', async (importOriginal) => {
  const actual = await importOriginal<typeof AssistantSettingsModule>()
  return { assistantSettingsApi: { ...actual.assistantSettingsApi, listSavedQuestions } }
})

import SalesAssistantChat from '../SalesAssistantChat.vue'
import type { TeamResponse } from '@/api/team'
import type { UserResponse } from '@/schemas/auth'
import type { AssistantCapabilities, ConversationReply, ConversationView } from '@/schemas/assistant-contracts'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const DRAFT_KEY = 'crmwolf:assistant:draft:1:12:asc_1'
const team: TeamResponse = { id: 1, name: '演示', code: 'DEMO', owner_id: '12', created_at: '2026-01-01T00:00:00Z' }
const owner: UserResponse = {
  id: 12, name: '所有者', email: 'owner@example.com', mobile: null, avatar_url: null, employee_no: null,
  region: null, status: 'active', created_at: null, updated_at: null, roles: null,
}
const baseView = (overrides: Partial<ConversationView> = {}): ConversationView => ({
  public_id: 'asc_1',
  version: 3,
  focused_task: null,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: null,
  messages: [],
  ...overrides,
})

type CapabilityAction = AssistantCapabilities['actions'][number]
const ACTIONS: CapabilityAction[] = [
  { kind: 'customer_activity', business_action: 'record_activity', label: '记跟进', description: '记录客户沟通、技术排查或会议跟进', keywords: ['跟进', '记录', 'activity', 'followup', 'jgj'] },
  { kind: 'contact_create', business_action: 'create_contact', label: '新建联系人', description: '为客户新增联系人信息', keywords: ['联系人', '新建', 'contact', 'lxr'] },
  { kind: 'contact_supplement', business_action: 'supplement_contact', label: '补充联系人', description: '为已有联系人补充电话、职位等资料', keywords: ['补充', '联系人', 'contact', 'supplement', 'bclxr'] },
  { kind: 'invoice_title_create', business_action: 'create_invoice_title', label: '新建开票抬头', description: '登记客户开票抬头与税号', keywords: ['开票', '抬头', '发票', 'invoice', 'kp'] },
  { kind: 'deployment_create', business_action: 'create_deployment', label: '新建部署信息', description: '记录客户环境或部署配置', keywords: ['部署', '环境', 'deployment', 'bs'] },
  { kind: 'opportunity_create', business_action: 'create_opportunity', label: '新建商机', description: '为客户创建新的销售商机', keywords: ['商机', '机会', 'opportunity', 'sj'] },
  { kind: 'customer_create', business_action: 'create_customer', label: '新建客户', description: '录入新客户档案', keywords: ['客户', '新建', 'customer', 'kh'] },
]
const capabilityList = (actions: CapabilityAction[], fingerprint = 'a'.repeat(64), teamId = 1): AssistantCapabilities => (
  { team_id: teamId, fingerprint, actions }
)
const kinds = (w: VueWrapper): (string | undefined)[] => (
  w.findAll('[data-assistant-slash-popover] [role="option"]').map((option) => option.attributes('data-assistant-slash-option'))
)

let wrapper: VueWrapper | undefined

const mountChat = async (overrides: Partial<ConversationView> = {}, attachTo?: HTMLElement): Promise<VueWrapper> => {
  setActivePinia(createPinia())
  useTeamStore().currentTeam = team
  useUserStore().userInfo = owner
  openConversation.mockResolvedValue(baseView(overrides))
  pendingDrafts.mockResolvedValue([])
  pendingSummary.mockResolvedValue({ total: 0, confirm: 0, supplement: 0, reconcile: 0, items: [] })
  listSavedQuestions.mockResolvedValue([])
  conversationText.mockResolvedValue({
    conversation: baseView({ version: 4 }),
    submission: null,
  })
  wrapper = mount(SalesAssistantChat, { ...(attachTo ? { attachTo } : {}), global: { stubs: { Teleport: { template: '<slot />' } } } })
  await flushPromises()
  return wrapper
}

describe('SalesAssistantChat / explicit action picker', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    capabilities.mockResolvedValue(capabilityList(ACTIONS))
    window.localStorage.clear()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
    vi.useRealTimers()
    window.localStorage.clear()
  })

  it('opens the role-visible actions from the / toolbar button and selects one as a removable chip', async () => {
    const w = await mountChat()
    const trigger = w.find('[data-assistant-slash-trigger]')
    expect(trigger.exists()).toBe(true)

    await trigger.trigger('click')
    const popover = w.find('[data-assistant-slash-popover]')
    expect(popover.exists()).toBe(true)
    const options = popover.findAll('[role="option"]')
    expect(options).toHaveLength(7)

    const supplementOption = popover.find('[data-assistant-slash-option="contact_supplement"]')
    expect(supplementOption.exists()).toBe(true)
    await supplementOption.trigger('mousedown')

    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(false)
    const chip = w.find('[data-assistant-composer-chips] [data-assistant-slash-chip]')
    expect(chip.exists()).toBe(true)
    expect(chip.text()).toContain('补充联系人')

    await chip.find('button[aria-label="移除操作"]').trigger('click')
    expect(w.find('[data-assistant-slash-chip]').exists()).toBe(false)
  })

  it('keeps the / popover open with the textarea focused after the toolbar click settles', async () => {
    const w = await mountChat({}, document.body)
    await w.get('[data-assistant-slash-trigger]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(0)

    expect(document.activeElement).toBe(w.get('textarea').element)
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(true)
    await w.get('[data-assistant-slash-option="customer_activity"]').trigger('mousedown')
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(false)
    expect(w.get('[data-assistant-slash-chip]').text()).toContain('记跟进')
  })

  it('triggers on / at start-of-line or after whitespace, filters by keyword, and supports keyboard navigation', async () => {
    const w = await mountChat()
    const textarea = w.find('textarea[aria-label="客户沟通内容"]')

    await textarea.setValue('/开票')
    const popover = w.find('[data-assistant-slash-popover]')
    expect(popover.exists()).toBe(true)
    expect(popover.findAll('[role="option"]')).toHaveLength(1)
    expect(popover.text()).toContain('新建开票抬头')

    await textarea.trigger('keydown', { key: 'Enter' })
    expect(w.find('[data-assistant-slash-chip]').text()).toContain('新建开票抬头')
    expect((textarea.element as HTMLTextAreaElement).value).toBe('')

    // Trigger after whitespace and navigate with ArrowDown + Escape
    await textarea.setValue('睿狐科技 /')
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(true)
    await textarea.trigger('keydown', { key: 'ArrowDown' })
    expect(w.findAll('[data-assistant-slash-popover] [role="option"]')[1]?.attributes('aria-selected')).toBe('true')
    await textarea.trigger('keydown', { key: 'Escape' })
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(false)
  })

  it('does not misfire on dates, URLs, or mid-word slashes', async () => {
    const w = await mountChat()
    const textarea = w.find('textarea[aria-label="客户沟通内容"]')

    for (const text of ['2026/11/30', 'https://example.com/path', '技术/售后支持']) {
      await textarea.setValue(text)
      expect(w.find('[data-assistant-slash-popover]').exists()).toBe(false)
    }
  })

  it('keeps at most 1 action chip and replaces previous action on re-select', async () => {
    const w = await mountChat()
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="customer_activity"]').trigger('mousedown')
    expect(w.findAll('[data-assistant-slash-chip]')).toHaveLength(1)
    expect(w.find('[data-assistant-slash-chip]').text()).toContain('记跟进')

    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="opportunity_create"]').trigger('mousedown')
    expect(w.findAll('[data-assistant-slash-chip]')).toHaveLength(1)
    expect(w.find('[data-assistant-slash-chip]').text()).toContain('新建商机')
  })

  it('requires text or attachment for /记跟进, but allows empty submit for the 6 entity actions', async () => {
    const w = await mountChat()
    const sendBtn = w.find('button[aria-label="发送"]')

    // Select /记跟进 without text -> send stays disabled
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="customer_activity"]').trigger('mousedown')
    expect(sendBtn.attributes('disabled')).toBeDefined()

    // Add text -> send enabled and sends explicit_action: 'customer_activity'
    await w.find('textarea[aria-label="客户沟通内容"]').setValue('和客户确认了排查进展')
    expect(sendBtn.attributes('disabled')).toBeUndefined()
    await sendBtn.trigger('click')
    await flushPromises()
    expect(conversationText).toHaveBeenCalledWith(
      expect.objectContaining({
        text: '和客户确认了排查进展',
        conversation_id: 'asc_1', explicit_action: 'customer_activity',
      })
    )
    expect(w.find('[data-assistant-slash-chip]').exists()).toBe(false)

    // Select an entity action without text -> send enabled and submits empty text + explicit_action
    conversationText.mockClear()
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="contact_create"]').trigger('mousedown')
    expect(sendBtn.attributes('disabled')).toBeUndefined()
    await sendBtn.trigger('click')
    await flushPromises()
    expect(conversationText).toHaveBeenCalledWith(
      expect.objectContaining({
        text: '',
        conversation_id: 'asc_1', explicit_action: 'contact_create',
      })
    )
  })

  it('persists and restores selected explicit_action in localStorage draft', async () => {
    const w = await mountChat()
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="deployment_create"]').trigger('mousedown')
    vi.advanceTimersByTime(350)

    const stored = JSON.parse(window.localStorage.getItem(DRAFT_KEY) ?? '{}') as Record<string, unknown>
    expect(stored['explicitAction']).toEqual({ kind: 'deployment_create', fingerprint: 'a'.repeat(64) })

    w.unmount()
    wrapper = undefined

    const w2 = await mountChat()
    expect(w2.find('[data-assistant-slash-chip]').text()).toContain('新建部署信息')
  })

  it('drops a restored action once the role menu has changed, keeping the draft text', async () => {
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({
      text: '穿山甲部署在专有云',
      mentionedCustomer: null,
      explicitAction: { kind: 'deployment_create', fingerprint: 'b'.repeat(64) },
      updatedAt: '2026-12-11T08:00:00+08:00',
    }))
    const w = await mountChat()

    expect(w.find('[data-assistant-slash-chip]').exists()).toBe(false)
    expect((w.find('textarea[aria-label="客户沟通内容"]').element as HTMLTextAreaElement).value).toBe('穿山甲部署在专有云')
  })

  it('clears the picked action on team switch and shows that team\'s menu', async () => {
    const w = await mountChat()
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    await w.find('[data-assistant-slash-option="opportunity_create"]').trigger('mousedown')
    expect(w.find('[data-assistant-slash-chip]').exists()).toBe(true)

    const visitAction: CapabilityAction = { kind: 'visit_plan_create', business_action: 'create_visit_plan', label: '新建拜访计划', description: '安排客户拜访', keywords: ['拜访'] }
    capabilities.mockResolvedValue(capabilityList([...ACTIONS.slice(0, 1), visitAction], 'c'.repeat(64), 2))
    useTeamStore().currentTeam = { ...team, id: 2, code: 'OTHER' }
    await flushPromises()

    expect(w.find('[data-assistant-slash-chip]').exists()).toBe(false)
    await w.find('[data-assistant-slash-trigger]').trigger('click')
    expect(kinds(w)).toEqual(['customer_activity', 'visit_plan_create'])
    await w.find('[data-assistant-slash-option="visit_plan_create"]').trigger('mousedown')
    await w.find('button[aria-label="发送"]').trigger('click')
    await flushPromises()
    expect(conversationText).toHaveBeenCalledWith(expect.objectContaining({ text: '', conversation_id: 'asc_1', explicit_action: 'visit_plan_create' }))
  })

  it('says the role has no actions when the server issues an empty menu', async () => {
    capabilities.mockResolvedValue(capabilityList([]))
    const w = await mountChat()
    await w.find('[data-assistant-slash-trigger]').trigger('click')

    expect(kinds(w)).toEqual([])
    expect(w.find('[data-assistant-slash-empty]').text()).toBe('当前角色暂无可用的快捷操作')
  })

  it('keeps the / trigger available under a pending two-choice card and disables it only while a send is in flight', async () => {
    const w = await mountChat({ pending_choice: { entry_id: 'e_1', prompt: '请选择' } })
    const trigger = w.get('[data-assistant-slash-trigger]')
    expect(trigger.attributes('disabled')).toBeUndefined()
    await trigger.trigger('click')
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(true)
    await w.get('textarea[aria-label="客户沟通内容"]').trigger('keydown', { key: 'Escape' })

    // This project targets ES2020, so Promise.withResolvers is not available.
    conversationText.mockImplementation(() => new Promise<ConversationReply>(() => undefined))
    await w.get('textarea[aria-label="客户沟通内容"]').setValue('先问一个别的问题')
    await w.get('button[aria-label="发送"]').trigger('click')
    await flushPromises()

    expect(trigger.attributes('disabled')).toBeDefined()
    await trigger.trigger('click')
    expect(w.find('[data-assistant-slash-popover]').exists()).toBe(false)
  })
})
