import { flushPromises, shallowMount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, type Component, type VNode } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'
import DealJourneysPanel from '@/components/panels/DealJourneysPanel.vue'
import TradePartyDealJourneysPanel from '@/components/panels/TradePartyDealJourneysPanel.vue'
import DealJourneyDetailHost from '@/components/business-journey/DealJourneyDetailHost.vue'
import ErrorState from '@/components/crmwolf/ErrorState.vue'
import customerApi, { type CustomerDetailResponse, type CustomerMemberResponse } from '@/api/customer'
import customerTimelineApi from '@/api/customerTimeline'
import { dealJourneyApi, type BusinessJourneyListItem, type DealJourney } from '@/api/dealJourney'
import invoiceApi from '@/api/invoice'
import deploymentApi from '@/api/deployment'
import { useUserStore } from '@/stores/user'

const passthroughStub = (name: string): Component =>
  defineComponent({
    name,
    inheritAttrs: true,
    setup(_, { slots, attrs }) {
      return (): VNode => h('div', attrs, slots['default']?.())
    },
  })

/** 并排容器：把目录和焦点两个插槽都渲染出来（shallowMount 默认会吞掉插槽内容） */
const splitSheetStub = defineComponent({
  name: 'DetailSplitSheet',
  setup(_, { slots }) {
    return (): VNode => h('div', [...(slots['directory']?.() ?? []), ...(slots['focus']?.() ?? [])])
  },
})

const customer = {
  id: 'cust-1',
  public_id: 'cust-1',
  account_name: '云启信息技术有限公司',
  owner_id: '1',
  contacts: [],
} as unknown as CustomerDetailResponse

const ownJourney: DealJourney = {
  id: 'djy_own',
  public_id: 'djy_own',
  name: '云启信息-25人-订阅1年',
  status: 'ACTIVE',
  current_board_stage: 'active_progress',
  current_board_stage_label: '持续推进',
  cumulative_progress_percent: 10,
  amount: 320000,
  purchase_type: 'NEW',
  started_at: null,
  closed_at: null,
  last_event_at: null,
  primary_opportunity: null,
}

const signingJourney: BusinessJourneyListItem = {
  ...ownJourney,
  id: 'djy_sign',
  public_id: 'djy_sign',
  name: '蓝湖科技-120人-订阅3年',
  current_board_stage: 'contract_processing',
  current_board_stage_label: '签约中',
  amount: 486000,
  customer_id: 'cus_lanhu',
  customer_name: '蓝湖科技',
  owner: null,
  primary_opportunity_name: '蓝湖采购',
  product_name: 'CRM',
  created_time: null,
  expected_closing_date: null,
  contract_amount: null,
  payment_remaining_amount: null,
  payment_progress: null,
  hidden_metrics: ['contract', 'payment'],
  contract_summary: { count: 0, signed_count: 0, amount: 0 },
  payment_summary: { plan_count: 0, record_count: 0, planned_amount: 0, paid_amount: 0, remaining_amount: 0 },
}

const journeyKpi = (wrapper: VueWrapper): string => {
  const kpi = wrapper.findAll('.mobile-detail-hero__kpi').find(item => item.text().includes('业务旅程'))
  if (kpi === undefined) throw new Error('Expected the 业务旅程 summary KPI')
  return kpi.text()
}

/** 测试工具里子组件的 vm 是 any；只取 $emit，避免把 any 带进断言。 */
interface StubEmitter { $emit: (event: string, ...args: unknown[]) => void }
const emitFrom = (child: { vm: unknown }, event: string, ...args: unknown[]): void => {
  const emitter = child.vm as unknown as StubEmitter
  emitter.$emit(event, ...args)
}

const switchToJourneys = async (wrapper: VueWrapper): Promise<void> => {
  emitFrom(wrapper.findComponent({ name: 'ContextTabs' }), 'update:activeTab', 'journeys')
  await flushPromises()
}

describe('CustomerDetailSheet 替其他客户签约的业务旅程', () => {
  beforeEach(() => {
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(customer)
    vi.spyOn(customerApi, 'getCustomerMembers').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerRelations').mockResolvedValue([])
    vi.spyOn(customerApi, 'getCustomerTradeParties').mockResolvedValue([])
    vi.spyOn(dealJourneyApi, 'listByCustomer').mockResolvedValue([ownJourney])
    vi.spyOn(dealJourneyApi, 'listTradePartyByCustomer').mockResolvedValue([])
    vi.spyOn(invoiceApi, 'getInvoiceTitles').mockResolvedValue({ invoice_titles: [] })
    vi.spyOn(deploymentApi, 'list').mockResolvedValue([])
    vi.spyOn(customerTimelineApi, 'getCustomerTimeline').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      total_pages: 0,
      counts: { all: 0, activity: 0, discussion: 0, journey: 0 },
      journey_options: [],
      unfiltered_total: 0,
      status_band: null,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  const mountSheet = (): VueWrapper => {
    const pinia = createPinia()
    setActivePinia(pinia)
    useUserStore().userInfo = { id: 1, name: '测试用户' } as never
    return shallowMount(CustomerDetailSheet, {
      props: { customerId: 'cust-1', visible: true },
      global: {
        stubs: {
          DetailSheetSurface: passthroughStub('DetailSheetSurface'),
          DetailSplitSheet: splitSheetStub,
          SheetHeader: passthroughStub('SheetHeader'),
          DetailSheetHead: defineComponent({
            name: 'DetailSheetHead',
            setup: (_, { slots }) => (): VNode => h('div', [slots['default']?.(), slots['tabs']?.()]),
          }),
          DetailSheetCanvas: passthroughStub('DetailSheetCanvas'),
        },
      },
    })
  }

  it('不出现替签卡片，页签只数自己的旅程', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)

    expect(dealJourneyApi.listTradePartyByCustomer).toHaveBeenCalledWith('cust-1')
    expect(wrapper.findComponent(TradePartyDealJourneysPanel).exists()).toBe(false)
    expect(wrapper.findComponent(ErrorState).exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'ContextTabs' }).props('tabs')).toEqual(
      expect.arrayContaining([expect.objectContaining({ key: 'journeys', count: 1 })]),
    )
  })

  it('原卡片下方出现替签卡片，页签数字和手机端摘要仍只数自己的旅程', async () => {
    vi.mocked(dealJourneyApi.listTradePartyByCustomer).mockResolvedValue([signingJourney])
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)

    const card = wrapper.findComponent(TradePartyDealJourneysPanel)
    expect(card.exists()).toBe(true)
    expect(card.props('journeys')).toEqual([signingJourney])
    expect(wrapper.findComponent(DealJourneysPanel).props('journeys')).toEqual([ownJourney])
    expect(wrapper.findComponent({ name: 'ContextTabs' }).props('tabs')).toEqual(
      expect.arrayContaining([expect.objectContaining({ key: 'journeys', count: 1 })]),
    )
    expect(journeyKpi(wrapper)).toBe('业务旅程1')
  })

  it('点替签旅程行，原地打开详情并带上旅程自己的客户，账务权交给详情自行判定', async () => {
    vi.mocked(dealJourneyApi.listTradePartyByCustomer).mockResolvedValue([signingJourney])
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)

    emitFrom(wrapper.findComponent(TradePartyDealJourneysPanel), 'view', signingJourney)
    await flushPromises()

    const host = wrapper.findComponent(DealJourneyDetailHost)
    expect(host.exists()).toBe(true)
    expect(host.props('journeyId')).toBe('djy_sign')
    expect(host.props('journeyName')).toBe('蓝湖科技-120人-订阅3年')
    expect(host.props('customerId')).toBe('cus_lanhu')
    expect(host.props('customerName')).toBe('蓝湖科技')
    expect(host.props('canEditCustomerBilling')).toBeNull()
    expect(host.props('customerMemberLevel')).toBeUndefined()
  })

  it('详情打开后替签列表刷新，已打开详情仍按旅程自己的客户和账务权判定', async () => {
    vi.mocked(dealJourneyApi.listTradePartyByCustomer).mockResolvedValue([signingJourney])
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)
    emitFrom(wrapper.findComponent(TradePartyDealJourneysPanel), 'view', signingJourney)
    await flushPromises()

    // 商机换了交易主体：这条旅程从替签列表消失，但详情还开着。
    vi.mocked(dealJourneyApi.listTradePartyByCustomer).mockResolvedValue([])
    // 挂载后的 vm 在测试工具里解析不出类型；这里只用组件对外暴露的 refresh。
    const sheet = wrapper.vm as unknown as { refresh: () => Promise<boolean> }
    await sheet.refresh()
    await flushPromises()

    const host = wrapper.findComponent(DealJourneyDetailHost)
    expect(host.exists()).toBe(true)
    expect(host.props('journeyName')).toBe('蓝湖科技-120人-订阅3年')
    expect(host.props('customerId')).toBe('cus_lanhu')
    expect(host.props('customerName')).toBe('蓝湖科技')
    expect(host.props('canEditCustomerBilling')).toBeNull()
  })

  it('点自己的旅程仍按当前客户打开详情', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)

    emitFrom(wrapper.findComponent(DealJourneysPanel), 'view', ownJourney.public_id)
    await flushPromises()

    const host = wrapper.findComponent(DealJourneyDetailHost)
    expect(host.props('journeyId')).toBe('djy_own')
    expect(host.props('customerId')).toBe('cust-1')
    expect(host.props('customerName')).toBe('云启信息技术有限公司')
    expect(host.props('canEditCustomerBilling')).toBe(false)
    expect(host.props('customerMemberLevel')).toBeNull()
  })

  it('自己的旅程把当前用户在本客户的成员级别交给详情；没加载成功时不下结论，重载期间沿用上一次的结论 (CRM-302)', async () => {
    const memberRow: CustomerMemberResponse = {
      id: 1, customer_id: 'cust-1', user_id: '1', member_role: 'PRESALES', access_level: 'VIEW', remark: null,
      created_by: '2', created_time: '2026-12-01T00:00:00', updated_time: '2026-12-01T00:00:00',
      user_info: { id: '1', name: '测试用户' }, can_manage: true,
    }
    vi.mocked(customerApi.getCustomerMembers).mockResolvedValue([memberRow])
    const member = mountSheet()
    await flushPromises()
    await switchToJourneys(member)
    emitFrom(member.findComponent(DealJourneysPanel), 'view', ownJourney.public_id)
    await flushPromises()
    expect(member.findComponent(DealJourneyDetailHost).props('customerMemberLevel')).toBe('VIEW')

    // 同一客户重载、成员请求还没回来：沿用上一次的结论，旅程不会闪回「非成员」
    let releaseMembers: () => void = () => undefined
    vi.mocked(customerApi.getCustomerMembers).mockReturnValue(new Promise<CustomerMemberResponse[]>((resolve): void => {
      releaseMembers = (): void => resolve([memberRow])
    }))
    // 挂载后的 vm 在测试工具里解析不出类型；这里只用组件对外暴露的 refresh。
    const sheet = member.vm as unknown as { refresh: () => Promise<boolean> }
    void sheet.refresh()
    await flushPromises()
    expect(member.findComponent(DealJourneyDetailHost).props('customerMemberLevel')).toBe('VIEW')
    releaseMembers()
    await flushPromises()

    // 从没加载成功过：不下结论，交回旅程组件自己解析
    vi.mocked(customerApi.getCustomerMembers).mockRejectedValue(new Error('network'))
    const unreachable = mountSheet()
    await flushPromises()
    await switchToJourneys(unreachable)
    emitFrom(unreachable.findComponent(DealJourneysPanel), 'view', ownJourney.public_id)
    await flushPromises()
    expect(unreachable.findComponent(DealJourneyDetailHost).props('customerMemberLevel')).toBeUndefined()
  })

  it('替签旅程加载失败时显示错误态，不当作没有旅程', async () => {
    vi.mocked(dealJourneyApi.listTradePartyByCustomer).mockRejectedValue(new Error('network'))
    const wrapper = mountSheet()
    await flushPromises()
    await switchToJourneys(wrapper)

    expect(wrapper.findComponent(ErrorState).exists()).toBe(true)
    expect(wrapper.findComponent(TradePartyDealJourneysPanel).exists()).toBe(false)
    expect(wrapper.findComponent(DealJourneysPanel).exists()).toBe(true)
  })
})
