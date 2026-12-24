/**
 * 嵌入纸面抽屉的采购阶段轨：画的是全系统共用的流程轨 ProgressDots——10px 节点 + 阶段名，
 * 已过 / 当前 / 未到三种状态，不显示百分比；只有下一阶段可点。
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

const stateOf = (step: { classes(): string[] }): string =>
  step.classes().find((name) => name === 'step--done' || name === 'step--now') ?? 'todo'

describe('OpportunityStageStepper embedded rail', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    procurementApi.getOpportunityProcurementStages.mockResolvedValue(stages)
  })

  it('draws the stages on the shared flow rail: done / current / todo, no percentages, connectors between steps', async () => {
    const wrapper = mountRail()
    await flushPromises()

    const rail = wrapper.get('[aria-label="采购阶段进度"]')
    const steps = rail.findAll('[role="listitem"]')
    expect(steps.map((step) => step.text())).toEqual(['需求确认', '方案交流', '产品试用', '合同签约'])
    expect(steps.map(stateOf)).toEqual(['step--done', 'step--done', 'step--now', 'todo'])
    expect(rail.findAll('.step__bar')).toHaveLength(3)
    // 当前阶段前面的两段连线是走过的
    expect(rail.findAll('.step__bar.is-done')).toHaveLength(2)
    expect(rail.text()).not.toContain('%')
    expect(steps[2]!.attributes('aria-current')).toBe('step')
  })

  it('only the next stage is a button and advancing it confirms, moves and reloads', async () => {
    confirmDialog.mockResolvedValue(true)
    procurementApi.moveOpportunityStage.mockResolvedValue({} as never)
    const wrapper = mountRail()
    await flushPromises()

    const steps = wrapper.findAll('[role="listitem"]')
    expect(steps.map((step) => step.find('button').exists())).toEqual([false, false, false, true])

    await steps[3]!.get('button').trigger('click')
    await flushPromises()

    expect(confirmDialog).toHaveBeenCalledTimes(1)
    expect(procurementApi.moveOpportunityStage).toHaveBeenCalledWith('opp_1', { stage_template_id: 4 })
    expect(procurementApi.getOpportunityProcurementStages).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('advanced')).toHaveLength(1)
  })

  it('is not interactive in readonly mode and renders nothing before the stages load', async () => {
    const readonly = mountRail({ canAdvance: false })
    await flushPromises()
    expect(readonly.findAll('[aria-label="采购阶段进度"] button')).toHaveLength(0)

    procurementApi.getOpportunityProcurementStages.mockReturnValue(new Promise(() => undefined) as never)
    const loading = mountRail()
    expect(loading.find('[aria-label="采购阶段进度"]').exists()).toBe(false)
  })
})
