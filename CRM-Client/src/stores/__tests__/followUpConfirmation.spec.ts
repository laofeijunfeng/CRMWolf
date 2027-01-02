import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import type { FollowUpConfirmationResolveResponse, TodoUrgentSummary } from '@/api/followUpTask'

const apiMocks = vi.hoisted(() => ({
  getPendingCount: vi.fn(),
  resolve: vi.fn(),
}))
const taskApiMocks = vi.hoisted(() => ({
  getUrgentSummary: vi.fn(),
}))
const logger = vi.hoisted(() => ({
  warn: vi.fn(),
}))

vi.mock('@/api/followUpTask', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/followUpTask')>()
  return {
    ...original,
    followUpConfirmationApi: apiMocks,
    followUpTaskApi: taskApiMocks,
  }
})
vi.mock('@/utils/logger', () => ({ logger }))

import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useTeamStore } from '@/stores/team'

const resolvedResponse: FollowUpConfirmationResolveResponse = {
  case: null,
  decision: {
    action: 'COMPLETE',
    confidence: 1,
    reason: '用户确认已完成',
    resolved: true,
    proposed_due_at: null,
    proposed_due_at_text: null,
  },
  application: {
    status: 'APPLIED',
    case_public_id: 'fuc_case_1',
    task_public_id: 'fut_1',
    action: 'COMPLETE',
    skip_reason: null,
    execution_results: [],
  },
  assistant_follow_up_prompt: null,
  usage_policy: { rule: 'application service' },
}

describe('useFollowUpConfirmationStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    apiMocks.getPendingCount.mockResolvedValue(1)
    apiMocks.resolve.mockResolvedValue(resolvedResponse)
  })

  it('loads the lightweight pending count used by existing navigation status', async () => {
    apiMocks.getPendingCount.mockResolvedValue(108)
    const store = useFollowUpConfirmationStore()

    await store.fetchPendingCount()

    expect(store.pendingCount).toBe(108)
  })

  it('resolves a task-owned case and refreshes only the lightweight count', async () => {
    apiMocks.getPendingCount.mockResolvedValue(0)
    const store = useFollowUpConfirmationStore()
    store.pendingCount = 1

    const result = await store.resolveCase('fuc_case_1', '已完成')

    expect(apiMocks.resolve).toHaveBeenCalledWith('fuc_case_1', { reply_text: '已完成' })
    expect(apiMocks.getPendingCount).toHaveBeenCalledOnce()
    expect(result).toEqual(resolvedResponse)
    expect(store.pendingCount).toBe(0)
    expect(store.resolvingCaseId).toBeNull()
  })

  it('keeps a successful resolution authoritative when count refresh fails', async () => {
    apiMocks.getPendingCount.mockRejectedValue(new Error('count refresh unavailable'))
    const store = useFollowUpConfirmationStore()
    store.pendingCount = 1

    const result = await store.resolveCase('fuc_case_1', '已完成')

    expect(result).toEqual(resolvedResponse)
    expect(store.pendingCount).toBe(0)
    expect(store.postResolveRefreshError).toBe('确认已处理，但待确认数量刷新失败，请稍后重试。')
    expect(store.resolvingCaseId).toBeNull()
  })

  it('never shows the previous team urgent count after switching teams (CRM-338)', async () => {
    const urgentSummary = (urgentCount: number): TodoUrgentSummary => ({
      urgent_count: urgentCount,
      pending_confirmation_count: 0,
      overdue_count: urgentCount,
      due_today_count: 0,
      unhandled_mention_count: 0,
      open_total: urgentCount,
      open_follow_up_count: urgentCount,
      open_collaboration_count: 0,
      assigned_by_me_open_count: 0,
    })
    const store = useFollowUpConfirmationStore()
    const teamStore = useTeamStore()
    taskApiMocks.getUrgentSummary.mockResolvedValueOnce(urgentSummary(9))
    await store.fetchUrgentSummary()
    expect(store.urgentCount).toBe(9)

    let resolvePreviousTeam: (value: TodoUrgentSummary) => void = () => undefined
    taskApiMocks.getUrgentSummary.mockReturnValueOnce(
      new Promise<TodoUrgentSummary>((resolve) => { resolvePreviousTeam = resolve }),
    )
    const previousTeamRequest = store.fetchUrgentSummary()
    teamStore.switchRevision += 1
    await nextTick()
    expect(store.urgentCount).toBe(0)

    resolvePreviousTeam(urgentSummary(9))
    await previousTeamRequest
    expect(store.urgentCount).toBe(0)

    taskApiMocks.getUrgentSummary.mockResolvedValueOnce(urgentSummary(2))
    await store.fetchUrgentSummary()
    expect(store.urgentCount).toBe(2)
  })
})
