import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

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

import type { AgentUIBlock, AgentUIEnvelope } from '@/schemas/agent-contracts'
import type { ChartBlock, ProvenanceMetadata } from '@/types/agentUi'

import AgentUIAnalysisContextBar from '../AgentUIAnalysisContextBar.vue'
import AgentUIChartBlock from '../AgentUIChartBlock.vue'
import AgentUIMessage from '../AgentUIMessage.vue'
import AgentUIMetricGroupBlock from '../AgentUIMetricGroupBlock.vue'
import AgentUIProvenanceBar from '../AgentUIProvenanceBar.vue'
import AgentUITableBlock from '../AgentUITableBlock.vue'

const makeProvenance = (overrides: Partial<ProvenanceMetadata> = {}): ProvenanceMetadata => ({
  metric_definition: '按合同签署日期统计签约总额',
  time_window: {
    start: '2026-07-01',
    end: '2026-09-30',
    label: '2026 Q3',
    grain: 'quarter',
  },
  scope_label: '华东大区',
  scope_clipped: false,
  scope_clip_reason: null,
  verify_route: {
    name: 'Contracts',
    query: { signed_from: '2026-07-01', signed_to: '2026-09-30' },
  },
  ...overrides,
})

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

describe('AgentUIProvenanceBar', () => {
  it('renders metric definition, time window, scope pill, and emits verify-route', async () => {
    const provenance = makeProvenance()
    const wrapper = mount(AgentUIProvenanceBar, { props: { provenance } })

    expect(wrapper.get('[data-provenance-definition]').text()).toContain('按合同签署日期统计签约总额')
    expect(wrapper.get('[data-provenance-window]').text()).toBe('2026 Q3')
    expect(wrapper.get('[data-provenance-scope]').attributes('data-scope-clipped')).toBe('false')

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(wrapper.emitted('verify-route')).toEqual([[provenance.verify_route]])
  })

  it('highlights clipped scope with warning state and reason tooltip', () => {
    const provenance = makeProvenance({
      scope_label: '已按权限收敛至个人数据',
      scope_clipped: true,
      scope_clip_reason: '当前角色仅可查看本人负责的合同',
    })
    const wrapper = mount(AgentUIProvenanceBar, { props: { provenance } })

    const scope = wrapper.get('[data-provenance-scope]')
    expect(scope.attributes('data-scope-clipped')).toBe('true')
    expect(scope.attributes('title')).toContain('当前角色仅可查看本人负责的合同')
  })
})

describe('AgentUIAnalysisContextBar', () => {
  it('distinguishes inherited vs current chips', () => {
    const wrapper = mount(AgentUIAnalysisContextBar, {
      props: {
        subject: '合同签约',
        items: [
          { target: 'time_window', key: 'period', label: '时间', display: '本季度', origin: 'inherited' },
          { target: 'filter', key: 'region', label: '区域', display: '华东', origin: 'current' },
        ],
      },
    })

    expect(wrapper.text()).toContain('已沿用上轮筛选：')
    const chips = wrapper.findAll('[data-analysis-context-chip]')
    expect(chips).toHaveLength(2)
    expect(chips[0]?.attributes('data-origin')).toBe('inherited')
    expect(chips[1]?.attributes('data-origin')).toBe('current')
  })
})

describe('AgentUIChartBlock', () => {
  it('renders bar chart with legend, drilldown chips, and provenance', async () => {
    const block: ChartBlock = {
      id: 'b_chart_bar',
      type: 'chart',
      chart_type: 'bar',
      title: '各负责人签约额对比',
      unit: '元',
      categories: [
        { key: 'u_1', label: '张明', drilldown_action_id: 'refine_u_1' },
        { key: 'u_2', label: '李华', drilldown_action_id: 'refine_u_2' },
      ],
      series: [
        {
          key: 'current',
          label: '本季度',
          role: 'primary',
          values: [
            { kind: 'money', value: 120000, display: '¥120,000' },
            { kind: 'money', value: 85000, display: '¥85,000' },
          ],
        },
        {
          key: 'previous',
          label: '上季度',
          role: 'comparison',
          comparison_kind: 'previous_period',
          values: [
            { kind: 'money', value: 100000, display: '¥100,000' },
            { kind: 'money', value: 90000, display: '¥90,000' },
          ],
        },
      ],
      provenance: makeProvenance(),
      drilldown_action_template: { label: '按负责人下钻', dimension: 'owner' },
    }

    const wrapper = mount(AgentUIChartBlock, {
      props: { block },
      global: { stubs: chartGlobalStubs },
    })

    expect(wrapper.get('[data-chart-title]').text()).toBe('各负责人签约额对比')
    expect(wrapper.get('[data-chart-unit]').text()).toContain('元')
    expect(wrapper.get('[data-chart-legend]').text()).toContain('上季度')

    await wrapper.get('[data-chart-drilldown-key="u_1"]').trigger('click')
    expect(wrapper.emitted('action')).toEqual([['refine_u_1']])

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(wrapper.emitted('verify-route')).toEqual([[block.provenance.verify_route]])
  })

  it('renders single-point line chart state cleanly', () => {
    const block: ChartBlock = {
      id: 'b_chart_line',
      type: 'chart',
      chart_type: 'line',
      title: '月度签约趋势',
      points: [{ key: '2026-09-01', label: '2026-09' }],
      series: [{
        key: 'amount',
        label: '签约额',
        role: 'primary',
        values: [{ kind: 'money', value: 50000, display: '¥50,000' }],
      }],
      provenance: makeProvenance(),
    }

    const wrapper = mount(AgentUIChartBlock, {
      props: { block },
      global: { stubs: chartGlobalStubs },
    })

    expect(wrapper.get('[data-chart-single-point]').text()).toContain('仅包含 1 个数据点')
  })

  it('renders donut and funnel charts with drilldown actions', async () => {
    const donutBlock: ChartBlock = {
      id: 'b_chart_donut',
      type: 'chart',
      chart_type: 'donut',
      title: '客户行业占比',
      categories: [
        { key: 'saas', label: 'SaaS', drilldown_action_id: 'refine_saas' },
        { key: 'mfg', label: '制造' },
      ],
      series: [{
        key: 'count',
        label: '客户数',
        role: 'primary',
        values: [
          { kind: 'number', value: 30, display: '30 家' },
          { kind: 'number', value: 10, display: '10 家' },
        ],
      }],
      provenance: makeProvenance(),
    }
    const donutWrapper = mount(AgentUIChartBlock, {
      props: { block: donutBlock },
      global: { stubs: chartGlobalStubs },
    })
    expect(donutWrapper.get('[data-chart-donut-list]').text()).toContain('75%')
    await donutWrapper.get('[data-chart-drilldown-key="saas"]').trigger('click')
    expect(donutWrapper.emitted('action')).toEqual([['refine_saas']])

    const funnelBlock: ChartBlock = {
      id: 'b_chart_funnel',
      type: 'chart',
      chart_type: 'funnel',
      title: '商机阶段漏斗',
      categories: [
        { key: 's1', label: '初步接洽', drilldown_action_id: 'refine_s1' },
        { key: 's2', label: '方案报价' },
      ],
      series: [{
        key: 'opps',
        label: '商机数',
        role: 'primary',
        values: [
          { kind: 'number', value: 20, display: '20 个' },
          { kind: 'number', value: 10, display: '10 个' },
        ],
      }],
      provenance: makeProvenance(),
    }
    const funnelWrapper = mount(AgentUIChartBlock, {
      props: { block: funnelBlock },
      global: { stubs: chartGlobalStubs },
    })
    expect(funnelWrapper.get('[data-chart-funnel-list]').text()).toContain('较上阶 50%')
    await funnelWrapper.get('[data-chart-drilldown-key="s1"]').trigger('click')
    expect(funnelWrapper.emitted('action')).toEqual([['refine_s1']])
  })

  it('renders empty state when all values are null', () => {
    const block: ChartBlock = {
      id: 'b_chart_empty',
      type: 'chart',
      chart_type: 'bar',
      title: '空数据图表',
      categories: [{ key: 'k1', label: '华北' }],
      series: [{
        key: 'amount',
        label: '签约额',
        role: 'primary',
        values: [{ kind: 'money', value: null, display: null }],
      }],
      provenance: makeProvenance(),
    }
    const wrapper = mount(AgentUIChartBlock, {
      props: { block },
      global: { stubs: chartGlobalStubs },
    })
    expect(wrapper.find('[data-chart-empty]').exists()).toBe(true)
  })
})

describe('AgentUIMetricGroupBlock', () => {
  it('colors positive/negative deltas semantically and renders provenance bar', async () => {
    const provenance = makeProvenance()
    const block: Extract<AgentUIBlock, { type: 'metric_group' }> = {
      id: 'b_metrics',
      type: 'metric_group',
      metrics: [
        {
          key: 'revenue',
          label: '签约总额',
          value: { kind: 'money', value: 240000, display: '¥240,000' },
          change: { kind: 'number', value: 15.2, display: '+15.2%' },
        },
        {
          key: 'churn',
          label: '回款率',
          value: { kind: 'number', value: 78, display: '78%' },
          change: { kind: 'number', value: -4.1, display: '-4.1%' },
        },
      ],
      provenance,
    }

    const wrapper = mount(AgentUIMetricGroupBlock, { props: { block } })
    const changes = wrapper.findAll('[data-metric-change]')
    expect(changes[0]?.classes()).toContain('text-tone-success')
    expect(changes[1]?.classes()).toContain('text-tone-danger')

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(wrapper.emitted('verify-route')).toEqual([[provenance.verify_route]])
  })
})

describe('AgentUITableBlock', () => {
  it('renders clickable links only for openable cell entity_ref and shows provenance bar', async () => {
    const customerRef = {
      ref_id: 'ref_cus_1',
      resource: 'customer' as const,
      public_id: `cus_${'a'.repeat(32)}`,
      display_name: '星辰科技',
      result_set_id: null,
    }
    const paymentRef = {
      ref_id: 'ref_pay_1',
      resource: 'payment' as const,
      public_id: 'pay_1',
      display_name: '回款 #1',
      result_set_id: null,
    }
    const provenance = makeProvenance()
    const block: Extract<AgentUIBlock, { type: 'table' }> = {
      id: 'b_table',
      type: 'table',
      caption: '重点客户回款明细',
      columns: [
        { key: 'customer', label: '客户', align: 'left' },
        { key: 'payment', label: '回款记录', align: 'left' },
      ],
      rows: [{
        id: 'row_1',
        cells: [
          { column_key: 'customer', value: { kind: 'text', value: '星辰科技', display: '星辰科技' }, entity_ref: customerRef },
          { column_key: 'payment', value: { kind: 'text', value: '回款 #1', display: '回款 #1' }, entity_ref: paymentRef },
        ],
      }],
      provenance,
    }

    const wrapper = mount(AgentUITableBlock, { props: { block } })
    const links = wrapper.findAll('[data-table-entity-link]')
    expect(links).toHaveLength(1)
    expect(links[0]?.text()).toBe('星辰科技')

    await links[0]?.trigger('click')
    expect(wrapper.emitted('open-entity')).toEqual([[customerRef]])

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(wrapper.emitted('verify-route')).toEqual([[provenance.verify_route]])
  })
})

describe('AgentUIMessage BI envelope', () => {
  it('renders analysis_context, chart, suggested refinement actions, and forwards events', async () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 101,
      turn_id: 'acm_bi_1:reply',
      role: 'assistant',
      state: 'final',
      blocks: [
        {
          id: 'b_ctx',
          type: 'analysis_context',
          context_id: 'ctx_1',
          subject: '合同签约',
          items: [{ target: 'time_window', key: 'period', label: '时间', display: '2026 Q3', origin: 'current' }],
        },
        {
          id: 'b_chart',
          type: 'chart',
          chart_type: 'bar',
          title: '区域签约额',
          categories: [{ key: 'east', label: '华东', drilldown_action_id: 'refine_east' }],
          series: [{
            key: 'amount',
            label: '签约额',
            role: 'primary',
            values: [{ kind: 'money', value: 180000, display: '¥180,000' }],
          }],
          provenance: makeProvenance(),
        },
      ],
      suggested_actions: [{
        type: 'query_refinement',
        action_id: 'refine_by_owner',
        label: '按负责人拆分',
      }],
      metadata: {
        display: 'MESSAGE',
        route: 'WORKFLOW',
        accessibility_label: '区域签约额图表',
      },
    }

    const wrapper = mount(AgentUIMessage, {
      props: { message },
      global: { stubs: chartGlobalStubs },
    })

    expect(wrapper.find('[data-agent-ui-analysis-context]').exists()).toBe(true)
    expect(wrapper.find('[data-agent-ui-chart="bar"]').exists()).toBe(true)

    await wrapper.get('[data-chart-drilldown-key="east"]').trigger('click')
    const refinementBtn = wrapper.findAll('button').find((button) => button.text() === '按负责人拆分')
    expect(refinementBtn).toBeDefined()
    await refinementBtn?.trigger('click')

    expect(wrapper.emitted('action')).toEqual([['refine_east'], ['refine_by_owner']])

    await wrapper.get('[data-provenance-verify]').trigger('click')
    expect(wrapper.emitted('verify-route')).toHaveLength(1)
  })

  it('renders a clarification card without prior-round chips and with the server hint', () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 102,
      turn_id: 'acm_bi_2:reply',
      role: 'assistant',
      state: 'final',
      blocks: [{
        id: 'b_interaction_1',
        type: 'interaction',
        interaction_id: 'clarify_1',
        interaction_type: 'choice',
        business_action: 'bi_clarify',
        state: 'ACTIVE',
        prompt: '「业绩」有3种统计口径，请选择',
        hint: '单选，点击即查。时间范围 2026-12-01~12-15；上一轮的筛选条件不会带入本次查询。',
        selection_mode: 'single',
        min_selections: 1,
        max_selections: 1,
        submit_on_select: true,
        submit_action_id: 'clarify_1',
        fields: [],
        facts: [],
        disposition_items: [],
        allow_cancel: false,
        submit_label: '提交',
        options: [
          { value: 'signed_amount', label: '有效合同签约额', description: '已签约合同金额合计', disabled: false },
          { value: 'paid_amount', label: '已确认回款额', description: '已确认回款金额合计', disabled: false },
        ],
      }],
      suggested_actions: [],
      metadata: {
        display: 'MESSAGE',
        route: 'CLARIFY',
        accessibility_label: '「业绩」有3种统计口径，请选择',
      },
    }

    const wrapper = mount(AgentUIMessage, { props: { message } })
    expect(wrapper.find('[data-agent-ui-analysis-context]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('已沿用上轮筛选')
    expect(wrapper.get('[data-agent-ui-choice-hint]').text()).toBe(
      '单选，点击即查。时间范围 2026-12-01~12-15；上一轮的筛选条件不会带入本次查询。',
    )
    const radios = wrapper.findAll('[role="radio"]')
    expect(radios.map((radio) => radio.attributes('aria-label'))).toEqual(['有效合同签约额', '已确认回款额'])
  })

  it('renders an unanswered notice after the answered result with its named title', () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 103,
      turn_id: 'acm_bi_3:reply',
      role: 'assistant',
      state: 'final',
      blocks: [
        {
          id: 'b_metric_group_1',
          type: 'metric_group',
          metrics: [{
            key: 'contract_total_amount',
            label: '合同金额',
            value: { kind: 'money', value: 8624000, display: '¥862.4万' },
          }],
        },
        {
          id: 'b_notice_bi_unanswered_1',
          type: 'notice',
          tone: 'warning',
          title: '没有回答：客户健康度分数',
          text: '没有登记这个指标。',
        },
      ],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '合同金额' },
    }

    const wrapper = mount(AgentUIMessage, { props: { message } })
    const html = wrapper.html()
    expect(html.indexOf('合同金额')).toBeLessThan(html.indexOf('没有回答：客户健康度分数'))
    expect(wrapper.get('[data-agent-ui-notice="titled"]').attributes('aria-label')).toBe('没有回答：客户健康度分数')
    expect(wrapper.text()).toContain('没有登记这个指标。')
  })

  it('renders server-issued follow-ups under the answer status and forwards their action id', async () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 104,
      turn_id: 'acm_bi_4:reply',
      role: 'assistant',
      state: 'final',
      blocks: [
        {
          id: 'b_metric_group_1',
          type: 'metric_group',
          metrics: [{ key: 'contract_total_amount', label: '合同金额', value: { kind: 'money', value: 8624000, display: '¥862.4万' } }],
        },
        {
          id: 'b_notice_bi_status_1',
          type: 'notice',
          tone: 'info',
          title: '已回答 1 项，1 项没有回答',
          text: '没有回答的是「客户健康度分数」，原因见下方。',
        },
        {
          id: 'b_notice_bi_unanswered_1',
          type: 'notice',
          tone: 'warning',
          title: '没有回答：客户健康度分数',
          text: '没有登记「客户健康度分数」这个指标或它的计算规则，所以没有给出数字。',
          actions: [
            { type: 'query_refinement', action_id: 'ref_status', label: '客户状态分布' },
            { type: 'query_refinement', action_id: 'ref_paid', label: '已确认回款额' },
          ],
        },
      ],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '已回答 1 项，1 项没有回答' },
    }

    const wrapper = mount(AgentUIMessage, { props: { message } })
    const html = wrapper.html()
    // Status first, then the answered metric, then the unanswered item with its way forward.
    expect(html.indexOf('已回答 1 项')).toBeLessThan(html.indexOf('合同金额'))
    expect(html.indexOf('合同金额')).toBeLessThan(html.indexOf('没有回答：客户健康度分数'))
    const followUps = wrapper.get('[data-agent-ui-notice-actions]')
    expect(followUps.text()).toContain('可以改问：')
    const buttons = followUps.findAll('button').map((button) => button.text())
    expect(buttons).toEqual(['客户状态分布', '已确认回款额'])
    await followUps.findAll('button')[1]?.trigger('click')
    expect(wrapper.emitted('action')).toEqual([['ref_paid']])
  })

  it('disables notice follow-ups with the rest of the message', () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 105,
      turn_id: 'acm_bi_5:reply',
      role: 'assistant',
      state: 'final',
      blocks: [{
        id: 'b_notice_bi_status_1',
        type: 'notice',
        tone: 'warning',
        title: '这项没有回答：大合同金额占比',
        text: '没有登记「大合同金额占比」这个指标或它的计算规则，所以没有给出数字。',
        actions: [{ type: 'query_refinement', action_id: 'ref_band', label: '合同金额按合同金额段' }],
      }],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'QUERY', accessibility_label: '这项没有回答：大合同金额占比' },
    }
    const wrapper = mount(AgentUIMessage, { props: { message, disabled: true } })
    expect(wrapper.get('[data-agent-ui-notice-actions] button').attributes('disabled')).toBeDefined()
  })

  it('folds an expired clarify card into a read-only line that says what to do next', () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 106,
      turn_id: 'acm_bi_6:reply',
      role: 'assistant',
      state: 'final',
      blocks: [{
        id: 'b_interaction_1',
        type: 'interaction',
        interaction_id: 'clarify_9',
        interaction_type: 'choice',
        business_action: 'bi_clarify',
        state: 'EXPIRED',
        prompt: '「业绩」有 3 种统计口径，请选择',
        submit_action_id: null,
        selection_mode: 'single',
        min_selections: 1,
        max_selections: 1,
        fields: [],
        facts: [],
        disposition_items: [],
        allow_cancel: false,
        submit_label: '提交',
        options: [{ value: 'signed_amount', label: '有效合同签约额', disabled: true }],
      }],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'CLARIFY', accessibility_label: '「业绩」有 3 种统计口径，请选择' },
    }
    const wrapper = mount(AgentUIMessage, { props: { message } })
    expect(wrapper.find('[role="radio"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('「业绩」有 3 种统计口径，请选择 · 请重新说明口径')
    expect(wrapper.text()).toContain('已过期')
  })

  it('folds a selected clarify card into a read-only line naming the chosen option', () => {
    const message: AgentUIEnvelope = {
      schema_version: 'crm.agent.ui.v1',
      message_id: 107,
      turn_id: 'acm_bi_7:reply',
      role: 'assistant',
      state: 'final',
      blocks: [{
        id: 'b_interaction_1',
        type: 'interaction',
        interaction_id: 'clarify_10',
        interaction_type: 'choice',
        business_action: 'bi_clarify',
        state: 'SUBMITTED',
        prompt: '「业绩」有 3 种统计口径，请选择',
        submit_action_id: null,
        selection_mode: 'single',
        min_selections: 1,
        max_selections: 1,
        fields: [],
        facts: [],
        disposition_items: [],
        allow_cancel: false,
        submit_label: '提交',
        submitted_values: { choice: 'confirmed_payment_amount' },
        options: [
          { value: 'contract_signed_amount', label: '有效合同签约额', disabled: false },
          { value: 'confirmed_payment_amount', label: '已确认回款额', disabled: false },
        ],
      }],
      suggested_actions: [],
      metadata: { display: 'MESSAGE', route: 'CLARIFY', accessibility_label: '「业绩」有 3 种统计口径，请选择' },
    }
    const wrapper = mount(AgentUIMessage, { props: { message } })
    expect(wrapper.find('[role="radio"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('「业绩」有 3 种统计口径，请选择 · 已选「已确认回款额」')
    expect(wrapper.text()).toContain('已处理')
  })
})
