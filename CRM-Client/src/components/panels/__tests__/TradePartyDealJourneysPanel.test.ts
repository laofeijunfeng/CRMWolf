import { describe, expect, it } from 'vitest'
import { defineComponent, h, type Component, type VNode } from 'vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import TradePartyDealJourneysPanel from '@/components/panels/TradePartyDealJourneysPanel.vue'
import type { BusinessJourneyListItem } from '@/api/dealJourney'

const makeJourney = (overrides: Partial<BusinessJourneyListItem> = {}): BusinessJourneyListItem => ({
  id: 'djy_1',
  public_id: 'djy_1',
  name: '蓝湖科技-120人-订阅3年',
  status: 'ACTIVE',
  current_board_stage: 'contract_processing',
  current_board_stage_label: '签约中',
  cumulative_progress_percent: 40,
  amount: 486000,
  purchase_type: 'NEW',
  started_at: null,
  closed_at: null,
  last_event_at: null,
  primary_opportunity: null,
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
  ...overrides,
})

// 说明文字默认收在悬停卡里；这里让它直接渲染，便于断言文案与触发器。
const HoverInfoStub = defineComponent({
  name: 'HoverInfo',
  setup(_, { slots }) {
    return (): VNode => h('div', [slots['trigger']?.(), slots['default']?.()])
  },
}) as Component

const mountPanel = (journeys: BusinessJourneyListItem[]): VueWrapper => mount(TradePartyDealJourneysPanel, {
  props: { journeys },
  global: { stubs: { HoverInfo: HoverInfoStub } },
})

describe('TradePartyDealJourneysPanel', () => {
  it('标题旁有问号说明，每行写明旅程、金额、阶段，并说明替哪个客户签约', () => {
    const lost = makeJourney({
      id: 'djy_2',
      public_id: 'djy_2',
      name: '星河零售-80人-订阅1年',
      current_board_stage: 'lost',
      current_board_stage_label: '已输单',
      amount: 96000,
      purchase_type: 'RENEWAL',
      customer_id: 'cus_xinghe',
      customer_name: '星河零售',
    })
    const wrapper = mountPanel([makeJourney(), lost])

    expect(wrapper.get('h3').text()).toContain('替其他客户签约的业务旅程')
    const help = wrapper.find('button[aria-label="替其他客户签约的业务旅程说明"]')
    expect(help.exists()).toBe(true)
    expect(wrapper.text()).toContain('合同跟这家客户签、款由它付、发票开给它（商机里的「交易主体」）。旅程属于对应客户，这里只读，不能新建、复制或推进。')

    const rows = wrapper.findAll('[role="list"] [role="button"]')
    expect(rows).toHaveLength(2)
    expect(rows[0]?.text()).toContain('蓝湖科技-120人-订阅3年')
    expect(rows[0]?.text()).toContain('签约中 · 替蓝湖科技签约，款由它付')
    expect(rows[0]?.text()).toContain('¥486,000.00')
    expect(rows[1]?.text()).toContain('星河零售-80人-订阅1年')
    expect(rows[1]?.text()).toContain('已输单 · 替星河零售签约，款由它付')
    expect(rows[1]?.text()).toContain('¥96,000.00')
  })

  it('只读：除问号外没有任何按钮，也没有新建商机和复制', () => {
    const wrapper = mountPanel([makeJourney()])

    // 唯一的按钮是问号触发器（只有图标，没有文字）；说明文字本身含「新建、复制」，所以按按钮断言。
    expect(wrapper.findAll('button').map(button => button.text())).toEqual([''])
    expect(wrapper.find('[data-testid="copy-customer-journey-opportunity"]').exists()).toBe(false)
  })

  it('点击或按 Enter 点行时把这条旅程交给客户详情打开', async () => {
    const journey = makeJourney()
    const wrapper = mountPanel([journey])
    const row = wrapper.find('[role="list"] [role="button"]')
    if (row === undefined) throw new Error('Expected a journey row')

    expect(row.attributes('tabindex')).toBe('0')
    await row.trigger('click')
    expect(wrapper.emitted('view')).toEqual([[journey]])

    await row.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('view')).toEqual([[journey], [journey]])
  })

  it('没有旅程时写「还没有业务旅程」，不回落到「暂无数据」', () => {
    const wrapper = mountPanel([])

    expect(wrapper.get('[role="status"]').text()).toBe('还没有业务旅程')
    expect(wrapper.text()).not.toContain('暂无数据')
  })

  it('shows the three journey metrics from the server row, dashes without permission, nothing without data', async () => {
    const priced = makeJourney({
      contract_amount: 548000,
      payment_remaining_amount: 192000,
      payment_progress: 65,
      hidden_metrics: [],
      contract_summary: { count: 1, signed_count: 1, amount: 548000 },
      payment_summary: { plan_count: 2, record_count: 1, planned_amount: 548000, paid_amount: 356000, remaining_amount: 192000 },
    })
    const hidden = makeJourney({
      contract_summary: { count: 0, signed_count: 0, amount: 0 },
      payment_summary: { plan_count: 2, record_count: 0, planned_amount: 100000, paid_amount: 0, remaining_amount: 100000 }
    })
    const wrapper = mountPanel([priced, hidden, makeJourney()])
    await wrapper.get('[data-testid="detail-more-bar"]').trigger('click')
    expect(wrapper.findAll('[role="list"] [role="button"]')).toHaveLength(3)
    const lines = wrapper.findAll('[data-testid="trade-journey-metrics"]').map((node) => node.text().replace(/\s+/g, ' '))

    expect(lines[0]).toBe('合同 ¥548,000.00 · 待回款 ¥192,000.00 · 回款进度 65%')
    // 没有查看权限：三个数都显示「-」，与「没有数据」同一种写法，不泄露也不报错。
    expect(lines[1]).toBe('合同 - · 待回款 - · 回款进度 -')
    // 既没有合同也没有回款计划：整行不出现，不摆三个「-」（与看板卡片、手机区块同一规则）。
    expect(lines).toHaveLength(2)
  })
})
