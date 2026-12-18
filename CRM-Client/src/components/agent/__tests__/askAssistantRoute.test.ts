import { afterEach, describe, expect, it, vi } from 'vitest'

import { askAssistantRoute, stashContextRecord } from '../askAssistantRoute'
import { ASSISTANT_CONTEXT_RECORD_KEY } from '@/components/sales-assistant/assistantContextRecord'

afterEach(() => {
  sessionStorage.clear()
  vi.restoreAllMocks()
})

describe('askAssistantRoute', () => {
  it('carries each detail record into the assistant address bar as ctx', () => {
    expect(askAssistantRoute({ kind: 'customer', id: 'cus_abc' })).toEqual({
      path: '/assistant',
      query: { ctx: 'customer:cus_abc' }
    })
    expect(askAssistantRoute({ kind: 'opportunity', id: 'opp_abc' })).toEqual({
      path: '/assistant',
      query: { ctx: 'opportunity:opp_abc' }
    })
    expect(askAssistantRoute({ kind: 'contract', id: '42' })).toEqual({
      path: '/assistant',
      query: { ctx: 'contract:42' }
    })
  })
})

describe('stashContextRecord', () => {
  it('hands the record and its name to the assistant page through the session', () => {
    vi.spyOn(Date, 'now').mockReturnValue(1_766_000_000_000)

    stashContextRecord({ kind: 'customer', id: 'cus_abc', name: '云杉科技' })

    expect(JSON.parse(sessionStorage.getItem(ASSISTANT_CONTEXT_RECORD_KEY) ?? 'null')).toEqual({
      kind: 'customer', id: 'cus_abc', name: '云杉科技', at: 1_766_000_000_000
    })
  })

  it('never blocks the jump when session storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })

    expect(() => stashContextRecord({ kind: 'contract', id: '42', name: '年度合同' })).not.toThrow()
  })
})
