import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as AssistantApiModule from '@/api/assistant'
import type * as CustomerApiModule from '@/api/customer'
import type * as AssistantSettingsModule from '@/api/assistantSettings'
import type * as AssistantConversationsModule from '@/api/assistantConversations'

const openConversation = vi.hoisted(() => vi.fn())
const conversationText = vi.hoisted(() => vi.fn())
const pendingDrafts = vi.hoisted(() => vi.fn())
const capabilities = vi.hoisted(() => vi.fn())
const getCustomers = vi.hoisted(() => vi.fn())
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
vi.mock('@/api/customer', async (importOriginal) => ({
  ...(await importOriginal<typeof CustomerApiModule>()),
  default: { getCustomers },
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
import type { CustomerResponse } from '@/api/customer'
import type { TeamResponse } from '@/api/team'
import type { UserResponse } from '@/schemas/auth'
import {
  ConversationMessageSchema,
  type AssistantCapabilities,
  type ConversationView,
} from '@/schemas/assistant-contracts'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const team: TeamResponse = { id: 1, name: '演示', code: 'DEMO', owner_id: '12', created_at: '2026-01-01T00:00:00Z' }
const owner: UserResponse = {
  id: 12, name: '所有者', email: 'owner@example.com', mobile: null, avatar_url: null, employee_no: null,
  region: null, status: 'active', created_at: null, updated_at: null, roles: null,
}
const ACTIONS: AssistantCapabilities['actions'] = [
  { kind: 'customer_activity', business_action: 'record_activity', label: '记跟进', description: '记录客户沟通', keywords: ['跟进'] },
  { kind: 'contact_create', business_action: 'create_contact', label: '新建联系人', description: '为客户新增联系人信息', keywords: ['联系人'] },
  { kind: 'deployment_create', business_action: 'create_deployment', label: '新建部署信息', description: '记录客户环境或部署配置', keywords: ['部署'] },
]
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
const customer = (id: string, name: string): CustomerResponse => ({
  id, public_id: `cus_${id}`, account_name: name, industry: null, city: '上海', address: null, company_scale: null,
  source: null, status: 1, owner_id: '12', source_lead_id: null, default_procurement_method_id: null,
  loss_reason: null, return_reason: null, returned_time: null, creator_id: '12',
  created_time: '2026-01-01T00:00:00', last_modified_time: '2026-01-01T00:00:00', version: 1,
  license_expiry_date: null, license_is_permanent: false, license_authorized_users: null, license_type: null,
})

let wrapper: VueWrapper | undefined

const mountChat = async (overrides: Partial<ConversationView> = {}): Promise<VueWrapper> => {
  setActivePinia(createPinia())
  useTeamStore().currentTeam = team
  useUserStore().userInfo = owner
  openConversation.mockResolvedValue(baseView(overrides))
  pendingDrafts.mockResolvedValue([])
  pendingSummary.mockResolvedValue({ total: 0, confirm: 0, supplement: 0, reconcile: 0, items: [] })
  listSavedQuestions.mockResolvedValue([])
  capabilities.mockResolvedValue({ team_id: 1, fingerprint: 'a'.repeat(64), actions: ACTIONS })
  wrapper = mount(SalesAssistantChat, { global: { stubs: { Teleport: { template: '<slot />' } } } })
  await flushPromises()
  return wrapper
}

describe('SalesAssistantChat sent / action & @ customer chips (CRM-272)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.clearAllMocks()
    window.localStorage.clear()
    getCustomers.mockResolvedValue([customer('1', '睿狐科技有限公司')])
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
    vi.useRealTimers()
    window.localStorage.clear()
  })

  it('renders / action then @ customer read-only chips optimistically and after server reconciliation', async () => {
    let resolveSend!: (value: { conversation: ConversationView; submission: null }) => void
    conversationText.mockImplementation(() => new Promise((resolve) => { resolveSend = resolve }))

    const w = await mountChat()
    await w.get('[data-assistant-slash-trigger]').trigger('click')
    await w.get('[data-assistant-slash-option="customer_activity"]').trigger('mousedown')

    const textarea = w.get('textarea[aria-label="客户沟通内容"]')
    await textarea.setValue('@睿狐')
    await vi.advanceTimersByTimeAsync(200)
    await flushPromises()
    await textarea.trigger('keydown', { key: 'Enter' })

    await textarea.setValue('客户已确认本周五安排终版方案评审')
    await w.get('button[aria-label="发送"]').trigger('click')
    await flushPromises()

    // Optimistic state: / action chip first, @ customer chip second, read-only (no remove buttons)
    const chipsContainer = w.get('[data-assistant-user-chips]')
    const chipElements = chipsContainer.findAll('[data-assistant-user-slash-chip], [data-assistant-user-mention-chip]')
    expect(chipElements).toHaveLength(2)
    expect(chipElements[0]?.attributes('data-assistant-user-slash-chip')).toBe('')
    expect(chipElements[0]?.text()).toContain('/')
    expect(chipElements[0]?.text()).toContain('记跟进')
    expect(chipElements[1]?.attributes('data-assistant-user-mention-chip')).toBe('')
    expect(chipElements[1]?.text()).toContain('@')
    expect(chipElements[1]?.text()).toContain('睿狐科技有限公司')
    expect(chipsContainer.findAll('button')).toHaveLength(0)

    // Reconcile with server response
    resolveSend({
      conversation: baseView({
        version: 4,
        messages: [
          {
            id: 'acm_1:user',
            role: 'user',
            text: '客户已确认本周五安排终版方案评审',
            at: '2026-12-12T10:00:00+08:00',
            task: null,
            boundary: null,
            outcome: null,
            ui: null,
            explicit_action: 'customer_activity',
            records: [{ kind: 'customer', id: 'cus_1', name: '睿狐科技有限公司' }],
          },
        ],
      }),
      submission: null,
    })
    await flushPromises()

    expect(w.findAll('[data-assistant-user-chips]')).toHaveLength(1)
    expect(w.get('[data-assistant-user-slash-chip]').text()).toContain('记跟进')
    expect(w.get('[data-assistant-user-mention-chip]').text()).toContain('睿狐科技有限公司')
  })

  it('sends entity-only / action without duplicate body text and keeps bubble visible after reload', async () => {
    conversationText.mockResolvedValue({
      conversation: baseView({
        version: 4,
        messages: [
          {
            id: 'acm_entity:user',
            role: 'user',
            text: '',
            at: '2026-12-12T10:05:00+08:00',
            task: null,
            boundary: null,
            outcome: null,
            ui: null,
            explicit_action: 'contact_create',
            records: [],
          },
        ],
      }),
      submission: null,
    })

    const w = await mountChat()
    await w.get('[data-assistant-slash-trigger]').trigger('click')
    await w.get('[data-assistant-slash-option="contact_create"]').trigger('mousedown')
    await w.get('button[aria-label="发送"]').trigger('click')
    await flushPromises()

    const bubble = w.get('[data-turn-anchor]')
    expect(bubble.find('[data-assistant-user-slash-chip]').text()).toContain('新建联系人')
    // No duplicate "/新建联系人" body div when text is empty
    expect(bubble.find('.whitespace-pre-wrap').exists()).toBe(false)
  })

  it('renders degraded mention chip and long customer name truncation on replayed history', async () => {
    const longName = '上海华东超长全称企业数字化转型智能科技有限公司（华东区总部）'
    const w = await mountChat({
      messages: [
        {
          id: 'acm_degraded:user',
          role: 'user',
          text: '跟进历史消息',
          at: '2026-12-12T09:00:00+08:00',
          task: null,
          boundary: null,
          outcome: null,
          ui: null,
          explicit_action: null,
          records: [{ kind: 'customer', id: 'cus_gone', name: null }],
        },
        {
          id: 'acm_long:user',
          role: 'user',
          text: '同步部署文档',
          at: '2026-12-12T09:10:00+08:00',
          task: null,
          boundary: null,
          outcome: null,
          ui: null,
          explicit_action: 'deployment_create',
          records: [{ kind: 'customer', id: 'cus_long', name: longName }],
        },
      ],
    })

    const degraded = w.get('[data-assistant-user-mention-degraded]')
    expect(degraded.text()).toContain('@')
    expect(degraded.text()).toContain('已关联客户')
    expect(degraded.classes()).toContain('text-muted-foreground')

    const mentionChips = w.findAll('[data-assistant-user-mention-chip]')
    expect(mentionChips).toHaveLength(2)
    const longChip = mentionChips[1]
    expect(longChip?.text()).toContain(longName)
    expect(longChip?.get('span.truncate').classes()).toContain('max-w-[160px]')
  })

  it('validates named and degraded record chips with the strict ConversationMessageSchema', () => {
    const base = {
      id: 'acm_schema:user',
      role: 'user' as const,
      text: '',
      at: '2026-12-12T09:00:00+08:00',
      task: null,
      boundary: null,
      outcome: null,
      ui: null,
    }
    expect(ConversationMessageSchema.safeParse({
      ...base,
      explicit_action: 'contact_create',
      records: [{ kind: 'customer', id: 'cus_1', name: '睿狐科技' }],
    }).success).toBe(true)
    expect(ConversationMessageSchema.safeParse({
      ...base,
      explicit_action: null,
      records: [{ kind: 'customer', id: 'cus_1', name: null }],
    }).success).toBe(true)
    expect(ConversationMessageSchema.safeParse({
      ...base,
      records: [{ kind: 'customer', id: 'cus_1', name: '睿狐科技', extra: 1 }],
    }).success).toBe(false)
    // The retired single-customer field is no longer part of the wire contract.
    expect(ConversationMessageSchema.safeParse({
      ...base,
      mentioned_customer: { public_id: 'cus_1', name: '睿狐科技' },
    }).success).toBe(false)
  })
})
