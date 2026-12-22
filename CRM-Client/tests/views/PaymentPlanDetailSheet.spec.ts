import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, ref, type PropType } from 'vue'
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

const viewport = vi.hoisted(() => ({ mobile: false }))
const approvalStore = vi.hoisted(() => ({
  submitEntity: vi.fn(),
}))

// v2 只改桌面版面：桌面不再有「查看客户 / 查看合同」互链，手机路径（原地替换下钻）仍保留这两个入口。
// 工厂在首次导入该模块时才执行（静态 import 已就绪），可以直接用顶部的 ref。
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: () => ref(viewport.mobile) }))

const routerPush = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({ useRouter: () => ({ push: routerPush }) }))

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

/** 右栏里的回款记录正文：暴露 refresh（计划刷新后跟着重载），能发编辑 / 重新提交 / 刷新 */
const recordPaneRefresh = vi.hoisted(() => vi.fn())
vi.mock('@/components/panels/PaymentRecordDetailContent.vue', () => ({
  default: defineComponent({
    name: 'PaymentRecordDetailContent',
    props: {
      recordId: { type: Number, default: null },
      record: { type: Object as PropType<PaymentRecordInfo | null>, default: null },
      approval: { type: Object as PropType<Record<string, unknown> | null>, default: null },
      embedded: Boolean,
      hideJourneyLink: Boolean,
    },
    emits: ['close', 'view-journey', 'edit', 'resubmit', 'refresh'],
    setup(_, { expose, emit }) {
      expose({ refresh: recordPaneRefresh })
      return () => h('div', { 'data-testid': 'record-pane' }, [
        h('button', { 'data-testid': 'record-pane-edit', onClick: () => emit('edit') }, '编辑'),
        h('button', { 'data-testid': 'record-pane-resubmit', onClick: () => emit('resubmit') }, '重新提交'),
      ])
    },
  }),
}))

/** 并排只看视口（≥1280 并排）；手机与否由上面 useMobileViewport 的桩决定 */
const stubWideViewport = (): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(min-width: 1280px)',
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

/** 右栏抬头里的路径段（上级可点段 + 当前段），按出现顺序 */
const pathText = (wrapper: VueWrapper): string[] =>
  wrapper.get('[data-testid="split-focus"] .split-head').findAll('.split-head__seg, .split-head__cur').map((segment) => segment.text())

/** 右栏退场走 <Transition>，收尾要等它的定时器跑完 */
const settle = async (): Promise<void> => {
  await flushPromises()
  await new Promise((resolve) => setTimeout(resolve, 10))
}

const mounted: VueWrapper[] = []
afterEach(async () => {
  await settle()
  mounted.splice(0).forEach((wrapper) => wrapper.unmount())
})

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
    SheetContent: passthrough('SheetContent'),
    SheetHeader: passthrough('SheetHeader'),
    SheetTitle: passthrough('SheetTitle'),
    SheetDescription: passthrough('SheetDescription'),
    SheetFooter: passthrough('SheetFooter'),
  }
})

vi.mock('@/components/ui/detail-sheet', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>()
  return {
    ...actual,
    DetailSheetContent: defineComponent({
      name: 'DetailSheetContent',
      setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
    }),
    DetailSheetSurface: defineComponent({
      name: 'DetailSheetSurface',
      props: { open: Boolean, split: Boolean },
      emits: ['update:open', 'escape-key-down'],
      setup: (props, { slots }) => () => (props.open ? h('section', { 'data-testid': 'sheet-root', 'data-split': String(props.split) }, slots.default?.()) : null),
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

/** 有没有某个文字的按钮（底栏收起与否看它） */
const hasButton = (wrapper: VueWrapper, text: string): boolean =>
  wrapper.findAll('button').some((candidate) => candidate.text().includes(text))

describe('PaymentPlanDetailSheet', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    paymentApi.getPaymentPlanDetail.mockResolvedValue(paymentPlanFixture())
    paymentApi.createPaymentRecord.mockResolvedValue({ id: 601 })
    paymentApi.updatePaymentRecord.mockResolvedValue({ id: 501 })
    paymentApi.resolvePaymentRecordWithRetry.mockResolvedValue({ id: 601 })
    setActivePinia(createPinia())
    approvalStore.submitEntity.mockResolvedValue({ approval_id: 100, status: 'PENDING' })
    viewport.mobile = false
    stubWideViewport()
    hostNodes.value = []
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

  it('on desktop a record row opens in the right pane as a leaf (期次 › 回款记录 #id); the plan stays as the directory without its footer', async () => {
    const plan = paymentPlanFixture({
      deal_journey_public_id: 'dj-1',
      deal_journey_name: '星衡云平台年度授权采购',
      deal_journey_customer_public_id: 'cus_303',
      deal_journey_customer_name: '上海测试客户',
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()

    // 单据之间不互链：客户、合同只以文字出现，跳转经所属业务旅程
    expect(wrapper.find('[aria-label="查看客户 上海测试客户"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="查看合同 年度服务合同"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(hasButton(wrapper, '登记回款')).toBe(true)

    await wrapper.get('[data-testid="record-click"]').trigger('click')
    await flushPromises()

    // 行点击不再交给页面：记录正文嵌在右栏；二级是叶子，不画路径（计划就在左栏）
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('true')
    expect(pathText(wrapper)).toEqual([])
    // 右栏记录不再放「所属旅程」（从它再下钻会是有去无回的死胡同；旅程入口在左栏抬头）
    expect(wrapper.findComponent({ name: 'PaymentRecordDetailContent' }).props()).toMatchObject({ recordId: 501, embedded: true, hideJourneyLink: true })
    expect(wrapper.emitted('record-click')).toBeUndefined()
    // 计划留在左栏做目录，底栏（登记回款）收起；抽屉没关
    expect(wrapper.get('[data-testid="payment-record-list"]').exists()).toBe(true)
    expect(hasButton(wrapper, '登记回款')).toBe(false)
    expect(wrapper.emitted('update:visible')).toBeUndefined()

    // 行首 × 关右栏：回到单抽屉，底栏回来
    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await settle()
    expect(wrapper.find('[data-testid="record-pane"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(hasButton(wrapper, '登记回款')).toBe(true)
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('on desktop 所属旅程 opens the journey host in the right pane; the content hands the sheet the full link', async () => {
    const plan = paymentPlanFixture({
      deal_journey_public_id: 'dj-1',
      deal_journey_name: '星衡云平台年度授权采购',
      deal_journey_customer_public_id: 'cus_303',
      deal_journey_customer_name: '上海测试客户',
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()

    await wrapper.get('[data-testid="payment-plan-journey-link"]').trigger('click')
    hostNodes.value = [{ label: '星衡云平台年度授权采购' }]
    await flushPromises()

    // 二级不画路径（计划就在左栏）
    expect(pathText(wrapper)).toEqual([])
    expect(wrapper.findComponent({ name: 'DealJourneyDetailHost' }).props()).toMatchObject({
      hideHeader: true,
      embedded: true,
      maxDepth: 2,
      customerId: 'cus_303',
      customerName: '上海测试客户',
      journeyId: 'dj-1',
      journeyName: '星衡云平台年度授权采购',
    })
    const content = wrapper.findComponent(PaymentPlanDetailContent)
    expect(content.emitted('view-journey')?.[0]).toEqual([{
      customerId: 'cus_303',
      journeyPublicId: 'dj-1',
      journeyName: '星衡云平台年度授权采购',
      customerName: '上海测试客户',
    }])
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('a refresh inside the journey pane reloads the plan and tells the page', async () => {
    const plan = paymentPlanFixture({
      deal_journey_public_id: 'dj-1',
      deal_journey_customer_public_id: 'cus_303',
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()
    await wrapper.get('[data-testid="payment-plan-journey-link"]').trigger('click')
    await flushPromises()
    paymentApi.getPaymentPlanDetail.mockClear()

    wrapper.findComponent({ name: 'DealJourneyDetailHost' }).vm.$emit('refresh')
    await flushPromises()

    expect(paymentApi.getPaymentPlanDetail).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('edit from the right-pane record reuses the plan content\'s edit dialog; the plan refresh then reloads the record', async () => {
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()
    await wrapper.get('[data-testid="record-click"]').trigger('click')
    await flushPromises()

    await wrapper.get('[data-testid="record-pane-edit"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="edit-record-dialog"]').exists()).toBe(true)

    await wrapper.get('[data-testid="dialog-submit-btn"]').trigger('click')
    await flushPromises()

    // 普通编辑：只更新记录，不提交审批；计划重载、页面刷新、右栏记录跟着重载且留在原位
    expect(paymentApi.updatePaymentRecord).toHaveBeenCalledWith(501, { actual_amount: 55000, payment_date: '2026-07-16' })
    expect(approvalStore.submitEntity).not.toHaveBeenCalled()
    expect(recordPaneRefresh).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    expect(wrapper.find('[data-testid="record-pane"]').exists()).toBe(true)
  })

  it('resubmit from the right-pane record updates the record and submits approval', async () => {
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()
    await wrapper.get('[data-testid="record-click"]').trigger('click')
    await flushPromises()

    await wrapper.get('[data-testid="record-pane-resubmit"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="dialog-submit-btn"]').trigger('click')
    await flushPromises()

    expect(paymentApi.updatePaymentRecord).toHaveBeenCalledWith(501, { actual_amount: 55000, payment_date: '2026-07-16' })
    expect(approvalStore.submitEntity).toHaveBeenCalledWith('PAYMENT', 501)
    expect(toast.success).toHaveBeenCalledWith('已重新提交审批', { description: '回款计划详情已同步。' })
  })

  it('on mobile the record row still goes to the page and 所属旅程 still routes to the customer journeys tab', async () => {
    viewport.mobile = true
    const plan = paymentPlanFixture({
      deal_journey_public_id: 'dj-1',
      deal_journey_customer_public_id: 'cus_303',
    })
    paymentApi.getPaymentPlanDetail.mockResolvedValue(plan)
    const wrapper = mount(PaymentPlanDetailSheet, {
      props: { visible: true, planId: 101 },
      attachTo: document.body,
    })
    mounted.push(wrapper)
    await flushPromises()

    await wrapper.get('[data-testid="record-click"]').trigger('click')
    await wrapper.get('[data-testid="payment-plan-journey-link"]').trigger('click')

    expect(wrapper.emitted('record-click')?.[0]).toEqual([plan.payment_records[0]])
    expect(routerPush).toHaveBeenCalledWith({
      path: '/customers',
      query: { customerId: 'cus_303', tab: 'journeys', journeyId: 'dj-1' },
    })
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
  })

  it('keeps the customer / contract navigation seams on the mobile path', async () => {
    viewport.mobile = true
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

    // 外层 Sheet 不再转发这两个入口，手机路径的互链止于内容组件
    const content = wrapper.findComponent(PaymentPlanDetailContent)
    expect(content.emitted('view-customer')?.[0]).toEqual(['303', plan])
    expect(content.emitted('view-contract')?.[0]).toEqual([202, plan])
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

    // 桌面登记入口在抽屉底栏（分组头不再重复）
    await getButtonByText(wrapper, '登记回款').trigger('click')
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
    viewport.mobile = true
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
    expect(wrapper.findComponent(PaymentPlanDetailContent).emitted('view-customer')).toBeUndefined()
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
    // 和所有地方同一套：流程轨（提交申请 › 财务复核 · 驳回）+ 事件行，驳回理由在行里
    expect(wrapper.findAll('.steps [role="listitem"]').map((step) => step.text())).toEqual(['提交申请', '财务复核 · 驳回'])
    const rows = wrapper.findAll('.approval-record-rows [role="listitem"]')
    // 时间按本地时区显示（夹具是 09:30Z / 10:00Z）
    expect(rows.map((row) => row.text())).toEqual(['2026-07-1017:30提交申请张三', '2026-07-1018:00财务复核 · 驳回财务经理 · 金额凭证不一致'])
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
    await getButtonByText(wrapper, '登记回款').trigger('click')
    await getButtonByText(wrapper, '提交审批').trigger('click')

    // These seam events should NOT be emitted
    expect(wrapper.emitted('register-payment')).toBeUndefined()
    expect(wrapper.emitted('submit-approval')).toBeUndefined()
    expect(wrapper.emitted('resubmit-approval')).toBeUndefined()
  })
})
