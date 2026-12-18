import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import { ref } from 'vue'
import type { Router } from 'vue-router'
import type { AssistantTurn } from '@/api/assistant'

const toastMock = vi.hoisted(() => vi.fn())
const getTurn = vi.hoisted(() => vi.fn())
vi.mock('vue-sonner', () => ({ toast: toastMock }))
vi.mock('@/api/assistant', () => ({ assistantApi: { getTurn } }))

import { handOffAssistantTurn, reclaimAssistantTurn, watchAssistantBackgroundTurn } from '../assistantBackgroundTurn'

const ARMED_KEY = 'crmwolf.assistant.background-turn'
const ACTIVE_DISPOSITION = { status: 'ACTIVE', customer_name: '星河科技', activity_kind_label: '会议', total: 1 }

const turn = (status: AssistantTurn['status'], turnId = 'turn-1', disposition: Record<string, unknown> | null = null): AssistantTurn => ({
  turn_id: turnId,
  status,
  events: [{ seq: 3, event: 'stage', data: {} }],
  task: { public_id: 'task-1', waiting: null, follow_up_disposition: disposition }
} as unknown as AssistantTurn)

const routerAt = (name: string): { router: Router; push: Mock; route: { value: { name: string } } } => {
  const route = ref({ name })
  const push = vi.fn()
  return { router: { currentRoute: route, push } as unknown as Router, push, route }
}

interface ToastOptions { description: string; action: { label: string; onClick: () => void } }
const toastOptions = (call = 0): ToastOptions => toastMock.mock.calls[call]?.[1] as ToastOptions

describe('assistant background turn', () => {
  beforeEach(() => {
    sessionStorage.clear()
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  })
  afterEach(() => {
    vi.useRealTimers()
    toastMock.mockReset()
    getTurn.mockReset()
  })

  it('announces a finished hand-off once and opens the conversation that owns the turn', async () => {
    const { router, push } = routerAt('CustomerList')
    getTurn.mockResolvedValueOnce(turn('RUNNING')).mockResolvedValue(turn('SUCCEEDED', 'turn-1', ACTIVE_DISPOSITION))
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-1' })
    const stop = watchAssistantBackgroundTurn(router)
    for (let i = 0; i < 4; i += 1) await vi.advanceTimersByTimeAsync(5000)
    stop()

    expect(getTurn).toHaveBeenNthCalledWith(1, 'task-1', 'turn-1', 0)
    expect(getTurn).toHaveBeenNthCalledWith(2, 'task-1', 'turn-1', 3)
    expect(getTurn).toHaveBeenCalledTimes(2)
    expect(toastMock).toHaveBeenCalledTimes(1)
    expect(toastMock.mock.calls[0]?.[0]).toBe('会议内容已经整理完')
    expect(toastOptions().description).toBe('星河科技 · 1 条跟进记录待确认')
    expect(toastOptions().action.label).toBe('去确认')
    // The newest conversation is not necessarily the one that finished: the toast names its conversation.
    toastOptions().action.onClick()
    expect(push).toHaveBeenCalledWith({ path: '/assistant', query: { c: 'asc_1' } })
  })

  it('stays quiet on the assistant page and after the chat reclaims the turn', async () => {
    const { router, route } = routerAt('SalesAssistant')
    getTurn.mockResolvedValue(turn('SUCCEEDED'))
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-1' })
    const stop = watchAssistantBackgroundTurn(router)
    await vi.advanceTimersByTimeAsync(5000)
    reclaimAssistantTurn('asc_1')
    route.value = { name: 'CustomerList' }
    await vi.advanceTimersByTimeAsync(5000)
    stop()

    expect(getTurn).not.toHaveBeenCalled()
    expect(toastMock).not.toHaveBeenCalled()
  })

  it('does not announce the same turn twice across tabs of one session', async () => {
    const { router } = routerAt('CustomerList')
    getTurn.mockResolvedValue(turn('SUCCEEDED'))
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-1' })
    const stop = watchAssistantBackgroundTurn(router)
    await vi.advanceTimersByTimeAsync(5000)
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-1' })
    await vi.advanceTimersByTimeAsync(5000)
    stop()

    expect(toastMock).toHaveBeenCalledTimes(1)
  })

  it('keeps one hand-off per conversation, so two conversations left mid-turn are both announced', async () => {
    const { router, push } = routerAt('CustomerList')
    getTurn.mockImplementation(async (targetId: string) => turn('SUCCEEDED', `turn-${targetId}`, targetId === 'task-1' ? ACTIVE_DISPOSITION : null))
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-task-1' })
    handOffAssistantTurn({ conversationId: 'asc_2', targetId: 'task-2', turnId: 'turn-task-2' })
    const stop = watchAssistantBackgroundTurn(router)
    await vi.advanceTimersByTimeAsync(5000)
    stop()

    expect(getTurn).toHaveBeenCalledWith('task-1', 'turn-task-1', 0)
    expect(getTurn).toHaveBeenCalledWith('task-2', 'turn-task-2', 0)
    expect(toastMock).toHaveBeenCalledTimes(2)
    for (let call = 0; call < 2; call += 1) toastOptions(call).action.onClick()
    expect(push.mock.calls).toEqual([
      [{ path: '/assistant', query: { c: 'asc_1' } }],
      [{ path: '/assistant', query: { c: 'asc_2' } }]
    ])
    expect(sessionStorage.getItem(ARMED_KEY)).toBeNull()
  })

  it('stops watching only the conversation whose chat took its turn back', async () => {
    const { router } = routerAt('CustomerList')
    getTurn.mockResolvedValue(turn('RUNNING'))
    handOffAssistantTurn({ conversationId: 'asc_1', targetId: 'task-1', turnId: 'turn-1' })
    handOffAssistantTurn({ conversationId: 'asc_2', targetId: 'task-2', turnId: 'turn-2' })
    reclaimAssistantTurn('asc_1')
    const stop = watchAssistantBackgroundTurn(router)
    await vi.advanceTimersByTimeAsync(5000)
    stop()

    expect(getTurn).toHaveBeenCalledTimes(1)
    expect(getTurn).toHaveBeenCalledWith('task-2', 'turn-2', 0)
  })
})
