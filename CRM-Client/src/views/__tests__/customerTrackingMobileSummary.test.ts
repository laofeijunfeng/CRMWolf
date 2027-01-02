import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import { defineComponent, ref, type PropType, type Ref } from 'vue'
import type { ListSummaryRequest, ListSummaryResponse } from '@/api/listSummary'

const { listTodos, listInbox, fetchSummary } = vi.hoisted((): Record<'listTodos' | 'listInbox' | 'fetchSummary', Mock> => ({
  listTodos: vi.fn(),
  listInbox: vi.fn(),
  fetchSummary: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRoute: (): { query: Record<string, never>; path: string } => ({ query: {}, path: '/customer-tracking' }),
  useRouter: (): { replace: Mock; push: Mock } => ({ replace: vi.fn(), push: vi.fn() }),
}))
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: (): Ref<boolean> => ref(true) }))
vi.mock('@/composables/usePageTitle', () => ({ usePageTitle: vi.fn() }))
vi.mock('@/composables/useTopBarRegistration', () => ({ useTopBarRegistration: vi.fn() }))
vi.mock('@/composables/useCustomFilterViews', () => ({
  isCustomFilterViewTab: (): boolean => false,
  useCustomFilterViews: (): Record<string, unknown> => ({
    applying: ref(false),
    applyError: ref(null),
    saving: ref(false),
    mergeTabs: <T,>(tabs: T[]): T[] => tabs,
    loadCustomViews: vi.fn().mockResolvedValue(undefined),
  }),
}))
vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: {
    list: listTodos,
    getUrgentSummary: vi.fn().mockResolvedValue({
      urgent_count: 4,
      pending_confirmation_count: 0,
      overdue_count: 3,
      due_today_count: 0,
      open_total: 10,
      open_follow_up_count: 10,
      open_collaboration_count: 0,
      unhandled_mention_count: 1,
      assigned_by_me_open_count: 0,
    }),
  },
}))
vi.mock('@/api/internalDiscussion', () => ({ internalDiscussionApi: { listInbox } }))
vi.mock('@/api/listSummary', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  listSummaryApi: { fetchSummary },
}))

import CustomerTracking from '../CustomerTracking.vue'

const DataTableStub = defineComponent({
  name: 'DataTable',
  props: {
    total: { type: Number, default: 0 },
    summaryEnabled: { type: Boolean, default: false },
    summaryData: { type: Object as PropType<ListSummaryResponse | null>, default: null },
  },
  template: '<div />',
})

const mention = {
  notification_public_id: 'dnt_1',
  discussion_public_id: 'dsc_1',
  root_discussion_public_id: 'dsc_1',
  source_kind: 'DISCUSSION',
  notification_type: 'MENTION',
  access_mode: 'full',
  actor: { id: 2, name: '同事', role_label: null, avatar_url: null },
  content_preview: '麻烦确认折扣',
  customer_name: '示例客户',
  entity_type: 'CUSTOMER',
  entity_type_label: '客户',
  source_badge: '',
  created_time: '2027-01-02T09:00:00',
  open_target: null,
}

const shown = (wrapper: VueWrapper): { list: number; card: number | null } => {
  const table = wrapper.getComponent(DataTableStub)
  return {
    list: table.props('total') ?? 0,
    card: table.props('summaryEnabled') === true ? (table.props('summaryData')?.total ?? null) : null,
  }
}

describe('待办中心手机端汇总卡 (CRM-338)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    const totalFor = (dueWindow: string | null | undefined): number => (dueWindow === 'overdue' ? 3 : 10)
    listTodos.mockImplementation((params: { due_window?: string }) =>
      Promise.resolve({ items: [], total: totalFor(params.due_window) }))
    fetchSummary.mockImplementation((_resource: string, payload: ListSummaryRequest) =>
      Promise.resolve({ total: totalFor(payload.due_window), columns: {}, hidden_columns: [] }))
    listInbox.mockResolvedValue({ unread_count: 1, total_count: 1, items: [mention] })
  })

  it('reports the same total as the list for every feed and urgent filter', async () => {
    const wrapper = mount(CustomerTracking, { global: { stubs: { DataTable: DataTableStub } } })
    await flushPromises()
    expect(shown(wrapper)).toEqual({ list: 11, card: 11 })

    await wrapper.get('[data-testid="todo-mobile-urgent-overdue"]').trigger('click')
    await flushPromises()
    expect(shown(wrapper)).toEqual({ list: 3, card: 3 })
    expect(fetchSummary).toHaveBeenLastCalledWith(
      'follow_up_tasks',
      expect.objectContaining({ due_window: 'overdue' }),
      expect.anything(),
    )

    const feeds = wrapper.get('[data-testid="todo-hub-mobile-summary"]').findAll('[role="tab"]')
    await feeds[2]?.trigger('mousedown', { button: 0 })
    await flushPromises()
    expect(shown(wrapper)).toEqual({ list: 1, card: null })
    wrapper.unmount()
  })
})
