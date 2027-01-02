import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { config, flushPromises, mount as vtuMount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, ref } from 'vue'
import type {
  ApprovalInfo,
  ApprovalInfoLite,
  ApprovalNodeInfo,
  PaymentRecordInfo
} from '@/api/payment'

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

/** 右栏退场走 <Transition>，收尾要等它的定时器跑完 */
const settle = async (): Promise<void> => {
  await flushPromises()
  await new Promise((resolve) => setTimeout(resolve, 10))
}

const paymentApi = vi.hoisted(() => ({
  getPaymentRecordDetail: vi.fn(),
}))

vi.mock('@/api/payment', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/payment')>()
  return {
    ...actual,
    default: paymentApi,
  }
})

vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({
    hasAnyPermission: vi.fn(() => false),
  }),
}))

vi.mock('@/stores/user', () => ({
  useUserStore: () => ({
    userInfo: { id: 'u-1' },
  }),
}))

// Type for component's local PaymentRecordDetailInfo
type PaymentRecordDetailInfo = PaymentRecordInfo & {
  record_number?: string
}

const windowOpenMock = vi.fn()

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
    DetailSheetSurface: defineComponent({
      name: 'DetailSheetSurface',
      props: { open: Boolean, embedded: Boolean, elevated: Boolean, split: Boolean },
      emits: ['update:open', 'escape-key-down'],
      setup: (props, { slots }) => () => (props.open ? h('section', { 'data-testid': 'sheet-root', 'data-split': String(props.split) }, slots.default?.()) : null),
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
      { ...attrs, type: props.type ?? 'button', disabled: props.disabled },
      slots.default?.()
    ),
  }),
}))

vi.mock('@/components/ui/badge', () => ({
  Badge: defineComponent({
    name: 'Badge',
    props: {
      variant: String,
      role: String,
    },
    setup: (props, { slots, attrs }) => () => h('span', { ...attrs, role: props.role ?? 'status' }, slots.default?.()),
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

vi.mock('@/components/ui/alert', () => {
  const passthrough = (name: string) => defineComponent({
    name,
    setup: (_, { slots, attrs }) => () => h('div', attrs, slots.default?.()),
  })

  return {
    Alert: passthrough('Alert'),
    AlertTitle: passthrough('AlertTitle'),
    AlertDescription: passthrough('AlertDescription'),
  }
})

vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: defineComponent({
    name: 'ApprovalProcessGeneric',
    props: {
      entityType: { type: String, required: true },
      entityId: { type: [Number, String], required: true },
      canApprove: Boolean,
      isSubmitter: Boolean,
    },
    setup: () => () => h(
      'div',
      { 'data-testid': 'approval-process-stepper' },
      [
        h('span', '提交申请'),
        h('span', '审批中'),
        h('span', '财务复核'),
        h('span', 'APPROVE'),
      ],
    ),
  }),
}))

import PaymentRecordDetailSheet from '@/components/panels/PaymentRecordDetailSheet.vue'

const paymentRecordFixture = (overrides: Partial<PaymentRecordDetailInfo> = {}): PaymentRecordDetailInfo => ({
  id: 501,
  actual_amount: 60000,
  payment_date: '2026-07-10',
  creator_name: '张三',
  confirmation_status: 'PENDING',
  created_time: '2026-07-10T09:30:00.000Z',
  ...overrides,
})

const approvalNodeFixture = (overrides: Partial<ApprovalNodeInfo> = {}): ApprovalNodeInfo => ({
  id: 1,
  node_order: 1,
  node_name: '财务复核',
  approve_role: 'FINANCE_MANAGER',
  status: 'PENDING',
  ...overrides,
})

const approvalInfoFixture = (overrides: Partial<ApprovalInfo> = {}): ApprovalInfo => ({
  id: 7001,
  status: 'PENDING',
  submitter_id: 'u-1',
  submitter_name: '张三',
  created_time: '2026-07-10T09:30:00.000Z',
  nodes: [approvalNodeFixture()],
  ...overrides,
})

const approvalInfoLiteFixture = (overrides: Partial<ApprovalInfoLite> = {}): ApprovalInfoLite => ({
  id: 7001,
  status: 'PENDING',
  nodes: [approvalNodeFixture()],
  ...overrides,
})


const originalPlugins = config.global.plugins
const activeWrappers: VueWrapper[] = []
const mount: typeof vtuMount = ((...args: Parameters<typeof vtuMount>) => {
  const wrapper = vtuMount(...args)
  activeWrappers.push(wrapper)
  return wrapper
}) as typeof vtuMount

describe('PaymentRecordDetailSheet', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    windowOpenMock.mockReset()
    vi.spyOn(window, 'open').mockImplementation(windowOpenMock)
    paymentApi.getPaymentRecordDetail.mockResolvedValue(paymentRecordFixture())
    config.global.plugins = [createPinia()]
  })

  afterEach(() => {
    while (activeWrappers.length > 0) {
      activeWrappers.pop()?.unmount()
    }
    document.body.innerHTML = ''
    vi.restoreAllMocks()
    config.global.plugins = originalPlugins
  })

  describe('Empty state rendering', () => {
    it('renders empty state when no record is provided', () => {
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: null,
          record: null,
        },
      })

      expect(wrapper.get('[data-testid="sheet-root"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('暂无回款记录信息')
      expect(wrapper.text()).toContain('请选择一个回款记录查看详情')
    })

    it('does not render empty state when record is provided', () => {
      const record = paymentRecordFixture()
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).not.toContain('暂无回款记录信息')
    })
  })

  describe('Record display', () => {
    it('renders record number in header when provided', () => {
      const record = paymentRecordFixture({ record_number: 'REC-2026-001' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('REC-2026-001')
    })

    it('renders fallback title when record_number is not provided', () => {
      const record = paymentRecordFixture()
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('回款记录详情')
    })

    it('renders stage name when provided', () => {
      const record = paymentRecordFixture()
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          stageName: '二期尾款',
        },
      })

      expect(wrapper.text()).toContain('二期尾款')
    })

    it('renders payment date', () => {
      const record = paymentRecordFixture({ payment_date: '2026-07-10' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('2026-07-10')
    })

    it('renders amount with currency format', () => {
      const record = paymentRecordFixture({ actual_amount: 60000 })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('¥60,000.00')
    })

    it('renders creator name', () => {
      const record = paymentRecordFixture({ creator_name: '李四' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('李四')
    })

    it('renders fallback text for missing creator name', () => {
      const record = paymentRecordFixture({ creator_name: '' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('未知登记人')
    })

    it('renders notes when provided', () => {
      const record = paymentRecordFixture({ notes: '这是备注内容' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).toContain('这是备注内容')
    })

    it('does not render notes section when notes is empty', () => {
      const record = paymentRecordFixture({ notes: undefined })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      expect(wrapper.text()).not.toContain('备注')
    })

    it('shows only its own facts on desktop, voucher first, and never the plan or the contract', async () => {
      const record = {
        ...paymentRecordFixture({
          record_number: 'REC-2026-001',
          proof_attachment: 'https://example.com/voucher.pdf',
          actual_payer_name: '星河科技有限公司',
          composition: { renewal: { headcount: 20, amount: 40000 }, expansion: { headcount: 0, amount: 0 } },
          notes: '首期到账',
        }),
        contract_name: '星河年度合同',
        payment_plan: {
          id: 9,
          plan_number: 'PLAN-009',
          stage_name: '首期款',
          planned_amount: 80000,
          paid_amount: 60000,
          remaining_amount: 20000,
          due_date: '2026-07-31',
          status: 'PARTIAL',
        },
      }
      paymentApi.getPaymentRecordDetail.mockResolvedValue(record)
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: { visible: true, recordId: record.id, record },
      })
      await flushPromises()

      const titles = wrapper.findAll('.grp__title').map((title) => title.text())
      expect(titles.slice(0, 2)).toEqual(['凭证', '回款信息'])
      expect(wrapper.text()).toContain('续购 20 人 ¥40,000.00')
      for (const foreign of ['所属计划', '所属回款计划', 'PLAN-009', '星河年度合同', '付款方式', '¥80,000.00']) {
        expect(wrapper.text(), foreign).not.toContain(foreign)
      }
    })
  })

  describe('Approval display with full ApprovalInfo', () => {
    it('renders approval progress section when approval is provided', () => {
      const record = paymentRecordFixture()
      const approval = approvalInfoFixture()
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval,
        },
      })

      expect(wrapper.text()).toContain('审批进度')
      expect(wrapper.text()).toContain('审批中')
    })

    it('renders approval records through ApprovalProcessStepper', () => {
      const record = paymentRecordFixture()
      const approval = approvalInfoFixture({
        nodes: [
          approvalNodeFixture({ node_name: '财务复核', status: 'APPROVED' }),
          approvalNodeFixture({ id: 2, node_order: 2, node_name: '总经理审批', status: 'PENDING' }),
        ],
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval,
        },
      })

      expect(wrapper.find('[data-testid="approval-process-stepper"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('提交申请')
      expect(wrapper.text()).toContain('财务复核')
      expect(wrapper.text()).toContain('APPROVE')
    })

    it('renders rejection reason when approval is rejected', () => {
      const record = paymentRecordFixture()
      const approval = approvalInfoFixture({
        status: 'REJECTED',
        reject_reason: '金额凭证不一致',
        nodes: [
          approvalNodeFixture({
            status: 'REJECT',
            comment: '金额凭证不一致',
          }),
        ],
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval,
        },
      })

      expect(wrapper.text()).toContain('审批被驳回')
      expect(wrapper.text()).toContain('金额凭证不一致')
    })

    it('renders submission time from full ApprovalInfo', () => {
      const record = paymentRecordFixture()
      const approval = approvalInfoFixture({
        created_time: '2026-07-10T09:30:00.000Z',
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval,
        },
      })

      expect(wrapper.text()).toContain('2026-07-10')
    })
  })

  describe('Approval display with ApprovalInfoLite', () => {
    it('renders approval progress with lite approval info', () => {
      const record = paymentRecordFixture()
      const approvalLite = approvalInfoLiteFixture({
        status: 'PENDING',
        nodes: [approvalNodeFixture({ node_name: '财务复核' })],
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval: approvalLite,
        },
      })

      expect(wrapper.text()).toContain('审批进度')
      expect(wrapper.find('[data-testid="approval-process-stepper"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('提交申请')
    })

    it('does not crash when ApprovalInfoLite lacks created_time', () => {
      const record = paymentRecordFixture()
      const approvalLite: ApprovalInfoLite = {
        id: 7001,
        status: 'PENDING',
        nodes: [approvalNodeFixture()],
      }
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
          approval: approvalLite,
        },
      })

      // Should render without crashing
      expect(wrapper.get('[data-testid="sheet-root"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('审批进度')
    })
  })

  describe('Voucher link behavior', () => {
    it('renders voucher button for PDF attachments', () => {
      const record = paymentRecordFixture({
        proof_attachment: 'https://example.com/voucher.pdf',
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      const button = wrapper.find('button[aria-label="预览凭证附件"]')
      expect(button.exists()).toBe(true)
      expect(button.text()).toContain('预览凭证')
    })

    it('does not render voucher section when proof_attachment is empty', () => {
      const record = paymentRecordFixture({ proof_attachment: '' })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      // Should not have voucher section
      expect(wrapper.find('[aria-label*="凭证附件"]').exists()).toBe(false)
    })

    it('renders inline image preview for image URLs', () => {
      const record = paymentRecordFixture({
        proof_attachment: 'https://example.com/voucher.jpg',
      })
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      const img = wrapper.find('img.voucher-image')
      expect(img.exists()).toBe(true)
      expect(img.attributes('src')).toBe('https://example.com/voucher.jpg')
      expect(img.attributes('loading')).toBe('lazy')
      // 缩略图套在有名字的按钮里，图本身不再重复念一遍
      expect(img.attributes('alt')).toBe('')
      expect(img.element.closest('button')?.getAttribute('aria-label')).toBe('放大预览凭证附件')
    })

    it('falls back to the file icon when the voucher image cannot be loaded', async () => {
      const record = paymentRecordFixture({ proof_attachment: 'https://example.com/voucher.jpg' })
      paymentApi.getPaymentRecordDetail.mockResolvedValue(record)
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })
      await flushPromises()

      // `window` is stubbed in this suite, so dispatch the native event.
      wrapper.get('img.voucher-image').element.dispatchEvent(new Event('error'))
      await flushPromises()
      expect(wrapper.find('img.voucher-image').exists()).toBe(false)
      expect(wrapper.find('button[aria-label="预览凭证附件"]').exists()).toBe(true)
    })

    it('opens the shared preview from the voucher thumbnail', async () => {
      const record = paymentRecordFixture({
        proof_attachment: 'https://example.com/voucher.png',
      })
      paymentApi.getPaymentRecordDetail.mockResolvedValue(record)
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      const img = wrapper.find('img.voucher-image')
      expect(img.exists()).toBe(true)

      const preview = wrapper.findComponent({ name: 'FilePreviewDialog' })
      expect(preview.props('open')).toBe(false)
      // `window` is stubbed in this suite, so trigger the native click instead of a synthetic event.
      ;(wrapper.get('button[aria-label="放大预览凭证附件"]').element as HTMLButtonElement).click()
      await flushPromises()
      expect(preview.props('open')).toBe(true)
      expect(preview.props('file')).toMatchObject({ name: 'voucher.png', url: 'https://example.com/voucher.png' })
    })

    it('detects various image extensions correctly', () => {
      const testCases = [
        { url: 'https://example.com/image.jpg', expectImage: true },
        { url: 'https://example.com/image.jpeg', expectImage: true },
        { url: 'https://example.com/image.png', expectImage: true },
        { url: 'https://example.com/image.gif', expectImage: true },
        { url: 'https://example.com/image.webp', expectImage: true },
        { url: 'https://example.com/image.svg', expectImage: true },
        { url: 'https://example.com/document.pdf', expectImage: false },
        { url: 'https://example.com/document.docx', expectImage: false },
      ]

      for (const { url, expectImage } of testCases) {
        const record = paymentRecordFixture({ proof_attachment: url })
        const wrapper = mount(PaymentRecordDetailSheet, {
          props: {
            visible: true,
            recordId: record.id,
            record,
          },
        })

        const img = wrapper.find('img.voucher-image')
        expect(img.exists()).toBe(expectImage)
      }
    })
  })

  describe('Close behavior', () => {
    it('does not render a text close button in the footer', () => {
      const record = paymentRecordFixture()
      const wrapper = mount(PaymentRecordDetailSheet, {
        props: {
          visible: true,
          recordId: record.id,
          record,
        },
      })

      const closeButtons = wrapper.findAll('button').filter((b) => b.text().replace(/\s+/g, '') === '关闭')
      expect(closeButtons).toHaveLength(0)
    })
  })

  describe('as a split host (v2)', () => {
    const journey = {
      deal_journey_public_id: 'djy_9a1c',
      deal_journey_name: '星衡云年度授权',
      deal_journey_customer_public_id: 'cus_7f3e',
      deal_journey_customer_name: '云启信息技术有限公司',
    }

    const mountWithJourney = (): VueWrapper => mount(PaymentRecordDetailSheet, {
      props: { visible: true, recordId: 501, record: paymentRecordFixture(), stageName: '二期尾款' },
      attachTo: document.body,
    })

    beforeEach(() => {
      hostNodes.value = []
      paymentApi.getPaymentRecordDetail.mockResolvedValue(paymentRecordFixture({ ...journey }))
    })

    it('所属旅程 on desktop opens the journey host in the right pane (期次 › 旅程) without routing or closing', async () => {
      desktop()
      const wrapper = mountWithJourney()
      await flushPromises()
      expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')

      await wrapper.get('[data-testid="payment-record-journey-link"]').trigger('click')
      hostNodes.value = [{ label: journey.deal_journey_name }]
      await flushPromises()

      // 完整的链接交给宿主（两把钥匙 + 两个名字），抬头隐藏、最多下钻一级
      const host = wrapper.findComponent({ name: 'DealJourneyDetailHost' })
      expect(host.exists()).toBe(true)
      expect(host.props()).toMatchObject({
        hideHeader: true,
        embedded: true,
        maxDepth: 2,
        customerId: journey.deal_journey_customer_public_id,
        customerName: journey.deal_journey_customer_name,
        journeyId: journey.deal_journey_public_id,
        journeyName: journey.deal_journey_name,
      })
      expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('true')
      // 二级不画路径：记录就在左栏，抬头只有 ×
      expect(pathText(wrapper)).toEqual([])
      expect(wrapper.get('[data-testid="split-pane-back"]').attributes('aria-label')).toBe('关闭右栏')
      expect(routerPush).not.toHaveBeenCalled()
      expect(wrapper.emitted('update:visible')).toBeUndefined()

      // 行首 × 关右栏：记录回到单抽屉，抽屉本身没关
      await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
      await settle()
      expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
      expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
      expect(wrapper.emitted('update:visible')).toBeUndefined()
    })

    it('a refresh inside the right pane reloads the record and tells the page', async () => {
      desktop()
      const wrapper = mountWithJourney()
      await flushPromises()
      await wrapper.get('[data-testid="payment-record-journey-link"]').trigger('click')
      await flushPromises()
      paymentApi.getPaymentRecordDetail.mockClear()

      wrapper.findComponent({ name: 'DealJourneyDetailHost' }).vm.$emit('refresh')
      await flushPromises()

      expect(paymentApi.getPaymentRecordDetail).toHaveBeenCalledWith(501)
      expect(wrapper.emitted('refresh')).toHaveLength(1)
    })

    it('on mobile 所属旅程 still routes to the customer journeys tab and closes the drawer', async () => {
      mobile()
      const wrapper = mountWithJourney()
      await flushPromises()

      await wrapper.get('[data-testid="payment-record-journey-link"]').trigger('click')

      expect(routerPush).toHaveBeenCalledWith({
        path: '/customers',
        query: { customerId: journey.deal_journey_customer_public_id, tab: 'journeys', journeyId: journey.deal_journey_public_id },
      })
      expect(wrapper.emitted('update:visible')).toEqual([[false]])
      expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    })
  })
})
