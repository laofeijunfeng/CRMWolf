import { defineStore, getActivePinia } from 'pinia'
import { ref, watch } from 'vue'
import {
  globalSearchApi,
  type RecentEntityType,
  type RecentViewItem,
} from '@/api/globalSearch'
import { useTeamStore } from '@/stores/team'

export type GlobalSearchActiveSheet =
  | {
      type: 'customer'
      customerId: string
      targetPanel?: 'customer-info' | 'followup' | 'journeys' | 'collaboration' | null
      targetActivityId?: number | null
      targetDiscussionId?: string | null
    }
  | {
      type: 'opportunity'
      opportunityId: string
      targetDiscussionId?: string | null
    }
  | {
      type: 'contract'
      contractId: number
      targetDiscussionId?: string | null
    }
  | {
      type: 'invoice'
      invoiceId: number
    }
  | {
      type: 'deal_journey'
      customerId: string
      journeyId: string
      journeyName?: string
      targetDiscussionId?: string | null
    }

const CONTACT_SUPPRESSION_WINDOW_MS = 4000

export const useGlobalSearchStore = defineStore('globalSearch', () => {
  const modalOpen = ref(false)
  const activeSheet = ref<GlobalSearchActiveSheet | null>(null)
  const recentViews = ref<RecentViewItem[]>([])
  const recentLoading = ref(false)
  const recentError = ref<string | null>(null)
  /** Bumped when search hands off a query to an already-mounted SalesAssistantChat. */
  const assistantPromptRevision = ref(0)

  // Suppress duplicate customer recent-view recording right after opening a customer via a contact result.
  const suppressedCustomerView = ref<{ customerId: string; until: number } | null>(null)

  const teamStore = useTeamStore()
  watch(
    () => teamStore.switchRevision,
    () => {
      modalOpen.value = false
      activeSheet.value = null
      recentViews.value = []
      recentError.value = null
      suppressedCustomerView.value = null
    },
  )

  const openModal = (): void => {
    modalOpen.value = true
  }

  const closeModal = (): void => {
    modalOpen.value = false
  }

  const toggleModal = (): void => {
    modalOpen.value = !modalOpen.value
  }

  const closeActiveSheet = (): void => {
    activeSheet.value = null
  }

  const openCustomerSheet = (
    customerId: string,
    options?: {
      targetPanel?: 'customer-info' | 'followup' | 'journeys' | 'collaboration' | null
      targetActivityId?: number | null
      targetDiscussionId?: string | null
      fromContactId?: string | null
    },
  ): void => {
    if (options?.fromContactId !== undefined && options.fromContactId !== null && options.fromContactId !== '') {
      suppressedCustomerView.value = {
        customerId,
        until: Date.now() + CONTACT_SUPPRESSION_WINDOW_MS,
      }
      void recordRecentView('contact', options.fromContactId)
    }
    modalOpen.value = false
    activeSheet.value = {
      type: 'customer',
      customerId,
      targetPanel: options?.targetPanel ?? null,
      targetActivityId: options?.targetActivityId ?? null,
      ...(options?.targetDiscussionId !== undefined && options.targetDiscussionId !== null && options.targetDiscussionId !== ''
        ? { targetDiscussionId: options.targetDiscussionId }
        : {}),
    }
  }

  const openOpportunitySheet = (
    opportunityId: string,
    options?: { targetDiscussionId?: string | null },
  ): void => {
    modalOpen.value = false
    activeSheet.value = {
      type: 'opportunity',
      opportunityId,
      ...(options?.targetDiscussionId !== undefined && options.targetDiscussionId !== null && options.targetDiscussionId !== ''
        ? { targetDiscussionId: options.targetDiscussionId }
        : {}),
    }
  }

  const openContractSheet = (
    contractId: number,
    options?: { targetDiscussionId?: string | null },
  ): void => {
    if (!Number.isFinite(contractId) || contractId <= 0) return
    modalOpen.value = false
    activeSheet.value = {
      type: 'contract',
      contractId,
      ...(options?.targetDiscussionId !== undefined && options.targetDiscussionId !== null && options.targetDiscussionId !== ''
        ? { targetDiscussionId: options.targetDiscussionId }
        : {}),
    }
  }

  const openInvoiceSheet = (invoiceId: number): void => {
    if (!Number.isFinite(invoiceId) || invoiceId <= 0) return
    modalOpen.value = false
    activeSheet.value = { type: 'invoice', invoiceId }
  }

  const openDealJourneySheet = (
    customerId: string,
    journeyId: string,
    journeyName?: string,
    options?: { targetDiscussionId?: string | null },
  ): void => {
    if (!customerId || !journeyId) return
    modalOpen.value = false
    activeSheet.value = {
      type: 'deal_journey',
      customerId,
      journeyId,
      ...(journeyName !== undefined ? { journeyName } : {}),
      ...(options?.targetDiscussionId !== undefined && options.targetDiscussionId !== null && options.targetDiscussionId !== ''
        ? { targetDiscussionId: options.targetDiscussionId }
        : {}),
    }
  }

  const fetchRecentViews = async (signal?: AbortSignal): Promise<void> => {
    recentLoading.value = true
    recentError.value = null
    try {
      const response = await globalSearchApi.listRecentViews(8, signal)
      recentViews.value = response.items
    } catch (error: unknown) {
      if (isAbortError(error)) return
      recentError.value = '最近看过加载失败'
    } finally {
      recentLoading.value = false
    }
  }

  const recordRecentView = async (
    entityType: RecentEntityType,
    entityId: string,
  ): Promise<void> => {
    const trimmed = entityId.trim()
    if (!trimmed) return

    if (entityType === 'customer' && suppressedCustomerView.value !== null) {
      const { customerId, until } = suppressedCustomerView.value
      if (customerId === trimmed && Date.now() <= until) {
        suppressedCustomerView.value = null
        return
      }
      if (Date.now() > until) {
        suppressedCustomerView.value = null
      }
    }

    try {
      await globalSearchApi.recordRecentView(entityType, trimmed)
    } catch {
      // Silent best-effort tracking; never disturb detail sheets.
    }
  }

  const notifyAssistantPromptReady = (): void => {
    assistantPromptRevision.value += 1
  }

  return {
    modalOpen,
    activeSheet,
    recentViews,
    recentLoading,
    recentError,
    assistantPromptRevision,
    openModal,
    closeModal,
    toggleModal,
    closeActiveSheet,
    openCustomerSheet,
    openOpportunitySheet,
    openContractSheet,
    openInvoiceSheet,
    openDealJourneySheet,
    fetchRecentViews,
    recordRecentView,
    notifyAssistantPromptReady,
  }
})

function isAbortError(error: unknown): boolean {
  if (error instanceof DOMException && error.name === 'AbortError') return true
  if (typeof error === 'object' && error !== null) {
    const rec = error as Record<string, unknown>
    if (rec['code'] === 'ERR_CANCELED' || rec['name'] === 'CanceledError' || rec['name'] === 'AbortError') {
      return true
    }
  }
  return false
}

/**
 * Safe fire-and-forget recent-view reporter for DetailSheets (works even in isolated unit tests without Pinia).
 */
export function reportRecentViewSilently(
  entityType: RecentEntityType,
  entityId: string | number | null | undefined,
): void {
  if (entityId === null || entityId === undefined) return
  if (getActivePinia() === undefined) return
  const store = useGlobalSearchStore()
  void store.recordRecentView(entityType, String(entityId))
}
