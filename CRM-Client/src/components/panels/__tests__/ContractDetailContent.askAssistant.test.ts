import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import contractApi, { type ContractResponse } from '@/api/contract'
import ContractDetailContent from '@/components/panels/ContractDetailContent.vue'
import { ASSISTANT_CONTEXT_RECORD_KEY } from '@/components/sales-assistant/assistantContextRecord'

const routerPush = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({
  useRouter: (): { push: typeof routerPush } => ({ push: routerPush })
}))
vi.mock('@/utils/request', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/stores/user', () => ({
  useUserStore: defineStore('contract-ask-assistant-user', {
    state: () => ({ userInfo: { id: 'creator-1' } })
  })
}))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: (): { canEditAll: () => boolean; canEditOwn: () => boolean; hasAnyPermission: () => boolean } => ({
    canEditAll: (): boolean => false, canEditOwn: (): boolean => true, hasAnyPermission: (): boolean => false,
  }),
}))
vi.mock('@/components/ui/dialog', () => ({
  Dialog: { props: ['open'], template: '<div v-if="open" role="dialog"><slot /></div>' },
  DialogContent: { template: '<div><slot /></div>' },
  DialogHeader: { template: '<header><slot /></header>' },
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: { template: '<p><slot /></p>' },
  DialogFooter: { template: '<footer><slot /></footer>' }
}))

interface StashedContextRecord {
  kind?: string
  id?: string
  name?: string
  at?: number
}

/** 助手页从 sessionStorage 读取「当前记录」；名称只能走这里，地址栏里只有 id。 */
const expectStashed = (kind: string, id: string, name: string): void => {
  const record = JSON.parse(sessionStorage.getItem(ASSISTANT_CONTEXT_RECORD_KEY) ?? 'null') as StashedContextRecord | null
  expect(record).toMatchObject({ kind, id, name })
  expect(typeof record?.at).toBe('number')
}

const contract = (): ContractResponse => ({
  id: 11, contract_number: 'HT-001', contract_name: '华东物流年度合同', customer_id: 'customer-1',
  opportunity_id: null, signing_contact_id: 1, user_count: 60, total_amount: '120000.00',
  license_type: 'SUBSCRIPTION', subscription_years: 1, standard_unit_price: '2000.00', status: 'SIGNED',
  approval_phase: 'approved', signing_date: '2026-10-21', effective_date: null, expiry_date: null,
  owner_id: 'creator-1', creator_id: 'creator-1', created_time: '2026-10-21T00:00:00Z',
  last_modified_time: '2026-10-21T00:00:00Z', can_request_change: true, change_disabled_reason: null,
  pending_change: null, change_history: [],
  financial_snapshot: { paid_amount: '60000.00', invoiced_amount: '60000.00', planned_amount: '100000.00', floor_amount: '100000.00' },
})

const mounted: VueWrapper[] = []

const renderDetail = async (readonly: boolean, contractOverride: Partial<ContractResponse> = {}): Promise<VueWrapper> => {
  vi.spyOn(contractApi, 'getContract').mockResolvedValue({ ...contract(), ...contractOverride })
  const wrapper = mount(ContractDetailContent, {
    props: { contractId: 11, readonly }, attachTo: document.body,
    global: {
      plugins: [createPinia()],
      stubs: {
        ScrollArea: { template: '<div><slot /></div>' },
        SheetHeader: { template: '<header><slot /></header>' },
        SheetTitle: { template: '<h1><slot /></h1>' },
        SheetDescription: { template: '<div><slot /></div>' },
        SheetFooter: { template: '<footer><slot /></footer>' },
        ContractFormDialog: true,
        ApprovalProcessGeneric: true,
      }
    }
  })
  mounted.push(wrapper)
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  routerPush.mockReset()
  sessionStorage.clear()
})
afterEach(() => {
  mounted.splice(0).forEach(wrapper => wrapper.unmount())
  vi.restoreAllMocks()
})

describe('ContractDetailContent 「问助手」', () => {
  it('hands the loaded contract to the assistant using its numeric id as text: the mobile bar icon, and the action it exposes for the close row', async () => {
    const wrapper = await renderDetail(false)
    const exposed = wrapper.vm as unknown as { askAssistant: () => void; canAskAssistant: boolean }

    // 手机顶栏的图标钮还在正文里；电脑端的按钮由宿主放在关闭行，点的是这里暴露的 askAssistant
    const entries = wrapper.findAll('[data-ask-assistant]')
    expect(entries).toHaveLength(1)
    expect(entries[0]?.attributes('aria-label')).toBe('问助手')
    expect(exposed.canAskAssistant).toBe(true)

    await entries[0]?.trigger('click')
    exposed.askAssistant()

    expect(routerPush).toHaveBeenCalledTimes(2)
    expect(routerPush).toHaveBeenLastCalledWith({ path: '/assistant', query: { ctx: 'contract:11' } })
    expectStashed('contract', '11', '华东物流年度合同')
  })

  it('offers no entry in the read-only approval drill-down', async () => {
    const wrapper = await renderDetail(true)

    expect(wrapper.find('[data-ask-assistant]').exists()).toBe(false)
    expect((wrapper.vm as unknown as { canAskAssistant: boolean }).canAskAssistant).toBe(false)
  })

  it('offers no entry to a customer collaborator who only reads the contract (CRM-302)', async () => {
    const wrapper = await renderDetail(false, { owner_id: 'owner-2', creator_id: 'owner-2' })

    expect(wrapper.find('[data-ask-assistant]').exists()).toBe(false)
  })
})

describe('ContractDetailContent write entries for a customer collaborator (CRM-302)', () => {
  const pending = {
    pending_change: {
      id: 5, creator_id: 'creator-1', status: 'PENDING', reason: '降价', created_time: '2026-12-01T00:00:00Z',
      change_items: [{ key: 'contract_amount', old_value: '120000.00', new_value: '100000.00' }],
    },
    pending_revoke: { id: 3, creator_id: 'creator-1', reason: '取消采购', created_time: '2026-12-02T00:00:00Z' },
  } as unknown as Partial<ContractResponse>
  const actionTexts = (wrapper: VueWrapper): string[] =>
    wrapper.findAll('button').map((button) => (button.attributes('aria-label') ?? button.text()).trim())
  const submitterByEntity = (wrapper: VueWrapper): Record<string, boolean> =>
    Object.fromEntries(
      wrapper.findAllComponents({ name: 'ApprovalProcessGeneric' })
        .map((card) => [String(card.props('entityType')), Boolean(card.props('isSubmitter'))]),
    )

  const draft: Partial<ContractResponse> = { status: 'DRAFT', approval_phase: 'draft' }

  it('the creator who is no longer the owner gets no change, edit or withdraw entry', async () => {
    const withPending = await renderDetail(false, { ...pending, owner_id: 'owner-2' })
    expect(submitterByEntity(withPending)).toMatchObject({ CONTRACT_CHANGE: false, CONTRACT_REVOKE: false, CONTRACT: false })

    const approved = await renderDetail(false, { owner_id: 'owner-2' })
    expect(actionTexts(approved)).not.toContain('申请变更')

    const editable = await renderDetail(false, { ...draft, owner_id: 'owner-2' })
    expect(actionTexts(editable)).not.toContain('编辑')
    expect(submitterByEntity(editable)).toMatchObject({ CONTRACT: false })
  })

  it('the owner keeps every entry on the same contracts', async () => {
    const withPending = await renderDetail(false, pending)
    expect(submitterByEntity(withPending)).toMatchObject({ CONTRACT_CHANGE: true, CONTRACT_REVOKE: true })

    const approved = await renderDetail(false)
    expect(actionTexts(approved)).toContain('申请变更')

    const editable = await renderDetail(false, draft)
    expect(actionTexts(editable)).toContain('编辑')
    expect(submitterByEntity(editable)).toMatchObject({ CONTRACT: true })
  })
})
