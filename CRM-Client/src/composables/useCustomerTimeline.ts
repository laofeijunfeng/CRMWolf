import { computed, ref, type ComputedRef, type Ref } from 'vue'
import customerTimelineApi, {
  type CustomerTimelineItem,
  type CustomerTimelinePage
} from '@/api/customerTimeline'
import type { CustomerActivityResponse } from '@/api/customerActivity'
import type { DiscussionItem } from '@/api/internalDiscussion'
import type {
  CustomerTimelineResponsePayload,
  CustomerTimelineStatusBand,
  CustomerTimelineType
} from '@/schemas/customerTimeline'
import { isActivityProcessing } from '@/utils/activityPrimaryContent'

export const CUSTOMER_TIMELINE_PAGE_SIZE = 50

export interface CustomerTimelineFilter {
  type: CustomerTimelineType
  journeyId: string | null
  /** Trimmed search text; empty means no keyword. */
  keyword: string
}

/** A fetched first page tagged with the filter it was requested under. */
export interface CustomerTimelineFetchResult {
  filter: CustomerTimelineFilter
  page: CustomerTimelinePage
}

export type CustomerTimelineCounts = CustomerTimelineResponsePayload['counts']
export type CustomerTimelineJourneyOption = CustomerTimelineResponsePayload['journey_options'][number]
export type CustomerTimelineTarget =
  | string
  | { kind: 'customer'; customerId: string }
  | { kind: 'journey'; journeyId: string }

const DEFAULT_FILTER: CustomerTimelineFilter = { type: 'all', journeyId: null, keyword: '' }
const EMPTY_COUNTS: CustomerTimelineCounts = { all: 0, activity: 0, discussion: 0, journey: 0 }

export interface CustomerTimelineState {
  items: Ref<CustomerTimelineItem[]>
  counts: Ref<CustomerTimelineCounts>
  journeyOptions: Ref<CustomerTimelineJourneyOption[]>
  /** Item count ignoring every filter; shown on the 「客户动态」 / 「旅程动态」 tab. */
  unfilteredTotal: Ref<number>
  /** Latest valid next step / risks; filter-independent, null when nothing qualifies. */
  statusBand: Ref<CustomerTimelineStatusBand | null>
  recommendedJourney: Ref<{ publicId: string | null; name: string | null; reason: string | null }>
  /** Item count under the current filter. */
  total: Ref<number>
  filter: Ref<CustomerTimelineFilter>
  loadingMore: Ref<boolean>
  loadMoreError: Ref<boolean>
  hasMore: ComputedRef<boolean>
  hasPendingActivity: ComputedRef<boolean>
  fetchFirstPage: (target: CustomerTimelineTarget) => Promise<CustomerTimelineFetchResult>
  applyFirstPage: (result: CustomerTimelineFetchResult, mode: 'replace' | 'merge') => void
  loadMore: (target: CustomerTimelineTarget) => Promise<void>
  patchActivity: (updated: CustomerActivityResponse) => void
  removeActivity: (activityId: number) => void
  patchDiscussion: (updated: DiscussionItem) => void
  removeDiscussion: (publicId: string) => void
  setFilter: (next: CustomerTimelineFilter) => void
  reset: () => void
}

/**
 * Paged state of the customer-detail 「客户动态」 timeline.
 *
 * - First pages are fetched and applied separately so callers can route them
 *   through panel request bookkeeping; a result fetched under another filter is dropped.
 * - `merge` keeps already loaded older pages (polling / post-mutation refresh);
 *   `replace` restarts paging (filter change / retry).
 * - `generation` invalidates in-flight 「加载更多」 requests whenever the list restarts.
 */
export function useCustomerTimeline(): CustomerTimelineState {
  const items = ref<CustomerTimelineItem[]>([])
  const counts = ref<CustomerTimelineCounts>({ ...EMPTY_COUNTS })
  const journeyOptions = ref<CustomerTimelineJourneyOption[]>([])
  const unfilteredTotal = ref(0)
  const statusBand = ref<CustomerTimelineStatusBand | null>(null)
  const recommendedJourney = ref<{ publicId: string | null; name: string | null; reason: string | null }>({
    publicId: null,
    name: null,
    reason: null
  })
  const total = ref(0)
  const filter = ref<CustomerTimelineFilter>({ ...DEFAULT_FILTER })
  const loadingMore = ref(false)
  const loadMoreError = ref(false)
  let generation = 0

  const hasMore = computed(() => items.value.length < total.value)
  const hasPendingActivity = computed(() => items.value.some((item) =>
    item.kind === 'activity' && isActivityProcessing(item.activity)
  ))

  const restart = (): void => {
    generation += 1
    loadingMore.value = false
    loadMoreError.value = false
  }

  const applyPageMeta = (page: CustomerTimelinePage): void => {
    counts.value = page.counts
    journeyOptions.value = page.journey_options
    unfilteredTotal.value = page.unfiltered_total
    statusBand.value = page.status_band
    total.value = page.total
    recommendedJourney.value = {
      publicId: page.recommended_journey_public_id ?? null,
      name: page.recommended_journey_name ?? null,
      reason: page.recommended_journey_reason ?? null
    }
  }

  const fetchPageForTarget = (
    target: CustomerTimelineTarget,
    query: { type: CustomerTimelineType; journeyId: string | null; keyword: string; skip: number }
  ): Promise<CustomerTimelinePage> => {
    if (typeof target !== 'string' && target.kind === 'journey') {
      return customerTimelineApi.getJourneyTimeline(target.journeyId, {
        type: query.type,
        keyword: query.keyword,
        skip: query.skip,
        limit: CUSTOMER_TIMELINE_PAGE_SIZE
      })
    }
    const customerId = typeof target === 'string' ? target : target.customerId
    return customerTimelineApi.getCustomerTimeline(customerId, {
      type: query.type,
      dealJourneyId: query.journeyId,
      keyword: query.keyword,
      skip: query.skip,
      limit: CUSTOMER_TIMELINE_PAGE_SIZE
    })
  }

  const fetchFirstPage = async (target: CustomerTimelineTarget): Promise<CustomerTimelineFetchResult> => {
    const snapshot = { ...filter.value }
    const page = await fetchPageForTarget(target, {
      type: snapshot.type,
      journeyId: snapshot.journeyId,
      keyword: snapshot.keyword,
      skip: 0
    })
    return { filter: snapshot, page }
  }

  const applyFirstPage = (result: CustomerTimelineFetchResult, mode: 'replace' | 'merge'): void => {
    const current = filter.value
    if (
      result.filter.type !== current.type ||
      result.filter.journeyId !== current.journeyId ||
      result.filter.keyword !== current.keyword
    ) return
    const { page } = result
    applyPageMeta(page)
    if (mode === 'replace') {
      restart()
      items.value = page.items
      return
    }
    const last = page.items[page.items.length - 1]
    if (last === undefined || page.items.length >= page.total) {
      items.value = page.items
      return
    }
    // Keep loaded older pages; anything newer than the page tail is authoritative from the page.
    const pageIds = new Set(page.items.map((item) => item.id))
    items.value = [
      ...page.items,
      ...items.value.filter((item) => !pageIds.has(item.id) && item.occurred_at <= last.occurred_at)
    ]
  }

  const loadMore = async (target: CustomerTimelineTarget): Promise<void> => {
    if (loadingMore.value || !hasMore.value) return
    const requestGeneration = generation
    loadingMore.value = true
    loadMoreError.value = false
    try {
      const page = await fetchPageForTarget(target, {
        type: filter.value.type,
        journeyId: filter.value.journeyId,
        keyword: filter.value.keyword,
        skip: items.value.length
      })
      if (requestGeneration !== generation) return
      const loadedIds = new Set(items.value.map((item) => item.id))
      items.value = [...items.value, ...page.items.filter((item) => !loadedIds.has(item.id))]
      applyPageMeta(page)
    } catch {
      if (requestGeneration === generation) loadMoreError.value = true
    } finally {
      if (requestGeneration === generation) loadingMore.value = false
    }
  }

  /** Swap in a fresh activity payload (e.g. retry response); keeps the server-derived one-line summary. */
  const patchActivity = (updated: CustomerActivityResponse): void => {
    items.value = items.value.map((item) => (
      item.kind === 'activity' && item.activity.id === updated.id
        ? {
            ...item,
            activity: {
              ...item.activity,
              ...updated,
              display_summary: item.activity.display_summary,
              comments: item.activity.comments,
              derived_todos: item.activity.derived_todos,
              source_task: item.activity.source_task,
              mentions: item.activity.mentions
            }
          }
        : item
    ))
  }

  const removeActivity = (activityId: number): void => {
    const next = items.value.filter((item) => !(item.kind === 'activity' && item.activity.id === activityId))
    total.value = Math.max(0, total.value - (items.value.length - next.length))
    items.value = next
  }

  const patchDiscussion = (updated: DiscussionItem): void => {
    items.value = items.value.map((item) => (
      item.kind === 'discussion' && item.discussion.public_id === updated.public_id
        ? { ...item, discussion: updated }
        : item
    ))
  }

  const removeDiscussion = (publicId: string): void => {
    const next = items.value.filter((item) => !(item.kind === 'discussion' && item.discussion.public_id === publicId))
    const removed = items.value.length - next.length
    if (removed > 0) {
      total.value = Math.max(0, total.value - removed)
      counts.value = {
        ...counts.value,
        all: Math.max(0, counts.value.all - removed),
        discussion: Math.max(0, counts.value.discussion - removed)
      }
      unfilteredTotal.value = Math.max(0, unfilteredTotal.value - removed)
    }
    items.value = next
  }
  const setFilter = (next: CustomerTimelineFilter): void => {
    restart()
    filter.value = { ...next }
  }

  const reset = (): void => {
    restart()
    items.value = []
    counts.value = { ...EMPTY_COUNTS }
    journeyOptions.value = []
    unfilteredTotal.value = 0
    statusBand.value = null
    recommendedJourney.value = { publicId: null, name: null, reason: null }
    total.value = 0
    filter.value = { ...DEFAULT_FILTER }
  }

  return {
    items,
    counts,
    journeyOptions,
    unfilteredTotal,
    statusBand,
    recommendedJourney,
    total,
    filter,
    loadingMore,
    loadMoreError,
    hasMore,
    hasPendingActivity,
    fetchFirstPage,
    applyFirstPage,
    loadMore,
    patchActivity,
    removeActivity,
    patchDiscussion,
    removeDiscussion,
    setFilter,
    reset
  }
}
