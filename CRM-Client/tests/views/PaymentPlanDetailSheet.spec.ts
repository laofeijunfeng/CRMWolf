import { readFileSync } from 'node:fs'
import { afterAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { compileStyleAsync, parse } from '@vue/compiler-sfc'
import { defineComponent, h, type Component, type PropType } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import type { PaymentPlanResponse, PaymentRecordInfo, PaymentRecordCreate, PaymentRecordUpdate } from '@/api/payment'

const paymentApi = vi.hoisted(() => ({
  getPaymentPlanDetail: vi.fn(),
  createPaymentRecord: vi.fn(),
  updatePaymentRecord: vi.fn(),
  resolvePaymentRecordWithRetry: vi.fn(),
}))
const handleApiError = vi.hoisted(() => vi.fn())
const handleOutcomeUnknown = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))
const approvalStore = vi.hoisted(() => ({
  submitEntity: vi.fn(),
}))

vi.mock('@/api/payment', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/payment')>()
  return {
    ...actual,
    default: paymentApi,
  }
})

vi.mock('@/utils/errorHandler', () => ({
  handleApiError,
  handleOutcomeUnknown,
  isOutcomeUnknown: () => false,
}))

vi.mock('vue-sonner', () => ({ toast }))

vi.mock('@/stores/approval', () => ({
  useApprovalStore: () => approvalStore,
}))

vi.mock('@/components/ui/sheet', () => {
  const passthrough = (name: string) => defineComponent({
    name,
    setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
  })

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

vi.mock('@/components/ui/detail-sheet', async () => {
  const sheet = await import('@/components/ui/sheet')
  return {
    ...Object.fromEntries(Object.entries(sheet).map(([name, part]) => [`Detail${name}`, part])),
    DetailSheetContent: defineComponent({
      name: 'DetailSheetContent',
      setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
    }),
    DetailSheetSurface: defineComponent({
      name: 'DetailSheetSurface',
      props: { open: Boolean },
      emits: ['update:open'],
      setup: (props, { slots }) => () => (props.open ? h('section', { 'data-testid': 'sheet-root' }, slots.default?.()) : null),
    }),
    DetailSheetSkeleton: defineComponent({
      name: 'DetailSheetSkeleton',
      setup: () => () => h('div', { class: 'detail-sheet-skeleton' }),
    }),
    MobileDetailBar: defineComponent({
      name: 'MobileDetailBar',
      props: { title: String, backLabel: String },
      emits: ['back'],
      setup: (props, { slots }) => () => h('div', { class: 'detail-sheet-mobile-bar' }, [props.title, slots.right?.()]),
    }),
  }
})

vi.mock('@/components/ui/card', () => {
  const passthrough = (name: string) => defineComponent({
    name,
    setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
  })

  return {
    Card: passthrough('Card'),
    CardHeader: passthrough('CardHeader'),
    CardTitle: passthrough('CardTitle'),
    CardDescription: passthrough('CardDescription'),
    CardContent: passthrough('CardContent'),
  }
})

vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'Button',
    props: {
      type: String,
      variant: String,
      size: String,
      disabled: Boolean,
    },
    setup: (props, { slots, attrs }) => () => h(
      'button',
      {
        ...attrs,
        class: ['inline-flex items-center justify-center whitespace-nowrap h-9', attrs.class],
        type: props.type ?? 'button',
        disabled: props.disabled,
      },
      slots.default?.()
    ),
  }),
}))

const buttonBaseStyle = document.createElement('style')
buttonBaseStyle.textContent = `
  .inline-flex { display: inline-flex; }
  .justify-center { justify-content: center; }
  .whitespace-nowrap { white-space: nowrap; }
  .h-9 { height: 2.25rem; }
`
document.head.append(buttonBaseStyle)
afterAll(() => {
  buttonBaseStyle.remove()
})

vi.mock('@/components/ui/badge', () => ({
  Badge: defineComponent({
    name: 'Badge',
    setup: (_, { slots, attrs }) => () => h('span', attrs, slots.default?.()),
  }),
}))

vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: defineComponent({
    name: 'ScrollArea',
    setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
  }),
}))

vi.mock('@/components/ui/empty', () => {
  const passthrough = (name: string) => defineComponent({
    name,
    setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
  })

  return {
    Empty: passthrough('Empty'),
    EmptyHeader: passthrough('EmptyHeader'),
    EmptyMedia: passthrough('EmptyMedia'),
    EmptyTitle: passthrough('EmptyTitle'),
    EmptyDescription: passthrough('EmptyDescription'),
  }
})

vi.mock('@/components/ui/skeleton', () => ({
  Skeleton: defineComponent({
    name: 'Skeleton',
    setup: (_, { attrs }) => () => h('div', attrs),
  }),
}))

vi.mock('@/components/crmwolf/StatusBadge.vue', () => ({
  default: defineComponent({
    name: 'StatusBadge',
    props: {
      status: { type: String, required: true },
      type: String,
    },
    setup: (props) => () => h('span', { 'data-testid': 'status-badge', 'data-status': props.status }, props.status),
  }),
}))

vi.mock('@/components/ApprovalProcessStepper.vue', () => ({
  default: defineComponent({
    name: 'ApprovalProcessStepper',
    props: {
      records: { type: Array as PropType<Array<{ action: string | null; node_name: string | null; comment: string | null }>>, required: true },
      isPending: Boolean,
    },
    setup: (props) => () => h('div', {
      'data-testid': 'approval-process-stepper',
      'data-record-count': String(props.records.length),
      'data-is-pending': String(props.isPending),
    }, props.records.map((record) => h('span', [
      record.action,
      record.node_name,
      record.comment,
    ].filter(Boolean).join(':')))),
  }),
}))

interface MockRecord {
  id: number
}

vi.mock('@/components/PaymentRecordList.vue', () => ({
  default: defineComponent({
    name: 'PaymentRecordList',
    props: {
      records: { type: Array as PropType<MockRecord[]>, required: true },
      canRegister: Boolean,
    },
    emits: ['register', 'record-click', 'edit-record', 'view-approval'],
    setup: (props, { emit }) => () => {
      const children = []
      if (props.canRegister) {
        children.push(h('button', { 'data-testid': 'record-register', onClick: () => emit('register') }, '登记回款'))
      }
      const firstRecord = props.records[0]
      if (firstRecord !== undefined) {
        children.push(h('button', { 'data-testid': 'record-click', onClick: () => emit('record-click', firstRecord) }, '记录点击'))
        children.push(h('button', { 'data-testid': 'edit-record-btn', onClick: () => emit('edit-record', firstRecord) }, '编辑'))
      }
      return h('div', {
        'data-testid': 'payment-record-list',
        'data-record-count': String(props.records.length),
        'data-can-register': String(props.canRegister),
      }, children)
    },
  }),
}))

// Mock PaymentRecordDialog
vi.mock('@/components/dialogs/PaymentRecordDialog.vue', () => ({
  default: defineComponent({
    name: 'PaymentRecordDialog',
    props: {
      open: Boolean,
      defaultAmount: [Number, null] as PropType<number | null>,
      submitting: Boolean,
    },
    emits: ['update:open', 'submit'],
    setup: (props, { emit }) => () => {
      if (!props.open) return null
      return h('div', { 'data-testid': 'payment-record-dialog' }, [
        h('button', {
          'data-testid': 'dialog-submit-btn',
          disabled: props.submitting,
          onClick: () => emit('submit', { actual_amount: 50000, payment_date: '2026-07-15' } as PaymentRecordCreate),
        }, '提交'),
      ])
    },
  }),
}))

// Mock EditRecordDialog
vi.mock('@/components/dialogs/EditRecordDialog.vue', () => ({
  default: defineComponent({
    name: 'EditRecordDialog',
    props: {
      open: Boolean,
      record: { type: Object as PropType<PaymentRecordInfo | null>, default: null },
      submitting: Boolean,
    },
    emits: ['update:open', 'submit'],
    setup: (props, { emit }) => () => {
      if (!props.open) return null
      return h('div', { 'data-testid': 'edit-record-dialog' }, [
        h('button', {
          'data-testid': 'dialog-submit-btn',
          disabled: props.submitting,
          onClick: () => {
            if (props.record) {
              emit('submit', props.record.id, { actual_amount: 55000, payment_date: '2026-07-16' } as PaymentRecordUpdate)
            }
          },
        }, '提交'),
      ])
    },
  }),
}))

import PaymentPlanDetailSheet from '@/components/panels/PaymentPlanDetailSheet.vue'
import PaymentPlanDetailContent from '@/components/panels/PaymentPlanDetailContent.vue'

const paymentRecordFixture = (): PaymentRecordInfo => ({
  id: 501,
  actual_amount: 60000,
  payment_date: '2026-07-10',
  creator_name: '张三',
  confirmation_status: 'PENDING',
  created_time: '2026-07-10T09:30:00.000Z',
})

const paymentPlanFixture = (overrides: Partial<PaymentPlanResponse> = {}): PaymentPlanResponse => ({
  id: 101,
  contract_id: 202,
  customer_id: '303',
  latest_approval: null,
  plan_number: 'PAY-2026-001',
  stage_name: '二期尾款',
  planned_amount: 120000,
  due_date: '2026-08-01',
  status: 'PARTIAL',
  paid_amount: 60000,
  remaining_amount: 60000,
  payment_records: [paymentRecordFixture()],
  contract_name: '年度服务合同',
  customer_name: '上海测试客户',
  invoice_count: 2,
  invoiced_amount: 50000,
  created_time: '2026-07-01T00:00:00.000Z',
  last_modified_time: '2026-07-10T00:00:00.000Z',
  ...overrides,
})

const getButtonByText = (wrapper: VueWrapper, text: string): DOMWrapper<Element> => {
  const button = wrapper.findAll('button').find((candidate) => candidate.text().includes(text))
  if (button === undefined) {
    throw new Error(`Button not found: ${text}`)
  }
  return button
}

const installPaymentPlanDetailStyles = async (): Promise<HTMLStyleElement> => {
  const filePath = `${process.cwd()}/src/components/panels/PaymentPlanDetailContent.vue`
  const { descriptor } = parse(readFileSync(filePath, 'utf8'), { filename: filePath })
  const styleBlock = descriptor.styles[0]
  const scopeId = (PaymentPlanDetailContent as Component & { __scopeId?: string }).__scopeId

  if (styleBlock === undefined || scopeId === undefined) {
    throw new Error('PaymentPlanDetailContent scoped styles are unavailable')
  }

  const tokensPath = `${process.cwd()}/src/styles/tokens.scss`
  const result = await compileStyleAsync({
    filename: filePath,
    id: scopeId.replace('data-v-', ''),
    source: styleBlock.content.replace('@/styles/tokens.scss', tokensPath),
    scoped: styleBlock.scoped,
    preprocessLang: styleBlock.lang,
  })

  if (result.errors.length > 0) {
    throw result.errors[0]
  }

  const style = document.createElement('style')
  style.textContent = result.code
  document.head.append(style)
  return style
}

describe('PaymentPlanDetailSheet', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(paymentPlanFixture())
    paymentApi.createPaymentRecord.mockResolvedValue({ id: 601 })
    paymentApi.updatePaymentRecord.mockResolvedValue({ id: 501 })
    paymentApi.resolvePaymentRecordWithRetry.mockResolvedValue({ id: 601 })
    setActivePinia(createPinia())
    approvalStore.submitEntity.mockResolvedValue({ approval_id: 100, status: 'PENDING' })
  })

  it('loads and renders the payment plan single-panel sheet foundation', async () => {
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledWith(101)
    expect(wrapper.get('[data-testid="sheet-root"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('二期尾款')
    expect(wrapper.get('[data-testid="status-badge"]').attributes('data-status')).toBe('partial')
    expect(wrapper.text()).toContain('¥120,000.00')
    expect(wrapper.text()).toContain('¥60,000.00')
    expect(wrapper.text()).toContain('上海测试客户')
    expect(wrapper.text()).toContain('年度服务合同')
    expect(wrapper.text()).toContain('2026-08-01')
    expect(wrapper.text()).toContain('¥50,000.00')
    expect(wrapper.text()).toContain('2 张')
    expect(wrapper.get('[data-testid="payment-record-list"]').attributes('data-record-count')).toBe('1')
  })

  it('keeps long customer and contract links wrapped inside their attribute cells', async () => {
    const plan = paymentPlanFixture({
      customer_name: '上海超长客户名称用于验证嵌套详情中的链接能够在网格单元格内安全换行',
      contract_name: '年度企业数字化转型与长期运营支持服务超长合同名称用于验证网格内换行',
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const componentStyle = await installPaymentPlanDetailStyles()
    const wrapper = mount(PaymentPlanDetailSheet, {
      attachTo: document.body,
      props: {
        visible: true,
        planId: 101,
      },
    })
    onTestFinished(() => {
      wrapper.unmount()
      componentStyle.remove()
    })
    await flushPromises()

    const customerLink = wrapper.get(`[aria-label="查看客户 ${plan.customer_name}"]`)
    const contractLink = wrapper.get(`[aria-label="查看合同 ${plan.contract_name}"]`)

    for (const link of [customerLink, contractLink]) {
      const style = getComputedStyle(link.element)

      expect(style.width).toBe('100%')
      expect(['0', '0px']).toContain(style.minWidth)
      expect(style.maxWidth).toBe('100%')
      expect(style.height).toBe('auto')
      expect(style.minHeight).toBe('var(--touch-target)')
      expect(style.whiteSpace).toBe('normal')
      expect(style.overflowWrap).toBe('anywhere')
      expect(style.justifyContent).toBe('flex-start')
      expect(style.textAlign).toBe('left')
    }

    await customerLink.trigger('click')
    await contractLink.trigger('click')

    expect(wrapper.emitted('view-customer')?.[0]).toEqual(['303', plan])

    expect(wrapper.emitted('view-contract')?.[0]).toEqual([202, plan])

  })

  it('emits navigation seams (view-customer, view-contract, record-click) without routing', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    await wrapper.get('[aria-label="查看客户 上海测试客户"]').trigger('click')
    await wrapper.get('[aria-label="查看合同 年度服务合同"]').trigger('click')
    await wrapper.get('[data-testid="record-click"]').trigger('click')

    expect(wrapper.emitted('view-customer')?.[0]).toEqual(['303', plan])
    expect(wrapper.emitted('view-contract')?.[0]).toEqual([202, plan])
    expect(wrapper.emitted('record-click')?.[0]).toEqual([plan.payment_records[0]])
  })

  it('opens register dialog on register click and submits payment record', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    // Click register button
    await wrapper.get('[data-testid="record-register"]').trigger('click')
    await flushPromises()

    // Dialog should be open
    expect(wrapper.find('[data-testid="payment-record-dialog"]').exists()).toBe(true)

    // Submit the dialog
    await wrapper.get('[data-testid="dialog-submit-btn"]').trigger('click')
    await flushPromises()

    // Should call API
    expect(paymentApi.createPaymentRecord).toHaveBeenCalledWith(
      101,
      { actual_amount: 50000, payment_date: '2026-07-15' },
      expect.objectContaining({
        correlationId: expect.any(String),
        idempotencyKey: expect.any(String),
      }),
    )
    expect(toast.success).toHaveBeenCalledWith(
      '回款登记成功，本次登记 ¥50000.00，剩余 ¥60000.00，计划状态：部分回款',
      { description: '回款计划详情已同步。' },
    )

    // Should reload and emit refresh
    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('submits approval and shows success toast', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    // Click submit approval
    await getButtonByText(wrapper, '提交审批').trigger('click')
    await flushPromises()

    // Should call approval store
    expect(approvalStore.submitEntity).toHaveBeenCalledWith('PAYMENT', 501)
    expect(toast.success).toHaveBeenCalledWith(
      '已提交审批，等待审批人处理',
      { description: '回款计划详情已同步。' },
    )

    // Should reload and emit refresh
    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('shows special toast when approval_id is 0 (no approval flow)', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    approvalStore.submitEntity.mockResolvedValue({ approval_id: 0, status: 'APPROVED' })

    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    await getButtonByText(wrapper, '提交审批').trigger('click')
    await flushPromises()

    expect(toast.success).toHaveBeenCalledWith(
      '未配置审批流，已转为财务确认',
      { description: '回款计划详情已同步。' },
    )
  })

  it('opens edit dialog for resubmit and submits update + approval', async () => {
    const rejectedPlan = paymentPlanFixture({
      latest_approval: {
        id: 7001,
        status: 'REJECTED',
        submitter_id: 'u-1',
        submitter_name: '张三',
        created_time: '2026-07-10T09:30:00.000Z',
        reject_reason: '金额凭证不一致',
        nodes: [
          {
            id: 1,
            node_order: 1,
            node_name: '财务复核',
            approve_role: 'FINANCE_MANAGER',
            status: 'REJECT',
            approver_name: '财务经理',
            approved_time: '2026-07-10T10:00:00.000Z',
            comment: '金额凭证不一致',
          },
        ],
      },
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(rejectedPlan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    // Click resubmit button
    await getButtonByText(wrapper, '重新提交审批').trigger('click')
    await flushPromises()

    // Dialog should be open
    expect(wrapper.find('[data-testid="edit-record-dialog"]').exists()).toBe(true)

    // Submit the dialog
    await wrapper.get('[data-testid="dialog-submit-btn"]').trigger('click')
    await flushPromises()

    // Should call update then submit
    expect(paymentApi.updatePaymentRecord).toHaveBeenCalledWith(501, { actual_amount: 55000, payment_date: '2026-07-16' })
    expect(approvalStore.submitEntity).toHaveBeenCalledWith('PAYMENT', 501)
    expect(toast.success).toHaveBeenCalledWith(
      '已重新提交审批',
      { description: '回款计划详情已同步。' },
    )

    // Should reload and emit refresh
    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('opens edit dialog for normal edit and submits update without approval', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    // Click edit from record list
    await wrapper.get('[data-testid="edit-record-btn"]').trigger('click')
    await flushPromises()

    // Dialog should be open
    expect(wrapper.find('[data-testid="edit-record-dialog"]').exists()).toBe(true)

    // Submit the dialog
    await wrapper.get('[data-testid="dialog-submit-btn"]').trigger('click')
    await flushPromises()

    // Should call update only, not approval
    expect(paymentApi.updatePaymentRecord).toHaveBeenCalledWith(501, { actual_amount: 55000, payment_date: '2026-07-16' })
    expect(approvalStore.submitEntity).not.toHaveBeenCalled()
    expect(toast.success).toHaveBeenCalledWith(
      '回款记录已更新',
      { description: '回款计划详情已同步。' },
    )

    // Should reload and emit refresh
    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('does not render or emit the customer navigation seam when customer_id is null', async () => {
    paymentApi.getPaymentPlanDetail.mockResolvedValue(paymentPlanFixture({
      customer_id: null,
      customer_name: '上海测试客户',
    }))
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    expect(wrapper.find('[aria-label="查看客户 上海测试客户"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text().includes('上海测试客户'))).toBe(false)
    expect(wrapper.emitted('view-customer')).toBeUndefined()
  })

  it('does not render the register payment action without a loaded plan', () => {
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: null,
      },
    })

    expect(wrapper.find('[data-testid="record-register"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text().includes('登记回款'))).toBe(false)
  })

  it('renders rejected approval progress with rejection reason', async () => {
    const rejectedPlan = paymentPlanFixture({
      latest_approval: {
        id: 7001,
        status: 'REJECTED',
        submitter_id: 'u-1',
        submitter_name: '张三',
        created_time: '2026-07-10T09:30:00.000Z',
        reject_reason: '金额凭证不一致',
        nodes: [
          {
            id: 1,
            node_order: 1,
            node_name: '财务复核',
            approve_role: 'FINANCE_MANAGER',
            status: 'REJECT',
            approver_name: '财务经理',
            approved_time: '2026-07-10T10:00:00.000Z',
            comment: '金额凭证不一致',
          },
        ],
      },
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(rejectedPlan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    expect(wrapper.text()).toContain('审批进度')
    expect(wrapper.text()).toContain('审批被驳回')
    expect(wrapper.text()).toContain('金额凭证不一致')
    expect(wrapper.text()).toContain('财务复核')
    expect(wrapper.get('[data-testid="approval-process-stepper"]').attributes('data-record-count')).toBe('2')
  })

  it('does not emit removed seam events (register-payment, edit-record, submit-approval, resubmit-approval)', async () => {
    const plan = paymentPlanFixture()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: {
        visible: true,
        planId: 101,
      },
    })

    await flushPromises()

    // Trigger all the actions that used to emit seam events
    await wrapper.get('[data-testid="record-register"]').trigger('click')
    await getButtonByText(wrapper, '提交审批').trigger('click')

    // These seam events should NOT be emitted
    expect(wrapper.emitted('register-payment')).toBeUndefined()
    expect(wrapper.emitted('submit-approval')).toBeUndefined()
    expect(wrapper.emitted('resubmit-approval')).toBeUndefined()
  })
})
