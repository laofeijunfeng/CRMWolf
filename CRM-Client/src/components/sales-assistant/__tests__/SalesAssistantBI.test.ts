import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type * as VueRouterModule from 'vue-router'
import type * as AssistantApiModule from '@/api/assistant'
import type { AgentUIEnvelope } from '@/schemas/agent-contracts'
import type { ConversationView } from '@/schemas/assistant-contracts'

const openConversation = vi.hoisted(() => vi.fn())
const getConversation = vi.hoisted(() => vi.fn())
const conversationRefinement = vi.hoisted(() => vi.fn())
const conversationClarification = vi.hoisted(() => vi.fn())
const routerPush = vi.hoisted(() => vi.fn())
const routerHasRoute = vi.hoisted(() => vi.fn(() => true))

vi.mock('@unovis/ts', () => ({
  CurveType: { MonotoneX: 'monotoneX' },
  Donut: { selectors: { segment: 'segment' } },
  GroupedBar: { selectors: { bar: 'bar' } },
  StackedBar: { selectors: { bar: 'stacked-bar' } },
  Scatter: { selectors: { point: 'point' } },
}))

vi.mock('@unovis/vue', () => Object.fromEntries(
  ['VisArea', 'VisAxis', 'VisCrosshair', 'VisDonut', 'VisGroupedBar', 'VisLine', 'VisScatter', 'VisSingleContainer', 'VisStackedBar', 'VisTooltip', 'VisXYContainer'].map((name) => [
    name,
    { template: `<div data-stub="${name}"><slot /></div>` },
  ]),
))

vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof VueRouterModule>()),
  useRouter: (): { push: typeof routerPush; hasRoute: typeof routerHasRoute } => ({
    push: routerPush,
    hasRoute: routerHasRoute,
  }),
}))

vi.mock('@/api/assistant', async (importOriginal) => ({
  ...(await importOriginal<typeof AssistantApiModule>()),
  assistantApi: {
    openConversation,
    getConversation,
    conversationRefinement,
    conversationClarification,
    retryConversationEntry: vi.fn(),
  },
  submitInputStream: vi.fn(),
}))

import SalesAssistantChat from '../SalesAssistantChat.vue'

const chartGlobalStubs = {
  VisXYContainer: { template: '<div data-stub="vis-xy"><slot /></div>' },
  VisSingleContainer: { template: '<div data-stub="vis-single"><slot /></div>' },
  VisGroupedBar: { template: '<div data-stub="vis-bar" />' },
  VisStackedBar: { template: '<div data-stub="vis-stacked-bar" />' },
  VisLine: { template: '<div data-stub="vis-line" />' },
  VisArea: { template: '<div data-stub="vis-area" />' },
  VisScatter: { template: '<div data-stub="vis-scatter" />' },
  VisDonut: { template: '<div data-stub="vis-donut" />' },
  VisAxis: { template: '<div data-stub="vis-axis" />' },
  ChartTooltip: { template: '<div data-stub="chart-tooltip" />' },
  ChartCrosshair: { template: '<div data-stub="chart-crosshair" />' },
}

const makeView = (ui: AgentUIEnvelope): ConversationView => ({
  public_id: 'asc_bi_1',
  version: 5,
  focused_task: null,
  pending_choice: null,
  has_pending_request: false,
  older_cursor: null,
  messages: [
    {
      id: 'acm_1:user',
      role: 'user',
      text: '看看本季度合同签约额',
      at: '2026-10-29T01:00:00',
      task: null,
      boundary: null,
      outcome: null,
      ui: null,
    },
    {
      id: 'acm_1:reply',
      role: 'assistant',
      text: '已生成签约额分析。',
      at: '2026-10-29T01:00:01',
      task: null,
      boundary: null,
      outcome: null,
      ui,
    },
  ],
})

const makeBiChartEnvelope = (): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1',
  message_id: 21,
  turn_id: 'acm_1:reply',
  role: 'assistant',
  state: 'final',
  blocks: [
    {
      id: 'b_ctx_1',
      type: 'analysis_context',
      context_id: 'ctx_bi_1',
      subject: '合同签约',
      items: [{ target: 'time_window', key: 'period', label: '时间', display: '2026 Q3', origin: 'current' }],
    },
    {
      id: 'b_chart_1',
      type: 'chart',
      chart_type: 'bar',
      title: '各负责人签约额',
      categories: [{ key: 'u_1', label: '张明', drilldown_action_id: 'refine_owner_u1' }],
      series: [{
        key: 'amount',
        label: '签约额',
        role: 'primary',
        values: [{ kind: 'money', value: 120000, display: '¥120,000' }],
      }],
      provenance: {
        metric_definition: '按合同签署日期统计签约额',
        time_window: { start: '2026-07-01', end: '2026-09-30', label: '2026 Q3', grain: 'quarter' },
        scope_label: '全部团队',
        scope_clipped: false,
        scope_clip_reason: null,
        verify_route: { name: 'Contracts', query: { signed_from: '2026-07-01' } },
      },
    },
  ],
  suggested_actions: [{
    type: 'query_refinement',
    action_id: 'refine_compare_q2',
    label: '环比上季度',
  }],
  metadata: { display: 'MESSAGE', route: 'WORKFLOW', accessibility_label: '签约额图表' },
})

const makeBiClarifyEnvelope = (): AgentUIEnvelope => ({
  schema_version: 'crm.agent.ui.v1',
  message_id: 22,
  turn_id: 'acm_1:reply',
  role: 'assistant',
  state: 'final',
  blocks: [{
    id: 'b_interaction_1',
    type: 'interaction',
    interaction_id: 'clarify_metric_01',
    interaction_type: 'choice',
    business_action: 'bi_clarify',
    state: 'ACTIVE',
    prompt: '您想按哪个金额口径统计？',
    hint: '请选择统计口径',
    selection_mode: 'single',
    min_selections: 1,
    max_selections: 1,
    submit_on_select: true,
    submit_action_id: 'clarify_metric_01',
    fields: [],
    disposition_items: [],
    facts: [],
    allow_cancel: false,
    submit_label: '确认',
    options: [
      { value: 'signed_amount', label: '合同签约额', disabled: false },
      { value: 'paid_amount', label: '实际回款额', disabled: false },
    ],
  }],
  suggested_actions: [],
  metadata: { display: 'MESSAGE', route: 'WORKFLOW', accessibility_label: '请选择统计口径' },
})

describe('SalesAssistantChat BI interactions', () => {
  beforeEach(() => {
    openConversation.mockReset()
    getConversation.mockReset()
    conversationRefinement.mockReset()
    conversationClarification.mockReset()
    routerPush.mockReset()
    routerHasRoute.mockReturnValue(true)
  })

  it('dispatches query_refinement, chart drilldown, and verify_route navigation', async () => {
    const initial = makeView(makeBiChartEnvelope())
    openConversation.mockResolvedValue(initial)
    conversationRefinement.mockResolvedValue({
      conversation: { ...initial, version: 6 },
      submission: null,
    })

    const wrapper = mount(SalesAssistantChat, {
      global: { stubs: chartGlobalStubs },
    })
    await flushPromises()

    const refinementBtn = wrapper.findAll('button').find((button) => button.text() === '环比上季度')
    expect(refinementBtn).toBeDefined()
    await refinementBtn?.trigger('click')
    await flushPromises()

    expect(conversationRefinement).toHaveBeenCalledTimes(1)
    expect(conversationRefinement).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_bi_1', action_id: 'refine_compare_q2',
      expected_version: 5,
    }))

    await wrapper.get('[data-chart-drilldown-key="u_1"]').trigger('click')
    await flushPromises()

    expect(conversationRefinement).toHaveBeenCalledTimes(2)
    expect(conversationRefinement).toHaveBeenLastCalledWith(expect.objectContaining({
      conversation_id: 'asc_bi_1', action_id: 'refine_owner_u1',
      expected_version: 6,
    }))

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(routerPush).toHaveBeenCalledWith({
      name: 'Contracts',
      query: { signed_from: '2026-07-01' },
    })
  })

  it('dispatches bi_clarify choice to conversationClarification', async () => {
    const initial = makeView(makeBiClarifyEnvelope())
    openConversation.mockResolvedValue(initial)
    conversationClarification.mockResolvedValue({
      conversation: { ...initial, version: 6 },
      submission: null,
    })

    const wrapper = mount(SalesAssistantChat, {
      global: { stubs: chartGlobalStubs },
    })
    await flushPromises()

    const choiceBtn = wrapper.findAll('button').find((button) => button.text().includes('实际回款额'))
    expect(choiceBtn).toBeDefined()
    await choiceBtn?.trigger('click')
    await flushPromises()

    expect(conversationClarification).toHaveBeenCalledTimes(1)
    expect(conversationClarification).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_bi_1', submit_action_id: 'clarify_metric_01',
      value: 'paid_amount',
      expected_version: 5,
    }))
  })

  it('marks a clarify card expired on ACTION_EXPIRED without the generic session banner', async () => {
    const initial = makeView(makeBiClarifyEnvelope())
    openConversation.mockResolvedValue(initial)
    // What the server projects after the refresh: the card is history, no longer a choice.
    const refreshed = makeBiClarifyEnvelope()
    const card = refreshed.blocks[0]
    if (card === undefined || card.type !== 'interaction') throw new Error('fixture must hold the clarify card')
    const expiredCard = {
      ...card, state: 'EXPIRED' as const, submit_action_id: null, submit_on_select: false,
      options: card.options.map((option) => ({ ...option, disabled: true })),
    }
    getConversation.mockResolvedValue({
      ...initial, version: 6,
      messages: [initial.messages[0], { ...initial.messages[1], ui: { ...refreshed, blocks: [expiredCard] } }],
    })
    conversationClarification.mockRejectedValue(Object.assign(new Error('conflict'), {
      isAxiosError: true,
      response: { status: 409, data: { detail: { code: 'ACTION_EXPIRED', message: '该口径选择已过期，请重新提问。' } } },
    }))

    const wrapper = mount(SalesAssistantChat, { global: { stubs: chartGlobalStubs } })
    await flushPromises()

    const choiceBtn = wrapper.findAll('button').find((button) => button.text().includes('实际回款额'))
    expect(choiceBtn).toBeDefined()
    await choiceBtn?.trigger('click')
    await flushPromises()

    expect(conversationClarification).toHaveBeenCalledTimes(1)
    const text = wrapper.text()
    expect(text).toContain('请重新说明口径')
    expect(text).toContain('已过期')
    expect(text).not.toContain('会话已更新')
  })

  it('runs a notice follow-up through conversationRefinement', async () => {
    const followUpEnvelope: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 23,
      turn_id: 'acm_1:reply',
      role: 'assistant',
      state: 'final',
      blocks: [{
        id: 'b_notice_bi_status_1',
        type: 'notice',
        tone: 'warning',
        title: '这项没有回答：大合同金额占比',
        text: '没有登记「大合同金额占比」这个指标或它的计算规则，所以没有给出数字。',
        actions: [{
          type: 'query_refinement',
          action_id: 'ref_follow_1',
          label: '合同金额按合同金额段',
          refinement_patch: { ops: [{ op: 'set', target: 'metric', key: 'contract_total_amount', display: '合同金额按合同金额段' }] },
        }],
      }],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '这项没有回答：大合同金额占比' },
    }
    const initial = makeView(followUpEnvelope)
    openConversation.mockResolvedValue(initial)
    conversationRefinement.mockResolvedValue({ conversation: { ...initial, version: 6 }, submission: null })

    const wrapper = mount(SalesAssistantChat, { global: { stubs: chartGlobalStubs } })
    await flushPromises()

    expect(wrapper.text()).toContain('可以改问：')
    const followUpBtn = wrapper.findAll('button').find((button) => button.text() === '合同金额按合同金额段')
    expect(followUpBtn).toBeDefined()
    await followUpBtn?.trigger('click')
    await flushPromises()

    expect(conversationRefinement).toHaveBeenCalledTimes(1)
    expect(conversationRefinement).toHaveBeenCalledWith(expect.objectContaining({
      conversation_id: 'asc_bi_1', action_id: 'ref_follow_1',
      expected_version: 5,
    }))
  })
})
