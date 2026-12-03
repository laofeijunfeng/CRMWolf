import { describe, expect, it, vi, beforeEach, type Mock } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, ref, type Ref, type VNode } from 'vue'
import type { FollowUpTaskItem } from '@/api/followUpTask'

const isMobileRef = ref(false)
const { listMock, getDetailMock } = vi.hoisted((): { listMock: Mock; getDetailMock: Mock } => ({
  listMock: vi.fn(),
  getDetailMock: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRoute: (): { query: Record<string, never>; path: string; name: string } => ({
    query: {},
    path: '/customer-tracking',
    name: 'CustomerTracking',
  }),
  useRouter: (): { replace: Mock; push: Mock } => ({
    replace: vi.fn(),
    push: vi.fn(),
  }),
}))

vi.mock('@/composables/useMobileViewport', () => ({
  useMobileViewport: (): { isMobile: Ref<boolean> } => ({ isMobile: isMobileRef }),
}))

vi.mock('@/composables/usePageTitle', () => ({
  usePageTitle: vi.fn(),
}))

vi.mock('@/composables/useTopBarRegistration', () => ({
  useTopBarRegistration: vi.fn(),
}))

vi.mock('@/composables/useCustomFilterViews', () => ({
  isCustomFilterViewTab: (): boolean => false,
  useCustomFilterViews: (): {
    applying: Ref<boolean>
    applyError: Ref<null>
    saving: Ref<boolean>
    mergeTabs: <T>(tabs: T[]) => T[]
    loadCustomViews: Mock
    retryViewApply: Mock
    saveCurrentAsCustomView: Mock
  } => ({
    applying: ref(false),
    applyError: ref(null),
    saving: ref(false),
    mergeTabs: <T,>(tabs: T[]): T[] => tabs,
    loadCustomViews: vi.fn().mockResolvedValue(undefined),
    retryViewApply: vi.fn(),
    saveCurrentAsCustomView: vi.fn(),
  }),
}))

vi.mock('@/api/followUpTask', () => ({
  followUpTaskApi: {
    list: listMock,
    getDetail: getDetailMock,
    transition: vi.fn(),
    exportFollowUpTasks: vi.fn(),
  },
}))

vi.mock('@/api/viewPreference', () => ({
  viewPreferenceApi: {
    get: vi.fn().mockResolvedValue(null),
    save: vi.fn().mockResolvedValue(null),
    reset: vi.fn().mockResolvedValue(null),
  },
}))

vi.mock('@/api/customer', () => ({
  customerApi: {
    getCustomer: vi.fn().mockResolvedValue(null),
  },
}))

import CustomerTracking from '../CustomerTracking.vue'

const DataTableStub = defineComponent({
  name: 'DataTable',
  props: {
    data: { type: Array, default: () => [] },
  },
  emits: ['row-click'],
  setup(props, { slots, emit }) {
    return (): VNode =>
      h('div', { 'data-testid': 'datatable-stub' }, [
        ...(props.data as Record<string, unknown>[]).map((row, index) =>
          h(
            'div',
            {
              key: String(row['public_id'] ?? index),
              'data-testid': `row-${String(row['public_id'] ?? index)}`,
              onClick: () => emit('row-click', row),
            },
            [
              slots['cell-tracking_content']?.({ row }),
              slots['mobile-card']?.({ row }),
            ],
          ),
        ),
      ])
  },
})

const PassthroughStub = defineComponent({
  setup(_, { slots, attrs }) {
    return (): VNode => h('div', attrs, slots['default']?.())
  },
})

const DetailSheetStub = defineComponent({
  props: { open: Boolean },
  setup(props, { slots }) {
    return (): VNode | null => (props.open ? h('div', { 'data-testid': 'detail-sheet-open' }, slots['default']?.()) : null)
  },
})

const MARKDOWN_SUMMARY = [
  '### 会议要点',
  '- **预算确认**：50万（act_7920528c3ef90b77）',
  '',
  '> [!WARNING]',
  '> - 法务审批周期较长',
  '',
  '<script>alert(1)</script>',
].join('\n')

function makeTask(overrides: Partial<FollowUpTaskItem> = {}): FollowUpTaskItem {
  return {
    id: 'task-1',
    public_id: 'task_pub_1',
    customer: {
      id: 'cust-1',
      public_id: 'cust_pub_1',
      name: '天融信',
      account_name: '天融信科技',
      product_name: '安全网关',
    },
    owner_id: 'user-1',
    owner_info: { id: 'user-1', name: '张三' },
    creator_id: 'user-1',
    title: '周五前发送正式报价单',
    description: MARKDOWN_SUMMARY,
    status: 'OPEN',
    due_at: '2026-12-05T10:00:00+08:00',
    source_activity: {
      title: 'POC 方案评审会',
      summary: MARKDOWN_SUMMARY,
      next_action: '发送报价单',
      occurred_at: '2026-12-03T14:00:00+08:00',
    },
    ...overrides,
  }
}

function mountView(): VueWrapper {
  return mount(CustomerTracking, {
    global: {
      stubs: {
        DataTable: DataTableStub,
        DetailSheet: DetailSheetStub,
        DetailSheetContent: PassthroughStub,
        DetailSheetHeader: PassthroughStub,
        DetailSheetTitle: PassthroughStub,
        DetailSheetFooter: PassthroughStub,
        MobileDetailBar: PassthroughStub,
        ScrollArea: PassthroughStub,
        Tooltip: PassthroughStub,
        TooltipTrigger: PassthroughStub,
        TooltipContent: PassthroughStub,
        HoverInfo: PassthroughStub,
        Dialog: true,
        FollowUpFormDialog: true,
        StatusBadge: true,
        MobileMonogram: true,
        MobileStatusDot: true,
        TableRowActions: true,
      },
    },
  })
}

describe('CustomerTracking Markdown rendering, deduplication, and fallback', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    isMobileRef.value = false
    listMock.mockReset()
    getDetailMock.mockReset()
  })

  it('deduplicates identical description and renders source Markdown fully expanded on desktop', async () => {
    const task = makeTask({ description: `  \r\n${MARKDOWN_SUMMARY.replace(/\n/g, '\r\n')}  ` })
    listMock.mockResolvedValue({ items: [task], total: 1 })
    getDetailMock.mockResolvedValue(task)

    const wrapper = mountView()
    await flushPromises()

    await wrapper.get('[data-testid="row-task_pub_1"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="tracking-detail-description"]').exists()).toBe(false)

    const sourceBody = wrapper.get('[data-testid="tracking-detail-source-body"]')
    expect(sourceBody.find('h3').text()).toBe('会议要点')
    expect(sourceBody.find('strong').text()).toBe('预算确认')
    expect(sourceBody.find('blockquote.activity-callout[data-callout="warning"]').exists()).toBe(true)
    expect(sourceBody.text()).not.toContain('act_7920528c3ef90b77')
    expect(sourceBody.html()).not.toContain('<script>')
    expect(sourceBody.text()).toContain('<script>alert(1)</script>')
    expect(wrapper.find('[data-activity-markdown-toggle]').exists()).toBe(false)
  })

  it('renders both description and source body as Markdown when they differ on mobile', async () => {
    isMobileRef.value = true
    const task = makeTask({
      description: '- **独立追踪说明**：联系采购负责人',
      source_activity: {
        title: '电话沟通',
        summary: '### 来源纪要\n- 客户认可 POC 效果',
        next_action: '跟进采购',
        occurred_at: '2026-12-03T14:00:00+08:00',
      },
    })
    listMock.mockResolvedValue({ items: [task], total: 1 })
    getDetailMock.mockResolvedValue(task)

    const wrapper = mountView()
    await flushPromises()

    await wrapper.get('[data-testid="row-task_pub_1"]').trigger('click')
    await flushPromises()

    const desc = wrapper.get('[data-testid="tracking-detail-description"]')
    expect(desc.find('strong').text()).toBe('独立追踪说明')

    const sourceBody = wrapper.get('[data-testid="tracking-detail-source-body"]')
    expect(sourceBody.find('h3').text()).toBe('来源纪要')
    expect(wrapper.find('[data-activity-markdown-toggle]').exists()).toBe(false)
  })

  it('strips Markdown syntax in list fallback when task title is empty', async () => {
    const task = makeTask({
      title: '   ',
      description: '### 沟通要点\n- **预算**：50万\n> [!WARNING]\n> - 法务审批周期长',
    })
    listMock.mockResolvedValue({ items: [task], total: 1 })

    const wrapper = mountView()
    await flushPromises()

    const row = wrapper.get('[data-testid="row-task_pub_1"]')
    const text = row.text()
    expect(text).toContain('沟通要点 预算：50万 法务审批周期长')
    expect(text).not.toContain('###')
    expect(text).not.toContain('**')
    expect(text).not.toContain('[!WARNING]')
  })
})
