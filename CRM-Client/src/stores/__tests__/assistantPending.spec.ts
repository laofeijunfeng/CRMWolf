import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import type { TeamResponse } from '@/api/team'
import type { PendingSummary } from '@/schemas/assistantConversations'

const apiMocks = vi.hoisted(() => ({
  pendingSummary: vi.fn(),
}))
const logger = vi.hoisted(() => ({
  warn: vi.fn(),
}))

vi.mock('@/api/assistantConversations', () => ({
  assistantConversationsApi: apiMocks,
}))
vi.mock('@/utils/logger', () => ({ logger }))

import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useTeamStore } from '@/stores/team'

const team = (id: number): TeamResponse => ({
  id, name: `团队 ${id}`, code: `T${id}`, owner_id: '1', created_at: '2026-01-01T00:00:00Z'
})

const summaryWithTotal = (total: number): PendingSummary => ({
  total, confirm: total, supplement: 0, reconcile: 0, items: []
})

describe('useAssistantPendingStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    useTeamStore().currentTeam = team(7)
  })

  it('stores the fetched summary so the sidebar, bottom nav and assistant page share one total', async () => {
    apiMocks.pendingSummary.mockResolvedValue(summaryWithTotal(4))
    const store = useAssistantPendingStore()

    await store.fetchSummary()

    expect(apiMocks.pendingSummary).toHaveBeenCalledOnce()
    expect(store.pendingTotal).toBe(4)
    expect(store.loadedTeamId).toBe(7)
  })

  it('keeps the last known total and does not throw when the request fails', async () => {
    apiMocks.pendingSummary.mockResolvedValueOnce(summaryWithTotal(4))
    const store = useAssistantPendingStore()
    await store.fetchSummary()
    apiMocks.pendingSummary.mockRejectedValueOnce(new Error('timeout'))

    await expect(store.fetchSummary()).resolves.toBeUndefined()

    expect(store.pendingTotal).toBe(4)
    expect(logger.warn).toHaveBeenCalledOnce()
  })

  it('clears the numbers as soon as the team changes and reloads them for the new team', async () => {
    apiMocks.pendingSummary.mockResolvedValue(summaryWithTotal(4))
    const store = useAssistantPendingStore()
    await store.fetchSummary()

    useTeamStore().currentTeam = team(8)
    await nextTick()

    expect(store.summary).toBeNull()
    expect(store.pendingTotal).toBe(0)
    expect(store.loadedTeamId).toBeNull()

    apiMocks.pendingSummary.mockResolvedValue(summaryWithTotal(1))
    await store.fetchSummary()

    expect(store.loadedTeamId).toBe(8)
    expect(store.pendingTotal).toBe(1)
  })

  it('drops a response that arrives after the team changed', async () => {
    let resolveSummary: (value: PendingSummary) => void = () => undefined
    apiMocks.pendingSummary.mockReturnValue(new Promise<PendingSummary>((resolve) => {
      resolveSummary = resolve
    }))
    const store = useAssistantPendingStore()

    const pending = store.fetchSummary()
    useTeamStore().currentTeam = team(8)
    await nextTick()
    resolveSummary(summaryWithTotal(9))
    await pending

    expect(store.summary).toBeNull()
    expect(store.pendingTotal).toBe(0)
  })
})
