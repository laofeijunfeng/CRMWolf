/**
 * 嵌入详情抽屉的采购阶段：电脑端是横向色块条（阶段名 + 赢率），手机沿用全系统共用的流程轨 ProgressDots；
 * 两端都是已过 / 当前 / 未到三种状态，只有下一阶段可点。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'

const procurementApi = vi.hoisted(() => ({
  getOpportunityProcurementStages: vi.fn(),
  moveOpportunityStage: vi.fn(),
}))
const confirmDialog = vi.hoisted(() => vi.fn())
const viewport = vi.hoisted(() => ({ mobile: false }))
vi.mock('@/api/procurement', () => ({ default: procurementApi }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn() } }))
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: () => ref(viewport.mobile) }))

import OpportunityStageStepper from '@/components/OpportunityStageStepper.vue'

const stages = [
  { id: 1, stage_name: '需求确认', win_probability: 10, sort_order: 1, is_current: false, is_default_start: true, can_skip: false },
  { id: 2, stage_name: '方案交流', win_probability: 20, sort_order: 2, is_current: false, is_default_start: false, can_skip: false },
  { id: 3, stage_name: '产品试用', win_probability: 30, sort_order: 3, is_current: true, is_default_start: false, can_skip: false },
  { id: 4, stage_name: '合同签约', win_probability: 100, sort_order: 4, is_current: false, is_default_start: false, can_skip: false },
]

const mountStages = (props: Record<string, unknown> = {}) =>
  mount(OpportunityStageStepper, { props: { opportunityId: 'opp_1', embedded: true, ...props } })
const stepsOf = (wrapper: VueWrapper) => wrapper.get('[aria-label="采购阶段进度"]').findAll('li, [role="listitem"]')

describe('OpportunityStageStepper embedded', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    viewport.mobile = false
    procurementApi.getOpportunityProcurementStages.mockResolvedValue(stages)
  })

  it('draws the stages as blocks with their win rate: done / current / todo', async () => {
    const wrapper = mountStages()
    await flushPromises()

    const steps = stepsOf(wrapper)
    expect(steps.map((step) => step.text())).toEqual(['需求确认 10%', '方案交流 20%', '产品试用 30%', '合同签约 100%'])
    expect(steps.map((step) => step.get('.seg').classes().find((name) => name.startsWith('seg--')))).toEqual(['seg--done', 'seg--done', 'seg--current', 'seg--todo'])
    expect(wrapper.get('[aria-current="step"]').text()).toBe('产品试用 30%')
  })

  it('only the next stage is a button; advancing confirms, moves and reloads while the blocks stay in place', async () => {
    confirmDialog.mockResolvedValue(true)
    let finishMove: (() => void) | undefined
    procurementApi.moveOpportunityStage.mockReturnValue(new Promise<void>((resolve) => { finishMove = resolve }))
    const wrapper = mountStages()
    await flushPromises()
    expect(stepsOf(wrapper).map((step) => step.find('button').exists())).toEqual([false, false, false, true])

    await stepsOf(wrapper)[3]!.get('button').trigger('click')
    await flushPromises()
    expect(confirmDialog).toHaveBeenCalledTimes(1)
    expect(procurementApi.moveOpportunityStage).toHaveBeenCalledWith('opp_1', { stage_template_id: 4 })
    // 请求进行中：色块不消失，只是不能再点
    expect(stepsOf(wrapper)).toHaveLength(4)
    expect(wrapper.find('button').exists()).toBe(false)

    finishMove?.()
    await flushPromises()
    expect(procurementApi.getOpportunityProcurementStages).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('advanced')).toHaveLength(1)
  })

  it('is not interactive in readonly mode', async () => {
    const readonly = mountStages({ canAdvance: false })
    await flushPromises()
    expect(readonly.findAll('button')).toHaveLength(0)
  })

  it('says the stages failed to load and offers a retry', async () => {
    procurementApi.getOpportunityProcurementStages.mockRejectedValueOnce(new Error('network'))
    const wrapper = mountStages()
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('采购阶段加载失败')

    await wrapper.get('[aria-label="重试加载采购阶段"]').trigger('click')
    await flushPromises()
    expect(stepsOf(wrapper)).toHaveLength(4)
  })

  it('keeps the shared flow rail on phones: names only, connectors between steps, next step clickable', async () => {
    viewport.mobile = true
    const wrapper = mountStages()
    await flushPromises()

    const steps = stepsOf(wrapper)
    expect(steps.map((step) => step.text())).toEqual(['需求确认', '方案交流', '产品试用', '合同签约'])
    expect(steps.map((step) => step.classes().find((name) => name === 'step--done' || name === 'step--now') ?? 'todo')).toEqual(['step--done', 'step--done', 'step--now', 'todo'])
    expect(wrapper.findAll('.step__bar')).toHaveLength(3)
    expect(wrapper.findAll('.step__bar.is-done')).toHaveLength(2)
    expect(steps.map((step) => step.find('button').exists())).toEqual([false, false, false, true])
  })
})
