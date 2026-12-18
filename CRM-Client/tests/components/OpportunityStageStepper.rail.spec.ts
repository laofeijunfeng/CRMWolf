/**
 * 嵌入纸面抽屉的采购阶段轨（v2 图 72 / 77）：10px 节点 + 阶段名，已过 / 当前 / 未到三种状态，不显示百分比。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const procurementApi = vi.hoisted(() => ({
  getOpportunityProcurementStages: vi.fn(),
  moveOpportunityStage: vi.fn(),
}))
const confirmDialog = vi.hoisted(() => vi.fn())
vi.mock('@/api/procurement', () => ({ default: procurementApi }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn() } }))

import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'

const stages = [
  { id: 1, stage_name: '需求确认', win_probability: 10, sort_order: 1, is_current: false, is_default_start: true, can_skip: false },
  { id: 2, stage_name: '方案交流', win_probability: 20, sort_order: 2, is_current: false, is_default_start: false, can_skip: false },
  { id: 3, stage_name: '产品试用', win_probability: 30, sort_order: 3, is_current: true, is_default_start: false, can_skip: false },
  { id: 4, stage_name: '合同签约', win_probability: 100, sort_order: 4, is_current: false, is_default_start: false, can_skip: false },
]

const mountRail = (props: Record<string, unknown> = {}) =>
  mount(OpportunityStageStepper, { props: { opportunityId: 'opp_1', embedded: true, ...props } })

describe('OpportunityStageStepper embedded rail', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    procurementApi.getOpportunityProcurementStages.mockResolvedValue(stages)
  })

  it('draws the stages as a rail: done / current / todo, no percentages, connectors between steps', async () => {
    const wrapper = mountRail()
    await flushPromises()

    const rail = wrapper.get('[aria-label="采购阶段进度"]')
    const steps = rail.findAll('.stage-rail__step')
    expect(steps.map((step) => step.text())).toEqual(['需求确认', '方案交流', '产品试用', '合同签约'])
    expect(steps.map((step) => step.classes().filter((name) => name.startsWith('stage-rail__step--')))).toEqual([
      ['stage-rail__step--done'],
      ['stage-rail__step--done'],
      ['stage-rail__step--current'],
      ['stage-rail__step--todo'],
    ])
    expect(rail.findAll('.stage-rail__link')).toHaveLength(3)
    expect(rail.findAll('.stage-rail__link.is-done')).toHaveLength(2)
    expect(rail.text()).not.toContain('%')
    expect(steps[2]!.attributes('aria-current')).toBe('step')
  })

  it('only the next stage is clickable and advancing it confirms, moves and reloads', async () => {
    confirmDialog.mockResolvedValue(true)
    procurementApi.moveOpportunityStage.mockResolvedValue({} as never)
    const wrapper = mountRail()
    await flushPromises()

    const steps = wrapper.findAll('.stage-rail__step')
    expect(steps.map((step) => step.attributes('tabindex'))).toEqual([undefined, undefined, undefined, '0'])

    await steps[3]!.trigger('click')
    await flushPromises()

    expect(confirmDialog).toHaveBeenCalledTimes(1)
    expect(procurementApi.moveOpportunityStage).toHaveBeenCalledWith('opp_1', { stage_template_id: 4 })
    expect(procurementApi.getOpportunityProcurementStages).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('advanced')).toHaveLength(1)
  })

  it('is not interactive in readonly mode and renders nothing before the stages load', async () => {
    const readonly = mountRail({ canAdvance: false })
    await flushPromises()
    expect(readonly.findAll('.stage-rail__step.is-clickable')).toHaveLength(0)

    procurementApi.getOpportunityProcurementStages.mockReturnValue(new Promise(() => undefined) as never)
    const loading = mountRail()
    expect(loading.find('[aria-label="采购阶段进度"]').exists()).toBe(false)
  })
})
