/**
 * 发票详情抽屉作为并排宿主（v2）：发票是一级，留作左栏目录；抬头「所属旅程」是二级，开在右栏
 * （路径 发票抬头 › 旅程 › …，旅程宿主内部还能下钻一级）。手机沿用跳客户页，审批只读来源 / 内嵌从不并排。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, ref, type VNode } from 'vue'
import type { InvoiceApplicationResponse } from '@/api/invoice'

const routerPush = vi.hoisted(() => vi.fn())
vi.mock('vue-router', () => ({ useRouter: () => ({ push: routerPush }) }))

const invoiceApi = vi.hoisted(() => ({
  getInvoiceApplication: vi.fn(),
}))
vi.mock('@/api/invoice', async (importOriginal) => ({
  ...await importOriginal<Record<string, unknown>>(),
  default: invoiceApi,
}))
vi.mock('@/api/approvalGeneric', () => ({ default: {} }))
vi.mock('@/api/fileUpload', async (importOriginal) => ({
  ...await importOriginal<Record<string, unknown>>(),
  createInvoiceFileObjectUrl: vi.fn(),
  createInvoiceRedOffsetFileObjectUrl: vi.fn(),
  createInvoiceReissueFileObjectUrl: vi.fn(),
  downloadInvoiceFile: vi.fn(),
  downloadInvoiceRedOffsetFile: vi.fn(),
  downloadInvoiceReissueFile: vi.fn(),
}))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({ hasAnyPermission: () => true, hasPermission: () => true }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({ userInfo: { id: 'u-1' } }),
}))
vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog: vi.fn(), confirmDiscardChanges: vi.fn() }))

/** 右栏里的旅程宿主：记录 back / navigate 调用；节点栈可变（旅程 › 合同） */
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

import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'

/** 抽屉外壳只留一个可读 split、可发 Esc 的透传壳；并排容器真实渲染（抬头路径是它画的） */
const surfaceStub = defineComponent({
  name: 'DetailSheetSurface',
  props: { open: Boolean, embedded: Boolean, elevated: Boolean, split: Boolean },
  emits: ['update:open', 'escape-key-down'],
  setup(props, { slots }) {
    return (): VNode => h('section', { 'data-testid': 'sheet-root', 'data-split': String(props.split) }, slots.default?.())
  },
})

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

/** 右栏抬头里可点的上级段 + 当前段，按出现顺序（目录抬头是关闭行，没有路径） */
const pathText = (wrapper: VueWrapper): string[] => {
  const head = wrapper.get('[data-testid="split-focus"] .split-head')
  return head.findAll('.split-head__seg, .split-head__cur').map((segment) => segment.text())
}
const host = (wrapper: VueWrapper): VueWrapper => wrapper.findComponent({ name: 'DealJourneyDetailHost' })
const hostProps = (wrapper: VueWrapper): Record<string, unknown> => host(wrapper).props() as unknown as Record<string, unknown>
/** 底栏动作（编辑）：右栏开着时目录不带底栏 */
const hasFooterEdit = (wrapper: VueWrapper): boolean =>
  wrapper.findAll('button').some((button) => button.text().includes('编辑'))

const mounted: VueWrapper[] = []

// 右栏退场走 <Transition>，收尾要等它的定时器跑完再卸载
const settle = async (): Promise<void> => {
  await flushPromises()
  await new Promise((resolve) => setTimeout(resolve, 10))
}

const INVOICE_ID = 88

/** 草稿发票（申请人就是当前用户 → 底栏有编辑 / 删除），归属一条旅程 */
const invoiceFixture = (): InvoiceApplicationResponse => ({
  id: INVOICE_ID,
  application_number: 'INV-2026-0088',
  customer_id: 'cus_7f3e',
  contract_id: 202,
  opportunity_id: null,
  deal_journey_public_id: 'djy_9a1c',
  deal_journey_name: '星衡云年度授权',
  deal_journey_customer_public_id: 'cus_7f3e',
  deal_journey_customer_name: '云启信息技术有限公司',
  payment_plan_id: 101,
  invoice_title_id: 31,
  invoice_type: 'VAT_NORMAL',
  invoice_amount: '50000',
  payment_record_id: null,
  status: 'DRAFT',
  approval_phase: 'draft',
  applicant_id: 'u-1',
  reviewer_id: null,
  review_comment: null,
  reviewed_time: null,
  invoice_title_type: 'COMPANY',
  invoice_title_text: '云启信息技术有限公司',
  invoice_taxpayer_id: '91310000MA1FL0000X',
  invoice_bank_name: null,
  invoice_bank_account: null,
  invoice_address: null,
  invoice_phone: null,
  remark: null,
  invoice_number: null,
  invoice_file_path: null,
  issued_time: null,
  created_time: '2026-07-01T00:00:00.000Z',
  last_modified_time: '2026-07-10T00:00:00.000Z',
  customer_name: '云启信息技术有限公司',
  contract_name: '年度服务合同',
  opportunity_name: null,
  payment_plan_stage_name: '二期尾款',
  invoice_title_title: null,
  applicant_name: '张三',
  reviewer_name: null,
  reissue_status: null,
  invoice_effective_status: null,
  red_offsets: [],
  reissue_applications: [],
})

describe('InvoiceDetailSheet as a split host', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    hostNodes.value = []
    desktop()
    invoiceApi.getInvoiceApplication.mockResolvedValue(invoiceFixture())
  })

  afterEach(async () => {
    await settle()
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  })

  const mountSheet = (props: Record<string, unknown> = {}): VueWrapper => {
    const wrapper = mount(InvoiceDetailSheet, {
      props: { visible: true, invoiceId: INVOICE_ID, ...props },
      attachTo: document.body,
      global: {
        stubs: {
          DetailSheetSurface: surfaceStub,
          InvoiceMarkIssuedDialog: true,
          InvoiceApplicationFormDialog: true,
          FilePreviewDialog: true,
          ApprovalProcessGeneric: true,
        },
      },
    })
    mounted.push(wrapper)
    return wrapper
  }

  const openJourney = async (wrapper: VueWrapper): Promise<void> => {
    await wrapper.get('[data-testid="invoice-journey-link"]').trigger('click')
    await flushPromises()
  }

  it('starts as a single drawer: the invoice with its footer, no right pane', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    expect(invoiceApi.getInvoiceApplication).toHaveBeenCalledWith(INVOICE_ID)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(hasFooterEdit(wrapper)).toBe(true)
    expect(host(wrapper).exists()).toBe(false)
  })

  it('所属旅程 opens the journey host in the right pane without routing or closing; level 2 draws no path, drilled the path starts with the invoice title; the footer yields', async () => {
    const wrapper = mountSheet()
    await flushPromises()

    await openJourney(wrapper)
    hostNodes.value = [{ label: '星衡云年度授权' }]
    await flushPromises()

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('true')
    expect(wrapper.find('[data-testid="detail-split-sheet"]').exists()).toBe(true)
    expect(hostProps(wrapper)).toMatchObject({
      hideHeader: true,
      embedded: true,
      maxDepth: 2,
      customerId: 'cus_7f3e',
      customerName: '云启信息技术有限公司',
      journeyId: 'djy_9a1c',
      journeyName: '星衡云年度授权',
    })
    // 二级不画路径（发票就在左栏）；下钻后第一段才是发票自己的抬头标题（{回款期次}发票）
    expect(pathText(wrapper)).toEqual([])
    hostNodes.value = [{ label: '星衡云年度授权' }, { label: '旅程合同' }]
    await flushPromises()
    expect(pathText(wrapper)).toEqual(['二期尾款发票', '星衡云年度授权', '旅程合同'])
    // 同一张发票留在左栏，只是不带底栏；没有路由跳转，抽屉也没关
    expect(wrapper.get('[data-testid="invoice-journey-link"]').exists()).toBe(true)
    expect(hasFooterEdit(wrapper)).toBe(false)
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('× closes the right pane: the invoice is a single drawer with its footer again', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    const link = wrapper.get('[data-testid="invoice-journey-link"]')
    ;(link.element as HTMLButtonElement).focus()
    await openJourney(wrapper)
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(true)

    await wrapper.get('[data-testid="split-pane-back"]').trigger('click')
    await settle()

    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(host(wrapper).exists()).toBe(false)
    expect(document.activeElement).toBe(link.element)
    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(hasFooterEdit(wrapper)).toBe(true)
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })

  it('a refresh inside the right pane reloads the invoice and tells the page', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await openJourney(wrapper)
    invoiceApi.getInvoiceApplication.mockClear()

    host(wrapper).vm.$emit('refresh')
    await flushPromises()

    expect(invoiceApi.getInvoiceApplication).toHaveBeenCalledWith(INVOICE_ID)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('the directory × closes the whole drawer; re-opening starts as a single drawer again', async () => {
    const wrapper = mountSheet()
    await flushPromises()
    await openJourney(wrapper)

    await wrapper.get('[aria-label="关闭发票详情"]').trigger('click')
    expect(wrapper.emitted('update:visible')).toEqual([[false]])

    // 页面把 visible 关掉再打开：右栏不还原
    await wrapper.setProps({ visible: false })
    await settle()
    await wrapper.setProps({ visible: true })
    await flushPromises()

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(hasFooterEdit(wrapper)).toBe(true)
  })

  it('on mobile 所属旅程 still routes to the customer journeys tab and closes the drawer', async () => {
    mobile()
    const wrapper = mountSheet()
    await flushPromises()

    await openJourney(wrapper)

    expect(routerPush).toHaveBeenCalledWith({
      path: '/customers',
      query: { customerId: 'cus_7f3e', tab: 'journeys', journeyId: 'djy_9a1c' },
    })
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
  })

  it.each([
    ['embedded', { embedded: true }],
    ['source-approval', { sourceApproval: { approvalLabel: '发票审批', applicationNumber: 'INV-2026-0088' } }],
  ])('never splits in %s mode', async (_label, props) => {
    const wrapper = mountSheet(props)
    await flushPromises()

    // 内嵌 / 审批只读来源：抬头链接要么不渲染，要么点了也不并排
    const link = wrapper.find('[data-testid="invoice-journey-link"]')
    if (link.exists()) await openJourney(wrapper)

    expect(wrapper.get('[data-testid="sheet-root"]').attributes('data-split')).toBe('false')
    expect(wrapper.find('[data-testid="split-focus"]').exists()).toBe(false)
    expect(host(wrapper).exists()).toBe(false)
    expect(routerPush).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')).toBeUndefined()
  })
})
