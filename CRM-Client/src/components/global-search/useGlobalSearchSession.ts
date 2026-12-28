import {
  computed,
  onBeforeUnmount,
  ref,
  watch,
  type Component,
  type ComputedRef,
  type Ref,
} from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import { assistantConversationsApi } from '@/api/assistantConversations'
import {
  globalSearchApi,
  type ActivitySearchItem,
  type ActivitySearchResponse,
  type QuickSearchGroup,
  type QuickSearchItem,
  type QuickSearchResponse,
  type RecentViewItem,
  type SearchBadge,
  type SearchFilterType,
} from '@/api/globalSearch'
import { APPROVALS_PATH, canShowBusinessNavItem } from '@/businessNavigation'
import type { StatusType } from '@/components/crmwolf/StatusBadge.vue'
import { stashAssistantSearchPrompt } from '@/components/sales-assistant/assistantSearchPrompt'
import { useApprovalStore } from '@/stores/approval'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { usePermissionStore } from '@/stores/permissions'
import { ENTITY_TYPE_ICONS, getEntityIcon } from '@/utils/entityIcons'
export type ActiveTab = SearchFilterType | 'activities'

export interface CategoryTabSpec {
  key: ActiveTab
  label: string
  isActivities?: boolean
}

export interface QuickPageEntry {
  path: string
  label: string
  hint?: string
  icon: Component
  badge?: string | undefined
  badgeTone: 'danger' | 'brand' | 'neutral'
}

export type ZeroNavItem =
  | { kind: 'recent'; item: RecentViewItem }
  | { kind: 'page'; item: QuickPageEntry }

export const CATEGORY_TABS: readonly CategoryTabSpec[] = [
  { key: 'all', label: '全部' },
  { key: 'customer', label: '客户' },
  { key: 'contact', label: '联系人' },
  { key: 'opportunity', label: '商机' },
  { key: 'contract', label: '合同' },
  { key: 'invoice', label: '发票' },
]

export type GlobalSearchPrimaryActionKind =
  | 'open-zero-item'
  | 'open-quick-item'
  | 'flush-quick-search'
  | 'search-activities'
  | 'open-activity-item'
  | 'ask-assistant'
  | 'retry-search'
export interface GlobalSearchPrimaryAction {
  kind: GlobalSearchPrimaryActionKind
  label: string
  disabled: boolean
  run: () => void
}
const DEBOUNCE_MS = 150
const SKELETON_DELAY_MS = 280

export interface GlobalSearchSession {
  modalOpen: Ref<boolean>
  recentViews: Ref<RecentViewItem[]>
  recentLoading: Ref<boolean>
  recentError: Ref<string | null>
  query: Ref<string>
  activeTab: Ref<ActiveTab>
  activeIndex: Ref<number>
  isComposing: Ref<boolean>
  handoffBusy: Ref<boolean>
  quickResponse: Ref<QuickSearchResponse | null>
  quickLoading: Ref<boolean>
  quickShowSkeleton: Ref<boolean>
  quickError: Ref<string | null>
  quickDebouncePending: Ref<boolean>
  activityResponse: Ref<ActivitySearchResponse | null>
  activityLoading: Ref<boolean>
  activityShowSkeleton: Ref<boolean>
  activityError: Ref<string | null>
  lastActivityQuery: Ref<string>
  recentShowSkeleton: Ref<boolean>
  trimmedQuery: ComputedRef<string>
  isZeroInput: ComputedRef<boolean>
  isActivitiesTab: ComputedRef<boolean>
  needsActivitySubmit: ComputedRef<boolean>
  quickPages: ComputedRef<QuickPageEntry[]>
  zeroNavItems: ComputedRef<ZeroNavItem[]>
  visibleGroups: ComputedRef<QuickSearchGroup[]>
  flatQuickItems: ComputedRef<QuickSearchItem[]>
  activityItems: ComputedRef<ActivitySearchItem[]>
  currentItemCount: ComputedRef<number>
  isTier1ZeroHit: ComputedRef<boolean>
  primaryAction: ComputedRef<GlobalSearchPrimaryAction>
  canTriggerPrimaryAction: ComputedRef<boolean>
  hasActiveSheet: ComputedRef<boolean>
  tabCount: (key: ActiveTab) => number | null
  flatIndexFor: (groupIndex: number, itemIndex: number) => number
  loadRecentViewsOnOpen: () => Promise<void>
  runQuickSearch: (searchQuery: string, filterType: SearchFilterType) => Promise<void>
  flushQuickSearch: () => boolean
  runActivitySearch: (searchQuery?: string) => Promise<void>
  selectTab: (tab: ActiveTab) => void
  switchToActivitiesTab: () => void
  openQuickItem: (item: QuickSearchItem) => void
  openActivityItem: (item: ActivitySearchItem) => void
  openRecentItem: (item: RecentViewItem) => void
  openQuickPage: (page: QuickPageEntry) => void
  askSalesAssistant: () => Promise<void>
  clearQuery: () => void
  setQuery: (value: string) => void
  setComposing: (value: boolean) => void
  closeModal: () => void
  triggerPrimaryAction: () => void
  recentEntityIcon: (entityType: RecentViewItem['entity_type']) => Component
}
function formatBadgeWithUnit(count: number, suffix: string): string | undefined {
  if (count <= 0) return undefined
  const label = count > 99 ? '99+' : String(count)
  return `${label} ${suffix}`
}

function isCanceled(error: unknown): boolean {
  if (error instanceof DOMException && error.name === 'AbortError') return true
  if (typeof error === 'object' && error !== null) {
    const rec = error as Record<string, unknown>
    return rec['code'] === 'ERR_CANCELED' || rec['name'] === 'CanceledError' || rec['name'] === 'AbortError'
  }
  return false
}

export function recentEntityIcon(entityType: RecentViewItem['entity_type']): Component {
  return getEntityIcon(entityType === 'deal_journey' ? 'journey' : entityType)
}

export function resolveSearchBadgeProps(badge: SearchBadge): {
  type: StatusType
  status: string
  label: string
} {
  switch (badge.tone) {
    case 'success':
      return { type: 'generic', status: 'success', label: badge.label }
    case 'warning':
      return { type: 'generic', status: 'warning', label: badge.label }
    case 'danger':
      return { type: 'generic', status: 'danger', label: badge.label }
    case 'info':
    case 'brand':
      return { type: 'agentFact', status: badge.label, label: badge.label }
    default:
      return { type: 'generic', status: 'inactive', label: badge.label }
  }
}
export function useGlobalSearchSession(): GlobalSearchSession {
  const router = useRouter()
  const globalSearchStore = useGlobalSearchStore()
  const permissionStore = usePermissionStore()
  const approvalStore = useApprovalStore()
  const confirmationStore = useFollowUpConfirmationStore()
  const assistantPendingStore = useAssistantPendingStore()

  const { modalOpen, activeSheet, recentViews, recentLoading, recentError } = storeToRefs(globalSearchStore)
  const { pendingCount: pendingApprovalCount } = storeToRefs(approvalStore)
  const { pendingCount: pendingConfirmationCount } = storeToRefs(confirmationStore)
  const { pendingTotal: pendingAssistantTotal } = storeToRefs(assistantPendingStore)

  const query = ref('')
  const activeTab = ref<ActiveTab>('all')
  const activeIndex = ref(0)
  const isComposing = ref(false)
  const handoffBusy = ref(false)

  // Tier-1 state
  const quickResponse = ref<QuickSearchResponse | null>(null)
  const quickLoading = ref(false)
  const quickShowSkeleton = ref(false)
  const quickError = ref<string | null>(null)
  const quickDebouncePending = ref(false)

  // Tier-2 on-demand state
  const activityResponse = ref<ActivitySearchResponse | null>(null)
  const activityLoading = ref(false)
  const activityShowSkeleton = ref(false)
  const activityError = ref<string | null>(null)
  const lastActivityQuery = ref('')

  // Zero-state skeleton timer
  const recentShowSkeleton = ref(false)

  let debounceTimer: number | undefined
  let quickSkeletonTimer: number | undefined
  let activitySkeletonTimer: number | undefined
  let recentSkeletonTimer: number | undefined
  let quickAbortController: AbortController | null = null
  let activityAbortController: AbortController | null = null
  let recentAbortController: AbortController | null = null
  let quickReqSeq = 0
  let activityReqSeq = 0

  const trimmedQuery = computed(() => query.value.trim())
  const isZeroInput = computed(() => trimmedQuery.value.length === 0)
  const isActivitiesTab = computed(() => activeTab.value === 'activities')
  const hasActiveSheet = computed(() => activeSheet.value !== null)
  const needsActivitySubmit = computed(
    () => isActivitiesTab.value && trimmedQuery.value !== '' && trimmedQuery.value !== lastActivityQuery.value,
  )

  const quickPages = computed<QuickPageEntry[]>(() => {
    const canShow = (path: string): boolean => {
      if (permissionStore.loadState !== 'ready') {
        return path === '/assistant'
      }
      return canShowBusinessNavItem(path, permissionStore.hasAnyPermission)
    }

    const list: QuickPageEntry[] = []
    if (canShow(APPROVALS_PATH)) {
      list.push({
        path: APPROVALS_PATH,
        label: '审批中心',
        icon: ENTITY_TYPE_ICONS.approval,
        badge: formatBadgeWithUnit(pendingApprovalCount.value, '条待我审批'),
        badgeTone: 'danger',
      })
    }
    if (canShow('/customer-tracking')) {
      list.push({
        path: '/customer-tracking',
        label: '客户追踪',
        icon: ENTITY_TYPE_ICONS.tracking,
        badge: formatBadgeWithUnit(pendingConfirmationCount.value, '条待确认'),
        badgeTone: 'neutral',
      })
    }
    if (canShow('/assistant')) {
      list.push({
        path: '/assistant',
        label: '销售助手',
        hint: '问数据、记跟进',
        icon: ENTITY_TYPE_ICONS.assistant,
        badge: formatBadgeWithUnit(pendingAssistantTotal.value, '条待处理'),
        badgeTone: 'brand',
      })
    }
    return list
  })

  const zeroNavItems = computed<ZeroNavItem[]>(() => [
    ...recentViews.value.map((item): ZeroNavItem => ({ kind: 'recent', item })),
    ...quickPages.value.map((item): ZeroNavItem => ({ kind: 'page', item })),
  ])

  const visibleGroups = computed<QuickSearchGroup[]>(() => quickResponse.value?.groups ?? [])

  const flatQuickItems = computed<QuickSearchItem[]>(() =>
    visibleGroups.value.flatMap(group => group.items),
  )

  const activityItems = computed<ActivitySearchItem[]>(() => activityResponse.value?.items ?? [])

  const currentItemCount = computed(() => {
    if (isZeroInput.value) return zeroNavItems.value.length
    if (isActivitiesTab.value) return activityItems.value.length
    return flatQuickItems.value.length
  })

  const isTier1ZeroHit = computed(
    () =>
      !isZeroInput.value &&
      !isActivitiesTab.value &&
      !quickLoading.value &&
      !quickDebouncePending.value &&
      quickResponse.value !== null &&
      quickResponse.value.query === trimmedQuery.value &&
      flatQuickItems.value.length === 0,
  )

  const primaryAction = computed<GlobalSearchPrimaryAction>(() => {
    if (isZeroInput.value) {
      const target = zeroNavItems.value[activeIndex.value] ?? zeroNavItems.value[0]
      return {
        kind: 'open-zero-item',
        label: '打开',
        disabled: target === undefined,
        run: (): void => {
          if (target === undefined) return
          if (target.kind === 'recent') openRecentItem(target.item)
          else openQuickPage(target.item)
        },
      }
    }

    if (isActivitiesTab.value) {
      if (needsActivitySubmit.value) {
        return {
          kind: 'search-activities',
          label: '搜跟进内容',
          disabled: activityLoading.value,
          run: (): void => {
            void runActivitySearch()
          },
        }
      }
      if (activityError.value !== null) {
        return {
          kind: 'retry-search',
          label: '重新加载',
          disabled: activityLoading.value,
          run: (): void => {
            void runActivitySearch()
          },
        }
      }
      if (activityResponse.value === null) {
        return {
          kind: 'search-activities',
          label: '搜跟进内容',
          disabled: activityLoading.value,
          run: (): void => {
            void runActivitySearch()
          },
        }
      }
      const targetActivity = activityItems.value[activeIndex.value] ?? activityItems.value[0]
      if (targetActivity !== undefined) {
        return {
          kind: 'open-activity-item',
          label: '打开客户时间线',
          disabled: activityLoading.value,
          run: (): void => {
            openActivityItem(targetActivity)
          },
        }
      }
      return {
        kind: 'ask-assistant',
        label: '去销售助手问',
        disabled: activityLoading.value || handoffBusy.value,
        run: (): void => {
          void askSalesAssistant()
        },
      }
    }

    if (quickDebouncePending.value) {
      return {
        kind: 'flush-quick-search',
        label: '立即搜索',
        disabled: quickLoading.value,
        run: (): void => {
          flushQuickSearch()
        },
      }
    }
    if (quickError.value !== null) {
      return {
        kind: 'retry-search',
        label: '重新加载',
        disabled: quickLoading.value,
        run: (): void => {
          void runQuickSearch(trimmedQuery.value, activeTab.value === 'activities' ? 'all' : activeTab.value)
        },
      }
    }
    if (quickResponse.value?.query !== trimmedQuery.value) {
      return {
        kind: 'flush-quick-search',
        label: '立即搜索',
        disabled: quickLoading.value,
        run: (): void => {
          flushQuickSearch()
        },
      }
    }

    const targetQuick = flatQuickItems.value[activeIndex.value] ?? flatQuickItems.value[0]
    if (targetQuick !== undefined) {
      return {
        kind: 'open-quick-item',
        label: '打开详情',
        disabled: quickLoading.value,
        run: (): void => {
          openQuickItem(targetQuick)
        },
      }
    }

    return {
      kind: 'search-activities',
      label: '搜跟进内容',
      disabled: quickLoading.value,
      run: (): void => {
        switchToActivitiesTab()
      },
    }
  })

  const canTriggerPrimaryAction = computed(() => !primaryAction.value.disabled)
  function tabCount(key: ActiveTab): number | null {
    if (key === 'activities') {
      if (activityResponse.value !== null && lastActivityQuery.value === trimmedQuery.value) {
        return activityResponse.value.total
      }
      return null
    }
    const counts = quickResponse.value?.counts
    if (!counts) return null
    return counts[key]
  }

  function flatIndexFor(groupIndex: number, itemIndex: number): number {
    let offset = 0
    for (let i = 0; i < groupIndex; i += 1) {
      offset += visibleGroups.value[i]?.items.length ?? 0
    }
    return offset + itemIndex
  }

  function clearTimersAndRequests(): void {
    if (debounceTimer !== undefined) {
      window.clearTimeout(debounceTimer)
      debounceTimer = undefined
    }
    quickDebouncePending.value = false
    if (quickSkeletonTimer !== undefined) {
      window.clearTimeout(quickSkeletonTimer)
      quickSkeletonTimer = undefined
    }
    if (activitySkeletonTimer !== undefined) {
      window.clearTimeout(activitySkeletonTimer)
      activitySkeletonTimer = undefined
    }
    if (recentSkeletonTimer !== undefined) {
      window.clearTimeout(recentSkeletonTimer)
      recentSkeletonTimer = undefined
    }
    quickAbortController?.abort()
    quickAbortController = null
    activityAbortController?.abort()
    activityAbortController = null
    recentAbortController?.abort()
    recentAbortController = null
  }

  async function loadRecentViewsOnOpen(): Promise<void> {
    recentAbortController?.abort()
    recentAbortController = new AbortController()
    recentShowSkeleton.value = false
    if (recentSkeletonTimer !== undefined) window.clearTimeout(recentSkeletonTimer)
    recentSkeletonTimer = window.setTimeout(() => {
      if (recentLoading.value && recentViews.value.length === 0) {
        recentShowSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)
    await globalSearchStore.fetchRecentViews(recentAbortController.signal)
    if (recentSkeletonTimer !== undefined) {
      window.clearTimeout(recentSkeletonTimer)
      recentSkeletonTimer = undefined
    }
    recentShowSkeleton.value = false
  }

  async function runQuickSearch(searchQuery: string, filterType: SearchFilterType): Promise<void> {
    const cleaned = searchQuery.trim()
    if (!cleaned) return
    quickAbortController?.abort()
    const controller = new AbortController()
    quickAbortController = controller
    const seq = ++quickReqSeq

    quickLoading.value = true
    quickError.value = null
    quickShowSkeleton.value = false
    if (quickSkeletonTimer !== undefined) window.clearTimeout(quickSkeletonTimer)
    quickSkeletonTimer = window.setTimeout(() => {
      if (quickLoading.value && seq === quickReqSeq) {
        quickShowSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)

    try {
      const res = await globalSearchApi.quickSearch({
        q: cleaned,
        type: filterType,
        limit: filterType === 'all' ? 5 : 20,
        signal: controller.signal,
      })
      if (seq !== quickReqSeq) return
      quickResponse.value = res
      activeIndex.value = 0
    } catch (error: unknown) {
      if (isCanceled(error) || seq !== quickReqSeq) return
      quickError.value = '搜索请求失败，请重试'
    } finally {
      if (seq === quickReqSeq) {
        quickLoading.value = false
        quickShowSkeleton.value = false
        if (quickSkeletonTimer !== undefined) {
          window.clearTimeout(quickSkeletonTimer)
          quickSkeletonTimer = undefined
        }
      }
    }
  }

  async function runActivitySearch(searchQuery?: string): Promise<void> {
    const cleaned = (searchQuery ?? query.value).trim()
    if (!cleaned) return
    activityAbortController?.abort()
    const controller = new AbortController()
    activityAbortController = controller
    const seq = ++activityReqSeq

    activityLoading.value = true
    activityError.value = null
    activityShowSkeleton.value = false
    if (activitySkeletonTimer !== undefined) window.clearTimeout(activitySkeletonTimer)
    activitySkeletonTimer = window.setTimeout(() => {
      if (activityLoading.value && seq === activityReqSeq) {
        activityShowSkeleton.value = true
      }
    }, SKELETON_DELAY_MS)

    try {
      const res = await globalSearchApi.searchActivities({
        q: cleaned,
        limit: 20,
        signal: controller.signal,
      })
      if (seq !== activityReqSeq) return
      activityResponse.value = res
      lastActivityQuery.value = cleaned
      activeIndex.value = 0
    } catch (error: unknown) {
      if (isCanceled(error) || seq !== activityReqSeq) return
      activityError.value = '跟进内容检索失败，请重试'
    } finally {
      if (seq === activityReqSeq) {
        activityLoading.value = false
        activityShowSkeleton.value = false
        if (activitySkeletonTimer !== undefined) {
          window.clearTimeout(activitySkeletonTimer)
          activitySkeletonTimer = undefined
        }
      }
    }
  }

  function scheduleQuickSearch(): void {
    if (debounceTimer !== undefined) {
      window.clearTimeout(debounceTimer)
      debounceTimer = undefined
    }
    quickDebouncePending.value = false
    const cleaned = trimmedQuery.value
    if (!cleaned) {
      quickAbortController?.abort()
      activityAbortController?.abort()
      quickResponse.value = null
      quickError.value = null
      quickLoading.value = false
      quickShowSkeleton.value = false
      activityResponse.value = null
      activityError.value = null
      activityLoading.value = false
      activityShowSkeleton.value = false
      lastActivityQuery.value = ''
      activeTab.value = 'all'
      activeIndex.value = 0
      return
    }

    // While on Tier-2 activities tab, do NOT fire embedding/Qdrant requests on every keystroke.
    if (isActivitiesTab.value) {
      return
    }

    const filterType = activeTab.value as SearchFilterType
    quickDebouncePending.value = true
    debounceTimer = window.setTimeout(() => {
      debounceTimer = undefined
      quickDebouncePending.value = false
      void runQuickSearch(cleaned, filterType)
    }, DEBOUNCE_MS)
  }

  function selectTab(tab: ActiveTab): void {
    if (activeTab.value === tab) {
      if (tab === 'activities' && trimmedQuery.value !== '') {
        void runActivitySearch()
      }
      return
    }
    activeTab.value = tab
    activeIndex.value = 0
    if (!trimmedQuery.value) return
    if (tab === 'activities') {
      if (lastActivityQuery.value !== trimmedQuery.value || activityResponse.value === null) {
        void runActivitySearch()
      }
      return
    }
    void runQuickSearch(trimmedQuery.value, tab)
  }

  function switchToActivitiesTab(): void {
    activeTab.value = 'activities'
    activeIndex.value = 0
    if (trimmedQuery.value) {
      void runActivitySearch()
    }
  }

  function openQuickItem(item: QuickSearchItem): void {
    if (item.entity_type === 'contact') {
      globalSearchStore.openCustomerSheet(item.open_target_id, {
        targetPanel: 'customer-info',
        fromContactId: item.entity_id,
      })
      return
    }
    if (item.open_target_type === 'customer') {
      globalSearchStore.openCustomerSheet(item.open_target_id)
      return
    }
    if (item.open_target_type === 'opportunity') {
      globalSearchStore.openOpportunitySheet(item.open_target_id)
      return
    }
    if (item.open_target_type === 'contract') {
      globalSearchStore.openContractSheet(Number(item.open_target_id))
      return
    }
    if (item.open_target_type === 'invoice') {
      globalSearchStore.openInvoiceSheet(Number(item.open_target_id))
    }
  }

  function openActivityItem(item: ActivitySearchItem): void {
    globalSearchStore.openCustomerSheet(item.customer_public_id, {
      targetPanel: 'followup',
      targetActivityId: item.activity_id,
    })
  }

  function openRecentItem(item: RecentViewItem): void {
    if (item.entity_type === 'contact') {
      globalSearchStore.openCustomerSheet(item.open_target_id, {
        targetPanel: 'customer-info',
        fromContactId: item.entity_id,
      })
      return
    }
    if (item.open_target_type === 'customer') {
      globalSearchStore.openCustomerSheet(item.open_target_id)
      return
    }
    if (item.open_target_type === 'opportunity') {
      globalSearchStore.openOpportunitySheet(item.open_target_id)
      return
    }
    if (item.open_target_type === 'contract') {
      globalSearchStore.openContractSheet(Number(item.open_target_id))
      return
    }
    if (item.open_target_type === 'invoice') {
      globalSearchStore.openInvoiceSheet(Number(item.open_target_id))
      return
    }
    if (item.open_target_type === 'deal_journey') {
      if (item.open_customer_id !== null && item.open_customer_id !== undefined && item.open_customer_id !== '') {
        globalSearchStore.openDealJourneySheet(item.open_customer_id, item.open_target_id, item.title)
      } else {
        globalSearchStore.closeModal()
        void router.push('/business-journeys')
      }
    }
  }

  function openQuickPage(page: QuickPageEntry): void {
    globalSearchStore.closeModal()
    void router.push(page.path)
  }

  async function askSalesAssistant(): Promise<void> {
    if (handoffBusy.value) return
    const text = trimmedQuery.value
    handoffBusy.value = true
    try {
      if (text) {
        stashAssistantSearchPrompt(text)
      }
      globalSearchStore.closeModal()
      try {
        const created = await assistantConversationsApi.createConversation(crypto.randomUUID())
        await router.push({ path: '/assistant', query: { c: created.public_id } })
      } catch {
        await router.push('/assistant')
      }
      globalSearchStore.notifyAssistantPromptReady()
    } finally {
      handoffBusy.value = false
    }
  }
  function clearQuery(): void {
    query.value = ''
    scheduleQuickSearch()
  }

  function setQuery(value: string): void {
    query.value = value
  }

  function setComposing(value: boolean): void {
    isComposing.value = value
  }

  function closeModal(): void {
    globalSearchStore.closeModal()
  }

  function flushQuickSearch(): boolean {
    if (isZeroInput.value || isActivitiesTab.value) return false
    if (!quickDebouncePending.value && quickResponse.value?.query === trimmedQuery.value) {
      return false
    }
    if (debounceTimer !== undefined) {
      window.clearTimeout(debounceTimer)
      debounceTimer = undefined
    }
    quickDebouncePending.value = false
    if (!quickLoading.value) {
      void runQuickSearch(trimmedQuery.value, activeTab.value as SearchFilterType)
    }
    return true
  }

  function triggerPrimaryAction(): void {
    if (primaryAction.value.disabled) return
    primaryAction.value.run()
  }

  watch(query, () => {
    scheduleQuickSearch()
  })

  watch(modalOpen, (open) => {
    if (open) {
      activeIndex.value = 0
      void loadRecentViewsOnOpen()
    } else {
      clearTimersAndRequests()
      query.value = ''
      activeTab.value = 'all'
      activeIndex.value = 0
      quickResponse.value = null
      quickError.value = null
      activityResponse.value = null
      activityError.value = null
      lastActivityQuery.value = ''
    }
  })

  onBeforeUnmount(() => {
    clearTimersAndRequests()
  })

  return {
    modalOpen,
    recentViews,
    recentLoading,
    recentError,
    query,
    activeTab,
    activeIndex,
    isComposing,
    handoffBusy,
    quickResponse,
    quickLoading,
    quickShowSkeleton,
    quickError,
    quickDebouncePending,
    activityResponse,
    activityLoading,
    activityShowSkeleton,
    activityError,
    lastActivityQuery,
    recentShowSkeleton,
    trimmedQuery,
    isZeroInput,
    isActivitiesTab,
    needsActivitySubmit,
    quickPages,
    zeroNavItems,
    visibleGroups,
    flatQuickItems,
    activityItems,
    currentItemCount,
    isTier1ZeroHit,
    primaryAction,
    canTriggerPrimaryAction,
    hasActiveSheet,
    tabCount,
    flatIndexFor,
    loadRecentViewsOnOpen,
    runQuickSearch,
    flushQuickSearch,
    runActivitySearch,
    selectTab,
    switchToActivitiesTab,
    openQuickItem,
    openActivityItem,
    openRecentItem,
    openQuickPage,
    askSalesAssistant,
    clearQuery,
    setQuery,
    setComposing,
    closeModal,
    triggerPrimaryAction,
    recentEntityIcon,
  }
}
