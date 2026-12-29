import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { h, type Component, type VNode } from 'vue'
import type * as VueRouterModule from 'vue-router'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import customerApi, { type CustomerDetailResponse } from '@/api/customer'
import customerTimelineApi from '@/api/customerTimeline'
import { dealJourneyApi } from '@/api/dealJourney'
import invoiceApi from '@/api/invoice'
import deploymentApi from '@/api/deployment'
import { ASSISTANT_CONTEXT_RECORD_KEY } from '@/components/sales-assistant/assistantContextRecord'
import { usePermissionStore } from '@/stores/permissions'
import { useUserStore } from '@/stores/user'

const routerPush = vi.hoisted(() => vi.fn())
vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof VueRouterModule>()),
  useRouter: (): { push: typeof routerPush } => ({ push: routerPush }),
}))

const CUSTOMER_PUBLIC_ID = 'cus_0123456789abcdef0123456789abcdef'

const customer = {
  id: 'cust-1',
  public_id: CUSTOMER_PUBLIC_ID,
  account_name: '云杉科技',
  industry: null,
  owner_id: '1',
  creator_id: '1',
  created_time: '2026-09-01T00:00:00Z',
  last_modified_time: '2026-09-01T00:00:00Z',
  contacts: [],
  days_since_last_touchpoint: 5,
  has_overdue_followup: 'NO',
  touchpoint_count_30d: 3,
  avg_activity_score_30d: 4.5,
  open_opportunity_count: 0,
  open_opportunity_amount: 0,
  highest_opportunity_stage: null,
  won_opportunity_count: 0,
  contract_count: 0,
  total_contract_amount: 0,
  pending_payment_amount: 0,
  overdue_payment_amount: 0,
  license_type: 'OFFICIAL',
  days_until_license_expiry: 180,
  contact_count: 0,
  has_decision_maker: 'NO',
} as unknown as CustomerDetailResponse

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

const passthroughStub = (name: string): Component => ({
  name,
  inheritAttrs: true,
  setup(_, { slots, attrs }) {
    return (): VNode => h('div', attrs, slots['default']?.())
  },
})

let wrapper: VueWrapper | undefined

const mountSheet = async (): Promise<VueWrapper> => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useUserStore().userInfo = { id: 1, name: '测试用户' } as never
  const permissionStore = usePermissionStore()
  vi.spyOn(permissionStore, 'hasPermission').mockReturnValue(false)
  vi.spyOn(permissionStore, 'hasAnyPermission').mockReturnValue(false)
  return mount(CustomerDetailSheet, {
    props: { customerId: 'cust-1', visible: true },
    attachTo: document.body,
    global: {
      plugins: [pinia],
      stubs: {
        DetailSheetSurface: passthroughStub('DetailSheetSurface'),
        DetailSheetHeader: passthroughStub('DetailSheetHeader'),
        DetailSheetFooter: passthroughStub('DetailSheetFooter'),
        ScrollArea: passthroughStub('ScrollArea'),
        TooltipProvider: passthroughStub('TooltipProvider'),
        Tooltip: passthroughStub('Tooltip'),
        TooltipTrigger: passthroughStub('TooltipTrigger'),
        TooltipContent: true,
        ContextTabs: true,
        CustomerTimelinePanel: true,
        FollowUpFormDialog: true,
        ContactsPanel: true,
        CustomerRelationsPanel: true,
        DealJourneysPanel: true,
        InvoicesPanel: true,
        TradePartyDealJourneysPanel: true,
        LicensePanel: true,
        CustomerMembersPanel: true,
        DealJourneyDetailHost: true,
        CustomerFormDialog: true,
        ContactFormDialog: true,
        OpportunityFormDialog: true,
        InvoiceTitleFormDialog: true,
        DeploymentInfoFormDialog: true,
        CustomerRelationDialog: true,
        CustomerTradePartyDialog: true,
        ApprovalSourceHeader: true,
        ApprovalSourceFooter: true,
        ErrorState: true,
        StatusBadge: true,
      },
    },
  })
}

beforeEach(() => {
  routerPush.mockReset()
  sessionStorage.clear()
  vi.spyOn(customerApi, 'getCustomerMembers').mockResolvedValue([])
  vi.spyOn(customerApi, 'getCustomerRelations').mockResolvedValue([])
  vi.spyOn(customerApi, 'getCustomerTradeParties').mockResolvedValue([])
  vi.spyOn(dealJourneyApi, 'listByCustomer').mockResolvedValue([])
  vi.spyOn(dealJourneyApi, 'listTradePartyByCustomer').mockResolvedValue([])
  vi.spyOn(invoiceApi, 'getInvoiceTitles').mockResolvedValue({ invoice_titles: [] })
  vi.spyOn(deploymentApi, 'list').mockResolvedValue([])
  vi.spyOn(customerTimelineApi, 'getCustomerTimeline').mockResolvedValue({
    items: [], total: 0, page: 1, page_size: 50, total_pages: 0,
    counts: { all: 0, activity: 0, discussion: 0, journey: 0 }, journey_options: [], unfiltered_total: 0, status_band: null,
  })
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.restoreAllMocks()
})

describe('CustomerDetailSheet 「问助手」', () => {
  it('hands the loaded customer to the assistant from the close row and the mobile bar', async () => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(customer)
    wrapper = await mountSheet()
    const mounted = wrapper
    await flushPromises()

    // 关闭行行尾的文字钮在前，移动顶栏的图标钮在后
    const entries = mounted.findAll('[data-ask-assistant]')
    expect(entries).toHaveLength(2)
    const [closeRow, mobileBar] = entries
    expect(closeRow?.text()).toBe('问助手')
    expect(mobileBar?.attributes('aria-label')).toBe('问助手')

    await closeRow?.trigger('click')
    await mobileBar?.trigger('click')

    expect(routerPush).toHaveBeenCalledTimes(2)
    expect(routerPush).toHaveBeenLastCalledWith({ path: '/assistant', query: { ctx: `customer:${CUSTOMER_PUBLIC_ID}` } })
    expectStashed('customer', CUSTOMER_PUBLIC_ID, '云杉科技')
  })

  it('offers no entry before the customer is loaded', async () => {
    // This project targets ES2020, so Promise.withResolvers is not available.
    vi.spyOn(customerApi, 'getCustomerDetail').mockReturnValue(new Promise<CustomerDetailResponse>(() => undefined))
    wrapper = await mountSheet()
    await flushPromises()

    expect(wrapper.find('[data-ask-assistant]').exists()).toBe(false)
  })
})
