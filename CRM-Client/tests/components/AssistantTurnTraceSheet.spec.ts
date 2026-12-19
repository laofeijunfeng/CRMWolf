import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { EntryTrace, LoopTraceStep, LoopTraceToolCall } from '@/schemas/assistantTrace'

const mocks = vi.hoisted(() => ({ getEntryTrace: vi.fn() }))
vi.mock('@/api/assistant', () => ({ assistantApi: { getEntryTrace: mocks.getEntryTrace } }))

import AssistantTurnTraceSheet from '@/components/sales-assistant/AssistantTurnTraceSheet.vue'

type ElementWrapper = DOMWrapper<Element>

const toolCall = (overrides: Partial<LoopTraceToolCall> = {}): LoopTraceToolCall => ({
  tool: 'query_records',
  call_index: 0,
  attempt: 1,
  arguments_summary: '{"resource":"payment_record"}',
  source: '回款记录',
  conditions: ['时间：2026-12-01 ~ 12-16', '范围：仅本人'],
  verify_route: null,
  status: 'COMPLETED',
  elapsed_ms: 3000,
  hits: 12,
  empty: false,
  clipped: false,
  scope_clipped: false,
  scope_clip_reason: null,
  error_code: null,
  error_message: null,
  ...overrides,
})

const modelCall = (overrides: Partial<LoopTraceStep['model_calls'][number]> = {}): LoopTraceStep['model_calls'][number] => ({
  stage: 'nominate',
  model: 'glm-4.6',
  duration_ms: 1200,
  result: 'success',
  code: null,
  ...overrides,
})

const step = (overrides: Partial<LoopTraceStep> = {}): LoopTraceStep => ({
  step: 1,
  title: '查询回款记录',
  status: 'COMPLETED',
  description: null,
  elapsed_ms: 4200,
  model_ms: 1200,
  tool_ms: 3000,
  rejected: false,
  calls: [toolCall()],
  model_calls: [modelCall()],
  ...overrides,
})

const trace = (overrides: Partial<EntryTrace> = {}): EntryTrace => ({
  entry_id: 'acm_a',
  outcome: 'answer',
  outcome_reason: null,
  created_time: '2026-12-18T10:00:00+08:00',
  elapsed_ms: 4200,
  attempts: 1,
  invalid_steps: 0,
  steps: [step()],
  previous: [],
  ...overrides,
})

/** A step that timed out on the first attempt of its only call and succeeded on the second. */
const retriedStep = step({
  step: 2,
  title: '并行查询 2 项数据',
  elapsed_ms: 30800,
  model_ms: 800,
  tool_ms: 30000,
  calls: [
    toolCall({ attempt: 1, status: 'FAILED', elapsed_ms: 30000, hits: null, error_code: 'UPSTREAM_TIMEOUT', error_message: '这一步查询超时' }),
    toolCall({ attempt: 2, verify_route: 'PaymentRecords', scope_clipped: true, scope_clip_reason: '只统计你负责的记录', clipped: true }),
  ],
  model_calls: [modelCall({ duration_ms: 800, result: 'error', code: 'MODEL_OUTPUT_INVALID' })],
})

let wrapper: VueWrapper | undefined

const mountOpen = async (): Promise<ElementWrapper> => {
  wrapper = mount(AssistantTurnTraceSheet, {
    attachTo: document.body,
    props: { open: true, entryId: 'acm_a', conversationId: 'asc_one' },
  })
  await flushPromises()
  const sheet = document.body.querySelector('[data-assistant-trace-sheet]')
  if (sheet === null) throw new Error('trace sheet did not render')
  return new DOMWrapper(sheet)
}
/** label → rendered value of one call block. */
const rowValues = (call: ElementWrapper): Record<string, string> => Object.fromEntries(
  call.findAll('.spec-row').map((row) => [row.get('.spec-label').text(), row.get('.spec-value').text()])
)

beforeEach(() => {
  mocks.getEntryTrace.mockReset()
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('AssistantTurnTraceSheet', () => {
  it('shows 加载中… until the trace arrives', async () => {
    // A request that never settles; Node 20 has no Promise.withResolvers, so the executor form stays.
    mocks.getEntryTrace.mockReturnValue(new Promise(() => undefined))

    const sheet = await mountOpen()

    expect(mocks.getEntryTrace).toHaveBeenCalledWith('acm_a', 'asc_one')
    expect(sheet.get('[data-assistant-trace-state="loading"]').text()).toBe('加载中…')
  })

  it('lists every step with its timings, every call with its rows, and every model call', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({ elapsed_ms: 35000, steps: [step(), retriedStep] }))

    const sheet = await mountOpen()

    expect(sheet.text()).toContain('这一轮的记录')
    expect(sheet.text()).toContain('2 步 · 35.0s')
    expect(sheet.get('.hero__facts').text()).toBe('2 步 · 35.0s')

    // Step headings carry the status word and the split timings.
    const groups = sheet.findAll('[data-assistant-trace-steps] > section')
    expect(groups).toHaveLength(3)
    expect(groups[0]?.text()).toContain('第 1 步 · 查询回款记录')
    expect(groups[0]?.get('.grp__acts').text()).toBe('已完成·模型 1.2s · 工具 3.0s')

    const firstCall = sheet.findAll('[data-assistant-trace-call]')[0]
    expect(firstCall).toBeDefined()
    expect(rowValues(firstCall!)).toEqual({
      工具: '查询明细',
      参数摘要: '{"resource":"payment_record"}',
      来源: '回款记录',
      条件: '时间：2026-12-01 ~ 12-16范围：仅本人',
      命中: '12 条',
      耗时: '3.0s',
      结果: '完成',
    })
    // Conditions take one line each.
    expect(firstCall!.findAll('.spec-value')[3]?.findAll('span').map((line) => [line.text(), line.classes()])).toEqual([
      ['时间：2026-12-01 ~ 12-16', ['block']],
      ['范围：仅本人', ['block']],
    ])
    expect(firstCall!.find('.spec-value.font-mono').exists()).toBe(true)

    // A retried call keeps the first failure as one muted line above its last attempt, which is the only block left.
    const retriedGroup = groups[1]!
    expect(retriedGroup.get('.grp__acts').text()).toBe('已完成·模型 800ms · 工具 30.0s')
    expect(retriedGroup.find('.grp__acts svg').exists()).toBe(false)
    const retriedCalls = retriedGroup.findAll('[data-assistant-trace-call]')
    expect(retriedCalls).toHaveLength(1)
    expect(retriedCalls[0]?.get('[data-assistant-trace-first-failure]').text()).toBe('第一次失败：这一步查询超时（UPSTREAM_TIMEOUT）')
    expect(retriedCalls[0]?.get('[data-assistant-trace-first-failure]').classes()).toContain('text-muted-foreground')
    expect(rowValues(retriedCalls[0]!)).toMatchObject({
      核对入口: '去回款记录核对',
      裁剪: '已裁剪：只统计你负责的记录已截断',
      结果: '完成',
    })
    // Permission clipping reads in warning tone with its reason; a plain truncation is its own muted line.
    const clipCell = retriedCalls[0]!.findAll('.spec-row').find((row) => row.get('.spec-label').text() === '裁剪')
    expect(clipCell?.get('.spec-value').findAll('span').map((span) => [span.text(), span.classes()])).toEqual([
      ['已裁剪：只统计你负责的记录', ['block', 'text-tone-warning']],
      ['已截断', ['block']],
    ])
  })

  it('writes a failed call result in danger tone and lists each model call with its outcome', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({
      steps: [
        step({ model_calls: [modelCall({ model: '', duration_ms: 950 })] }),
        retriedStep,
        step({
          step: 3,
          title: '整理回答',
          description: '模型提名失败：没有回应。',
          status: 'FAILED',
          rejected: true,
          calls: [toolCall({ tool: 'lookup_knowledge', status: 'FAILED', elapsed_ms: 42, error_code: 'INTERNAL_ERROR', error_message: '查询执行出错，请稍后重试' })],
          model_calls: [],
        }),
      ],
    }))

    const sheet = await mountOpen()

    const failedResult = sheet.findAll('[data-assistant-trace-call-result]').find((result) => result.text() === '失败：查询执行出错，请稍后重试（INTERNAL_ERROR）')
    expect(failedResult?.classes()).toContain('text-tone-danger')
    // A rejected nomination keeps the server's own wording.
    // A failed step carries the status word in danger with a red cross.
    expect(sheet.get('[data-assistant-trace-step-description]').text()).toBe('模型提名失败：没有回应。')
    const failedStep = sheet.findAll('[data-assistant-trace-steps] > section')[2]
    expect(failedStep?.get('.grp__acts').text()).toBe('失败·模型 1.2s · 工具 3.0s')
    expect(failedStep?.get('.grp__acts svg').classes()).toContain('text-tone-danger')

    const modelCalls = sheet.get('[data-assistant-trace-model-calls]')
    expect(modelCalls.get('h3').text()).toBe('模型调用 2 次')
    expect(modelCalls.findAll('[data-assistant-trace-model-call]').map((call) => call.text())).toEqual([
      '第 1 步 · - · 950ms · 成功',
      '第 2 步 · glm-4.6 · 800ms · 失败：MODEL_OUTPUT_INVALID',
    ])
    expect(modelCalls.findAll('[data-assistant-trace-model-call] .text-tone-danger')).toHaveLength(1)
  })

  it('folds earlier attempts of the same entry, counted back from the latest one', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({
      attempts: 3,
      previous: [
        { outcome: 'error', elapsed_ms: 900, steps: [step({ step: 1, title: '第一次的步骤', calls: [], model_calls: [] })] },
        { outcome: 'stopped', elapsed_ms: 400, steps: [step({ step: 1, title: '第二次的步骤', calls: [], model_calls: [] })] },
      ],
    }))

    const sheet = await mountOpen()

    const triggers = sheet.findAll('[data-assistant-trace-previous] > button')
    expect(triggers.map((trigger) => trigger.text())).toEqual(['更早的尝试（2）', '更早的尝试（1）'])
    expect(triggers[0]?.attributes('aria-expanded')).toBe('false')

    await triggers[0]?.trigger('click')

    expect(triggers[0]?.attributes('aria-expanded')).toBe('true')
    expect(triggers[0]?.text()).toBe('更早的尝试（2）')
    expect(sheet.findAll('[data-assistant-trace-steps]')[1]?.text()).toContain('第一次的步骤')
    expect(sheet.findAll('[data-assistant-trace-steps]')[1]?.find('[data-assistant-trace-model-calls]').exists()).toBe(false)
  })

  it('shows one block per call for a parallel step stored before retries were recorded', async () => {
    // Two calls of one step, both carrying the default call_index and attempt: they are separate calls, not a retry.
    mocks.getEntryTrace.mockResolvedValue(trace({
      steps: [step({
        calls: [
          toolCall({ tool: 'query_records', call_index: 0, status: 'FAILED', error_code: 'UPSTREAM_TIMEOUT', error_message: '这一步查询超时' }),
          toolCall({ tool: 'aggregate', call_index: 0, status: 'COMPLETED' }),
        ],
        model_calls: [],
      })],
    }))

    const sheet = await mountOpen()

    const calls = sheet.findAll('[data-assistant-trace-call]')
    expect(calls).toHaveLength(2)
    expect(sheet.find('[data-assistant-trace-first-failure]').exists()).toBe(false)
    expect(calls.map((call) => rowValues(call).工具)).toEqual(['查询明细', '聚合'])
  })

  it('says how many stored records could not be read instead of presenting the rest as complete', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({ invalid_steps: 2 }))

    const sheet = await mountOpen()

    const note = sheet.get('[data-assistant-trace-unreadable]')
    expect(note.text()).toBe('另有 2 条记录无法读取，没有显示。')
    expect(note.attributes('role')).toBe('status')
    expect(note.classes()).toContain('text-muted-foreground')
  })

  it('keeps saying how many records could not be read when none of them can', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({ steps: [], invalid_steps: 2 }))

    const sheet = await mountOpen()

    expect(sheet.find('[data-assistant-trace-state="empty"]').exists()).toBe(false)
    expect(sheet.get('[data-assistant-trace-unreadable]').text()).toBe('另有 2 条记录无法读取，没有显示。')
  })

  it('leaves out the arguments row of a call that has no argument summary, and names the leads route', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({
      steps: [
        step({
          title: '今日关注',
          calls: [toolCall({ tool: 'today_focus', arguments_summary: '', source: '', conditions: [], hits: null, verify_route: 'Leads' })],
          model_calls: [],
        }),
      ],
    }))

    const sheet = await mountOpen()

    const rows = rowValues(sheet.get('[data-assistant-trace-call]'))
    expect(rows.参数摘要).toBeUndefined()
    expect(rows.工具).toBe('今日关注')
    expect(rows.核对入口).toBe('去线索列表核对')
  })

  it('shows no timing for a step recorded without one, instead of 0ms', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({
      outcome: 'cannot_answer',
      elapsed_ms: 0,
      steps: [
        step({ title: '理解查询意图', elapsed_ms: 0, model_ms: 0, tool_ms: 0, calls: [], model_calls: [] }),
        step({
          step: 2,
          title: '查询 CRM 数据',
          status: 'FAILED',
          description: '没有「有效合同签约额」的查看权限。',
          elapsed_ms: 0,
          model_ms: 0,
          tool_ms: 0,
          calls: [],
          model_calls: [],
        }),
      ],
    }))

    const sheet = await mountOpen()

    expect(sheet.findAll('[data-assistant-trace-steps] .grp__acts').map((acts) => acts.text())).toEqual([
      '已完成',
      '失败',
    ])
    expect(sheet.get('[data-assistant-trace-step-description]').text()).toBe('没有「有效合同签约额」的查看权限。')
    // The head counts the steps and claims no time that was never measured.
    expect(sheet.get('.hero__facts').text()).toBe('2 步')
  })

  it('explains a failed read in the server\'s words and retries', async () => {
    mocks.getEntryTrace
      .mockRejectedValueOnce(Object.assign(new Error('Request failed with status code 500'), {
        isAxiosError: true, response: { status: 500, data: { detail: '服务暂时不可用' } },
      }))
      .mockResolvedValueOnce(trace())

    const sheet = await mountOpen()

    const alert = sheet.get('[data-assistant-trace-state="error"]')
    expect(alert.text()).toContain('记录没有取到，请稍后再试。')
    expect(alert.text()).toContain('服务暂时不可用')
    expect(sheet.find('[data-assistant-trace-steps]').exists()).toBe(false)

    await alert.get('button').trigger('click')
    await flushPromises()

    expect(mocks.getEntryTrace).toHaveBeenCalledTimes(2)
    expect(sheet.find('[data-assistant-trace-state="error"]').exists()).toBe(false)
    expect(sheet.get('[data-assistant-trace-steps]').text()).toContain('第 1 步 · 查询回款记录')
  })

  it('says so when the turn has nothing to look back at', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace({ outcome: null, elapsed_ms: 0, steps: [], attempts: 1 }))

    const sheet = await mountOpen()

    expect(sheet.get('[data-assistant-trace-state="empty"]').text()).toContain('这一轮没有可回看的记录。')
    expect(sheet.find('.hero__facts').exists()).toBe(false)
  })

  it('closes from the narrow-viewport back control', async () => {
    mocks.getEntryTrace.mockResolvedValue(trace())

    const sheet = await mountOpen()

    await sheet.get('button[aria-label="返回"]').trigger('click')

    expect(wrapper?.emitted('update:open')).toEqual([[false]])
  })
})
