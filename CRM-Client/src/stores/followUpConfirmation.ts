import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { logger } from '@/utils/logger'
import { useTeamStore } from '@/stores/team'
import {
  followUpConfirmationApi,
  followUpTaskApi,
  type FollowUpConfirmationResolveResponse,
  type TodoUrgentSummary,
} from '@/api/followUpTask'

const EMPTY_URGENT_SUMMARY: TodoUrgentSummary = {
  urgent_count: 0,
  pending_confirmation_count: 0,
  overdue_count: 0,
  due_today_count: 0,
  unhandled_mention_count: 0,
  open_total: 0,
  open_follow_up_count: 0,
  open_collaboration_count: 0,
  assigned_by_me_open_count: 0,
}

export const useFollowUpConfirmationStore = defineStore('followUpConfirmation', () => {
  const pendingCount = ref(0)
  const urgentSummary = ref<TodoUrgentSummary>({ ...EMPTY_URGENT_SUMMARY })
  const urgentSummaryLoaded = ref(false)
  const resolvingCaseId = ref<string | null>(null)
  const postResolveRefreshError = ref<string | null>(null)
  const teamStore = useTeamStore()

  watch(
    () => teamStore.switchRevision,
    () => {
      urgentSummary.value = { ...EMPTY_URGENT_SUMMARY }
      urgentSummaryLoaded.value = false
      pendingCount.value = 0
    },
  )

  const urgentCount = computed<number>(() =>
    urgentSummaryLoaded.value ? urgentSummary.value.urgent_count : 0,
  )
  const unhandledMentionCount = computed<number>(() => urgentSummary.value.unhandled_mention_count)

  const fetchPendingCount = async (): Promise<void> => {
    const revision = teamStore.switchRevision
    const count = await followUpConfirmationApi.getPendingCount()
    if (revision !== teamStore.switchRevision) return
    pendingCount.value = count
  }

  const fetchUrgentSummary = async (): Promise<TodoUrgentSummary> => {
    const revision = teamStore.switchRevision
    const summary = await followUpTaskApi.getUrgentSummary()
    // 请求期间换了团队：这份结果属于上一个团队，不能写进当前团队的角标
    if (revision !== teamStore.switchRevision) return summary
    urgentSummary.value = summary
    urgentSummaryLoaded.value = true
    pendingCount.value = summary.pending_confirmation_count
    return summary
  }

  const refreshPendingCountAfterResolve = (): void => {
    void fetchPendingCount().catch((error: unknown) => {
      postResolveRefreshError.value = '确认已处理，但待确认数量刷新失败，请稍后重试。'
      logger.warn('[FollowUpConfirmationStore]', 'pendingCountRefresh:failedAfterResolve', {
        errorMessage: error instanceof Error ? error.message : String(error),
      })
    })
    if (urgentSummaryLoaded.value) {
      void fetchUrgentSummary().catch((error: unknown) => {
        logger.warn('[FollowUpConfirmationStore]', 'urgentSummaryRefresh:failedAfterResolve', {
          errorMessage: error instanceof Error ? error.message : String(error),
        })
      })
    }
  }

  const resolveCase = async (caseId: string, replyText: string): Promise<FollowUpConfirmationResolveResponse> => {
    resolvingCaseId.value = caseId
    postResolveRefreshError.value = null
    try {
      const response = await followUpConfirmationApi.resolve(caseId, { reply_text: replyText })
      if (response.decision.resolved) {
        pendingCount.value = Math.max(0, pendingCount.value - 1)
        refreshPendingCountAfterResolve()
      }
      return response
    } finally {
      resolvingCaseId.value = null
    }
  }

  return {
    pendingCount,
    urgentSummary,
    urgentSummaryLoaded,
    urgentCount,
    unhandledMentionCount,
    resolvingCaseId,
    postResolveRefreshError,
    fetchPendingCount,
    fetchUrgentSummary,
    resolveCase,
  }
})
