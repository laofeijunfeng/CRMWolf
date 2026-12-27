import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, nextTick } from 'vue'

vi.stubGlobal('matchMedia', (query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  addListener: vi.fn(),
  removeListener: vi.fn(),
  dispatchEvent: vi.fn(() => false),
}))

const journeyApiMocks = vi.hoisted(() => ({
  list: vi.fn(),
  getBoard: vi.fn(),
  getChart: vi.fn(),
  getOwnerFilterOptions: vi.fn(),
}))
const viewPreferenceMocks = vi.hoisted(() => ({
  listCustomViews: vi.fn(),
  createCustomView: vi.fn(),
  updateCustomView: vi.fn(),
  deleteCustomView: vi.fn(),
}))
const routerMocks = vi.hoisted(() => ({
  push: vi.fn(),
}))

vi.mock('@/api/dealJourney', () => ({
  dealJourneyApi: journeyApiMocks,
  default: journeyApiMocks,
}))
vi.mock('@/api/viewPreference', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/viewPreference')>()
  return {
    ...original,
    viewPreferenceApi: viewPreferenceMocks,
  }
})
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerMocks.push }),
}))
vi.mock('@/composables/usePageTitle', () => ({ usePageTitle: vi.fn() }))
vi.mock('@/utils/logger', () => ({ logger: { error: vi.fn() } }))
vi.mock('vue-sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn() } }))
vi.mock('@/utils/renameDialog', () => ({ renameDialog: vi.fn().mockResolvedValue('已驳回视图') }))
vi.mock('@/components/panels/DealJourneyDetailSheet.vue', () => ({
  default: defineComponent({
    name: 'DealJourneyDetailSheet',
    props: {
      customerId: String,
      customerName: String,
      journeyId: String,
      journeyName: String,
      visible: Boolean,
    },
    emits: ['update:visible', 'refresh', 'view-customer'],
    setup: props => () => h('div', {
      'data-testid': 'journey-detail-sheet',
      'data-visible': String(props.visible),
    }),
  }),
}))
vi.mock('@/components/panels/CustomerDetailSheet.vue', () => ({
  default: defineComponent({
    name: 'CustomerDetailSheet',
    props: {
      customerId: String,
      visible: Boolean,
    },
    emits: ['update:visible', 'refresh', 'view-customer'],
    setup: props => () => h('div', {
      'data-testid': 'customer-detail-sheet',
      'data-visible': String(props.visible),
      'data-customer-id': props.customerId ?? '',
    }),
  }),
}))

import BusinessJourneys from '@/views/BusinessJourneys.vue'
import BusinessJourneyTableView from '@/components/business-journey/BusinessJourneyTableView.vue'
import BusinessJourneyBoardView from '@/components/business-journey/BusinessJourneyBoardView.vue'
import BusinessJourneyChartView from '@/components/business-journey/BusinessJourneyChartView.vue'
import { useHeaderStore } from '@/stores/header'
import DealJourneyDetailSheet from '@/components/panels/DealJourneyDetailSheet.vue'
import CustomerDetailSheet from '@/components/panels/CustomerDetailSheet.vue'

const emptyList = {
  items: [],
  total: 0,
  page: 1,
  page_size: 20,
  total_pages: 0,
}
const emptyBoard = {
  columns: [],
  summary: {
    total_count: 0,
    total_amount: 0,
    active_count: 0,
    completed_count: 0,
    lost_count: 0,
  },
  truncated: false,
}
const emptyChart = {
  summary: { total_count: 0, total_amount: 0 },
  cards: [],
}
const customLostBoardViewResponse = {
  view_key: 'business-journeys.list',
  items: [{
    id: 7,
    team_id: 1,
    user_id: 2,
    view_key: 'business-journeys.list',
    scope: 'personal' as const,
    preference_key: 'custom:7',
    name: '流失看板',
    is_default: false,
    sort_order: null,
    config: {
      version: 1,
      columns: [],
      filters: [{ field: 'status', op: 'eq', value: 'LOST' }],
      sorts: [],
      display_mode: 'board' as const,
    },
    created_by: 2,
    updated_by: 2,
    created_time: '2026-09-20T10:00:00',
    updated_time: '2026-09-20T10:00:00',
  }],
}
const customLostTableViewResponse = {
  ...customLostBoardViewResponse,
  items: [{
    ...customLostBoardViewResponse.items[0],
    config: {
      ...customLostBoardViewResponse.items[0].config,
      display_mode: 'table' as const,
    },
  }],
}


const listItemFixture = {
  customer_id: 'cus_table',
  customer_name: '表格客户',
  public_id: 'djy_table',
  name: '华东续约旅程',
}

const boardItemFixture = {
  customerId: 'cus_board',
  journeyPublicId: 'djy_board',
}

const boardCardFixture = {
  public_id: 'djy_board',
  journey_name: '华南新签旅程',
  customer_id: 'cus_board',
  customer_name: '看板客户',
  owner: null,
  status: 'ACTIVE',
  current_board_stage: 'active_progress',
  amount: 1000,
  contract_amount: null,
  payment_remaining_amount: null,
  payment_progress: null,
  hidden_metrics: ['contract', 'payment'],
  contract_summary: { count: 0, signed_count: 0, amount: 0 },
  payment_summary: { plan_count: 0, record_count: 0, planned_amount: 0, paid_amount: 0, remaining_amount: 0 },
  invoice_summary: { application_count: 0, issued_count: 0, applied_amount: 0, issued_amount: 0 },
}

const TableStub = defineComponent({
  name: 'BusinessJourneyTableView',
  props: {
    data: { type: Array, default: () => [] },
    viewApplyError: { type: Object, default: null },
    displayMode: { type: String, default: 'table' },
    contentHidden: { type: Boolean, default: false },
    loading: { type: Boolean, default: false },
    mobileInfiniteScroll: { type: Boolean, default: false },
    mobileLoadingMore: { type: Boolean, default: false },
  },
  emits: ['update:view-display-mode', 'row-click', 'retry-view-apply', 'filter-apply', 'save-current-view', 'load-more', 'search-apply'],
  setup: (props, { emit, slots }) => () => h('section', {
    'data-testid': 'table-projection',
    'data-display-mode': props.displayMode,
    'data-content-hidden': String(props.contentHidden),
    'data-loading': String(props.loading),
  }, [
    h('button', {
      type: 'button',
      'data-testid': 'switch-to-board',
      onClick: () => emit('update:view-display-mode', 'board'),
    }, 'table'),
    h('button', {
      type: 'button',
      'data-testid': 'switch-to-chart',
      onClick: () => emit('update:view-display-mode', 'chart'),
    }, 'chart'),
    slots.tableTools?.(),
    props.contentHidden ? slots.replacement?.() : null,
  ]),
})

const BoardStub = defineComponent({
  name: 'BusinessJourneyBoardView',
  props: {
    board: { type: Object, default: null },
    loading: { type: Boolean, default: false },
    errorMessage: { type: String, default: '' },
  },
  emits: ['retry', 'row-click'],
  setup: (_, { emit }) => () => h('div', {
    'data-testid': 'board-projection',
    onClick: () => emit('row-click', boardItemFixture),
  }, 'board'),
})

const ChartStub = defineComponent({
  name: 'BusinessJourneyChartView',
  props: {
    chart: { type: Object, default: null },
    loading: { type: Boolean, default: false },
    errorMessage: { type: String, default: '' },
    segmentOpen: { type: Boolean, default: false },
  },
  emits: ['retry', 'open-segment', 'update:segment-open', 'open-journey'],
  setup: (props, { emit }) => () => h('div', {
    'data-testid': 'chart-projection',
    'data-loading': String(props.loading),
    'data-has-chart': String(props.chart !== null),
    'data-error': props.errorMessage,
  }, [
    props.errorMessage && props.chart === null
      ? h('button', {
          type: 'button',
          'data-testid': 'chart-retry',
          onClick: () => emit('retry'),
        }, '重新加载')
      : null,
    h('button', {
      type: 'button',
      'data-testid': 'chart-open-journey',
      onClick: () => emit('open-journey', boardItemFixture),
    }, 'chart'),
  ]),
})

function mountPage() {
  return mount(BusinessJourneys, {
    global: {
      plugins: [createPinia()],
      stubs: {
        BusinessJourneyTableView: TableStub,
        BusinessJourneyBoardView: BoardStub,
        BusinessJourneyChartView: ChartStub,
        DealJourneyDetailSheet: false,
        CustomerDetailSheet: false,
      },
    },
  })
}

describe('BusinessJourneys', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    journeyApiMocks.list.mockResolvedValue(emptyList)
    journeyApiMocks.getBoard.mockResolvedValue(emptyBoard)
    journeyApiMocks.getChart.mockResolvedValue(emptyChart)
    journeyApiMocks.getOwnerFilterOptions.mockResolvedValue({ data: [] })
    viewPreferenceMocks.listCustomViews.mockResolvedValue({ view_key: 'business-journeys.list', items: [] })
    viewPreferenceMocks.updateCustomView.mockImplementation(async (_key, _id, payload) => ({
      ...customLostBoardViewResponse.items[0],
      config: payload.config ?? customLostBoardViewResponse.items[0].config,
    }))
  })

  it('loads only the table projection initially', async () => {
    mountPage()
    await flushPromises()

    expect(journeyApiMocks.list).toHaveBeenCalledOnce()
    expect(journeyApiMocks.getBoard).not.toHaveBeenCalled()
  })

  it('keeps one table frame and renders board and chart through replacement slots', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const table = wrapper.getComponent(BusinessJourneyTableView)

    table.vm.$emit('update:view-display-mode', 'board')
    await flushPromises()
    expect(wrapper.findAllComponents(BusinessJourneyTableView)).toHaveLength(1)
    expect(wrapper.getComponent(BusinessJourneyTableView).props('contentHidden')).toBe(true)
    expect(wrapper.find('[data-testid="board-projection"]').exists()).toBe(true)

    table.vm.$emit('update:view-display-mode', 'chart')
    await flushPromises()
    expect(journeyApiMocks.getChart).toHaveBeenCalledOnce()
    expect(wrapper.findAllComponents(BusinessJourneyTableView)).toHaveLength(1)
    expect(wrapper.find('[data-testid="chart-projection"]').exists()).toBe(true)
  })

  it('passes chart loading state through the persistent table frame', async () => {
    let resolveChart: (value: typeof emptyChart) => void = () => undefined
    journeyApiMocks.getChart.mockReturnValueOnce(new Promise<typeof emptyChart>((resolve) => {
      resolveChart = resolve
    }))
    const wrapper = mountPage()
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'chart')
    await nextTick()

    expect(wrapper.getComponent(BusinessJourneyTableView).props('loading')).toBe(true)
    expect(wrapper.getComponent(BusinessJourneyChartView).props('loading')).toBe(true)

    resolveChart(emptyChart)
    await flushPromises()
    expect(wrapper.getComponent(BusinessJourneyChartView).props('loading')).toBe(false)
  })

  it('shows chart failure and retries the chart projection', async () => {
    journeyApiMocks.getChart.mockRejectedValueOnce(new Error('offline'))
    const wrapper = mountPage()
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'chart')
    await flushPromises()

    expect(wrapper.getComponent(BusinessJourneyChartView).props('errorMessage')).toContain('图表加载失败')
    await wrapper.get('[data-testid="chart-retry"]').trigger('click')
    await flushPromises()
    expect(journeyApiMocks.getChart).toHaveBeenCalledTimes(2)
  })

  it('switches to board through the existing view config event', async () => {
    const wrapper = mountPage()
    await flushPromises()

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'board')
    await flushPromises()

    expect(journeyApiMocks.getBoard).toHaveBeenCalledOnce()
    expect(wrapper.findComponent(BusinessJourneyBoardView).exists()).toBe(true)
  })
  it('starts the board projection while custom-view persistence is pending', async () => {
    viewPreferenceMocks.listCustomViews.mockResolvedValue(customLostTableViewResponse)
    const wrapper = mountPage()
    await flushPromises()
    const headerStore = useHeaderStore()
    headerStore.setActiveTab('custom-view:7')
    await flushPromises()

    let resolvePersistence: (value: typeof customLostBoardViewResponse.items[0]) => void = () => undefined
    const persistence = new Promise<typeof customLostBoardViewResponse.items[0]>((resolve) => {
      resolvePersistence = resolve
    })
    let resolveBoard: (value: typeof emptyBoard) => void = () => undefined
    const boardResponse = new Promise<typeof emptyBoard>((resolve) => {
      resolveBoard = resolve
    })
    viewPreferenceMocks.updateCustomView.mockReturnValueOnce(persistence)
    journeyApiMocks.getBoard.mockReturnValueOnce(boardResponse)

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'board')
    await wrapper.vm.$nextTick()

    expect(viewPreferenceMocks.updateCustomView).toHaveBeenCalledOnce()
    expect(journeyApiMocks.getBoard).toHaveBeenCalledOnce()
    expect(viewPreferenceMocks.updateCustomView.mock.calls[0]?.[2].config).not.toHaveProperty('display_mode')
    expect(wrapper.getComponent(BusinessJourneyBoardView).props('loading')).toBe(true)

    resolvePersistence({
      ...customLostBoardViewResponse.items[0],
      config: {
        ...customLostBoardViewResponse.items[0].config,
        display_mode: 'board',
      },
    })
    resolveBoard(emptyBoard)
    await flushPromises()

    expect(journeyApiMocks.getBoard).toHaveBeenCalledOnce()
  })


  it('uses built-in tab at runtime and explicit filters for a saved board view', async () => {
    viewPreferenceMocks.listCustomViews.mockResolvedValue(customLostBoardViewResponse)
    const wrapper = mountPage()
    await flushPromises()
    const headerStore = useHeaderStore()

    headerStore.setActiveTab('active')
    await flushPromises()
    expect(journeyApiMocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ tab: 'active' }))

    headerStore.setActiveTab('custom-view:7')
    await flushPromises()
    const params = journeyApiMocks.getBoard.mock.calls.at(-1)?.[0]
    expect(params?.tab).toBe('all')
    expect(JSON.parse(params?.filters ?? '[]')).toEqual([
      { field: 'status', op: 'eq', value: 'LOST' },
    ])
    expect(wrapper.findComponent(BusinessJourneyBoardView).exists()).toBe(true)
  })

  it('retains approval rejected scope after saving and switching to a custom view', async () => {
    viewPreferenceMocks.createCustomView.mockImplementation(async (_key, payload) => ({
      ...customLostBoardViewResponse.items[0],
      config: payload.config,
    }))
    const wrapper = mountPage()
    await flushPromises()
    useHeaderStore().setActiveTab('approval_rejected')
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('filter-apply', [
      { field: 'owner_id', op: 'eq', value: '7' },
    ])
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('save-current-view')
    await flushPromises()

    const params = journeyApiMocks.list.mock.calls.at(-1)?.[0]
    expect(params?.tab).toBe('all')
    expect(JSON.parse(params?.filters ?? '[]')).toContainEqual({
      field: 'stage', op: 'eq', value: 'approval_rejected',
    })
  })

  it('keeps a failed custom view apply stable until explicit retry', async () => {
    viewPreferenceMocks.listCustomViews.mockResolvedValue(customLostTableViewResponse)
    const wrapper = mountPage()
    await flushPromises()
    journeyApiMocks.list.mockClear()
    const headerStore = useHeaderStore()
    journeyApiMocks.list.mockRejectedValueOnce(new Error('offline'))

    // Simulate the stale header value being replayed after the composable rolls
    // the page state back. The watcher must consume it instead of applying again.
    headerStore.setActiveTab('custom-view:7')
    await flushPromises()
    headerStore.setActiveTab('custom-view:7')
    await flushPromises()

    expect(journeyApiMocks.list).toHaveBeenCalledOnce()
    expect(wrapper.findComponent(BusinessJourneyTableView).exists()).toBe(true)
    expect(wrapper.getComponent(BusinessJourneyTableView).props('viewApplyError')).toMatchObject({
      title: '视图应用失败',
      retryable: true,
    })
    expect(headerStore.activeTab).toBe('all')

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('retry-view-apply')
    await flushPromises()

    expect(journeyApiMocks.list).toHaveBeenCalledTimes(2)
    expect(headerStore.activeTab).toBe('custom-view:7')
  })

  it('keeps table and board last-success state independent across stale failures', async () => {
    const firstList = { ...emptyList, items: [{ public_id: 'djy_table' }], total: 1, total_pages: 1 }
    journeyApiMocks.list.mockResolvedValueOnce(firstList)
    const wrapper = mountPage()
    await flushPromises()

    journeyApiMocks.getBoard.mockResolvedValueOnce({
      ...emptyBoard,
      columns: [{ key: 'active_progress', title: '积极推进', description: '', count: 0, amount: 0, cards: [] }],
    })
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'board')
    await flushPromises()

    journeyApiMocks.getBoard.mockRejectedValueOnce(new Error('offline'))
    const board = wrapper.getComponent(BusinessJourneyBoardView)
    board.vm.$emit('retry')
    await flushPromises()

    expect(wrapper.getComponent(BusinessJourneyBoardView).props('board')).not.toBeNull()
    expect(wrapper.getComponent(BusinessJourneyBoardView).props('errorMessage')).toContain('上次成功加载的数据')
  })

  it('opens from table and restores the originating focus after close', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('row-click', {
      customerId: listItemFixture.customer_id,
      journeyPublicId: listItemFixture.public_id,
    })
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: listItemFixture.customer_id,
      journeyId: listItemFixture.public_id,
      visible: true,
    })

    wrapper.getComponent(DealJourneyDetailSheet).vm.$emit('update:visible', false)
    await nextTick()
    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: null,
      journeyId: null,
      visible: false,
    })
    expect(document.activeElement).toBe(trigger)
    trigger.remove()
  })

  it('passes the journey name from the table row into the sheet and clears it on close', async () => {
    journeyApiMocks.list.mockResolvedValueOnce({
      ...emptyList,
      items: [listItemFixture],
      total: 1,
      total_pages: 1,
    })
    const wrapper = mountPage()
    await flushPromises()

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('row-click', {
      customerId: listItemFixture.customer_id,
      journeyPublicId: listItemFixture.public_id,
    })
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: listItemFixture.customer_id,
      customerName: listItemFixture.customer_name,
      journeyId: listItemFixture.public_id,
      journeyName: listItemFixture.name,
      visible: true,
    })
    expect(routerMocks.push).not.toHaveBeenCalled()

    wrapper.getComponent(DealJourneyDetailSheet).vm.$emit('update:visible', false)
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: null,
      customerName: undefined,
      journeyId: null,
      journeyName: undefined,
      visible: false,
    })
  })

  it('drills from journey detail into the customer sheet and restores the originating focus', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()

    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('row-click', {
      customerId: listItemFixture.customer_id,
      journeyPublicId: listItemFixture.public_id,
    })
    await nextTick()
    wrapper.getComponent(DealJourneyDetailSheet).vm.$emit('view-customer', listItemFixture.customer_id)
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: null,
      journeyId: null,
      visible: false,
    })
    expect(wrapper.getComponent(CustomerDetailSheet).props()).toMatchObject({
      customerId: listItemFixture.customer_id,
      visible: true,
    })
    expect(routerMocks.push).not.toHaveBeenCalled()

    wrapper.getComponent(CustomerDetailSheet).vm.$emit('update:visible', false)
    await nextTick()
    await nextTick()

    expect(wrapper.getComponent(CustomerDetailSheet).props()).toMatchObject({
      customerId: null,
      visible: false,
    })
    expect(document.activeElement).toBe(trigger)
    trigger.remove()
  })

  it('opens the same independent sheet from the board public-id payload', async () => {
    const wrapper = mountPage()
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'board')
    await flushPromises()

    wrapper.getComponent(BusinessJourneyBoardView).vm.$emit('row-click', boardItemFixture)
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: boardItemFixture.customerId,
      journeyId: boardItemFixture.journeyPublicId,
      visible: true,
    })
  })

  it('resolves the journey name from the board card public-id payload', async () => {
    journeyApiMocks.getBoard.mockResolvedValueOnce({
      ...emptyBoard,
      columns: [{
        key: 'active_progress',
        title: '积极推进',
        description: '',
        count: 1,
        amount: 1000,
        cards: [boardCardFixture],
      }],
    })
    const wrapper = mountPage()
    await flushPromises()
    wrapper.getComponent(BusinessJourneyTableView).vm.$emit('update:view-display-mode', 'board')
    await flushPromises()

    wrapper.getComponent(BusinessJourneyBoardView).vm.$emit('row-click', boardItemFixture)
    await nextTick()

    expect(wrapper.getComponent(DealJourneyDetailSheet).props()).toMatchObject({
      customerId: boardItemFixture.customerId,
      customerName: boardCardFixture.customer_name,
      journeyId: boardItemFixture.journeyPublicId,
      journeyName: boardCardFixture.journey_name,
      visible: true,
    })
    expect(routerMocks.push).not.toHaveBeenCalled()
  })

  it('appends next page on mobile load-more and resets pagination after tab or search changes', async () => {
    const originalMatchMedia = window.matchMedia
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === '(max-width: 767px)',
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(() => false),
    }))
    try {
      const pageOneItems = Array.from({ length: 20 }, (_, index) => ({
        ...listItemFixture,
        public_id: `djy_p1_${index + 1}`,
        name: `旅程 ${index + 1}`,
      }))
      const pageTwoItems = Array.from({ length: 5 }, (_, index) => ({
        ...listItemFixture,
        public_id: `djy_p2_${index + 1}`,
        name: `旅程 ${index + 21}`,
      }))
      const activeTabPageOne = Array.from({ length: 20 }, (_, index) => ({
        ...listItemFixture,
        public_id: `djy_active_p1_${index + 1}`,
        name: `进行中旅程 ${index + 1}`,
      }))
      const activeTabPageTwo = [{
        ...listItemFixture,
        public_id: 'djy_active_p2_1',
        name: '进行中旅程 21',
      }]

      journeyApiMocks.list
        .mockResolvedValueOnce({ items: pageOneItems, total: 25, page: 1, page_size: 20, total_pages: 2 })
        .mockResolvedValueOnce({ items: pageTwoItems, total: 25, page: 2, page_size: 20, total_pages: 2 })
        .mockResolvedValueOnce({ items: activeTabPageOne, total: 21, page: 1, page_size: 20, total_pages: 2 })
        .mockResolvedValueOnce({ items: activeTabPageTwo, total: 21, page: 2, page_size: 20, total_pages: 2 })

      const wrapper = mountPage()
      await flushPromises()

      const tableView = wrapper.getComponent(BusinessJourneyTableView)
      expect(tableView.props('mobileInfiniteScroll')).toBe(true)
      expect(tableView.props('data')).toHaveLength(20)

      tableView.vm.$emit('load-more')
      await flushPromises()

      expect(journeyApiMocks.list).toHaveBeenNthCalledWith(2, expect.objectContaining({
        skip: 20,
        limit: 20,
        tab: 'all',
      }))
      expect(tableView.props('data')).toHaveLength(25)

      const headerStore = useHeaderStore()
      headerStore.setActiveTab('active')
      await flushPromises()

      expect(journeyApiMocks.list).toHaveBeenNthCalledWith(3, expect.objectContaining({
        skip: 0,
        limit: 20,
        tab: 'active',
      }))
      expect(tableView.props('data')).toHaveLength(20)

      tableView.vm.$emit('load-more')
      await flushPromises()

      expect(journeyApiMocks.list).toHaveBeenNthCalledWith(4, expect.objectContaining({
        skip: 20,
        limit: 20,
        tab: 'active',
      }))
      expect(tableView.props('data')).toHaveLength(21)
    } finally {
      vi.stubGlobal('matchMedia', originalMatchMedia)
    }
  })
})
