import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, ref } from 'vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import { LicenseType, OpportunityStatus, PurchaseType, type Opportunity } from '@/api/opportunity'

/** 右栏里的旅程宿主：记录 back / navigate 调用；节点栈可变（路径段来自它） */
const hostCalls = vi.hoisted(() => ({ back: vi.fn(), navigate: vi.fn() }))
const hostNodes = ref<{ label: string }[]>([])
vi.mock('@/components/business-journey/DealJourneyDetailHost.vue', () => ({
  default: defineComponent({
    name: 'DealJourneyDetailHost',
    props: {
      customerId: { type: String, default: '' },
      customerName: { type: String, default: '' },
      journeyId: { type: String, default: '' },
      journeyName: { type: String, default: '' },
      hideHeader: Boolean,
      embedded: Boolean,
      maxDepth: { type: Number, default: 5 },
    },
    emits: ['close', 'refresh'],
    setup(_, { expose }) {
      expose({ nodes: hostNodes, back: hostCalls.back, navigate: hostCalls.navigate })
      return () => h('div', { 'data-testid': 'journey-host-stub' })
    },
  }),
}))

/** 并排只看视口：电脑 ≥1280 并排，手机不并排 */
const stubViewport = (matches: (query: string) => boolean): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}
const desktop = (): void => stubViewport((query) => query === '(min-width: 1280px)')
const mobile = (): void => stubViewport((query) => query === '(max-width: 767px)')

/** 右栏抬头里的路径段（上级可点段 + 当前段），按出现顺序 */
const pathText = (wrapper: VueWrapper): string[] =>
  wrapper.get('[data-testid="split-focus"] .split-head').findAll('.split-head__seg, .split-head__cur').map((segment) => segment.text())

const mounted: VueWrapper[] = []

/** 底栏动作（编辑）：右栏开着时目录不带底栏 */
const hasFooterEdit = (wrapper: VueWrapper): boolean =>
  wrapper.findAll('button').some((button) => button.text().includes('编辑'))

const routerPush = vi.hoisted(() => vi.fn())
const opportunityApi = vi.hoisted(() => ({
  getOpportunity: vi.fn(),
  markAsWon: vi.fn(),
  markAsLost: vi.fn(),
}))
const contractApi = vi.hoisted(() => ({
  getContractByOpportunity: vi.fn(),
}))
const handleApiError = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerPush }),
  RouterLink: defineComponent({
    name: 'RouterLink',
    props: { to: [String, Object] },
    setup: (_, { slots }) => () => h('a', slots.default?.()),
  }),
}))

vi.mock('@/api/opportunity', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/opportunity')>()
  return {
    ...actual,
    opportunityApi,
  }
})
vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({ hasAnyPermission: () => true, hasPermission: () => true }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ userInfo: { id: '9' } }),
}))

vi.mock('@/components/ui/sheet', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Sheet: defineComponent({
      name: 'Sheet',
      props: { open: Boolean },
      emits: ['update:open'],
      setup: (props, { slots }) => () => props.open ? h('section', { 'data-testid': 'sheet-root' }, slots.default?.()) : null,
    }),
    SheetHeader: passthrough('SheetHeader'),
    SheetTitle: passthrough('SheetTitle'),
    SheetDescription: passthrough('SheetDescription'),
    SheetFooter: passthrough('SheetFooter'),
  }
})

vi.mock('@/components/ui/detail-sheet', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/components/ui/detail-sheet')>()
  const sheet = await import('@/components/ui/sheet')
  return {
    ...actual,
    ...Object.fromEntries(Object.entries(sheet).map(([name, part]) => [`Detail${name}`, part])),
    // 外壳只留可读 split、可发 Esc 的透传壳（并排容器真实渲染，抬头路径是它画的）
    DetailSheetSurface: defineComponent({
      name: 'DetailSheetSurface',
      props: { open: Boolean, embedded: Boolean, elevated: Boolean, split: Boolean },
      emits: ['update:open', 'escape-key-down'],
      setup: (props, { slots }) => () => (props.open ? h('section', { 'data-testid': 'sheet-root', 'data-split': String(props.split) }, slots.default?.()) : null),
    }),
    MobileDetailBar: defineComponent({ name: 'MobileDetailBar', props: { title: String, backLabel: String }, emits: ['back'], setup: (props, { slots }) => () => h('div', { class: 'detail-sheet-mobile-bar' }, [props.title, slots.right?.()]) }),
  }
})

vi.mock('@/components/ui/card', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Card: passthrough('Card'),
    CardHeader: passthrough('CardHeader'),
    CardContent: passthrough('CardContent'),
  }
})

vi.mock('@/components/ui/badge', () => ({
  Badge: defineComponent({ name: 'Badge', setup: (_, { slots }) => () => h('span', slots.default?.()) }),
}))

vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'Button',
    props: { type: String, variant: String, size: String, disabled: Boolean },
    setup: (props, { slots, attrs }) => () => h('button', { ...attrs, type: props.type ?? 'button', disabled: props.disabled }, slots.default?.()),
  }),
}))

vi.mock('@/components/ui/separator', () => ({
  Separator: defineComponent({ name: 'Separator', setup: () => () => h('hr') }),
}))

vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: defineComponent({ name: 'ScrollArea', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
}))

vi.mock('@/components/ui/dialog', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Dialog: passthrough('Dialog'),
    DialogContent: passthrough('DialogContent'),
    DialogHeader: passthrough('DialogHeader'),
    DialogTitle: passthrough('DialogTitle'),
    DialogDescription: passthrough('DialogDescription'),
    DialogFooter: passthrough('DialogFooter'),
  }
})

vi.mock('@/components/ui/input', () => ({
  Input: defineComponent({ name: 'Input', setup: () => () => h('input') }),
}))

vi.mock('@/components/ui/label', () => ({
  Label: defineComponent({ name: 'Label', setup: (_, { slots }) => () => h('label', slots.default?.()) }),
}))

vi.mock('@/components/ui/textarea', () => ({
  Textarea: defineComponent({ name: 'Textarea', setup: () => () => h('textarea') }),
}))

vi.mock('@/components/ui/date-picker', () => ({
  DatePicker: defineComponent({ name: 'DatePicker', setup: () => () => h('input', { type: 'date' }) }),
}))

vi.mock('@/components/OpportunityStageStepper.vue', () => ({
  default: defineComponent({
    name: 'OpportunityStageStepper',
    props: { canAdvance: { type: Boolean, default: true } },
    setup: (props) => () => h('div', { 'data-can-advance': String(props.canAdvance) }, 'stage stepper'),
  }),
}))

vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: defineComponent({ name: 'ApprovalProcessGeneric', setup: () => () => h('div', { 'data-testid': 'approval-process' }) }),
}))

const OPPORTUNITY_PUBLIC_ID = 'opp_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
const CUSTOMER_PUBLIC_ID = 'cus_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
const JOURNEY_PUBLIC_ID = 'djy_cccccccccccccccccccccccccccccccc'

const opportunityFixture = (): Opportunity => ({
  id: OPPORTUNITY_PUBLIC_ID,
  public_id: OPPORTUNITY_PUBLIC_ID,
  opportunity_number: 'OPP-88',
  opportunity_name: 'CRM 升级项目',
  customer_id: CUSTOMER_PUBLIC_ID,
  customer_name: '上海测试客户',
  procurement_method_id: null,
  total_amount: 320000,
  user_count: 20,
  unit_price: 16000,
  license_type: LicenseType.SUBSCRIPTION,
  subscription_years: 1,
  purchase_type: PurchaseType.NEW,
  decision_maker_count: 1,
  expected_closing_date: '2026-08-30',
  procurement_stage_id: 1,
  stage_name: '方案沟通',
  win_probability: 50,
  owner_id: '9',
  status: OpportunityStatus.FOLLOW_UP,
  approval_phase: 'draft',
  creator_id: '9',
  created_time: '2026-07-15T00:00:00.000Z',
  updated_time: '2026-07-15T00:00:00.000Z',
  version: 1,
  customer_info: {
    id: CUSTOMER_PUBLIC_ID,
    account_name: '上海测试客户',
  },
  deal_journey_id: JOURNEY_PUBLIC_ID,
})

describe('OpportunityDetailSheet content reuse', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    hostNodes.value = []
    desktop()
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture())
    contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
  })

  afterEach(() => {
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  })

  it('renders the reusable opportunity detail content inside a single sheet shell', async () => {
    const wrapper = mount(OpportunityDetailSheet, {
      props: {
        visible: true,
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()

    expect(wrapper.findAll('[data-testid="sheet-root"]')).toHaveLength(1)
    const content = wrapper.get('[data-testid="opportunity-detail-content"]')
    expect(content.attributes('data-opportunity-id')).toBe(OPPORTUNITY_PUBLIC_ID)
  })

  it('on mobile 所属旅程 routes to the customer journeys tab then closes the sheet', async () => {
    mobile()
    const wrapper = mount(OpportunityDetailSheet, {
      props: {
        visible: true,
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()

    await wrapper.get('[data-testid="view-deal-journey"]').trigger('click')

    expect(routerPush).toHaveBeenCalledWith({
      path: '/customers',
      query: {
        customerId: CUSTOMER_PUBLIC_ID,
        tab: 'journeys',
        journeyId: JOURNEY_PUBLIC_ID,
      },
    })
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
  })

  it('所属旅程 on desktop opens the journey host in the right pane (商机名 › 旅程) without routing or closing', async () => {
    const wrapper = mount(OpportunityDetailSheet, {
      props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()
    expect(hasFooterEdit(wrapper)).toBe(true)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')

    await wrapper.get('[data-testid="view-deal-journey"]').trigger('click')
    // 真宿主对没有名字的旅程标「业务旅程」；桩只画节点栈
    hostNodes.value = [{ label: '业务旅程' }]
    await flushPromises()

    // 商机带不出旅程名：两把钥匙 + 客户名交给宿主，抬头隐藏、最多下钻一级
    const host = wrapper.findComponent({ name: 'DealJourneyDetailHost' })
    expect(host.exists()).toBe(true)
    expect(host.props()).toMatchObject({
      hideHeader: true,
      embedded: true,
      maxDepth: 2,
      customerId: CUSTOMER_PUBLIC_ID,
      customerName: '上海测试客户',
      journeyId: JOURNEY_PUBLIC_ID,
      journeyName: '',
    })
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('true')
    expect(wrapper.find('[data-testid="detail-split-sheet"]').exists()).toBe(true)
    // 二级不画路径：商机就在左栏，抬头只有 ×
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.find('.split-head__title').exists()).toBe(false)
    // 同一条商机留在左栏做目录，只是不带底栏；没有路由跳转，抽屉也没关
    expect(wrapper.get('[data-testid="opportunity-detail-content"]').attributes('data-opportunity-id')).toBe(OPPORTUNITY_PUBLIC_ID)
    expect(hasFooterEdit(wrapper)).toBe(false)
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('× closes the right pane: the opportunity is a single drawer with its footer again', async () => {
    const wrapper = mount(OpportunityDetailSheet, {
      props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()
    await wrapper.get('[data-testid="view-deal-journey"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await flushPromises()
    await new Promise((resolve) => setTimeout(resolve, 10))

    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'DealJourneyDetailHost' }).exists()).toBe(false)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(hasFooterEdit(wrapper)).toBe(true)
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  describe('approval source mode', () => {
    const sourceApproval = { approvalLabel: '商机审批', applicationNumber: 'OPP-20261108-001' }

    it('without sourceApproval keeps approval process, actions and journey entry', async () => {
      const draft = mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID },
      })
      await flushPromises()
      expect(draft.find('[data-testid="approval-process"]').exists()).toBe(true)
      draft.unmount()

      opportunityApi.getOpportunity.mockResolvedValue({ ...opportunityFixture(), approval_phase: 'approved' })
      const wrapper = mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID },
      })
      await flushPromises()

      expect(wrapper.find('[data-testid="view-deal-journey"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('赢单')
      expect(wrapper.find('[data-testid="approval-source-banner"]').exists()).toBe(false)
    })

    it('does not mount the approval process in source mode while approval is open', async () => {
      const wrapper = mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID, sourceApproval },
      })
      await flushPromises()

      expect(wrapper.text()).toContain('CRM 升级项目')
      expect(wrapper.findComponent({ name: 'ApprovalProcessGeneric' }).exists()).toBe(false)
    })

    it('renders read-only with banner and back entries, hiding mutating/approval/navigation controls', async () => {
      opportunityApi.getOpportunity.mockResolvedValue({ ...opportunityFixture(), approval_phase: 'approved' })
      const wrapper = mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID, elevated: true, sourceApproval },
      })
      await flushPromises()

      expect(wrapper.get('[data-testid="approval-source-banner"]').text()).toContain('来自商机审批 OPP-20261108-001 · 只读查看')
      expect(wrapper.text()).toContain('商机详情')
      expect(wrapper.findComponent({ name: 'ApprovalProcessGeneric' }).exists()).toBe(false)
      expect(wrapper.find('[data-testid="view-deal-journey"]').exists()).toBe(false)
      expect(wrapper.find('[data-testid="opportunity-detail-back"]').exists()).toBe(false)
      expect(wrapper.findComponent({ name: 'RouterLink' }).exists()).toBe(false)
      expect(wrapper.get('[data-can-advance]').attributes('data-can-advance')).toBe('false')
      for (const label of ['赢单', '输单', '编辑']) {
        expect(wrapper.findAll('button').some(button => button.text().includes(label))).toBe(false)
      }

      await wrapper.get('[data-testid="approval-source-back-top"]').trigger('click')
      await wrapper.get('[data-testid="approval-source-back-bottom"]').trigger('click')
      expect(wrapper.emitted('back')).toHaveLength(2)
      expect(wrapper.emitted('update:visible')).toBeUndefined()
      expect(routerPush).not.toHaveBeenCalled()
    })

    it.each([403, 404])('shows an inline error without toast when subject GET returns %i', async (status) => {
      opportunityApi.getOpportunity.mockRejectedValue({ response: { status } })
      const wrapper = mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID, sourceApproval },
      })
      await flushPromises()

      expect(handleApiError.mock.calls.filter(call => call[1] === '获取商机详情')).toHaveLength(0)
      expect(wrapper.text()).toContain(status === 403 ? '你没有商机的访问权限' : '商机不存在')
      expect(wrapper.find('[data-testid="retry-opportunity-detail"]').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('CRM 升级项目')
    })

    it('keeps the generic toast for 403 outside source mode', async () => {
      opportunityApi.getOpportunity.mockRejectedValue({ response: { status: 403 } })
      mount(OpportunityDetailSheet, {
        props: { visible: true, opportunityId: OPPORTUNITY_PUBLIC_ID },
      })
      await flushPromises()

      expect(handleApiError.mock.calls.filter(call => call[1] === '获取商机详情')).toHaveLength(1)
    })
  })
})
