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

describe('DealJourneysPanel copy action', () => {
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
})
