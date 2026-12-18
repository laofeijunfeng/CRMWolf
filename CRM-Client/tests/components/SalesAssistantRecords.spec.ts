// @vitest-environment happy-dom
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CustomerResponse } from '@/api/customer'
import type { OpportunityListResponse } from '@/api/opportunity'
import type { ContractListResponse } from '@/api/contract'
import type * as CustomerApiModule from '@/api/customer'
import type * as OpportunityApiModule from '@/api/opportunity'
import type * as ContractApiModule from '@/api/contract'
import type { ConversationReply, ConversationView } from '@/schemas/assistant-contracts'
import { mocks, reply, show, stores, view } from './assistantChatHarness'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'
import type { AssistantContextRecord } from '@/components/sales-assistant/assistantContextRecord'

const getCustomers = vi.hoisted(() => vi.fn())
const getOpportunities = vi.hoisted(() => vi.fn())
const getContracts = vi.hoisted(() => vi.fn())

vi.mock('@/api/customer', async (importOriginal) => ({
  ...(await importOriginal<typeof CustomerApiModule>()),
  default: { getCustomers },
}))
vi.mock('@/api/opportunity', async (importOriginal) => ({
  ...(await importOriginal<typeof OpportunityApiModule>()),
  opportunityApi: { getOpportunities },
}))
vi.mock('@/api/contract', async (importOriginal) => ({
  ...(await importOriginal<typeof ContractApiModule>()),
  contractApi: { getContracts },
}))

// The chat reads `public_id`/`account_name` (customer), `public_id`/`opportunity_name` and `id`/`contract_name`.
const customer = (id: string, name: string): CustomerResponse => ({ public_id: id, account_name: name } as CustomerResponse)
const opportunity = (id: string, name: string): OpportunityListResponse => ({ public_id: id, opportunity_name: name } as OpportunityListResponse)
const contract = (id: number, name: string): ContractListResponse => ({ id, contract_name: name } as ContractListResponse)

const CUSTOMERS = [customer('cus_1', '睿狐科技'), customer('cus_2', '睿狐数据')]
const OPPORTUNITIES = [opportunity('opp_1', 'POC 部署')]
const CONTRACTS = [contract(9, '年度框架合同')]
const CONTEXT_KEY = 'crmwolf.assistant.context-record'

let wrapper: VueWrapper | undefined

const mountChat = async (permissions: readonly string[] = [], props: Record<string, unknown> = {}): Promise<VueWrapper> => {
  wrapper = mount(SalesAssistantChat, {
    attachTo: document.body,
    props,
    global: { plugins: [stores(permissions)], stubs: { Teleport: { template: '<slot />' } } },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  sessionStorage.clear()
  window.localStorage.clear()
  getCustomers.mockResolvedValue(CUSTOMERS)
  getOpportunities.mockResolvedValue(OPPORTUNITIES)
  getContracts.mockResolvedValue(CONTRACTS)
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.useRealTimers()
  sessionStorage.clear()
})

const composer = (mounted: VueWrapper): DOMWrapper<HTMLTextAreaElement> => mounted.get('textarea[aria-label="客户沟通内容"]')
const popover = (mounted: VueWrapper): DOMWrapper<Element> => mounted.get('[data-assistant-mention-popover]')
const options = (mounted: VueWrapper): DOMWrapper<Element>[] => mounted.findAll('[data-assistant-mention-popover] [role="option"]')
const openMention = async (mounted: VueWrapper, query = ''): Promise<void> => {
  await composer(mounted).setValue(`@${query}`)
  await vi.advanceTimersByTimeAsync(200)
  await flushPromises()
}
const pick = async (mounted: VueWrapper, name: string): Promise<void> => {
  const option = options(mounted).find((candidate) => candidate.text() === name)
  if (option === undefined) throw new Error(`missing mention option ${name}`)
  await option.trigger('mousedown')
  await flushPromises()
}
const send = async (mounted: VueWrapper, text: string): Promise<void> => {
  await composer(mounted).setValue(text)
  await mounted.get('button[aria-label="发送"]').trigger('click')
  await flushPromises()
}
const sentRecords = (call = 0): unknown => (mocks.text.mock.calls[call]?.[0] as { records?: unknown }).records
const contextIndicator = (mounted: VueWrapper): DOMWrapper<Element> => mounted.get('[data-assistant-context-indicator]')
type SentRecords = NonNullable<ConversationView['messages'][number]['records']>
/** What the server echoes for a sent text: the same user message, carrying the records it was sent with. */
const echo = (text: string, records: SentRecords): ConversationReply => reply(view({ version: 1, messages: [
  { id: 'acm_1:user', role: 'user', text, at: '2026-12-18T09:00:00', task: null, boundary: null, outcome: null, ui: null, records }
] }))
const bubbleChips = (mounted: VueWrapper): string[] => mounted.findAll('[data-assistant-user-chips] [data-assistant-user-mention-chip]').map((chip) => chip.text())

describe('SalesAssistantChat @ record search', () => {
  it('searches only customers until the view permissions are confirmed, with the record caption and name', async () => {
    const mounted = await mountChat()
    await openMention(mounted, '睿狐')

    expect(getCustomers).toHaveBeenCalledWith({ search: '睿狐', limit: 6 })
    expect(getOpportunities).not.toHaveBeenCalled()
    expect(getContracts).not.toHaveBeenCalled()
    expect(popover(mounted).attributes('aria-label')).toBe('选择关联记录')
    expect(popover(mounted).text()).toContain('选择客户、商机或合同 · 输入关键词筛选（↑↓ 选择，Enter 确认）')
    expect(popover(mounted).findAll('ul').map((group) => group.attributes('aria-label'))).toEqual(['客户'])
    expect(options(mounted).map((option) => option.text())).toEqual(['睿狐科技', '睿狐数据'])
    expect(mounted.get('[data-assistant-mention-trigger]').attributes('aria-label')).toBe('@ 指定客户、商机或合同')
  })

  it('groups customers, opportunities and contracts once the matching view permissions are held', async () => {
    const mounted = await mountChat(['opportunity:view:own', 'contract:view:all'])
    await openMention(mounted)

    expect(getCustomers).toHaveBeenCalledWith({ limit: 6 })
    expect(getOpportunities).toHaveBeenCalledWith({ limit: 4 })
    expect(getContracts).toHaveBeenCalledWith({ limit: 4 })
    expect(popover(mounted).findAll('ul').map((group) => group.attributes('aria-label'))).toEqual(['客户', '商机', '合同'])
    expect(options(mounted).map((option) => option.text())).toEqual(['睿狐科技', '睿狐数据', 'POC 部署', '年度框架合同'])
  })

  it('keeps the groups that loaded when one of the lists fails', async () => {
    getContracts.mockRejectedValue(new Error('timeout'))
    const mounted = await mountChat(['opportunity:view:own', 'contract:view:all'])
    await openMention(mounted)

    expect(popover(mounted).findAll('ul').map((group) => group.attributes('aria-label'))).toEqual(['客户', '商机'])
    expect(options(mounted).map((option) => option.text())).toEqual(['睿狐科技', '睿狐数据', 'POC 部署'])
    expect(popover(mounted).text()).not.toContain('没有找到匹配的记录')
  })

  it('says it is searching at once and reports no match instead of an empty list', async () => {
    getCustomers.mockResolvedValue([])
    const mounted = await mountChat()
    await composer(mounted).setValue('@')
    expect(popover(mounted).text()).toContain('正在搜索…')
    expect(popover(mounted).text()).not.toContain('没有找到匹配的记录')
    await vi.advanceTimersByTimeAsync(200)
    await flushPromises()
    expect(options(mounted)).toHaveLength(0)
    expect(popover(mounted).text()).toContain('没有找到匹配的记录')
    expect(popover(mounted).text()).not.toContain('正在搜索…')
  })
})

describe('SalesAssistantChat record chips and payload', () => {
  it('keeps one chip per kind, replaces a kind on re-pick, and names the kind when removing', async () => {
    const mounted = await mountChat(['opportunity:view:own'])
    await openMention(mounted)
    await pick(mounted, '睿狐科技')
    expect(mounted.get('[data-assistant-mention-chip]').text()).toContain('@ 睿狐科技')

    await openMention(mounted)
    await pick(mounted, '睿狐数据')
    expect(mounted.findAll('[data-assistant-mention-chip]')).toHaveLength(1)
    expect(mounted.get('[data-assistant-mention-chip]').text()).toContain('@ 睿狐数据')

    await openMention(mounted)
    await pick(mounted, 'POC 部署')
    const chips = mounted.findAll('[data-assistant-mention-chip]')
    expect(chips.map((chip) => chip.text())).toEqual(['@ 睿狐数据', '@ POC 部署'])
    expect(chips.map((chip) => chip.get('button').attributes('aria-label'))).toEqual(['移除关联客户', '移除关联商机'])

    await chips[1]?.get('button[aria-label="移除关联商机"]').trigger('click')
    expect(mounted.findAll('[data-assistant-mention-chip]').map((chip) => chip.text())).toEqual(['@ 睿狐数据'])
  })

  it('sends every pick as a mention record instead of a mentioned customer', async () => {
    const mounted = await mountChat(['opportunity:view:own'])
    mocks.text.mockResolvedValue(reply(view({ version: 1 })))
    await openMention(mounted)
    await pick(mounted, '睿狐数据')
    await openMention(mounted)
    await pick(mounted, 'POC 部署')
    await send(mounted, '这两个项目这周有进展吗')

    expect(mocks.text).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_one',
      records: [
        { kind: 'customer', id: 'cus_2', source: 'mention' },
        { kind: 'opportunity', id: 'opp_1', source: 'mention' }
      ]
    }))
    expect(mocks.text.mock.calls[0]?.[0]).not.toHaveProperty('mentioned_customer_public_id')
    expect(mounted.findAll('[data-assistant-mention-chip]')).toHaveLength(0)
  })

  it('lets an @ pick of the same kind outrank the record carried in from the page', async () => {
    const carried: AssistantContextRecord = { kind: 'customer', id: 'cus_page', name: '云杉科技' }
    mocks.text.mockResolvedValue(echo('最近聊了什么', [{ kind: 'customer', id: 'cus_2', name: '睿狐数据' }]))
    const mounted = await mountChat([], { contextRecord: carried })
    await openMention(mounted)
    await pick(mounted, '睿狐数据')
    await send(mounted, '最近聊了什么')

    expect(sentRecords()).toEqual([{ kind: 'customer', id: 'cus_2', source: 'mention' }])
    expect(bubbleChips(mounted)).toEqual(['@睿狐数据'])
  })

  it('sends the page record of another kind as a page record and shows it as an extra chip', async () => {
    const carried: AssistantContextRecord = { kind: 'opportunity', id: 'opp_page', name: '框架商机' }
    mocks.text.mockResolvedValue(echo('最近聊了什么', [
      { kind: 'customer', id: 'cus_2', name: '睿狐数据' },
      { kind: 'opportunity', id: 'opp_page', name: '框架商机' }
    ]))
    const mounted = await mountChat([], { contextRecord: carried })
    await openMention(mounted)
    await pick(mounted, '睿狐数据')
    await send(mounted, '最近聊了什么')

    expect(sentRecords()).toEqual([
      { kind: 'customer', id: 'cus_2', source: 'mention' },
      { kind: 'opportunity', id: 'opp_page', source: 'page' }
    ])
    expect(bubbleChips(mounted)).toEqual(['@睿狐数据', '@框架商机'])
    expect(mounted.get('[data-assistant-user-chips]').findAll('button')).toHaveLength(0)
  })

  it('sends nothing once the page record is dropped from the composer', async () => {
    const mounted = await mountChat([], { contextRecord: { kind: 'customer', id: 'cus_page', name: '云杉科技' } })
    mocks.text.mockResolvedValue(reply(view({ version: 1 })))

    expect(contextIndicator(mounted).text()).toContain('当前：云杉科技')
    await send(mounted, '第一次带着当前记录')
    expect(sentRecords(0)).toEqual([{ kind: 'customer', id: 'cus_page', source: 'page' }])

    await contextIndicator(mounted).get('button[aria-label="本次不带当前记录"]').trigger('click')
    expect(mounted.find('[data-assistant-context-indicator]').exists()).toBe(false)
    await send(mounted, '第二次不带')
    expect(mocks.text.mock.calls[1]?.[0]).not.toHaveProperty('records')
  })

  it('reads the stashed page context once, then leaves it to this page to drop', async () => {
    sessionStorage.setItem(CONTEXT_KEY, JSON.stringify({ kind: 'contract', id: '77', name: '年度框架合同' }))
    const mounted = await mountChat()
    expect(contextIndicator(mounted).text()).toContain('当前：年度框架合同')
    expect(sessionStorage.getItem(CONTEXT_KEY)).toBeNull()

    mounted.unmount()
    wrapper = await mountChat()
    expect(wrapper.find('[data-assistant-context-indicator]').exists()).toBe(false)
  })
})

describe('SalesAssistantChat sent record chips', () => {
  it('renders one read-only chip per sent record and a degraded chip when the name is gone', async () => {
    show(view({ messages: [{
      id: 'acm_1:user', role: 'user', text: '跟进历史消息', at: '2026-12-12T09:00:00', task: null, boundary: null, outcome: null, ui: null,
      records: [
        { kind: 'customer', id: 'cus_1', name: '睿狐科技有限公司' },
        { kind: 'contract', id: '9', name: null }
      ]
    }] }))
    const mounted = await mountChat()

    const chips = mounted.findAll('[data-assistant-user-chips] [data-assistant-user-mention-chip]')
    expect(chips).toHaveLength(2)
    expect(chips[0]?.text()).toBe('@睿狐科技有限公司')
    expect(chips[0]?.attributes('data-assistant-user-mention-degraded')).toBeUndefined()
    expect(chips[1]?.attributes('data-assistant-user-mention-degraded')).toBe('')
    expect(chips[1]?.text()).toBe('@已关联合同')
    expect(mounted.get('[data-assistant-user-chips]').findAll('button')).toHaveLength(0)
  })

  it('shows the picked record chip at once and keeps one chip once the server echoes the send', async () => {
    let resolveSend: ((value: ConversationReply) => void) | undefined
    // This project targets ES2020, so Promise.withResolvers is not available.
    mocks.text.mockImplementation(() => new Promise<ConversationReply>((resolve) => { resolveSend = resolve }))
    const mounted = await mountChat(['contract:view:all'])
    await openMention(mounted)
    await pick(mounted, '年度框架合同')
    await send(mounted, '这份合同什么时候到期')

    expect(bubbleChips(mounted)).toEqual(['@年度框架合同'])
    resolveSend?.(echo('这份合同什么时候到期', [{ kind: 'contract', id: '9', name: '年度框架合同' }]))
    await flushPromises()
    expect(bubbleChips(mounted)).toEqual(['@年度框架合同'])
    expect(sentRecords()).toEqual([{ kind: 'contract', id: '9', source: 'mention' }])
  })
})
