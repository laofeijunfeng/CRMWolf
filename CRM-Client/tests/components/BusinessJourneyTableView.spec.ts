import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

vi.stubGlobal('matchMedia', (query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  addListener: vi.fn(),
  removeListener: vi.fn(),
  dispatchEvent: vi.fn(() => false),
}))
import BusinessJourneyTableView from '@/components/business-journey/BusinessJourneyTableView.vue'
import { createBusinessJourneyListFields } from '@/components/business-journey/businessJourneyListFields'
import type { BusinessJourneyListItem } from '@/schemas/dealJourney'
import { projectListFieldCatalog } from '@/components/crmwolf/listFieldCatalog'

const journeyFixture: BusinessJourneyListItem = {
  id: 'djy_test',
  public_id: 'djy_test',
  name: '华东续约旅程',
  status: 'ACTIVE',
  current_board_stage: 'active_progress',
  current_board_stage_label: '持续推进',
  cumulative_progress_percent: 75,
  amount: 168000,
  purchase_type: 'RENEWAL',
  started_at: '2026-09-01T00:00:00',
  closed_at: null,
  last_event_at: '2026-09-20T00:00:00',
  primary_opportunity: null,
  customer_id: 'cus_test',
  customer_name: '示例科技',
  owner: { id: '7', name: '王小明', avatar_url: null },
  primary_opportunity_name: '续约商机',
  product_name: 'CRM 企业版',
  created_time: '2026-09-01T00:00:00',
  expected_closing_date: '2026-10-01',
  contract_amount: null,
  payment_remaining_amount: null,
  payment_progress: null,
  hidden_metrics: ['contract', 'payment'],
  contract_summary: { count: 0, signed_count: 0, amount: 0 },
  payment_summary: { plan_count: 0, record_count: 0, planned_amount: 0, paid_amount: 0, remaining_amount: 0 },
}

const mountJourneyTable = (data: BusinessJourneyListItem[]) => mount(
  BusinessJourneyTableView,
  {
    props: {
      fields: createBusinessJourneyListFields([]),
      data,
      total: data.length,
      page: 1,
      pageSize: 20,
      filters: [],
      sorts: [],
      columns: [],
      search: '',
      displayMode: 'table',
    },
  },
)

describe('BusinessJourneyTableView layout', () => {
  it('renders the standard list-page table height', () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        fields: [],
        data: [],
        total: 0,
        page: 1,
        pageSize: 20,
        filters: [],
        sorts: [],
        columns: [],
        search: '',
        displayMode: 'table',
      },
    })

    const card = wrapper.get('.data-table-card')
    const content = wrapper.get('.data-table-content')

    expect((card.element as HTMLElement).style.height).toBe('calc(100vh - 65px)')
    expect(card.classes()).toContain('data-table-card--fill')
    expect(content.classes()).toContain('data-table-content--contained')
  })

  it('renders the journey name as the standard detail link and emits one row click', async () => {
    const wrapper = mountJourneyTable([journeyFixture])
    const link = wrapper.get('[data-testid="business-journey-name-link"]')

    expect(link.text()).toBe(journeyFixture.name)
    expect(link.classes()).toContain('business-journey-name-link')

    await link.trigger('click')

    expect(wrapper.emitted('row-click')).toEqual([[
      {
        customerId: journeyFixture.customer_id,
        journeyPublicId: journeyFixture.public_id,
      },
    ]])
  })

  it('shows the primary opportunity expected closing date instead of the journey start time', () => {
    const wrapper = mountJourneyTable([{
      ...journeyFixture,
      started_at: '2026-09-01T00:00:00',
      expected_closing_date: '2026-10-01',
    }])
    const dateField = createBusinessJourneyListFields([]).find(field => field.key === 'expected_closing_date')

    expect(dateField).toMatchObject({
      label: '预计成交日期',
      type: 'date',
      filter: true,
      sort: true,
    })
    expect(createBusinessJourneyListFields([]).some(field => field.key === 'started_at')).toBe(false)
    expect(wrapper.text()).toContain('预计 2026-10-01')
    expect(wrapper.text()).toContain('2026-10-01')
    expect(wrapper.text()).not.toContain('开始时间')
    expect(wrapper.text()).not.toContain('2026-09-01')
  })

  it('registers progress immediately after stage with cumulative progress range filter only', () => {
    const fields = createBusinessJourneyListFields([])

    expect(fields.map(field => field.key)).toEqual([
      'name',
      'customer_name',
      'current_board_stage',
      'progress',
      'primary_opportunity_name',
      'product_name',
      'amount',
      'contract_amount',
      'payment_remaining_amount',
      'payment_progress',
      'purchase_type',
      'owner_id',
      'last_event_at',
      'expected_closing_date'
    ])

    expect(fields[3]).toMatchObject({
      key: 'progress',
      label: '累计进度',
      type: 'number',
      column: { width: '96px' },
      filter: {
        apiKey: 'cumulative_progress_percent',
        operators: ['between'],
        range: {
          min: 0,
          max: 100,
          step: 1,
          unit: '%',
          ticks: [0, 25, 50, 75, 100]
        }
      },
      sort: false,
      sortDisabledReason: '累计进度由当前有效里程碑即时计算，不支持排序',
      export: false
    })

    const projected = projectListFieldCatalog(fields)
    expect(projected.columns.map(column => column.key)).toContain('progress')
    expect(projected.filterFields.map(field => field.key)).toContain('cumulative_progress_percent')
    expect(projected.sortFields.map(field => field.key)).not.toContain('progress')
    expect(projected.exportFields.map(field => field.fieldKey)).not.toContain('progress')
  })

  it('renders contract amount, remaining amount and payment progress right after the opportunity amount', () => {
    const wrapper = mountJourneyTable([{
      ...journeyFixture,
      contract_amount: 548000,
      payment_remaining_amount: 192000,
      payment_progress: 65,
      hidden_metrics: [],
      contract_summary: { count: 1, signed_count: 1, amount: 548000 },
      payment_summary: { plan_count: 2, record_count: 1, planned_amount: 548000, paid_amount: 356000, remaining_amount: 192000 },
    }])
    const headers = wrapper.findAll('.data-table thead th').map(th => th.text().trim())
    const firstRowCells = wrapper.findAll('.data-table tbody tr')[0].findAll('td').map(td => td.text().trim())
    const cell = (title: string): string | undefined => firstRowCells[headers.indexOf(title)]

    expect(headers.filter(title => ['商机金额', '合同金额', '待回款金额', '回款进度'].includes(title)))
      .toEqual(['商机金额', '合同金额', '待回款金额', '回款进度'])
    expect(cell('商机金额')).toBe('¥168,000.00')
    expect(cell('合同金额')).toBe('¥548,000.00')
    expect(cell('待回款金额')).toBe('¥192,000.00')
    const paymentProgress = wrapper.get('[data-testid="business-journey-payment-progress"]')
    expect(paymentProgress.attributes('aria-label')).toBe('华东续约旅程 回款进度 65%')
    expect(paymentProgress.text()).toBe('65%')

    const mobileMetrics = wrapper.get('.data-table-mobile-card [data-testid="journey-payment-metrics"]')
    expect(mobileMetrics.attributes('aria-label')).toBe('华东续约旅程 回款进度')
    expect(mobileMetrics.text()).toContain('合同金额')
    expect(mobileMetrics.text()).toContain('¥548,000.00')
    expect(mobileMetrics.text()).toContain('¥192,000.00')
    expect(mobileMetrics.text()).toContain('65%')
  })

  it('shows a dash and no progress bar when the journey has a contract but no payment plan', () => {
    const wrapper = mountJourneyTable([{
      ...journeyFixture,
      contract_amount: 100000,
      payment_remaining_amount: null,
      payment_progress: null,
      hidden_metrics: [],
      contract_summary: { count: 1, signed_count: 0, amount: 100000 },
      payment_summary: { plan_count: 0, record_count: 0, planned_amount: 0, paid_amount: 0, remaining_amount: 0 },
    }])
    const headers = wrapper.findAll('.data-table thead th').map(th => th.text().trim())
    const firstRowCells = wrapper.findAll('.data-table tbody tr')[0].findAll('td').map(td => td.text().trim())
    const cell = (title: string): string | undefined => firstRowCells[headers.indexOf(title)]

    expect(cell('合同金额')).toBe('¥100,000.00')
    expect(cell('待回款金额')).toBe('-')
    expect(cell('回款进度')).toBe('-')
    expect(wrapper.find('[data-testid="business-journey-payment-progress"]').exists()).toBe(false)
    const mobileMetrics = wrapper.get('.data-table-mobile-card [data-testid="journey-payment-metrics"]')
    expect(mobileMetrics.text()).toContain('待回款金额')
    expect(mobileMetrics.text().endsWith('-')).toBe(true)
  })

  it('omits the payment section from cards when the journey has no contract, plan or record', () => {
    const wrapper = mountJourneyTable([journeyFixture])

    expect(wrapper.find('[data-testid="journey-payment-metrics"]').exists()).toBe(false)
  })
  it('renders API cumulative progress independently from the current stage', () => {
    const wrapper = mountJourneyTable([journeyFixture])
    const progressCell = wrapper.get('.data-table tbody [data-testid="business-journey-progress"]')
    const progress = progressCell.get('[role="progressbar"]')

    expect(progressCell.attributes('aria-label')).toBe('华东续约旅程 累计进度 75%')
    expect(progress.attributes('aria-label')).toBe('华东续约旅程 累计进度 75%')
    expect(progressCell.text()).toContain('75%')
    expect(progressCell.classes()).toContain('items-center')
    expect(progress.classes()).toContain('h-1.5')
  })
  it('renders API cumulative progress in mobile cards without changing the current stage', () => {
    const wrapper = mountJourneyTable([journeyFixture])
    const card = wrapper.get('.data-table-mobile-card')
    const progressCell = card.get('[data-testid="business-journey-progress"]')
    const progress = progressCell.get('[role="progressbar"]')

    expect(card.text()).toContain('华东续约旅程')
    expect(card.text()).toContain('示例科技')
    expect(card.get('[data-testid="business-journey-mobile-stage-badge"]').text()).toContain('持续推进')
    expect(progressCell.attributes('aria-label')).toBe('华东续约旅程 累计进度 75%')
    expect(progressCell.text()).toContain('75%')
    expect(progress.attributes('aria-label')).toBe('华东续约旅程 累计进度 75%')
  })

  it.each([
    ['early_communication', 'neutral'],
    ['invoice_processing', 'neutral'],
    ['completed', 'success'],
    ['lost', 'danger'],
    ['approval_rejected', 'warning'],
  ] as const)('tones the %s stage badge as %s', (stage, tone) => {
    const wrapper = mountJourneyTable([{ ...journeyFixture, current_board_stage: stage }])
    const badge = wrapper.get('[data-testid="business-journey-stage-badge"]')
    expect(badge.attributes('data-tone')).toBe(tone)
  })

  it('offers list, board, and chart modes from the shared DataTable toolbar', () => {
    const wrapper = mountJourneyTable([])

    expect(wrapper.findAll('[role="tab"]').map(tab => tab.attributes('aria-label'))).toEqual(['列表视图', '看板视图', '图表视图'])
  })

  it('renders non-list replacement content inside the DataTable frame', () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        fields: [],
        data: [],
        total: 0,
        page: 1,
        pageSize: 20,
        filters: [],
        sorts: [],
        columns: [],
        search: '',
        displayMode: 'board',
      },
      slots: {
        replacement: '<div data-testid="journey-replacement">看板内容</div>',
      },
    })

    const card = wrapper.get('.data-table-card')
    expect(card.get('[data-testid="journey-replacement"]').text()).toBe('看板内容')
    expect(card.find('.data-table').exists()).toBe(false)
  })

  const filteredJourneyProps = {
    fields: createBusinessJourneyListFields([{ value: '7', label: 'Eddie' }]),
    data: [],
    total: 0,
    page: 1,
    pageSize: 20,
    filters: [{ field: 'owner_id', op: 'in' as const, value: ['7'] }],
    sorts: [{ field: 'last_event_at', direction: 'desc' as const }],
    columns: [{ key: 'amount', order: 60, visible: false }],
    search: '续约',
    contentHidden: true,
  }

  it('shows only the filter on the chart summary and keeps refresh without sort or view config', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: { ...filteredJourneyProps, displayMode: 'chart' },
      slots: {
        tableTools: '<button type="button">刷新</button>',
        replacement: '<div data-testid="journey-replacement">图表内容</div>',
      },
    })
    await flushPromises()

    const toolLabels = wrapper.findAll('.data-table-tools button').map(button => button.attributes('aria-label') || button.text().trim())
    expect(toolLabels).toContain('刷新')
    expect(toolLabels.some(label => label.startsWith('筛选'))).toBe(true)
    expect(toolLabels.some(label => label.startsWith('排序'))).toBe(false)
    expect(toolLabels.some(label => label.startsWith('字段配置'))).toBe(false)
    expect(toolLabels.some(label => label.includes('更多列表设置'))).toBe(false)

    const summary = wrapper.get('.list-view-state-summary')
    expect(summary.get('.list-view-state-summary-filter').attributes('aria-label')).toBe('负责人 属于 “Eddie”')
    expect(summary.text()).toContain('负责人')
    expect(summary.text()).toContain('Eddie')
    expect(summary.text()).toContain('清除')
    expect(summary.text()).toContain('另存为视图')
    expect(summary.text()).not.toContain('排序：')
    expect(summary.text()).not.toContain('已隐藏')
    expect(wrapper.get('[data-testid="journey-replacement"]').text()).toBe('图表内容')

    await summary.get('.list-view-state-summary-clear').trigger('click')
    expect(wrapper.emitted('filter-reset')).toEqual([[]])
    expect(wrapper.emitted('update:filters')).toEqual([[[]]])
    expect(wrapper.emitted('sort-reset')).toBeUndefined()
    expect(wrapper.emitted('column-config-reset')).toBeUndefined()
  })

  it('removes one chart filter without touching the sort or hidden columns', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: { ...filteredJourneyProps, displayMode: 'chart' },
    })
    await flushPromises()

    await wrapper.get('[aria-label="移除筛选：负责人"]').trigger('click')

    const applied = wrapper.emitted('filter-apply')
    expect(applied?.[0]?.[0]).toEqual([])
    expect(wrapper.emitted('sort-reset')).toBeUndefined()
    expect(wrapper.emitted('column-config-reset')).toBeUndefined()
    expect(wrapper.emitted('update:view-display-mode')).toBeUndefined()
  })

  it('hides the chart summary bar when only a sort remains', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        ...filteredJourneyProps,
        displayMode: 'chart',
        filters: [],
      },
    })
    await flushPromises()

    expect(wrapper.find('.list-view-state-summary').exists()).toBe(false)
    const toolLabels = wrapper.findAll('.data-table-tools button').map(button => button.attributes('aria-label') || button.text().trim())
    expect(toolLabels.some(label => label.startsWith('排序'))).toBe(false)
  })

  it('shows the filter in board summary and keeps sort in toolbar without view config', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: { ...filteredJourneyProps, displayMode: 'board' },
      slots: {
        tableTools: '<button type="button">刷新</button>',
        replacement: '<div data-testid="journey-replacement">看板内容</div>',
      },
    })
    await flushPromises()

    const toolLabels = wrapper.findAll('.data-table-tools button').map(button => button.attributes('aria-label') || button.text().trim())
    expect(toolLabels).toContain('刷新')
    expect(toolLabels.some(label => label.startsWith('排序'))).toBe(true)
    expect(toolLabels.some(label => label.startsWith('字段配置'))).toBe(false)

    const summary = wrapper.get('.list-view-state-summary')
    expect(summary.get('.list-view-state-summary-filter').attributes('aria-label')).toBe('负责人 属于 “Eddie”')
    expect(summary.text()).not.toContain('排序：')
    expect(summary.text()).not.toContain('已隐藏')
    expect(summary.text()).toContain('清除')
    expect(summary.text()).toContain('另存为视图')

    await summary.get('.list-view-state-summary-clear').trigger('click')
    expect(wrapper.emitted('filter-reset')).toEqual([[]])
    expect(wrapper.emitted('sort-reset')).toEqual([[]])
    expect(wrapper.emitted('update:sorts')).toEqual([[[]]])
    expect(wrapper.emitted('column-config-reset')).toBeUndefined()
  })

  it('still clears filters, sorts, and hidden columns together on the list', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        ...filteredJourneyProps,
        displayMode: 'table',
        contentHidden: false,
      },
    })
    await flushPromises()

    const toolLabels = wrapper.findAll('.data-table-tools button').map(button => button.attributes('aria-label') || button.text().trim())
    expect(toolLabels.some(label => label.startsWith('字段配置'))).toBe(true)
    expect(toolLabels.some(label => label.startsWith('排序'))).toBe(true)
    const summary = wrapper.get('.list-view-state-summary')
    expect(summary.text()).not.toContain('排序：')
    expect(summary.text()).toContain('已隐藏 1 列')

    await summary.get('.list-view-state-summary-clear').trigger('click')
    expect(wrapper.emitted('filter-reset')).toEqual([[]])
    expect(wrapper.emitted('sort-reset')).toEqual([[]])
    expect(wrapper.emitted('column-config-reset')).toEqual([[]])
  })

  it('keeps save-as-view on the status bar and out of the field config footer', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        ...filteredJourneyProps,
        displayMode: 'table',
        contentHidden: false,
      },
      attachTo: document.body,
    })
    await flushPromises()

    const summary = wrapper.get('.list-view-state-summary')
    expect(summary.text()).toContain('清除')
    expect(summary.text()).toContain('另存为视图')

    const trigger = wrapper.findAll('button').find((button) => (button.attributes('aria-label') || button.text()).includes('字段配置'))
    expect(trigger).toBeDefined()
    await trigger?.trigger('click')
    await flushPromises()

    const footer = document.body.querySelector('.table-toolbar-builder-footer')
    expect(footer).not.toBeNull()
    expect(footer?.textContent).toContain('恢复默认')
    expect(footer?.textContent).toContain('保存')
    expect(footer?.textContent).not.toContain('另存为视图')
    wrapper.unmount()
  })

  it('hides both status actions when only a search term is set', async () => {
    const wrapper = mount(BusinessJourneyTableView, {
      props: {
        ...filteredJourneyProps,
        displayMode: 'table',
        contentHidden: false,
        filters: [],
        sorts: [],
        columns: [],
        search: '续约',
      },
    })
    await flushPromises()

    expect(wrapper.find('.list-view-state-summary').exists()).toBe(false)
  })
})
