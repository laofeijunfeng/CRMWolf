import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { requestGet, confirmDialog } = vi.hoisted(() => ({
  requestGet: vi.fn(),
  confirmDialog: vi.fn(),
}))

vi.mock('@/utils/request', () => ({ default: { get: requestGet } }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog }))
const { followUpTaskList, internalDiscussionMock } = vi.hoisted(() => ({
  followUpTaskList: vi.fn(),
  internalDiscussionMock: {
    create: vi.fn(),
    reply: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
    listMentionCandidates: vi.fn(),
  },
}))
vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: {
    list: followUpTaskList,
    transition: vi.fn(),
    createCollaborationTodo: vi.fn(),
    updateCollaborationTodo: vi.fn(),
  },
}))
vi.mock('@/api/internalDiscussion', () => ({
  internalDiscussionApi: internalDiscussionMock,
}))

import CustomerTimelinePanel from '@/components/panels/CustomerTimelinePanel.vue'
import { useCustomerTimeline, type CustomerTimelineState } from '@/composables/useCustomerTimeline'

const CUSTOMER_ID = 'cus_1'
const journey = { public_id: `djy_${'a'.repeat(32)}`, name: '华东续约旅程', status: 'ACTIVE' }

const activityItem = (id: number, occurredAt: string, summary: string): Record<string, unknown> => ({
  kind: 'activity',
  id: `activity:${id}`,
  occurred_at: occurredAt,
  journey: null,
  activity: {
    id,
    customer_id: CUSTOMER_ID,
    original_lead_id: null,
    deal_journey_id: null,
    activity_kind: 'PHONE_CALL',
    activity_category: 'FOLLOW_UP',
    activity_label: '电话沟通',
    title: null,
    source_content: `${summary}原文`,
    content_json: null,
    summary: `${summary}全文`,
    brief_summary: summary,
    display_summary: summary,
    processing_status: 'COMPLETED',
    processing_error: null,
    processed_at: occurredAt,
    next_follow_time: null,
    next_action: null,
    occurred_at: occurredAt,
    creator_id: '1',
    created_time: occurredAt,
    creator_info: { id: '1', name: '张三', avatar_url: null },
    customer_info: { id: CUSTOMER_ID, public_id: CUSTOMER_ID, account_name: '测试客户' },
    effectiveness_score: null,
    effectiveness_is_valid: null,
    effectiveness_reason: null,
    effectiveness_detail_json: null,
    effectiveness_status: null,
    effectiveness_evaluated_time: null,
    effectiveness_error_message: null,
  },
})

const journeyEvent = (id: number, occurredAt: string): Record<string, unknown> => ({
  kind: 'journey_event',
  id: `event:${id}`,
  occurred_at: occurredAt,
  event_type: 'STAGE_CHANGED',
  summary: '进入方案报价',
  operator_name: '张三',
  journey,
})

const rawPage = (
  items: Record<string, unknown>[],
  total = items.length,
  statusBand: Record<string, unknown> | null = null,
): Record<string, unknown> => ({
  items,
  total,
  page: 1,
  page_size: 50,
  total_pages: Math.ceil(total / 50),
  counts: { all: total, activity: total, discussion: 0, journey: 0 },
  journey_options: [{ ...journey, count: 1 }],
  unfiltered_total: total,
  status_band: statusBand,
})

const loadFirstPage = async (
  timeline: CustomerTimelineState,
  items: Record<string, unknown>[],
  total = items.length,
): Promise<void> => {
  requestGet.mockResolvedValueOnce(rawPage(items, total))
  timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'replace')
}

const mountPanel = (timeline: CustomerTimelineState): VueWrapper =>
  mount(CustomerTimelinePanel, {
    props: { timeline, customerId: CUSTOMER_ID, currentUserId: '1', canCreate: true },
    attachTo: document.body,
  })

const itemIds = (timeline: CustomerTimelineState): string[] => timeline.items.value.map((item) => item.id)

beforeEach(() => {
  requestGet.mockReset()
  confirmDialog.mockReset()
  followUpTaskList.mockReset()
  followUpTaskList.mockResolvedValue({ items: [], total: 0 })
})

afterEach(() => {
  document.body.innerHTML = ''
})

describe('CustomerTimelinePanel', () => {
  it('groups items by month and keeps several cards expanded independently, collapsed by default', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [
      activityItem(3, '2026-12-08T10:00:00', '确认续约预算'),
      journeyEvent(9, '2026-12-02T09:00:00'),
      activityItem(2, '2026-11-20T15:00:00', '约定下周演示'),
    ])
    const wrapper = mountPanel(timeline)
    await flushPromises()

    expect(wrapper.findAll('[data-testid="timeline-month"]').map((month) => month.find('h4').text()))
      .toEqual(['2026 年 12 月', '2026 年 11 月'])
    const cards = wrapper.findAll('[data-testid="timeline-activity"]')
    expect(cards.map((card) => card.find('[data-testid="timeline-activity-summary"]').text()))
      .toEqual(['确认续约预算', '约定下周演示'])
    expect(cards.map((card) => card.attributes('data-expanded'))).toEqual(['false', 'false'])

    await cards[0]?.find('[data-testid="timeline-activity-toggle"]').trigger('click')
    await cards[1]?.find('[data-testid="timeline-activity-toggle"]').trigger('click')
    expect(cards.map((card) => card.attributes('data-expanded'))).toEqual(['true', 'true'])

    await cards[0]?.find('[data-testid="timeline-activity-toggle"]').trigger('click')
    expect(cards.map((card) => card.attributes('data-expanded'))).toEqual(['false', 'true'])
  })

  it('expands short rows in place and sends long rows and meeting notes to the reading dialog', async () => {
    const timeline = useCustomerTimeline()
    const short = activityItem(3, '2026-12-08T10:00:00', '确认续约预算')
    const long = activityItem(2, '2026-12-05T10:00:00', '续约复盘')
    Object.assign(long['activity'] as Record<string, unknown>, { summary: '预算、排期与决策链逐项复盘。'.repeat(30) })
    const meeting = activityItem(1, '2026-12-01T10:00:00', '季度复盘会')
    Object.assign(meeting['activity'] as Record<string, unknown>, { activity_kind: 'ONLINE_MEETING', activity_category: 'MEETING' })
    await loadFirstPage(timeline, [short, long, meeting])
    const wrapper = mountPanel(timeline)
    await flushPromises()
    const cards = wrapper.findAll('[data-testid="timeline-activity"]')
    const dialogText = (): string => document.body.querySelector('[role="dialog"]')?.textContent ?? ''

    await cards[0]?.find('[data-testid="timeline-activity-summary"]').trigger('click')
    expect(cards[0]?.attributes('data-expanded')).toBe('true')
    expect(cards[0]?.text()).toContain('确认续约预算全文')
    expect(cards[0]?.find('[data-testid="timeline-activity-open-reading"]').exists()).toBe(false)
    expect(dialogText()).toBe('')

    await cards[1]?.find('[data-testid="timeline-activity-summary"]').trigger('click')
    await flushPromises()
    expect(cards[1]?.attributes('data-expanded')).toBe('false')
    expect(dialogText()).toContain('预算、排期与决策链逐项复盘。')

    expect(cards[2]?.find('[data-testid="timeline-activity-toggle"]').exists()).toBe(false)
    await cards[2]?.find('[data-testid="timeline-activity-open-reading"]').trigger('click')
    await flushPromises()
    expect(cards[2]?.attributes('data-expanded')).toBe('false')
    expect(dialogText()).toContain('季度复盘会全文')
  })

  it('changes the type filter and asks the host to refetch', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '确认续约预算')])
    const wrapper = mountPanel(timeline)
    await flushPromises()

    await wrapper.find('[data-testid="timeline-filter-journey"]').trigger('mousedown', { button: 0 })

    expect(timeline.filter.value).toEqual({ type: 'journey', journeyId: null, keyword: '' })
    expect(wrapper.emitted('filter-change')).toHaveLength(1)
  })

  it('shows the journey filter whenever at least one journey option exists and hides it when empty', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '确认续约预算')])
    timeline.journeyOptions.value = []
    const wrapper = mountPanel(timeline)
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-journey-filter"]').exists()).toBe(false)

    timeline.journeyOptions.value = [
      { ...journey, count: 1 },
    ]
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-journey-filter"]').exists()).toBe(true)
  })

  it('applies the trimmed search text as a keyword filter once typing pauses', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '确认续约预算')])
    const wrapper = mountPanel(timeline)
    await flushPromises()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      const search = wrapper.find('[data-testid="timeline-search"]')
      await search.setValue('华')
      vi.advanceTimersByTime(200)
      await search.setValue('  华东  ')
      vi.advanceTimersByTime(299)
      expect(wrapper.emitted('filter-change')).toBeUndefined()

      vi.advanceTimersByTime(1)
      expect(timeline.filter.value).toEqual({ type: 'all', journeyId: null, keyword: '华东' })
      expect(wrapper.emitted('filter-change')).toHaveLength(1)
    } finally {
      vi.useRealTimers()
    }

    await loadFirstPage(timeline, [])
    expect(requestGet).toHaveBeenLastCalledWith(
      `/v1/customers/${CUSTOMER_ID}/timeline`,
      { params: { type: 'all', skip: 0, limit: 50, keyword: '华东' } },
    )
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-filtered-empty"]').text()).toContain('没有找到与“华东”相关的动态')
  })

  it('does not render the retired read-only statusBand strip (replaced by unified TimelinePinnedTodos in CRM-332)', async () => {
    const timeline = useCustomerTimeline()
    const items = [activityItem(1, '2026-12-08T10:00:00', '确认续约预算')]
    requestGet.mockResolvedValueOnce(rawPage(items, 1, {
      next_action: '安排产品演示',
      next_follow_time: '2026-12-05T14:00:00',
      is_overdue: true,
      risks: ['预算未批', '竞品压价'],
    }))
    timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'replace')
    const wrapper = mountPanel(timeline)
    await flushPromises()

    expect(wrapper.find('[data-testid="timeline-status-band"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="timeline-status-next"]').exists()).toBe(false)
  })

  it('offers a filter reset when the filtered list is empty', async () => {
    const timeline = useCustomerTimeline()
    timeline.setFilter({ type: 'activity', journeyId: journey.public_id, keyword: '预算' })
    await loadFirstPage(timeline, [])
    const wrapper = mountPanel(timeline)
    await flushPromises()

    const empty = wrapper.find('[data-testid="timeline-filtered-empty"]')
    expect(wrapper.find('[data-testid="timeline-empty"]').exists()).toBe(false)
    await empty.findAll('button').find((button) => button.text() === '重置筛选')?.trigger('click')

    expect(timeline.filter.value).toEqual({ type: 'all', journeyId: null, keyword: '' })
    expect(wrapper.emitted('filter-change')).toHaveLength(1)
  })

  it('emits delete only after the destructive confirmation is accepted', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '确认续约预算')])
    const wrapper = mountPanel(timeline)
    await flushPromises()
    await wrapper.find('[data-testid="timeline-activity-toggle"]').trigger('click')

    confirmDialog.mockResolvedValueOnce(false)
    await wrapper.find('[data-testid="timeline-activity-delete"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('delete')).toBeUndefined()

    confirmDialog.mockResolvedValueOnce(true)
    await wrapper.find('[data-testid="timeline-activity-delete"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('delete')?.[0]?.[0]).toMatchObject({ id: 1 })
  })

  it('loads further pages without duplicating items that shifted across the page boundary', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [
      activityItem(3, '2026-12-08T10:00:00', '第三条'),
      activityItem(2, '2026-12-05T10:00:00', '第二条'),
    ], 3)
    const wrapper = mountPanel(timeline)
    await flushPromises()

    requestGet.mockResolvedValueOnce(rawPage([
      activityItem(2, '2026-12-05T10:00:00', '第二条'),
      activityItem(1, '2026-11-01T10:00:00', '第一条'),
    ], 3))
    await wrapper.find('[data-testid="timeline-load-more"]').trigger('click')
    await flushPromises()

    expect(requestGet).toHaveBeenLastCalledWith(
      `/v1/customers/${CUSTOMER_ID}/timeline`,
      { params: { type: 'all', skip: 2, limit: 50 } },
    )
    expect(itemIds(timeline)).toEqual(['activity:3', 'activity:2', 'activity:1'])
    expect(wrapper.find('[data-testid="timeline-load-more"]').exists()).toBe(false)
  })
  it('renders unified internal discussion cards with historical source badge and filters by discussion tab', async () => {
    const timeline = useCustomerTimeline()
    const discussionItem: Record<string, unknown> = {
      kind: 'discussion',
      id: 'discussion:dsc_hist_1',
      occurred_at: '2026-12-09T11:30:00',
      journey,
      discussion: {
        public_id: 'dsc_hist_1',
        entity_type: 'CONTRACT',
        entity_id: '89',
        customer_public_id: CUSTOMER_ID,
        deal_journey_public_id: journey.public_id,
        source_badge: {
          entity_type: 'CONTRACT',
          entity_id: '89',
          label: '历史来源：合同 HT-2026-089',
          short_label: '合同 HT-2026-089',
        },
        parent_public_id: null,
        author: { id: 2, name: '李明', avatar_url: null, role_label: '售前经理' },
        content: '@王芳 合同交付排期确认一下',
        mentions: [{ user_id: 3, name: '王芳' }],
        is_deleted: false,
        is_edited: false,
        can_edit: false,
        can_delete: false,
        created_time: '2026-12-09T11:30:00',
        edited_at: null,
        replies: [],
      },
    }
    requestGet.mockResolvedValueOnce({
      items: [discussionItem],
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      counts: { all: 1, activity: 0, discussion: 1, journey: 0 },
      journey_options: [{ ...journey, count: 1 }],
      unfiltered_total: 1,
      status_band: null,
    })
    timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'replace')
    const wrapper = mountPanel(timeline)
    await flushPromises()

    const card = wrapper.find('[data-discussion-id="dsc_hist_1"]')
    expect(card.exists()).toBe(true)
    expect(card.text()).toContain('仅内部')
    expect(card.text()).toContain('历史来源：合同 HT-2026-089')
    expect(card.text()).toContain('@王芳')

    await wrapper.find('[data-testid="timeline-filter-discussion"]').trigger('mousedown', { button: 0 })
    expect(timeline.filter.value).toEqual({ type: 'discussion', journeyId: null, keyword: '' })
    expect(wrapper.emitted('filter-change')).toHaveLength(1)
  })

  it('shows derived todos as a plain summary that jumps to the pinned area, without a second checkbox (CRM-338)', async () => {
    const now = new Date()
    const at = (dayOffset: number, hour: number): string => {
      const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + dayOffset)
      const pad = (value: number): string => String(value).padStart(2, '0')
      return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}T${pad(hour)}:00:00`
    }
    const derived = (id: string, overrides: Record<string, unknown>): Record<string, unknown> => ({
      public_id: id,
      title: `待办 ${id}`,
      business_type: 'CUSTOMER_FOLLOW_UP',
      business_type_label: '客户跟进',
      status: 'OPEN',
      owner_id: '1',
      can_operate: true,
      ...overrides,
    })
    const source = activityItem(5, '2026-12-08T10:00:00', '确认续约预算')
    const withTodos = {
      ...source,
      activity: {
        ...(source['activity'] as Record<string, unknown>),
        derived_todos: [
          derived('fut_late', { due_at: at(-3, 0), due_at_granularity: 'DATE' }),
          derived('fut_today', { due_at: at(0, 0), due_at_granularity: 'DATE' }),
          derived('fut_done', { due_at: at(-3, 0), due_at_granularity: 'DATE', status: 'COMPLETED' }),
        ],
      },
    }
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [withTodos])
    const wrapper = mountPanel(timeline)
    await flushPromises()

    const row = (id: string): string => `[data-testid="timeline-activity-derived-todo-${id}"]`
    const locateButton = (id: string): string => `[data-testid="timeline-activity-derived-todo-locate-${id}"]`
    expect(wrapper.get('[data-testid="timeline-activity-derived-todos"]').find('[role="checkbox"]').exists()).toBe(false)
    expect(wrapper.get(row('fut_late')).text()).toContain('逾期 3 天')
    expect(wrapper.get(row('fut_today')).text()).toContain('今日到期')
    expect(wrapper.get(row('fut_done')).text()).toContain('已完成')
    expect(wrapper.find(locateButton('fut_late')).exists()).toBe(true)
    expect(wrapper.find(locateButton('fut_done')).exists()).toBe(false)
    wrapper.unmount()
  })

  it('hides journey filter dropdown and uses journey timeline endpoint in lockedJourneyId mode', async () => {
    const timeline = useCustomerTimeline()
    requestGet.mockResolvedValueOnce(rawPage([activityItem(1, '2026-12-08T10:00:00', '旅程内沟通')]))
    timeline.applyFirstPage(await timeline.fetchFirstPage({ kind: 'journey', journeyId: journey.public_id }), 'replace')
    expect(requestGet).toHaveBeenLastCalledWith(
      `/v1/business-journeys/${journey.public_id}/timeline`,
      { params: { type: 'all', skip: 0, limit: 50 } },
    )
    timeline.journeyOptions.value = [
      { ...journey, count: 1 },
      { public_id: `djy_${'b'.repeat(32)}`, name: '另一旅程', status: 'ACTIVE', count: 2 },
    ]
    const wrapper = mount(CustomerTimelinePanel, {
      props: {
        timeline,
        customerId: CUSTOMER_ID,
        currentUserId: '1',
        canCreate: true,
        lockedJourneyId: journey.public_id,
        lockedJourneyName: journey.name,
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="timeline-journey-filter"]').exists()).toBe(false)
  })

  it('auto-switches to discussion filter when targetDiscussionId is not in current items', async () => {
    const timeline = useCustomerTimeline()
    requestGet.mockResolvedValueOnce({
      ...rawPage([activityItem(1, '2026-12-08T10:00:00', '普通跟进')], 2),
      counts: { all: 2, activity: 1, discussion: 1, journey: 0 },
    })
    timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'replace')
    const wrapper = mount(CustomerTimelinePanel, {
      props: {
        timeline,
        customerId: CUSTOMER_ID,
        currentUserId: '1',
        canCreate: true,
        targetDiscussionId: 'dsc_deep_999',
      },
      attachTo: document.body,
    })
    await flushPromises()
    expect(timeline.filter.value.type).toBe('discussion')
    expect(wrapper.emitted('filter-change')).toHaveLength(1)
  })
})

describe('useCustomerTimeline', () => {
  it('merge keeps loaded older pages; replace restarts from page 1', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(3, '2026-12-08T10:00:00', '三'), activityItem(2, '2026-12-05T10:00:00', '二')], 3)
    requestGet.mockResolvedValueOnce(rawPage([activityItem(1, '2026-11-01T10:00:00', '一')], 3))
    await timeline.loadMore(CUSTOMER_ID)

    // Polling: a new activity arrives and activity 3 (inside the page-1 range) was deleted elsewhere;
    // activity 1 lies past the page tail, so it survives from the loaded second page.
    const polledPage = [activityItem(4, '2026-12-09T10:00:00', '四'), activityItem(2, '2026-12-05T10:00:00', '二')]
    requestGet.mockResolvedValueOnce(rawPage(polledPage, 3))
    timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'merge')
    expect(itemIds(timeline)).toEqual(['activity:4', 'activity:2', 'activity:1'])

    requestGet.mockResolvedValueOnce(rawPage(polledPage, 3))
    timeline.applyFirstPage(await timeline.fetchFirstPage(CUSTOMER_ID), 'replace')
    expect(itemIds(timeline)).toEqual(['activity:4', 'activity:2'])
    expect(timeline.hasMore.value).toBe(true)
  })

  it('drops a first page fetched under a filter that has since changed', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '一')])

    requestGet.mockResolvedValueOnce(rawPage([journeyEvent(9, '2026-12-02T09:00:00')]))
    const stale = await timeline.fetchFirstPage(CUSTOMER_ID)
    timeline.setFilter({ type: 'activity', journeyId: null, keyword: '' })
    timeline.applyFirstPage(stale, 'replace')

    expect(itemIds(timeline)).toEqual(['activity:1'])
  })

  it('drops a first page fetched under a keyword that has since changed', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(1, '2026-12-08T10:00:00', '一')])

    requestGet.mockResolvedValueOnce(rawPage([journeyEvent(9, '2026-12-02T09:00:00')]))
    const stale = await timeline.fetchFirstPage(CUSTOMER_ID)
    timeline.setFilter({ type: 'all', journeyId: null, keyword: '预算' })
    timeline.applyFirstPage(stale, 'replace')

    expect(itemIds(timeline)).toEqual(['activity:1'])
  })

  it('discards a 加载更多 response that lands after the filter changed', async () => {
    const timeline = useCustomerTimeline()
    await loadFirstPage(timeline, [activityItem(2, '2026-12-08T10:00:00', '二')], 2)

    // The response settles on a later microtask, so the synchronous filter change lands first.
    requestGet.mockResolvedValueOnce(rawPage([activityItem(1, '2026-11-01T10:00:00', '一')], 2))
    const pending = timeline.loadMore(CUSTOMER_ID)
    expect(timeline.loadingMore.value).toBe(true)

    timeline.setFilter({ type: 'journey', journeyId: null, keyword: '' })
    await pending

    expect(itemIds(timeline)).toEqual(['activity:2'])
    expect(timeline.loadingMore.value).toBe(false)
  })
})
