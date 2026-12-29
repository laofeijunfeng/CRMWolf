import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import {
  internalDiscussionApi,
  type DiscussionInboxItem,
  type DiscussionOpenTarget,
  type RedactedDiscussionThreadResponse,
} from '@/api/internalDiscussion'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useTeamStore } from '@/stores/team'
import { logger } from '@/utils/logger'
import { toast } from 'vue-sonner'

export const useInternalDiscussionInboxStore = defineStore('internalDiscussionInbox', () => {
  const unreadCount = ref(0)
  const filterMode = ref<'unread' | 'all'>('unread')
  const items = ref<DiscussionInboxItem[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const markingAll = ref(false)

  // Standalone redacted reply dialog state (mounted in AppLayout)
  const redactedDialogOpen = ref(false)
  const redactedLoading = ref(false)
  const redactedError = ref<string | null>(null)
  const redactedThread = ref<RedactedDiscussionThreadResponse | null>(null)
  const redactedDiscussionPublicId = ref<string | null>(null)

  const teamStore = useTeamStore()
  const globalSearchStore = useGlobalSearchStore()
  const followUpConfirmationStore = useFollowUpConfirmationStore()

  const syncMergedTodoBadge = (): void => {
    void followUpConfirmationStore.fetchUrgentSummary().catch((err: unknown) => {
      logger.warn('[InternalDiscussionInbox]', '同步待办中心角标失败', { error: err })
    })
  }

  watch(
    () => teamStore.switchRevision,
    () => {
      unreadCount.value = 0
      items.value = []
      error.value = null
      redactedDialogOpen.value = false
      redactedThread.value = null
      redactedDiscussionPublicId.value = null
      redactedError.value = null
    },
  )

  const fetchUnreadCount = async (): Promise<void> => {
    try {
      const response = await internalDiscussionApi.getUnreadCount()
      unreadCount.value = response.unread_count
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '获取 @我的讨论 未读数失败', { error: err })
    }
  }

  const fetchInbox = async (mode?: 'unread' | 'all'): Promise<void> => {
    if (mode !== undefined) {
      filterMode.value = mode
    }
    loading.value = true
    error.value = null
    try {
      const response = await internalDiscussionApi.listInbox(filterMode.value, 30, 0)
      unreadCount.value = response.unread_count
      items.value = response.items
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '获取 @我的讨论 列表失败', { error: err })
      error.value = '加载 @我的讨论 失败，请重试'
    } finally {
      loading.value = false
    }
  }

  const markItemRead = async (notificationPublicId: string): Promise<void> => {
    try {
      const response = await internalDiscussionApi.markRead(notificationPublicId)
      unreadCount.value = response.unread_count
      const target = items.value.find(item => item.notification_public_id === notificationPublicId)
      if (target) {
        target.is_read = true
      }
      if (filterMode.value === 'unread') {
        items.value = items.value.filter(item => item.notification_public_id !== notificationPublicId)
      }
      syncMergedTodoBadge()
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '标记讨论通知已处理失败', { error: err })
    }
  }

  const markAllRead = async (): Promise<void> => {
    if (markingAll.value || unreadCount.value === 0) return
    markingAll.value = true
    try {
      await internalDiscussionApi.markAllRead()
      unreadCount.value = 0
      if (filterMode.value === 'unread') {
        items.value = []
      } else {
        items.value = items.value.map(item => ({ ...item, is_read: true }))
      }
      syncMergedTodoBadge()
      toast.success('已全部标为已处理')
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '全部标为已处理失败', { error: err })
      toast.error('操作失败，请稍后重试')
    } finally {
      markingAll.value = false
    }
  }

  const openAuthorizedTarget = (
    target: DiscussionOpenTarget,
    discussionPublicId: string,
  ): void => {
    const customerId = target.customer_public_id ?? ''
    const journeyId = target.journey_public_id ?? ''
    const activityId = target.activity_id ?? null
    if (customerId !== '') {
      globalSearchStore.openCustomerSheet(customerId, {
        targetPanel: 'followup',
        targetJourneyId: journeyId !== '' ? journeyId : null,
        targetActivityId: activityId,
        targetDiscussionId: discussionPublicId.startsWith('act_') ? null : discussionPublicId,
      })
    }
  }

  const openDiscussionByPublicId = async (
    discussionPublicId: string,
    _options?: { notificationPublicId?: string },
  ): Promise<boolean> => {
    redactedError.value = null
    try {
      // CRM-332: 打开不扣减红点，仅回复或手动点「已处理」才扣减
      const resolved = await internalDiscussionApi.resolve(discussionPublicId, false)

      if (resolved.access_mode === 'full' && resolved.open_target) {
        redactedDialogOpen.value = false
        openAuthorizedTarget(resolved.open_target, resolved.discussion_public_id)
        return true
      }

      if (resolved.redacted_thread) {
        redactedDiscussionPublicId.value = resolved.discussion_public_id
        redactedThread.value = resolved.redacted_thread
        redactedDialogOpen.value = true
        return true
      }

      toast.error('未能打开该讨论')
      return false
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '解析讨论直达目标失败', { error: err })
      toast.error('该讨论不存在或你暂时无权查看')
      return false
    }
  }

  const openInboxItem = async (item: DiscussionInboxItem): Promise<void> => {
    await openDiscussionByPublicId(item.discussion_public_id, {
      notificationPublicId: item.notification_public_id,
    })
  }

  const closeRedactedDialog = (): void => {
    redactedDialogOpen.value = false
  }

  const updateRedactedThread = (thread: RedactedDiscussionThreadResponse): void => {
    redactedThread.value = thread
    void fetchUnreadCount()
    syncMergedTodoBadge()
  }

  return {
    unreadCount,
    filterMode,
    items,
    loading,
    error,
    markingAll,
    redactedDialogOpen,
    redactedLoading,
    redactedError,
    redactedThread,
    redactedDiscussionPublicId,
    fetchUnreadCount,
    fetchInbox,
    markItemRead,
    markAllRead,
    openAuthorizedTarget,
    openDiscussionByPublicId,
    openInboxItem,
    closeRedactedDialog,
    updateRedactedThread,
  }
})
