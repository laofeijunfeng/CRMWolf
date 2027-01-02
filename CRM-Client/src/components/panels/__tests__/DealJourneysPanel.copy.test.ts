import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import DealJourneysPanel from '@/components/panels/DealJourneysPanel.vue'
import type { DealJourney } from '@/api/dealJourney'

const makeJourney = (overrides: Partial<DealJourney> = {}): DealJourney => ({
  id: 'dj_1',
  public_id: 'dj_1',
  name: 'CRM 采购项目',
  status: 'IN_PROGRESS',
  current_board_stage: 'active_progress',
  current_board_stage_label: '推进中',
  cumulative_progress_percent: 50,
  amount: 120000,
  purchase_type: 'NEW',
  started_at: '2026-01-01T00:00:00.000Z',
  closed_at: null,
  last_event_at: '2026-01-02T00:00:00.000Z',
  primary_opportunity: {
    public_id: 'opp_1',
    opportunity_name: 'CRM 采购',
    status: 0,
    approval_phase: 'approved',
    product_name: 'CRM',
    expected_closing_date: '2026-09-30',
    win_probability: 50,
  },
  ...overrides,
})

describe('DealJourneysPanel', () => {
  it('shows copy action only for journeys with primary_opportunity when canCopy is true, and stops click propagation', async () => {
    const withOpp = makeJourney({ id: 'dj_1', public_id: 'dj_1' })
    const withoutOpp = makeJourney({ id: 'dj_2', public_id: 'dj_2', name: '无主商机旅程', primary_opportunity: null })

    const wrapper = mount(DealJourneysPanel, {
      props: {
        customerId: 'cus_1',
        journeys: [withOpp, withoutOpp],
        canCopy: true,
      },
    })

    const copyButtons = wrapper.findAll('[data-testid="copy-customer-journey-opportunity"]')
    expect(copyButtons).toHaveLength(1)
    expect(copyButtons[0]?.attributes('aria-label')).toBe('复制 CRM 采购项目 的商机')

    const copyButton = copyButtons[0]
    if (copyButton === undefined) throw new Error('Expected copy button')
    await copyButton.trigger('click')
    expect(wrapper.emitted('copy')).toEqual([[withOpp]])
    expect(wrapper.emitted('view')).toBeUndefined()
  })

  it('hides copy action when canCopy is false', () => {
    const wrapper = mount(DealJourneysPanel, {
      props: {
        customerId: 'cus_1',
        journeys: [makeJourney()],
        canCopy: false,
      },
    })

    expect(wrapper.findAll('[data-testid="copy-customer-journey-opportunity"]')).toHaveLength(0)
  })

  it('renders one row per journey (name, stage · progress, amount) that opens it on click or Enter', async () => {
    const journey = makeJourney()
    const wrapper = mount(DealJourneysPanel, {
      props: { customerId: 'cus_1', journeys: [journey] },
    })

    const row = wrapper.get('[role="button"]')
    expect(row.attributes('data-list-card-row-id')).toBe('dj_1')
    expect(row.text()).toContain('CRM 采购项目')
    expect(row.text()).toContain('推进中 · 进度 50%')
    expect(row.text()).toContain('¥120,000.00')

    await row.trigger('click')
    await row.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('view')).toEqual([['dj_1'], ['dj_1']])
  })

  it('keeps two journeys and folds the rest in place, unless the highlighted journey is among them', async () => {
    const journeys = Array.from({ length: 5 }, (_, index): DealJourney => makeJourney({
      id: `dj_${index}`,
      public_id: `dj_${index}`,
      name: `旅程 ${index}`,
    }))

    const wrapper = mount(DealJourneysPanel, { props: { customerId: 'cus_1', journeys } })
    expect(wrapper.findAll('[data-list-card-row-id]')).toHaveLength(2)
    const more = wrapper.get('[data-testid="detail-more-bar"]')
    expect(more.text()).toBe('展开其余 3 条业务旅程')

    await more.trigger('click')
    expect(wrapper.findAll('[data-list-card-row-id]')).toHaveLength(5)
    expect(wrapper.get('[data-testid="detail-more-bar"]').text()).toBe('收起')

    const highlighted = mount(DealJourneysPanel, {
      props: { customerId: 'cus_1', journeys, highlightedJourneyId: 'dj_4' },
    })
    expect(highlighted.findAll('[data-list-card-row-id]')).toHaveLength(5)
    expect(highlighted.get('[data-list-card-row-id="dj_4"]').attributes('aria-current')).toBe('true')
  })

  it('draws no group head on desktop (the ＋ lives in the tab row) and writes「还没有业务旅程」when empty', async () => {
    const wrapper = mount(DealJourneysPanel, {
      props: { customerId: 'cus_1', journeys: [], showAdd: true },
    })

    // 桌面：这一段就是页签里的清单，没有「业务旅程 · N ＋」标题行
    expect(wrapper.find('.grp__head').exists()).toBe(false)
    expect(wrapper.find('[aria-label="添加商机"]').exists()).toBe(false)
    expect(wrapper.get('[role="status"]').text()).toBe('还没有业务旅程')
  })
})
