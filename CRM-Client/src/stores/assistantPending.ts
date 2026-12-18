import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { assistantConversationsApi } from '@/api/assistantConversations'
import type { PendingSummary } from '@/schemas/assistantConversations'
import { useTeamStore } from '@/stores/team'
import { logger } from '@/utils/logger'

/**
 * 销售助手待处理汇总：侧栏「销售助手」角标、移动端「助手」角标、助手顶栏与底部摘要行共用同一份数据。
 * 刷新时机由调用方决定（挂载、每 45 秒、窗口聚焦、一轮结束），store 自己不定时。
 */
export const useAssistantPendingStore = defineStore('assistantPending', () => {
  const teamStore = useTeamStore()
  const summary = ref<PendingSummary | null>(null)
  /** 当前汇总所属的团队；null 表示还没有可展示的汇总。 */
  const loadedTeamId = ref<number | null>(null)
  const pendingTotal = computed(() => summary.value?.total ?? 0)

  const clear = (): void => {
    summary.value = null
    loadedTeamId.value = null
  }

  const fetchSummary = async (): Promise<void> => {
    const teamId = teamStore.currentTeam?.id ?? null
    if (loadedTeamId.value !== teamId) {
      // 换团队后旧数字立即失效，不等新请求返回。
      summary.value = null
      loadedTeamId.value = teamId
    }
    try {
      const next = await assistantConversationsApi.pendingSummary()
      // 请求期间团队又变了：这份结果属于上一个团队，丢弃。
      if (loadedTeamId.value !== teamId) return
      summary.value = next
    } catch (error) {
      logger.warn('[AssistantPendingStore]', 'pendingSummary:failed', {
        errorMessage: error instanceof Error ? error.message : String(error)
      })
    }
  }

  watch(() => teamStore.currentTeam?.id ?? null, () => clear())

  return {
    summary,
    loadedTeamId,
    pendingTotal,
    fetchSummary,
    clear
  }
})
