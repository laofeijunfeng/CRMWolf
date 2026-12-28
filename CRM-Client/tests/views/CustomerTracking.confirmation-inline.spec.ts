import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { computed, defineComponent, h, ref, toValue, type PropType } from 'vue'
import CustomerTracking from '@/views/CustomerTracking.vue'
import type { FollowUpTaskItem } from '@/api/followUpTask'
import type { TabItem } from '@/stores/header'

const followUpTaskApi = vi.hoisted(() => ({
  list: vi.fn(),
  getDetail: vi.fn(),
  transition: vi.fn(),
  getUrgentSummary: vi.fn().mockResolvedValue({
    urgent_count: 1,
    pending_confirmation_count: 1,
    overdue_count: 0,
    due_today_count: 0,
    open_total: 2,
    open_follow_up_count: 2,
    open_collaboration_count: 0,
    assigned_by_me_open_count: 0,
  }),
}))
const followUpConfirmationApi = vi.hoisted(() => ({
  list: vi.fn(),
  getPendingCount: vi.fn(),
  resolve: vi.fn(),
}))
const headerStore = vi.hoisted(() => ({ activeTab: '' }))
const topBarState = vi.hoisted(() => ({ tabs: [] as TabItem[], actions: [] as Array<{ id?: string; handler: () => void }> }))
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }))

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: vi.fn(() => Promise.resolve()) }),
}))

vi.mock('@/api/followUpTask', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/followUpTask')>()
  return {
    ...original,
    followUpTaskApi,
    followUpConfirmationApi,
  }
})
vi.mock('@/stores/header', () => ({ useHeaderStore: () => headerStore }))
vi.mock('@/composables/usePageTitle', () => ({ usePageTitle: vi.fn() }))
vi.mock('@/composables/useTopBarRegistration', () => ({
  useTopBarRegistration: (options: { tabs?: unknown; actions?: unknown }): void => {
    topBarState.tabs = options.tabs === undefined ? [] : toValue(options.tabs as never)
    topBarState.actions = typeof options.actions === 'function' ? options.actions() as Array<{ id?: string; handler: () => void }> : []
  },
}))
vi.mock('@/composables/useCustomFilterViews', () => ({
  isCustomFilterViewTab: (key: string) => key.startsWith('custom-view:'),
  useCustomFilterViews: () => ({
    customViews: ref([]),
    customViewTabs: computed(() => []),
    loading: ref(false),
    saving: ref(false),
    applying: ref(false),
    applyError: ref(null),
    mergeTabs: (tabs: TabItem[]) => tabs,
    loadCustomViews: vi.fn(() => Promise.resolve()),
    applyCustomViewTab: vi.fn(() => false),
    applyBuiltInTab: vi.fn(() => false),
    consumeFailedViewApply: vi.fn(() => false),
    retryViewApply: vi.fn(() => Promise.resolve()),
    saveAsCustomView: vi.fn(() => Promise.resolve()),
    saveCurrentAsCustomView: vi.fn(() => Promise.resolve()),
    updateActiveCustomViewConfig: vi.fn(() => Promise.resolve()),
    saveActiveCustomViewColumns: vi.fn(() => Promise.resolve()),
  }),
}))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog: vi.fn(() => Promise.resolve(true)) }))
vi.mock('vue-sonner', () => ({ toast }))

vi.mock('@/components/crmwolf', () => ({
  DataTable: defineComponent({
    name: 'DataTable',
    props: {
      data: { type: Array as PropType<Record<string, unknown>[]>, default: () => [] },
      getRowActions: {
        type: Function as PropType<(
          row: Record<string, unknown>,
          index: number,
        ) => {
          primaryActions?: Array<{
            label: string
            visible?: boolean
            disabled?: boolean
            handler: (row: Record<string, unknown>) => void
          }>
          secondaryActions?: Array<{
            label: string
            visible?: boolean
            disabled?: boolean
            handler: (row: Record<string, unknown>) => void
          }>
        } | null>,
        default: undefined,
      },
    },
    emits: ['row-click'],
    setup: (props, { emit, slots }) => () => h('div', { 'data-testid': 'tracking-table' },
      props.data.map((row, index) => {
        const actions = props.getRowActions?.(row, index)
        const rowActions = [
          ...(actions?.primaryActions ?? []),
          ...(actions?.secondaryActions ?? []),
        ]
        return h('article', {
          'data-testid': `task-${String(row['public_id'])}`,
          onClick: () => emit('row-click', row),
        }, [
          slots['cell-tracking_content']?.({ row }),
          slots['cell-status_label']?.({ row }),
          slots['cell-actions']?.({ row }),
          ...rowActions
            .filter(action => action.visible !== false)
            .map(action => h('button', {
              type: 'button',
              'data-action': action.label,
              disabled: action.disabled === true,
              onClick: (event: Event) => {
                event.stopPropagation()
                action.handler(row)
              },
            }, action.label)),
        ])
      }),
    ),
  }),
  HoverInfo: defineComponent({
    name: 'HoverInfo',
    setup: (_, { slots }) => () => h('div', slots.trigger?.()),
  }),
  TableRowActions: defineComponent({
    name: 'TableRowActions',
    props: {
      row: { type: Object as PropType<Record<string, unknown>>, required: true },
      primaryActions: { type: Array as PropType<Array<{ label: string; visible?: boolean; handler: (row: Record<string, unknown>) => void }>>, default: () => [] },
      secondaryActions: { type: Array as PropType<Array<{ label: string; visible?: boolean; handler: (row: Record<string, unknown>) => void }>>, default: () => [] },
    },
    setup: (props) => () => h('div', [
      ...props.primaryActions,
      ...props.secondaryActions,
    ].filter(action => action.visible !== false).map(action => h('button', {
      type: 'button',
      'data-action': action.label,
      onClick: () => action.handler(props.row),
    }, action.label))),
  }),
  DateField: defineComponent({ name: 'DateField', setup: () => () => null }),
  InputField: defineComponent({ name: 'InputField', setup: () => () => null }),
  SelectField: defineComponent({ name: 'SelectField', setup: () => () => null }),
  TextareaField: defineComponent({ name: 'TextareaField', setup: () => () => null }),
  SegmentedChoiceControl: defineComponent({ name: 'SegmentedChoiceControl', setup: () => () => null }),
  TableToolbarButton: defineComponent({ name: 'TableToolbarButton', setup: (_, { slots }) => () => h('button', { type: 'button' }, slots.default?.()) }),
  TopBarTabs: defineComponent({ name: 'TopBarTabs', setup: () => () => null }),
  MobileStatusDot: defineComponent({ name: 'MobileStatusDot', setup: () => () => null }),
  StatusBadge: defineComponent({
    name: 'StatusBadge',
    props: { type: String, status: [String, Number], label: String, size: String },
    setup: (props, { attrs, slots }) => () => h('span', attrs, slots.default?.() ?? props.label ?? String(props.status ?? '')),
  }),
  PersonAvatar: defineComponent({
    name: 'PersonAvatar',
    props: {
      name: { type: String, default: undefined },
      avatarUrl: { type: String, default: undefined },
      seed: { type: [String, Number], default: undefined },
      size: { type: String, default: 'xs' },
      showName: { type: Boolean, default: true },
      emptyText: { type: String, default: '-' },
    },
    setup: (props, { attrs }) => () => {
      const normalized = (props.name ?? '').trim()
      return h('span', attrs, normalized !== '' ? (props.showName ? normalized : '') : props.emptyText)
    },
  }),
}))

vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'Button',
    setup: (_, { slots, attrs }) => () => h('button', { ...attrs, type: 'button' }, slots.default?.()),
  }),
}))
vi.mock('@/components/ui/badge', () => ({
  Badge: defineComponent({ name: 'Badge', setup: (_, { slots }) => () => h('span', slots.default?.()) }),
}))
vi.mock('@/components/ui/card', () => ({
  Card: defineComponent({ name: 'Card', setup: (_, { slots }) => () => h('section', slots.default?.()) }),
  CardContent: defineComponent({ name: 'CardContent', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
}))
vi.mock('@/components/ui/dialog', () => ({
  Dialog: defineComponent({ name: 'Dialog', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
  DialogContent: defineComponent({ name: 'DialogContent', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
  DialogDescription: defineComponent({ name: 'DialogDescription', setup: (_, { slots }) => () => h('p', slots.default?.()) }),
  DialogFooter: defineComponent({ name: 'DialogFooter', setup: (_, { slots }) => () => h('footer', slots.default?.()) }),
  DialogHeader: defineComponent({ name: 'DialogHeader', setup: (_, { slots }) => () => h('header', slots.default?.()) }),
  DialogTitle: defineComponent({ name: 'DialogTitle', setup: (_, { slots }) => () => h('h2', slots.default?.()) }),
}))
vi.mock('@/components/ui/sheet', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Sheet: defineComponent({
      name: 'Sheet',
      props: { open: { type: Boolean, default: false } },
      setup: (props, { slots }) => () => props.open
        ? h('aside', { 'data-testid': 'tracking-detail-sheet' }, slots.default?.())
        : null,
    }),
    SheetContent: passthrough('SheetContent'),
    SheetDescription: passthrough('SheetDescription'),
    SheetFooter: defineComponent({ name: 'SheetFooter', setup: (_, { slots }) => () => h('footer', slots.default?.()) }),
    SheetHeader: defineComponent({ name: 'SheetHeader', setup: (_, { slots }) => () => h('header', slots.default?.()) }),
    SheetTitle: defineComponent({ name: 'SheetTitle', setup: (_, { slots }) => () => h('h2', slots.default?.()) }),
  }
})
vi.mock('@/components/ui/detail-sheet', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return {
    ...actual,
    DetailSheetContent: defineComponent({ name: 'DetailSheetContent', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
    MobileDetailBar: defineComponent({ name: 'MobileDetailBar', props: { title: String, backLabel: String }, emits: ['back'], setup: (props, { slots }) => () => h('div', { class: 'detail-sheet-mobile-bar' }, [props.title, slots.right?.()]) }),
  }
})
vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: defineComponent({ name: 'ScrollArea', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
}))
vi.mock('@/components/dialogs/FollowUpFormDialog.vue', () => ({
  default: defineComponent({ name: 'FollowUpFormDialog', setup: () => () => null }),
}))

const taskFixture = (): FollowUpTaskItem => ({
  id: '10',
  public_id: 'fut_10',
  customer: {
    id: 'customer_1',
    public_id: 'cus_1',
    name: '中移互联网',
    account_name: '中移互联网',
  },
  owner_id: '1',
  creator_id: '1',
  title: '本周四反馈新的数据分级分类收集表给张雷雨',
  status: 'OPEN',
  due_at: '2026-08-13T09:00:00+08:00',
  pending_confirmations: [{
    public_id: 'fuc_case_13',
    question_text: '8 月 13 号待办的「本周四反馈新的数据分级分类收集表给张雷雨」现在完成了吗?',
    suggested_action: 'COMPLETE',
    created_time: '2026-08-12T04:13:48+08:00',
  }],
})

const unrelatedTaskFixture = (): FollowUpTaskItem => ({
  id: '11',
  public_id: 'fut_11',
  customer: {
    id: 'customer_2',
    public_id: 'cus_2',
    name: '另一客户',
    account_name: '另一客户',
  },
  owner_id: '1',
  creator_id: '1',
  title: '补充部署信息',
  status: 'OPEN',
  due_at: '2026-08-18T09:00:00+08:00',
  pending_confirmations: [],
})

const regularTaskFixture = (): FollowUpTaskItem => ({
  id: '12',
  public_id: 'fut_12',
  customer: {
    id: 'customer_3',
    public_id: 'cus_3',
    name: '普通客户',
    account_name: '普通客户',
  },
  owner_id: '1',
  creator_id: '1',
  title: '确认部署时间',
  status: 'OPEN',
  due_at: '2026-08-20T09:00:00+08:00',
  pending_confirmations: [],
})

const resolvedResponse = {
  case: null,
  decision: {
    action: 'COMPLETE',
    confidence: 1,
    reason: '用户确认已完成',
    resolved: true,
    proposed_due_at: null,
    proposed_due_at_text: null,
  },
  application: {
    status: 'APPLIED',
    case_public_id: 'fuc_case_13',
    task_public_id: 'fut_10',
    action: 'COMPLETE',
    skip_reason: null,
    execution_results: [],
  },
  assistant_follow_up_prompt: null,
  usage_policy: { rule: 'application service' },
}

describe('CustomerTracking inline follow-up confirmations', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    followUpTaskApi.list.mockReset()
    followUpTaskApi.getDetail.mockReset()
    followUpTaskApi.transition.mockReset()
    followUpConfirmationApi.resolve.mockReset()
    followUpConfirmationApi.getPendingCount.mockReset()
    headerStore.activeTab = ''
    topBarState.tabs = []
    topBarState.actions = []
    followUpTaskApi.list.mockResolvedValue({ items: [taskFixture(), unrelatedTaskFixture()], total: 2 })
    followUpTaskApi.getDetail.mockResolvedValue(taskFixture())
    followUpConfirmationApi.getPendingCount.mockResolvedValue(1)
    followUpConfirmationApi.resolve.mockResolvedValue(resolvedResponse)
  })

  it('does not expose a confirmation tab and renders the case on its matching task', async () => {
    const wrapper = mount(CustomerTracking, { global: { plugins: [createPinia()] } })
    await flushPromises()

    expect(topBarState.tabs.map(tab => tab.label)).not.toContain('待确认')
    const task = wrapper.get('[data-testid="task-fut_10"]')
    expect(task.text()).toContain('需确认')
    expect(task.text()).toContain('8 月 13 号待办的「本周四反馈新的数据分级分类收集表给张雷雨」现在完成了吗?')
    expect(task.get('[data-action="确认"]').exists()).toBe(true)

    const unrelatedTask = wrapper.get('[data-testid="task-fut_11"]')
    expect(unrelatedTask.text()).not.toContain('需确认')
    expect(unrelatedTask.text()).not.toContain('上次安排的')
    expect(unrelatedTask.find('[data-action="确认"]').exists()).toBe(false)
  })

  it('resolves the task-owned case through the confirmation API and refreshes tasks', async () => {
    const wrapper = mount(CustomerTracking, { global: { plugins: [createPinia()] } })
    await flushPromises()

    await wrapper.get('[data-action="确认"]').trigger('click')
    await flushPromises()

    expect(followUpConfirmationApi.resolve).toHaveBeenCalledWith('fuc_case_13', { reply_text: '已完成' })
    expect(followUpTaskApi.transition).not.toHaveBeenCalled()
    expect(followUpTaskApi.list).toHaveBeenCalledTimes(2)
  })

  it('closes the detail sheet after manually completing the selected task', async () => {
    const task = regularTaskFixture()
    const completedTask = { ...task, status: 'COMPLETED' }
    followUpTaskApi.list
      .mockResolvedValueOnce({ items: [task], total: 1 })
      .mockResolvedValueOnce({ items: [], total: 0 })
    followUpTaskApi.getDetail.mockResolvedValue(task)
    followUpTaskApi.transition.mockResolvedValue({
      executed: true,
      result: {},
      task: completedTask,
    })

    const wrapper = mount(CustomerTracking, { global: { plugins: [createPinia()] } })
    await flushPromises()

    await wrapper.get('[data-testid="task-fut_12"]').trigger('click')
    await flushPromises()
    const completeButton = wrapper.get('[data-testid="tracking-detail-sheet"]').findAll('button').find(button => button.text() === '完成')
    expect(completeButton).toBeDefined()
    await completeButton!.trigger('click')
    await flushPromises()

    expect(followUpTaskApi.transition).toHaveBeenCalledWith('fut_12', {
      action: 'complete',
      reason: 'manual_complete',
    }, expect.objectContaining({
      correlationId: expect.any(String),
      idempotencyKey: expect.any(String),
      operationId: expect.any(String),
    }))
    expect(wrapper.find('[data-testid="tracking-detail-sheet"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="task-fut_12"]').exists()).toBe(false)
  })

  it('closes the detail sheet after completing a pending confirmation', async () => {
    followUpTaskApi.list
      .mockResolvedValueOnce({ items: [taskFixture(), unrelatedTaskFixture()], total: 2 })
      .mockResolvedValueOnce({ items: [unrelatedTaskFixture()], total: 1 })
    followUpTaskApi.getDetail.mockResolvedValue(taskFixture())

    const wrapper = mount(CustomerTracking, { global: { plugins: [createPinia()] } })
    await flushPromises()

    await wrapper.get('[data-testid="task-fut_10"]').trigger('click')
    await flushPromises()
    const confirmButton = wrapper.get('[data-testid="tracking-detail-sheet"]').findAll('button').find(button => button.text() === '确认完成')
    expect(confirmButton).toBeDefined()
    await confirmButton!.trigger('click')
    await flushPromises()

    expect(followUpConfirmationApi.resolve).toHaveBeenCalledWith('fuc_case_13', { reply_text: '已完成' })
    expect(wrapper.find('[data-testid="tracking-detail-sheet"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="task-fut_10"]').exists()).toBe(false)
    expect(followUpTaskApi.getDetail).toHaveBeenCalledTimes(1)
  })

  it('does not let an older list response restore a completed task', async () => {
    const task = regularTaskFixture()
    let resolveOldList: ((response: { items: FollowUpTaskItem[]; total: number }) => void) | undefined
    const oldList = new Promise<{ items: FollowUpTaskItem[]; total: number }>((resolve) => {
      resolveOldList = resolve
    })
    followUpTaskApi.list
      .mockResolvedValueOnce({ items: [task], total: 1 })
      .mockReturnValueOnce(oldList)
      .mockResolvedValueOnce({ items: [], total: 0 })
    followUpTaskApi.getDetail.mockResolvedValue(task)
    followUpTaskApi.transition.mockResolvedValue({
      executed: true,
      result: {},
      task: { ...task, status: 'COMPLETED' },
    })

    const wrapper = mount(CustomerTracking, { global: { plugins: [createPinia()] } })
    await flushPromises()
    expect(wrapper.get('[data-testid="task-fut_12"]').exists()).toBe(true)

    topBarState.actions.find(action => action.id === 'refresh-tracking')?.handler()
    await Promise.resolve()
    await wrapper.get('[data-action="标记完成"]').trigger('click')
    await flushPromises()

    expect(followUpTaskApi.list).toHaveBeenCalledTimes(3)
    expect(wrapper.find('[data-testid="task-fut_12"]').exists()).toBe(false)

    resolveOldList?.({ items: [task], total: 1 })
    await flushPromises()

    expect(wrapper.find('[data-testid="task-fut_12"]').exists()).toBe(false)
  })
})
