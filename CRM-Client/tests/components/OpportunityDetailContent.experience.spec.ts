import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref, type Ref } from 'vue'
import OpportunityDetailContent from '@/components/panels/OpportunityDetailContent.vue'
import { LicenseType, OpportunityStatus, PurchaseType, type Opportunity } from '@/api/opportunity'

const opportunityApi = vi.hoisted(() => ({
  getOpportunity: vi.fn(),
  markAsWon: vi.fn(),
  markAsLost: vi.fn(),
}))
const contractApi = vi.hoisted(() => ({
  getContractByOpportunity: vi.fn(),
}))
const approvalGenericApi = vi.hoisted(() => ({
  submitApproval: vi.fn(),
}))
const customerApi = vi.hoisted(() => ({
  getCustomerDetail: vi.fn(),
  getCustomerMembers: vi.fn(),
}))
const paymentApi = vi.hoisted(() => ({
  getPaymentPlans: vi.fn(),
}))
const invoiceApi = vi.hoisted(() => ({
  getInvoiceApplications: vi.fn(),
}))
const licenseApplicationApi = vi.hoisted(() => ({
  list: vi.fn(),
}))
const deploymentApi = vi.hoisted(() => ({
  list: vi.fn(),
}))
const handleApiError = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }))
/** 步骤器桩暴露给父组件的 canAdvanceToNext：测试放进去一个 ref，才能验证底栏按钮随它显隐 */
const stageStepper = vi.hoisted(() => ({
  canAdvanceToNext: undefined as Ref<boolean> | undefined,
  advanceToNext: vi.fn(),
}))

vi.mock('vue-router', () => ({
  RouterLink: defineComponent({
    name: 'RouterLink',
    props: { to: [String, Object] },
    setup: (_, { slots }) => () => h('a', slots.default?.()),
  }),
  useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('@/api/opportunity', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/opportunity')>()
  return {
    ...actual,
    opportunityApi,
  }
})
vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/api/approvalGeneric', () => ({ default: approvalGenericApi }))
vi.mock('@/api/customer', () => ({ default: customerApi }))
vi.mock('@/api/payment', () => ({ default: paymentApi }))
vi.mock('@/api/invoice', () => ({ default: invoiceApi }))
vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/api/deployment', () => ({ default: deploymentApi }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({ hasAnyPermission: () => true, hasPermission: () => true }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ userInfo: { id: '9' } }),
}))

vi.mock('@/components/ui/card', () => {
  const passthrough = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })
  return {
    Card: passthrough('Card'),
    CardHeader: passthrough('CardHeader'),
    CardContent: passthrough('CardContent'),
  }
})
vi.mock('@/components/ui/badge', () => ({ Badge: defineComponent({ name: 'Badge', setup: (_, { slots }) => () => h('span', slots.default?.()) }) }))
vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'Button',
    props: { type: String, variant: String, size: String, disabled: Boolean },
    setup: (props, { slots, attrs }) => () => h('button', { ...attrs, type: props.type ?? 'button', disabled: props.disabled }, slots.default?.()),
  }),
}))
vi.mock('@/components/ui/separator', () => ({ Separator: defineComponent({ name: 'Separator', setup: () => () => h('hr') }) }))
vi.mock('@/components/ui/scroll-area', () => ({ ScrollArea: defineComponent({ name: 'ScrollArea', setup: (_, { slots }) => () => h('div', slots.default?.()) }) }))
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
vi.mock('@/components/ui/input', () => ({ Input: defineComponent({ name: 'Input', setup: () => () => h('input') }) }))
vi.mock('@/components/ui/label', () => ({ Label: defineComponent({ name: 'Label', setup: (_, { slots }) => () => h('label', slots.default?.()) }) }))
vi.mock('@/components/ui/textarea', () => ({ Textarea: defineComponent({ name: 'Textarea', setup: () => () => h('textarea') }) }))
vi.mock('@/components/ui/date-picker', () => ({ DatePicker: defineComponent({ name: 'DatePicker', setup: () => () => h('input', { type: 'date' }) }) }))
vi.mock('@/components/OpportunityStageStepper.vue', () => ({
  default: defineComponent({
    name: 'OpportunityStageStepper',
    setup(_, { expose }) {
      expose({ advanceToNext: stageStepper.advanceToNext, canAdvanceToNext: stageStepper.canAdvanceToNext })
      return () => h('div', 'stage stepper')
    },
  }),
}))
vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: defineComponent({
    name: 'ApprovalProcessGeneric',
    emits: ['resubmit'],
    setup: (_, { emit }) => () => h('button', {
      'data-testid': 'approval-resubmit',
      onClick: () => emit('resubmit'),
    }, '修改并重新提交'),
  }),
}))
vi.mock('@/components/dialogs/OpportunityFormDialog.vue', () => ({
  default: defineComponent({
    name: 'OpportunityFormDialog',
    props: {
      open: Boolean,
      dialogTitle: String,
      submitText: String,
    },
    emits: ['update:open', 'success'],
    setup: (props, { emit }) => () => props.open
      ? h('button', {
        'data-testid': 'opportunity-form-submit',
        onClick: () => {
          emit('update:open', false)
          emit('success')
        },
      }, props.submitText ?? '确定')
      : null,
  }),
}))

const OPPORTUNITY_PUBLIC_ID = 'opp_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
const CUSTOMER_PUBLIC_ID = 'cus_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
const JOURNEY_PUBLIC_ID = 'djy_cccccccccccccccccccccccccccccccc'

const stageCanAdvanceToNext = ref(false)
stageStepper.canAdvanceToNext = stageCanAdvanceToNext

const opportunityFixture = (overrides: Partial<Opportunity> = {}): Opportunity => ({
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
  ...overrides,
})

describe('OpportunityDetailContent experience states', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stageCanAdvanceToNext.value = false
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture())
    contractApi.getContractByOpportunity.mockRejectedValue({ response: { status: 404 } })
    approvalGenericApi.submitApproval.mockResolvedValue({ approval_id: 99 })
    customerApi.getCustomerDetail.mockResolvedValue({
      id: CUSTOMER_PUBLIC_ID,
      account_name: '上海测试客户',
      owner_id: '9',
    })
    customerApi.getCustomerMembers.mockResolvedValue([])
    paymentApi.getPaymentPlans.mockResolvedValue([])
    invoiceApi.getInvoiceApplications.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 100 })
    licenseApplicationApi.list.mockResolvedValue([])
    deploymentApi.list.mockResolvedValue([])
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('moves focus to the back button when embedded detail opens', async () => {
    const wrapper = mount(OpportunityDetailContent, {
      attachTo: document.body,
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
        embedded: true,
        customerContext: { customerId: CUSTOMER_PUBLIC_ID, customerName: '上海测试客户' },
      },
    })

    await flushPromises()
    await nextTick()

    const backButton = wrapper.get('[data-testid="opportunity-detail-back"]')
    expect(document.activeElement).toBe(backButton.element)
  })

  it('announces loading state while opportunity detail is being fetched', async () => {
    opportunityApi.getOpportunity.mockReturnValue(new Promise(() => undefined))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await nextTick()

    const loadingState = wrapper.get('[role="status"]')
    expect(loadingState.attributes('aria-live')).toBe('polite')
    expect(loadingState.text()).toContain('加载中')
  })

  it('shows an inline error with a retry action when loading detail fails', async () => {
    opportunityApi.getOpportunity
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce(opportunityFixture())

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()

    const errorState = wrapper.get('[role="alert"]')
    expect(errorState.text()).toContain('商机详情加载失败')

    await wrapper.get('[data-testid="retry-opportunity-detail"]').trigger('click')
    await flushPromises()

    expect(opportunityApi.getOpportunity).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it('keeps resubmit intent when the form closes before emitting success', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      approval_phase: 'rejected',
    }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()

    await wrapper.get('[data-testid="approval-resubmit"]').trigger('click')
    await nextTick()

    await wrapper.get('[data-testid="opportunity-form-submit"]').trigger('click')
    await flushPromises()

    expect(approvalGenericApi.submitApproval).toHaveBeenCalledWith('OPPORTUNITY', OPPORTUNITY_PUBLIC_ID)
    expect(toast.success).toHaveBeenCalledWith('商机已重新提交审批')
  })

  it('does not load contracts, payments, invoices, or licenses', async () => {
    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    expect(opportunityApi.getOpportunity).toHaveBeenCalledWith(OPPORTUNITY_PUBLIC_ID)
    expect(contractApi.getContractByOpportunity).not.toHaveBeenCalled()
    expect(paymentApi.getPaymentPlans).not.toHaveBeenCalled()
    expect(invoiceApi.getInvoiceApplications).not.toHaveBeenCalled()
    expect(licenseApplicationApi.list).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('商机信息')
    expect(wrapper.text()).toContain('编辑')
    expect(wrapper.text()).not.toContain('合同')
    expect(wrapper.text()).not.toContain('回款')
    expect(wrapper.text()).not.toContain('发票')
    expect(wrapper.text()).not.toContain('许可')
  })

  it('enables loss for a won opportunity without an active contract', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      status: OpportunityStatus.WON,
      approval_phase: 'approved',
      loss_unavailable_reason: null,
    }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    const loseButton = wrapper.findAll('button').find(button => button.text() === '输单')
    expect(loseButton).toBeDefined()
    expect(loseButton?.attributes('disabled')).toBeUndefined()
  })

  it('hides loss for a won opportunity with an active contract instead of disabling it', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      status: OpportunityStatus.WON,
      approval_phase: 'approved',
      loss_unavailable_reason: '该商机已有合同，请先处理合同后再标记输单',
    }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    expect(wrapper.findAll('button').some(button => button.text() === '输单')).toBe(false)
  })

  it('shows 推进阶段 only while the stepper can advance and delegates the click to it', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      approval_phase: 'approved',
    }))
    let finishAdvance: (() => void) | undefined
    stageStepper.advanceToNext.mockReturnValue(new Promise<void>(resolve => { finishAdvance = resolve }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    const advanceButton = () => wrapper.findAll('button').find(button => button.text() === '推进阶段')
    expect(advanceButton()).toBeUndefined()

    stageCanAdvanceToNext.value = true
    await nextTick()

    expect(advanceButton()).toBeDefined()
    await advanceButton()?.trigger('click')

    // 请求进行中步骤器会报「不可推进」：按钮留在原位转圈，而不是让底栏跳一下
    stageCanAdvanceToNext.value = false
    await nextTick()
    expect(advanceButton()).toBeDefined()

    finishAdvance?.()
    await flushPromises()
    expect(stageStepper.advanceToNext).toHaveBeenCalledTimes(1)
    expect(advanceButton()).toBeUndefined()
  })


  it('emits view-journey when deal_journey_id is present', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      deal_journey_id: JOURNEY_PUBLIC_ID,
    }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    await wrapper.get('[data-testid="view-deal-journey"]').trigger('click')

    // 载荷是完整的 DealJourneyLink（二级并排要靠名字画路径）；商机上没有旅程名，留空
    expect(wrapper.emitted('view-journey')).toEqual([[{
      customerId: CUSTOMER_PUBLIC_ID,
      journeyPublicId: JOURNEY_PUBLIC_ID,
      journeyName: '',
      customerName: '上海测试客户',
    }]])
  })

  it('hides view-journey when deal_journey_id is null', async () => {
    opportunityApi.getOpportunity.mockResolvedValue(opportunityFixture({
      deal_journey_id: null,
    }))

    const wrapper = mount(OpportunityDetailContent, {
      props: {
        opportunityId: OPPORTUNITY_PUBLIC_ID,
      },
    })

    await flushPromises()
    await nextTick()

    expect(wrapper.find('[data-testid="view-deal-journey"]').exists()).toBe(false)
  })
})
