import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import OpportunityDetailSheet from '@/components/panels/OpportunityDetailSheet.vue'
import { LicenseType, OpportunityStatus, PurchaseType, type Opportunity } from '@/api/opportunity'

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
    DetailSheetContent: defineComponent({ name: 'DetailSheetContent', setup: (_, { slots }) => () => h('div', slots.default?.()) }),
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
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture())
    contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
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

  it('opens the customer journeys tab for the deal journey then closes the sheet', async () => {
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
