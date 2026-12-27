<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch, type Component } from 'vue'
import { storeToRefs } from 'pinia'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  ArrowUpRight,
  Building2,
  ClipboardCheck,
  Clock,
  FileText,
  GitBranch,
  Receipt,
  RefreshCw,
  Search,
  Sparkles,
  Stamp,
  TrendingUp,
  UserRound,
  X,
} from 'lucide-vue-next'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { assistantConversationsApi } from '@/api/assistantConversations'
import {
  globalSearchApi,
  type ActivitySearchItem,
  type ActivitySearchResponse,
  type QuickSearchItem,
  type QuickSearchResponse,
  type RecentViewItem,
  type SearchEntityType,
  type SearchFilterType,
} from '@/api/globalSearch'
import {
  APPROVALS_PATH,
  canShowBusinessNavItem,
} from '@/businessNavigation'
import { stashAssistantSearchPrompt } from '@/components/sales-assistant/assistantSearchPrompt'
import { useMobileViewport } from '@/composables/useMobileViewport'
import { useApprovalStore } from '@/stores/approval'
import { useAssistantPendingStore } from '@/stores/assistantPending'
import { useFollowUpConfirmationStore } from '@/stores/followUpConfirmation'
import { useGlobalSearchStore } from '@/stores/globalSearch'
import { usePermissionStore } from '@/stores/permissions'
import GlobalSearchActivityRow from './GlobalSearchActivityRow.vue'
import GlobalSearchResultRow from './GlobalSearchResultRow.vue'
import { formatRelativeRecentTime } from './highlightText'

type ActiveTab = SearchFilterType | 'activities'

interface CategoryTabSpec {
  key: ActiveTab
  label: string
  isActivities?: boolean
}

interface QuickPageEntry {
  path: string
  label: string
  hint?: string
  icon: Component
  badge?: string | undefined
  badgeTone: 'danger' | 'brand' | 'neutral'
}
type ZeroNavItem =
  | { kind: 'recent'; item: RecentViewItem }
  | { kind: 'page'; item: QuickPageEntry }

const CATEGORY_TABS: readonly CategoryTabSpec[] = [
  { key: 'all', label: '全部' },
  { key: 'customer', label: '客户' },
  { key: 'contact', label: '联系人' },
  { key: 'opportunity', label: '商机' },
  { key: 'contract', label: '合同' },
  { key: 'invoice', label: '发票' },
]

const TAB_CYCLE: readonly ActiveTab[] = [
  'all',
  'customer',
  'contact',
  'opportunity',
  'contract',
  'invoice',
  'activities',
]

const DEBOUNCE_MS = 150
const SKELETON_DELAY_MS = 280

const router = useRouter()
const isMobile = useMobileViewport()
const globalSearchStore = useGlobalSearchStore()
const permissionStore = usePermissionStore()
const approvalStore = useApprovalStore()
const confirmationStore = useFollowUpConfirmationStore()
const assistantPendingStore = useAssistantPendingStore()

const { modalOpen, recentViews, recentLoading, recentError } = storeToRefs(globalSearchStore)
const { pendingCount: pendingApprovalCount } = storeToRefs(approvalStore)
const { pendingCount: pendingConfirmationCount } = storeToRefs(confirmationStore)
const { pendingTotal: pendingAssistantTotal } = storeToRefs(assistantPendingStore)

const inputRef = ref<HTMLInputElement | null>(null)
const listContainerRef = ref<HTMLElement | null>(null)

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
const needsActivitySubmit = computed(
  () => isActivitiesTab.value && trimmedQuery.value !== '' && trimmedQuery.value !== lastActivityQuery.value,
)

function formatBadgeWithUnit(count: number, suffix: string): string | undefined {
  if (count <= 0) return undefined
  const label = count > 99 ? '99+' : String(count)
  return `${label} ${suffix}`
}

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
      icon: Stamp,
      badge: formatBadgeWithUnit(pendingApprovalCount.value, '条待我审批'),
      badgeTone: 'danger',
    })
  }
  if (canShow('/customer-tracking')) {
    list.push({
      path: '/customer-tracking',
      label: '客户追踪',
      icon: ClipboardCheck,
      badge: formatBadgeWithUnit(pendingConfirmationCount.value, '条待确认'),
      badgeTone: 'neutral',
    })
  }
  if (canShow('/assistant')) {
    list.push({
      path: '/assistant',
      label: '销售助手',
      hint: '问数据、记跟进',
      icon: Sparkles,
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

const visibleGroups = computed(() => quickResponse.value?.groups ?? [])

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
const canTriggerPrimaryAction = computed(() => {
  if (isZeroInput.value) return zeroNavItems.value.length > 0
  if (isActivitiesTab.value) return !activityLoading.value
  return !quickLoading.value
})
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

function isCanceled(error: unknown): boolean {
  if (error instanceof DOMException && error.name === 'AbortError') return true
  if (typeof error === 'object' && error !== null) {
    const rec = error as Record<string, unknown>
    return rec['code'] === 'ERR_CANCELED' || rec['name'] === 'CanceledError' || rec['name'] === 'AbortError'
  }
  return false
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
  void nextTick(() => {
    inputRef.value?.focus()
  })
}

function scrollActiveIntoView(): void {
  void nextTick(() => {
    const activeEl = listContainerRef.value?.querySelector<HTMLElement>('[aria-selected="true"]')
    activeEl?.scrollIntoView({ block: 'nearest' })
  })
}

function handleKeydown(event: KeyboardEvent): void {
  if (isComposing.value || event.isComposing || event.keyCode === 229) return

  if (event.key === 'ArrowDown') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'ArrowUp') {
    if (currentItemCount.value === 0) return
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + currentItemCount.value) % currentItemCount.value
    scrollActiveIntoView()
    return
  }

  if (event.key === 'Tab') {
    event.preventDefault()
    const currentPos = TAB_CYCLE.indexOf(activeTab.value)
    const delta = event.shiftKey ? -1 : 1
    const nextPos = (currentPos + delta + TAB_CYCLE.length) % TAB_CYCLE.length
    const nextTab = TAB_CYCLE[nextPos]
    if (nextTab !== undefined) {
      if (nextTab === 'activities') {
        activeTab.value = 'activities'
        activeIndex.value = 0
      } else {
        selectTab(nextTab)
      }
    }
    return
  }

  if (event.key === 'Enter') {
    event.preventDefault()
    triggerPrimaryAction()
  }
}

function triggerPrimaryAction(): void {
  if (isZeroInput.value) {
    const target = zeroNavItems.value[activeIndex.value]
    if (!target) return
    if (target.kind === 'recent') openRecentItem(target.item)
    else openQuickPage(target.item)
    return
  }

  if (isActivitiesTab.value) {
    if (needsActivitySubmit.value || activityResponse.value === null) {
      void runActivitySearch()
      return
    }
    const targetActivity = activityItems.value[activeIndex.value]
    if (targetActivity) {
      openActivityItem(targetActivity)
    } else {
      void askSalesAssistant()
    }
    return
  }

  // Guard against pressing Enter before debounce settles or while quickResponse still holds an older query.
  if (quickDebouncePending.value || quickResponse.value?.query !== trimmedQuery.value) {
    if (debounceTimer !== undefined) {
      window.clearTimeout(debounceTimer)
      debounceTimer = undefined
    }
    quickDebouncePending.value = false
    if (!quickLoading.value) {
      void runQuickSearch(trimmedQuery.value, activeTab.value as SearchFilterType)
    }
    return
  }

  // Tier 1 Enter behavior: open selected item, or if 0 hits trigger Tier-2 follow-up search
  const targetQuick = flatQuickItems.value[activeIndex.value]
  if (targetQuick) {
    openQuickItem(targetQuick)
  } else if (!quickLoading.value && flatQuickItems.value.length === 0) {
    switchToActivitiesTab()
  }
}

function recentEntityIcon(entityType: RecentViewItem['entity_type']): Component {
  switch (entityType) {
    case 'customer':
      return Building2
    case 'contact':
      return UserRound
    case 'opportunity':
      return TrendingUp
    case 'contract':
      return FileText
    case 'invoice':
      return Receipt
    case 'deal_journey':
      return GitBranch
  }
}

function recentAvatarTone(entityType: RecentViewItem['entity_type']): string {
  switch (entityType) {
    case 'customer':
      return 'brand'
    case 'opportunity':
      return 'warning'
    case 'contract':
      return 'info'
    case 'invoice':
      return 'success'
    case 'deal_journey':
      return 'brand'
    default:
      return 'neutral'
  }
}

function viewCategoryAll(entityType: SearchEntityType): void {
  selectTab(entityType)
}

watch(query, () => {
  scheduleQuickSearch()
})

watch(modalOpen, (open) => {
  if (open) {
    activeIndex.value = 0
    void loadRecentViewsOnOpen()
    void nextTick(() => {
      inputRef.value?.focus()
      inputRef.value?.select()
    })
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
</script>

<template>
  <Dialog :open="modalOpen" @update:open="modalOpen = $event">
    <DialogContent
      :size="isMobile ? 'full' : 'lg'"
      :elevated="true"
      :hide-close="true"
      class="gs-dialog-content flex flex-col gap-0 overflow-hidden p-0"
      :class="isMobile ? 'gs-dialog-content--mobile bg-background' : 'bg-card'"
    >
      <DialogTitle class="sr-only">全站快捷搜索</DialogTitle>
      <DialogDescription class="sr-only">
        搜索客户、联系人、商机、合同、发票以及客户跟进记录
      </DialogDescription>

      <div
        class="gs-shell flex min-h-0 flex-1 flex-col overflow-hidden"
        @keydown="handleKeydown"
      >
        <!-- Search Input Bar -->
        <div
          class="gs-input-bar flex shrink-0 items-center gap-space-2 border-b border-border"
          :class="isMobile ? 'bg-card px-space-3 py-space-2' : 'px-space-4 py-space-3'"
        >
          <div
            class="flex min-w-0 flex-1 items-center gap-space-2"
            :class="
              isMobile
                ? 'rounded-pill border border-transparent bg-muted/70 px-space-3 py-space-2 focus-within:border-brand focus-within:bg-card focus-within:ring-2 focus-within:ring-brand/20'
                : ''
            "
          >
            <Search class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <input
              ref="inputRef"
              v-model="query"
              type="text"
              autocomplete="off"
              spellcheck="false"
              class="gs-input min-w-0 flex-1 border-0 bg-transparent p-0 text-body text-foreground shadow-none ring-0 placeholder:text-muted-foreground focus:border-0 focus:shadow-none focus:outline-none focus:ring-0 focus-visible:outline-none"
              placeholder="搜索客户、联系人、手机号、合同号，或拼音首字母..."
              aria-label="全站搜索"
              @compositionstart="isComposing = true"
              @compositionend="isComposing = false"
            />
          <button
            v-if="query.length > 0"
            type="button"
            class="gs-clear-btn inline-flex shrink-0 items-center justify-center rounded-full text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            aria-label="清空搜索词"
            @click="clearQuery"
          >
            <X class="size-3.5" aria-hidden="true" />
          </button>
        </div>

        <button
          v-if="isMobile"
          type="button"
          class="shrink-0 px-space-2 py-space-1 text-body font-medium text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="globalSearchStore.closeModal()"
        >
          取消
        </button>
        <kbd
          v-else
          class="gs-kbd hidden shrink-0 items-center rounded-sm border border-border bg-muted/60 px-space-2 py-0.5 font-mono text-caption text-muted-foreground sm:inline-flex"
        >
          Esc
        </kbd>
      </div>

      <!-- Category Tabs Bar (kept persistent across zero-input & typing to avoid layout shift, matching Mockup 3) -->
      <div
        class="gs-tabs-bar flex shrink-0 items-center justify-between gap-space-2 border-b border-border px-space-3 py-space-2"
        :class="isMobile ? 'bg-card' : 'px-space-4'"
        role="tablist"
        aria-label="搜索结果分类"
      >
        <div class="gs-tabs-scroll flex min-w-0 flex-1 items-center gap-space-1 overflow-x-auto">
          <button
            v-for="tab in CATEGORY_TABS"
            :key="tab.key"
            type="button"
            role="tab"
            :aria-selected="activeTab === tab.key"
            class="gs-tab-pill inline-flex shrink-0 items-center gap-1 rounded-pill px-space-3 py-space-1 text-caption font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :class="
              activeTab === tab.key
                ? 'bg-brand text-brand-foreground'
                : 'text-muted-foreground hover:bg-accent hover:text-foreground'
            "
            @click="selectTab(tab.key)"
          >
            <span>{{ tab.label }}</span>
            <span
              v-if="tabCount(tab.key) !== null"
              class="tabular-nums"
              :class="activeTab === tab.key ? 'opacity-90' : 'text-muted-foreground/80'"
            >
              {{ tabCount(tab.key) }}
            </span>
          </button>
        </div>
        <div v-if="!isMobile" class="mx-space-1 h-4 w-px shrink-0 bg-border" aria-hidden="true" />

        <button
          type="button"
          role="tab"
          :aria-selected="isActivitiesTab"
          class="gs-tab-pill inline-flex shrink-0 items-center gap-1 rounded-pill border px-space-3 py-space-1 text-caption font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :class="
            isActivitiesTab
              ? 'border-brand bg-brand text-brand-foreground'
              : 'border-brand/30 bg-brand/5 text-brand hover:bg-brand/10'
          "
          @click="selectTab('activities')"
        >
          <Sparkles class="size-3" aria-hidden="true" />
          <span>跟进内容</span>
          <span
            v-if="tabCount('activities') !== null"
            class="tabular-nums"
            :class="isActivitiesTab ? 'opacity-90' : ''"
          >
            {{ tabCount('activities') }}
          </span>
        </button>
      </div>

      <!-- Scrollable Body -->
      <div
        ref="listContainerRef"
        class="gs-body min-h-0 flex-1 overflow-y-auto"
        :class="isMobile ? 'px-space-3 py-space-3' : 'px-space-3 py-space-3'"
        role="listbox"
        :aria-label="isZeroInput ? '最近看过与常用页面' : '搜索结果'"
      >
        <!-- ZERO-INPUT STATE -->
        <template v-if="isZeroInput">
          <!-- Recent Views -->
          <section class="mb-space-4">
            <div class="mb-space-2 flex items-center justify-between px-space-2">
              <span class="text-caption font-medium text-muted-foreground">最近看过</span>
              <span class="text-caption text-muted-foreground/80">仅自己可见</span>
            </div>

            <div v-if="recentShowSkeleton" class="space-y-space-2 px-space-2">
              <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-lg" />
            </div>

            <div
              v-else-if="recentError"
              class="flex items-center justify-between rounded-lg border border-border bg-muted/40 px-space-3 py-space-3 text-caption text-muted-foreground"
            >
              <span>{{ recentError }}</span>
              <Button variant="ghost" size="sm" @click="loadRecentViewsOnOpen">
                <RefreshCw class="mr-1 size-3.5" aria-hidden="true" />
                重试
              </Button>
            </div>

            <div
              v-else-if="recentViews.length === 0"
              class="flex items-center gap-space-2 rounded-lg px-space-3 py-space-3 text-caption text-muted-foreground"
            >
              <Clock class="size-4 shrink-0 opacity-70" aria-hidden="true" />
              <span>你最近打开过的客户、商机、合同、发票会出现在这里</span>
            </div>

            <div v-else :class="isMobile ? 'space-y-space-2' : 'space-y-0.5'">
              <button
                v-for="(item, idx) in recentViews"
                :key="`${item.entity_type}:${item.entity_id}`"
                type="button"
                role="option"
                :aria-selected="activeIndex === idx"
                class="gs-recent-row flex w-full items-center gap-space-3 rounded-lg px-space-3 py-space-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                :class="[
                  activeIndex === idx ? 'bg-brand/10' : 'hover:bg-accent/50',
                  isMobile ? 'border border-border bg-card' : '',
                ]"
                @click="openRecentItem(item)"
                @mouseenter="activeIndex = idx"
              >
                <span
                  class="gs-recent-avatar tone-surface flex shrink-0 items-center justify-center font-semibold select-none"
                  :class="item.entity_type === 'contact' ? 'rounded-full' : 'rounded-md'"
                  :data-tone="recentAvatarTone(item.entity_type)"
                  aria-hidden="true"
                >
                  <template v-if="(item.entity_type === 'customer' || item.entity_type === 'contact') && item.monogram">
                    {{ item.monogram }}
                  </template>
                  <component :is="recentEntityIcon(item.entity_type)" v-else class="size-4" />
                </span>

                <span class="min-w-0 flex-1">
                  <span class="flex items-center gap-space-2">
                    <span class="truncate text-body font-medium text-foreground">{{ item.title }}</span>
                    <span
                      v-if="item.code"
                      class="hidden shrink-0 rounded-sm border border-border bg-muted/60 px-space-1 py-0.5 font-mono text-caption text-muted-foreground tabular-nums sm:inline-flex"
                    >
                      {{ item.code }}
                    </span>
                  </span>
                  <span class="mt-0.5 block truncate text-caption text-muted-foreground">
                    {{ item.subtitle }}
                  </span>
                </span>

                <span class="flex shrink-0 items-center gap-space-2">
                  <Badge
                    v-if="item.badge"
                    variant="status"
                    :data-tone="item.badge.tone"
                    class="hidden sm:inline-flex"
                  >
                    {{ item.badge.label }}
                  </Badge>
                  <span class="text-caption text-muted-foreground tabular-nums">
                    {{ formatRelativeRecentTime(item.viewed_at) }}
                  </span>
                </span>
              </button>
            </div>
          </section>

          <!-- Quick Page Shortcuts (fixed 3 permission-filtered pages, vertical rows matching Mockup 3 Status A) -->
          <section v-if="quickPages.length > 0">
            <div class="mb-space-2 px-space-2 text-caption font-medium text-muted-foreground">
              常用页面直达
            </div>
            <div :class="isMobile ? 'space-y-space-2' : 'space-y-0.5'">
              <button
                v-for="(page, pageIdx) in quickPages"
                :key="page.path"
                type="button"
                role="option"
                :aria-selected="activeIndex === recentViews.length + pageIdx"
                class="gs-quick-page flex w-full items-center justify-between gap-space-3 rounded-lg px-space-3 py-space-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                :class="[
                  activeIndex === recentViews.length + pageIdx
                    ? 'bg-brand/10'
                    : 'hover:bg-accent/50',
                  isMobile ? 'border border-border bg-card' : '',
                ]"
                @click="openQuickPage(page)"
                @mouseenter="activeIndex = recentViews.length + pageIdx"
              >
                <span class="flex min-w-0 items-center gap-space-3">
                  <span
                    class="gs-recent-avatar tone-surface flex shrink-0 items-center justify-center rounded-md"
                    data-tone="neutral"
                    aria-hidden="true"
                  >
                    <component :is="page.icon" class="size-4" />
                  </span>
                  <span class="truncate text-body font-medium text-foreground">{{ page.label }}</span>
                </span>

                <span class="flex shrink-0 items-center gap-space-2">
                  <span
                    v-if="page.badge !== undefined"
                    class="tone-surface inline-flex shrink-0 items-center rounded-pill px-space-2 py-0.5 text-caption font-medium tabular-nums"
                    :data-tone="page.badgeTone"
                  >
                    {{ page.badge }}
                  </span>
                  <span
                    v-else-if="page.hint"
                    class="text-caption text-muted-foreground"
                  >
                    {{ page.hint }}
                  </span>
                </span>
              </button>
            </div>
          </section>
        </template>

        <!-- TIER-2 ON-DEMAND ACTIVITIES MODE -->
        <template v-else-if="isActivitiesTab">
          <!-- Scope & trigger status strip -->
          <div
            class="mb-space-3 flex flex-wrap items-center justify-between gap-space-2 rounded-md border border-border bg-muted/40 px-space-3 py-space-2 text-caption text-muted-foreground"
          >
            <span class="flex items-center gap-1.5">
              <Sparkles class="size-3.5 text-brand" aria-hidden="true" />
              <template v-if="activityResponse && !needsActivitySubmit">
                <span>
                  {{ activityResponse.mode_used === 'hybrid' ? '关键词 + 语义匹配' : '关键词匹配' }}
                  · {{ activityResponse.scope_label }}
                  （<span class="tabular-nums">{{ activityResponse.total }}</span> 条命中）
                </span>
              </template>
              <template v-else>
                <span>按回车触发跟进记录与会议纪要的关键词 + 语义检索</span>
              </template>
            </span>

            <button
              v-if="needsActivitySubmit"
              type="button"
              class="inline-flex items-center gap-1 rounded-sm bg-brand px-space-2 py-0.5 text-caption font-medium text-brand-foreground"
              @click="runActivitySearch()"
            >
              立即搜索 ↵
            </button>
            <span v-else class="text-caption text-muted-foreground/80">按回车触发</span>
          </div>

          <div
            v-if="activityResponse?.degraded_reason && !needsActivitySubmit"
            class="mb-space-2 px-space-2 text-caption text-muted-foreground"
          >
            {{ activityResponse.degraded_reason }}
          </div>

          <div v-if="activityShowSkeleton" class="space-y-space-2 px-space-1">
            <Skeleton v-for="i in 3" :key="i" class="h-control-lg w-full rounded-lg" />
          </div>

          <div
            v-else-if="activityError"
            class="flex flex-col items-center gap-space-3 py-space-8 text-center"
          >
            <p class="text-body text-muted-foreground">{{ activityError }}</p>
            <Button variant="outline" size="sm" @click="runActivitySearch()">
              <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
              重试检索
            </Button>
          </div>

          <div
            v-else-if="needsActivitySubmit"
            class="flex flex-col items-center gap-space-3 py-space-8 text-center"
          >
            <p class="text-body text-muted-foreground">
              搜索词已更新为「{{ trimmedQuery }}」
            </p>
            <Button size="sm" @click="runActivitySearch()">
              <Sparkles class="mr-1.5 size-3.5" aria-hidden="true" />
              按回车搜索跟进内容
            </Button>
          </div>

          <div
            v-else-if="activityItems.length === 0 && !activityLoading"
            class="flex flex-col items-center gap-space-3 py-space-8 text-center"
          >
            <p class="text-body text-muted-foreground">
              在你可见客户的跟进记录和会议纪要中，未找到与「{{ trimmedQuery }}」相关的内容
            </p>
            <Button size="sm" :disabled="handoffBusy" @click="askSalesAssistant">
              <Sparkles class="mr-1.5 size-3.5" aria-hidden="true" />
              去销售助手问「{{ trimmedQuery }}」
              <ArrowUpRight class="ml-1 size-3.5" aria-hidden="true" />
            </Button>
          </div>

          <div v-else class="space-y-space-2">
            <GlobalSearchActivityRow
              v-for="(item, idx) in activityItems"
              :key="item.activity_id"
              :item="item"
              :active="activeIndex === idx"
              :compact="isMobile"
              @select="openActivityItem(item)"
              @hover="activeIndex = idx"
            />
          </div>

          <!-- Tier-2 Bottom Assistant Handoff Strip -->
          <div
            v-if="activityItems.length > 0"
            class="mt-space-4 flex items-center justify-between gap-space-2 rounded-lg border border-brand/20 bg-brand/5 px-space-3 py-space-2"
          >
            <span class="flex items-center gap-1.5 text-caption text-foreground">
              <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
              <span>需要跨客户归纳结论或汇总涉及金额？</span>
            </span>
            <button
              type="button"
              class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :disabled="handoffBusy"
              @click="askSalesAssistant"
            >
              带去销售助手问
              <ArrowUpRight class="size-3.5" aria-hidden="true" />
            </button>
          </div>
        </template>

        <!-- TIER-1 REAL-TIME STRUCTURED RESULTS -->
        <template v-else>
          <div v-if="quickShowSkeleton" class="space-y-space-2 px-space-2">
            <Skeleton v-for="i in 4" :key="i" class="h-control-lg w-full rounded-lg" />
          </div>

          <div
            v-else-if="quickError"
            class="flex flex-col items-center gap-space-3 py-space-8 text-center"
          >
            <p class="text-body text-muted-foreground">{{ quickError }}</p>
            <Button
              variant="outline"
              size="sm"
              @click="runQuickSearch(trimmedQuery, activeTab as SearchFilterType)"
            >
              <RefreshCw class="mr-1.5 size-3.5" aria-hidden="true" />
              重试
            </Button>
          </div>

          <!-- 0-Hit State -->
          <div
            v-else-if="!quickLoading && quickResponse !== null && flatQuickItems.length === 0"
            class="flex flex-col items-center gap-space-4 py-space-8 text-center"
          >
            <div class="space-y-space-1">
              <p class="text-body font-medium text-foreground">
                未找到与「{{ trimmedQuery }}」相关的单据
              </p>
              <p class="text-caption text-muted-foreground">
                试试拼音首字母（如 yskj）、手机号尾号，或到历史跟进与销售助手中查找
              </p>
            </div>
            <div class="flex flex-wrap items-center justify-center gap-space-2">
              <Button variant="outline" size="sm" @click="switchToActivitiesTab">
                <Sparkles class="mr-1.5 size-3.5 text-brand" aria-hidden="true" />
                在跟进内容中搜「{{ trimmedQuery }}」↵
              </Button>
              <Button size="sm" :disabled="handoffBusy" @click="askSalesAssistant">
                去销售助手问「{{ trimmedQuery }}」
                <ArrowUpRight class="ml-1 size-3.5" aria-hidden="true" />
              </Button>
            </div>
          </div>

          <!-- Grouped Result List -->
          <div v-else class="space-y-space-4">
            <section v-for="(group, groupIdx) in visibleGroups" :key="group.entity_type">
              <div class="mb-space-1 flex items-center justify-between px-space-2">
                <span class="text-caption font-medium text-muted-foreground">
                  {{ group.label }}
                  <span class="ml-1 tabular-nums text-muted-foreground/80">{{ group.total }}</span>
                </span>
                <button
                  v-if="activeTab === 'all' && group.total > group.items.length"
                  type="button"
                  class="inline-flex items-center gap-0.5 text-caption font-medium text-brand hover:underline"
                  @click="viewCategoryAll(group.entity_type)"
                >
                  查看全部 {{ group.total }} 条
                  <ArrowRight class="size-3" aria-hidden="true" />
                </button>
              </div>

              <div :class="isMobile ? 'space-y-space-2' : 'space-y-0.5'">
                <GlobalSearchResultRow
                  v-for="(item, itemIdx) in group.items"
                  :key="`${item.entity_type}:${item.entity_id}`"
                  :item="item"
                  :active="activeIndex === flatIndexFor(groupIdx, itemIdx)"
                  :compact="isMobile"
                  @select="openQuickItem(item)"
                  @hover="activeIndex = flatIndexFor(groupIdx, itemIdx)"
                />
              </div>
            </section>

            <!-- Desktop Tier-2 Discovery Banner -->
            <div
              v-if="!isMobile && flatQuickItems.length > 0"
              class="flex items-center justify-between gap-space-2 rounded-lg border border-brand/20 bg-brand/5 px-space-3 py-space-2"
            >
              <span class="flex items-center gap-1.5 text-caption text-foreground">
                <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
                <span>想找「{{ trimmedQuery }}」在历史跟进或会议纪要里聊过的话？</span>
              </span>
              <button
                type="button"
                class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                @click="switchToActivitiesTab"
              >
                切到跟进内容
                <ArrowRight class="size-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </template>
      </div>

      <!-- Mobile Sticky Tier-2 Discovery Bar -->
      <div
        v-if="isMobile && !isZeroInput && !isActivitiesTab"
        class="gs-mobile-sticky-bar flex shrink-0 items-center justify-between gap-space-2 border-t border-border bg-card px-space-4 py-space-3"
      >
        <span class="flex min-w-0 items-center gap-1.5 truncate text-caption text-foreground">
          <Sparkles class="size-3.5 shrink-0 text-brand" aria-hidden="true" />
          <span class="truncate">搜「{{ trimmedQuery }}」在历史跟进里聊过的话</span>
        </span>
        <button
          type="button"
          class="inline-flex shrink-0 items-center gap-1 text-caption font-medium text-brand"
          @click="switchToActivitiesTab"
        >
          查看
          <ArrowRight class="size-3.5" aria-hidden="true" />
        </button>
      </div>

      <!-- Desktop Footer Bar -->
      <div
        v-if="!isMobile"
        class="gs-footer flex shrink-0 items-center justify-between gap-space-3 border-t border-border bg-muted/30 px-space-4 py-space-2 text-caption text-muted-foreground"
      >
        <div class="flex items-center gap-space-3">
          <template v-if="isZeroInput">
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">↑</kbd><kbd class="gs-kbd-sm">↓</kbd> 切换
            </span>
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">↵</kbd> 打开
            </span>
          </template>
          <template v-else>
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">↑</kbd><kbd class="gs-kbd-sm">↓</kbd> 切换
            </span>
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">Tab</kbd> 切分类
            </span>
            <span class="inline-flex items-center gap-1">
              <kbd class="gs-kbd-sm">Esc</kbd> 关闭
            </span>
          </template>
        </div>

        <div class="flex items-center gap-space-3">
          <template v-if="isZeroInput">
            <span>支持拼音首字母，如 <code class="font-mono font-semibold text-foreground">yskj</code></span>
          </template>
          <template v-else>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md px-space-2 py-space-1 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              :class="
                isTier1ZeroHit
                  ? 'bg-brand text-brand-foreground shadow-1 hover:bg-brand/90'
                  : 'text-muted-foreground hover:text-brand'
              "
              :disabled="handoffBusy"
              data-testid="gs-footer-assistant-btn"
              @click="askSalesAssistant"
            >
              去销售助手问
              <ArrowUpRight class="size-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md px-space-3 py-space-1 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              :class="
                isTier1ZeroHit
                  ? 'border border-border bg-card text-foreground hover:bg-accent'
                  : 'bg-brand text-brand-foreground shadow-1 hover:bg-brand/90'
              "
              :disabled="!canTriggerPrimaryAction"
              data-testid="gs-footer-primary-btn"
              @click="triggerPrimaryAction"
            >
              <template v-if="isActivitiesTab && (needsActivitySubmit || activityResponse === null)">搜跟进内容</template>
              <template v-else-if="isActivitiesTab && activityItems.length > 0">打开客户时间线</template>
              <template v-else-if="isActivitiesTab">去销售助手问</template>
              <template v-else-if="isTier1ZeroHit">搜跟进内容</template>
              <template v-else>打开详情</template>
              <span aria-hidden="true">↵</span>
            </button>
          </template>
        </div>
      </div>
      </div>
    </DialogContent>
  </Dialog>
</template>

<style lang="scss">
.crm-dialog-content.gs-dialog-content {
  max-height: min(82dvh, 660px);
}

@media (max-width: 767px) {
  .crm-dialog-content.gs-dialog-content--mobile {
    max-height: 100dvh;
    height: 100dvh;
    padding: var(--safe-top) 0 0 0;
    background: hsl(var(--background));
    overflow: hidden;
  }
}
</style>

<style scoped lang="scss">
.gs-input {
  appearance: none;
  border: 0;
  padding: 0;
  margin: 0;
  background: transparent;
  box-shadow: none;
  line-height: var(--line-height-body);

  &:focus,
  &:focus-visible {
    border: 0;
    outline: none;
    box-shadow: none;
  }
}
.gs-clear-btn {
  width: 24px;
  height: 24px;
  transition: background-color var(--duration-fast) var(--ease-standard), color var(--duration-fast) var(--ease-standard);
}

.gs-tabs-scroll {
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }
}

.gs-tab-pill {
  transition: background-color var(--duration-fast) var(--ease-standard), color var(--duration-fast) var(--ease-standard), border-color var(--duration-fast) var(--ease-standard);
}

.gs-recent-row {
  min-height: var(--control-h-lg);
  transition: background-color var(--duration-fast) var(--ease-standard);
}

.gs-recent-avatar {
  width: 32px;
  height: 32px;
  font-size: var(--font-size-control-sm);
}

.gs-quick-page {
  transition: background-color var(--duration-fast) var(--ease-standard), border-color var(--duration-fast) var(--ease-standard);
}

.gs-kbd-sm {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  padding: 0 4px;
  border-radius: 4px;
  border: 1px solid hsl(var(--border));
  background: hsl(var(--card));
  font-family: var(--font-mono);
  font-size: var(--font-size-caption);
  color: hsl(var(--muted-foreground));
}

.gs-mobile-sticky-bar {
  padding-bottom: calc(var(--space-3) + var(--safe-bottom));
}
</style>
