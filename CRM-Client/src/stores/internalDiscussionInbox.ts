import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import {
  internalDiscussionApi,
  type DiscussionInboxItem,
  type DiscussionOpenTarget,
  type RedactedDiscussionThreadResponse,
} from '@/api/internalDiscussion'
import { useGlobalSearchStore } from '@/stores/globalSearch'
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
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '标记讨论通知已读失败', { error: err })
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
      toast.success('已全部标为已读')
    } catch (err: unknown) {
      logger.warn('[InternalDiscussionInbox]', '全部标为已读失败', { error: err })
      toast.error('操作失败，请稍后重试')
    } finally {
      markingAll.value = false
    }
  }

  const openAuthorizedTarget = (
    target: DiscussionOpenTarget,
    discussionPublicId: string,
  ): void => {
    if (
      target.entity_type === 'CUSTOMER'
      && target.customer_public_id !== null
      && target.customer_public_id !== undefined
      && target.customer_public_id !== ''
    ) {
      globalSearchStore.openCustomerSheet(target.customer_public_id, {
        targetPanel: 'collaboration',
        targetDiscussionId: discussionPublicId,
      })
      return
    }
    if (
      target.entity_type === 'OPPORTUNITY'
      && target.opportunity_public_id !== null
      && target.opportunity_public_id !== undefined
      && target.opportunity_public_id !== ''
    ) {
      globalSearchStore.openOpportunitySheet(target.opportunity_public_id, {
        targetDiscussionId: discussionPublicId,
      })
      return
    }
    if (
      target.entity_type === 'DEAL_JOURNEY'
      && target.customer_public_id !== null
      && target.customer_public_id !== undefined
      && target.customer_public_id !== ''
      && target.journey_public_id !== null
      && target.journey_public_id !== undefined
      && target.journey_public_id !== ''
    ) {
      globalSearchStore.openDealJourneySheet(
        target.customer_public_id,
        target.journey_public_id,
        undefined,
        { targetDiscussionId: discussionPublicId },
      )
      return
    }
    if (
      target.entity_type === 'CONTRACT'
      && target.contract_id !== null
      && target.contract_id !== undefined
      && target.contract_id > 0
    ) {
      globalSearchStore.openContractSheet(target.contract_id, {
        targetDiscussionId: discussionPublicId,
      })
    }
  }

  const openDiscussionByPublicId = async (
    discussionPublicId: string,
    options?: { notificationPublicId?: string },
  ): Promise<boolean> => {
    redactedError.value = null
    try {
      const resolved = await internalDiscussionApi.resolve(discussionPublicId, true)
      if (options?.notificationPublicId !== undefined && options.notificationPublicId !== '') {
        const target = items.value.find(
          item => item.notification_public_id === options.notificationPublicId,
        )
        if (target && !target.is_read) {
          target.is_read = true
          if (filterMode.value === 'unread') {
            items.value = items.value.filter(
              item => item.notification_public_id !== options.notificationPublicId,
            )
          }
        }
      }
      void fetchUnreadCount()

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
