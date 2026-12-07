import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, h, type Component, type VNode } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'
import paymentApi, { type PaymentPlanResponse } from '@/api/payment'

const makePaymentPlan = (overrides: Partial<PaymentPlanResponse> = {}): PaymentPlanResponse => ({
  id: 1,
  stage_name: '首付款',
  planned_amount: 100000,
  received_amount: 0,
  remaining_amount: 100000,
  planned_date: '2026-12-31',
  status: 'PENDING',
  customer_id: 'cust-1',
  customer_name: '测试客户',
  contract_id: 'contract-1',
  contract_name: '测试合同',
  payment_records: [],
  latest_approval: null,
  ...overrides,
} as unknown as PaymentPlanResponse)

const passthroughStub = (name: string): Component =>
  defineComponent({
    name,
    inheritAttrs: true,
    setup(_, { slots, attrs }) {
      return (): VNode => h('div', attrs, slots['default']?.())
    },
  })

describe('PaymentPlanDetailContent desktop footer deduplication', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  const mountContent = (): VueWrapper =>
    mount(PaymentPlanDetailContent, {
      props: { planId: 1, visible: true },
      global: {
        plugins: [createPinia()],
        stubs: {
          DetailSheetHeader: passthroughStub('DetailSheetHeader'),
          DetailSheetTitle: passthroughStub('DetailSheetTitle'),
          DetailSheetDescription: passthroughStub('DetailSheetDescription'),
          DetailSheetFooter: passthroughStub('DetailSheetFooter'),
          SheetHeader: passthroughStub('SheetHeader'),
          SheetTitle: passthroughStub('SheetTitle'),
          SheetDescription: passthroughStub('SheetDescription'),
          SheetFooter: passthroughStub('SheetFooter'),
          DialogTitle: passthroughStub('DialogTitle'),
          DialogDescription: passthroughStub('DialogDescription'),
          DetailSheetField: true,
          DetailSheetSectionCard: passthroughStub('DetailSheetSectionCard'),
          DetailSheetSkeleton: true,
          MobileDetailBar: true,
          MobileAttributeCard: true,
          ScrollArea: passthroughStub('ScrollArea'),
          StatusBadge: true,
          AmountText: true,
          PaymentRecordList: true,
          PaymentRecordDialog: true,
          EditRecordDialog: true,
          ApprovalProcessStepper: true,
          ApprovalStatusBadge: true,
          ErrorState: true,
          Progress: true,
        },
      },
    })

  it('hides desktop footer when only register-payment action exists while keeping mobile register button', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlanDetail').mockResolvedValue(makePaymentPlan())

    const wrapper = mountContent()
    await flushPromises()

    const footer = wrapper.find('.payment-sheet-footer')
    expect(footer.exists()).toBe(true)
    expect(footer.classes()).toContain('payment-sheet-footer--desktop-empty')

    const registerBtn = footer.findAll('button').find((btn) => btn.text().includes('登记回款'))
    expect(registerBtn).toBeDefined()
    expect(registerBtn?.classes()).toContain('sm:hidden')
  })

  it('keeps desktop footer visible when approval action exists while keeping register button mobile-only', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlanDetail').mockResolvedValue(
      makePaymentPlan({
        payment_records: [
          {
            id: 'rec-1',
            amount: 50000,
            confirmation_status: 'PENDING',
            approval_phase: 'draft',
          } as never,
        ],
        latest_approval: null,
      }),
    )

    const wrapper = mountContent()
    await flushPromises()

    const footer = wrapper.find('.payment-sheet-footer')
    expect(footer.exists()).toBe(true)
    expect(footer.classes()).not.toContain('payment-sheet-footer--desktop-empty')

    const submitBtn = footer.findAll('button').find((btn) => btn.text().includes('提交审批'))
    expect(submitBtn).toBeDefined()

    const registerBtn = footer.findAll('button').find((btn) => btn.text().includes('登记回款'))
    expect(registerBtn).toBeDefined()
    expect(registerBtn?.classes()).toContain('sm:hidden')
  })
})
