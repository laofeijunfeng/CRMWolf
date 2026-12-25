import { describe, expect, it } from 'vitest'

import { EntryTraceSchema } from '../assistantTrace'
import { AgentUIBlockSchema } from '../agent-contracts/ui-blocks'

const call = {
  tool: 'query_records',
  source: '回款记录',
  conditions: ['时间：2026-12-01 ~ 12-16', '范围：仅本人'],
  status: 'COMPLETED',
  elapsed_ms: 3200,
  hits: 12,
}

const processBlock = {
  id: 'process_1',
  type: 'process',
  title: '查了什么',
  items: [{ key: 'query', title: '查询回款记录', status: 'COMPLETED' }],
}

const toolCall = {
  tool: 'query_records',
  call_index: 0,
  attempt: 1,
  arguments_summary: '{"resource":"payment_record"}',
  source: '回款记录',
  conditions: ['范围：仅本人'],
  verify_route: null,
  status: 'COMPLETED',
  elapsed_ms: 3200,
  hits: 12,
  empty: false,
  clipped: false,
  scope_clipped: false,
  scope_clip_reason: null,
  error_code: null,
  error_message: null,
}

const entryTrace = {
  entry_id: 'acm_a',
  outcome: 'answer',
  outcome_reason: null,
  created_time: '2026-12-18T10:00:00+08:00',
  elapsed_ms: 3200,
  attempts: 2,
  invalid_steps: 1,
  steps: [{
    step: 1,
    title: '查询回款记录',
    status: 'COMPLETED',
    description: null,
    elapsed_ms: 4200,
    model_ms: 1000,
    tool_ms: 3200,
    rejected: false,
    rejection_code: null,
    calls: [{ ...toolCall, attempt: 1, status: 'FAILED', error_code: 'UPSTREAM_TIMEOUT', error_message: '这一步查询超时' }, { ...toolCall, attempt: 2 }],
    model_calls: [{ stage: 'nominate', model: 'glm-4.6', duration_ms: 1000, result: 'success', code: null }],
  }],
  previous: [{ outcome: 'error', elapsed_ms: 0, steps: [] }],
}

describe('process step calls (crm.agent.ui.v1 closed extension)', () => {
  it('keeps steps written before calls existed loadable and reads the new fields when present', () => {
    expect(AgentUIBlockSchema.parse(processBlock).type).toBe('process')
    const parsed = AgentUIBlockSchema.parse({
      ...processBlock,
      items: [{ ...processBlock.items[0], calls: [call, { ...call, tool: 'aggregate', scope_clipped: true, scope_clip_reason: '只统计你负责的记录' }], model_ms: 900, rejected: false }],
    })
    expect(parsed.type === 'process' && parsed.items[0]?.calls?.map((item) => item.tool)).toEqual(['query_records', 'aggregate'])
  })

  it('rejects a call outside the closed shape or beyond the per-step limit', () => {
    const item = { ...processBlock.items[0], calls: [call] }
    expect(AgentUIBlockSchema.safeParse({ ...processBlock, items: [{ ...item, calls: [{ ...call, arguments_summary: '{}' }] }] }).success).toBe(false)
    expect(AgentUIBlockSchema.safeParse({ ...processBlock, items: [{ ...item, calls: [{ ...call, conditions: ['', '范围：仅本人'] }] }] }).success).toBe(false)
    expect(AgentUIBlockSchema.safeParse({ ...processBlock, items: [{ ...item, calls: [call, call, call, call, call] }] }).success).toBe(false)
    expect(AgentUIBlockSchema.safeParse({ ...processBlock, items: [{ ...item, duration_ms: 1000 }] }).success).toBe(false)
  })
})

describe('entry trace', () => {
  it('reads a turn with retried calls and earlier attempts, and an old entry that recorded nothing', () => {
    const parsed = EntryTraceSchema.parse(entryTrace)
    expect(parsed.steps[0]?.calls.map((item) => [item.attempt, item.status])).toEqual([[1, 'FAILED'], [2, 'COMPLETED']])
    // Model calls stay on their step; the view carries no second, flattened copy.
    expect('model_calls' in parsed).toBe(false)
    expect(EntryTraceSchema.safeParse({ ...entryTrace, model_calls: [] }).success).toBe(false)
    expect(parsed.previous).toHaveLength(1)

    const unrecorded = EntryTraceSchema.parse({ ...entryTrace, outcome: null, outcome_reason: null, elapsed_ms: 0, steps: [], previous: [] })
    expect(unrecorded.steps).toEqual([])
    expect(EntryTraceSchema.parse({ ...entryTrace, outcome: 'cannot_answer', outcome_reason: 'not_in_crm' }).outcome_reason).toBe('not_in_crm')

    // A step the server rejected keeps one fixed cause next to the sentence (CRM-306).
    const rejected = EntryTraceSchema.parse({
      ...entryTrace,
      steps: [{ ...entryTrace.steps[0], status: 'FAILED', rejected: true, rejection_code: 'ROLE_DENIED' }],
    })
    expect(rejected.steps[0]?.rejection_code).toBe('ROLE_DENIED')
    expect(EntryTraceSchema.safeParse({
      ...entryTrace, steps: [{ ...entryTrace.steps[0], rejection_code: 'NOT_A_CAUSE' }],
    }).success).toBe(false)
  })

  it('rejects fields and outcomes outside the contract', () => {
    expect(EntryTraceSchema.safeParse({ ...entryTrace, steps: [{ ...entryTrace.steps[0], duration_ms: 1 }] }).success).toBe(false)
    expect(EntryTraceSchema.safeParse({ ...entryTrace, outcome: 'refused' }).success).toBe(false)
    expect(EntryTraceSchema.safeParse({ ...entryTrace, steps: [{ ...entryTrace.steps[0], calls: [{ ...toolCall, prompt: '…' }] }] }).success).toBe(false)
  })
})
