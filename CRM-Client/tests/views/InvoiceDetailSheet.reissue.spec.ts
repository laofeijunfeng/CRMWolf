/**
 * 发票详情（电脑端）的重开与冲红：默认只露最新、当前有效的那次重开，更早的原地展开；
 * 发票号码写当前有效的那张；原蓝字发票作废后灰显、不能下载。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, type VNode } from 'vue'
import type { InvoiceApplicationResponse, InvoiceReissueApplicationResponse } from '@/api/invoice'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
const invoiceApi = vi.hoisted(() => ({ getInvoiceApplication: vi.fn() }))
vi.mock('@/api/invoice', async (importOriginal) => ({
  ...await importOriginal<Record<string, unknown>>(),
  default: invoiceApi,
}))
const files = vi.hoisted(() => ({
  createInvoiceFileObjectUrl: vi.fn(),
  createInvoiceRedOffsetFileObjectUrl: vi.fn(),
  createInvoiceReissueFileObjectUrl: vi.fn(),
  downloadInvoiceFile: vi.fn(),
  downloadInvoiceRedOffsetFile: vi.fn(),
  downloadInvoiceReissueFile: vi.fn(),
}))
vi.mock('@/api/fileUpload', async (importOriginal) => ({
  ...await importOriginal<Record<string, unknown>>(),
  ...files,
}))
vi.mock('@/stores/permissions', () => ({
  usePermissionStore: () => ({ hasAnyPermission: () => true, hasPermission: () => true }),
}))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ userInfo: { id: 'u-1' } }) }))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/business-journey/DealJourneyDetailHost.vue', () => ({ default: { name: 'DealJourneyDetailHost', render: () => null } }))
vi.mock('@/components/ApprovalProcessGeneric.vue', () => ({
  default: defineComponent({
    name: 'ApprovalProcessGeneric',
    props: { entityType: { type: String, default: '' }, entityId: { type: [String, Number], default: '' } },
    setup: (props, { expose }) => {
      expose({ status: 'APPROVED' })
      return () => h('div', { 'data-testid': 'approval', 'data-entity': `${props.entityType}:${props.entityId}` })
    },
  }),
}))

import InvoiceDetailSheet from '@/components/panels/InvoiceDetailSheet.vue'

const surfaceStub = defineComponent({
  name: 'DetailSheetSurface',
  setup: (_, { slots }) => (): VNode => h('section', slots.default?.()),
})

const reissue = (ordinal: number, overrides: Partial<InvoiceReissueApplicationResponse> = {}): InvoiceReissueApplicationResponse => ({
  id: ordinal,
  application_number: `INVR-${ordinal}`,
  original_invoice_application_id: 18,
  applicant_id: 'u-2',
  applicant_name: '周远',
  reason: `第 ${ordinal} 次更正`,
  status: 'COMPLETED',
  approval_phase: 'approved',
  invoice_title_type: 'COMPANY',
  invoice_title_text: '北京星衡云智科技有限公司',
  invoice_taxpayer_id: '91110108MA02B7N19X',
  invoice_bank_name: null,
  invoice_bank_account: null,
  invoice_address: null,
  invoice_phone: null,
  invoice_amount: '360000.00',
  invoice_type: 'VAT_SPECIAL',
  red_invoice_file_path: `invoices/red-${ordinal}.pdf`,
  red_invoice_number: `RED-00${ordinal}`,
  red_issued_time: `2026-1${ordinal}-02T10:00:00`,
  new_invoice_file_path: `invoices/new-${ordinal}.pdf`,
  new_invoice_number: `NEW-00${ordinal}`,
  new_issued_time: `2026-1${ordinal}-02T10:00:00`,
  completed_time: `2026-1${ordinal}-02T10:00:00`,
  created_time: `2026-1${ordinal}-01T10:00:00`,
  last_modified_time: `2026-1${ordinal}-02T10:00:00`,
  ...overrides,
} as InvoiceReissueApplicationResponse)

const invoice = (overrides: Partial<InvoiceApplicationResponse> = {}): InvoiceApplicationResponse => ({
  id: 18,
  application_number: 'INV-2026-0412',
  customer_id: 'cus_1',
  contract_id: 7,
  opportunity_id: null,
  payment_plan_id: 9,
  invoice_title_id: 4,
  invoice_type: 'VAT_SPECIAL',
  invoice_amount: '360000.00',
  payment_record_id: null,
  status: 'ISSUED',
  approval_phase: 'approved',
  applicant_id: 'u-2',
  applicant_name: '周远',
  reviewer_id: 'u-3',
  reviewer_name: '赵敏',
  review_comment: null,
  reviewed_time: '2026-10-18T11:08:00',
  invoice_title_type: 'COMPANY',
  invoice_title_text: '星衡智能科技有限公司',
  invoice_taxpayer_id: '91110108MA01X9K82L',
  invoice_bank_name: '招商银行北京中关村支行',
  invoice_bank_account: '110948210910801',
  invoice_address: '北京市海淀区中关村软件园二期 9 号楼',
  invoice_phone: '010-82914400',
  invoice_number: 'BLUE-001',
  invoice_file_path: 'invoices/original.pdf',
  issued_time: '2026-10-18T11:08:00',
  created_time: '2026-10-16T10:00:00',
  last_modified_time: '2026-10-18T11:08:00',
  customer_name: '星衡智能科技有限公司',
  contract_name: '星衡年度授权合同',
  opportunity_name: null,
  payment_plan_stage_name: '首付款',
  red_offsets: [],
  reissue_applications: [],
  reissue_status: 'NONE',
  invoice_effective_status: 'EFFECTIVE',
  ...overrides,
} as unknown as InvoiceApplicationResponse)

const mounted: VueWrapper[] = []
const open = async (data: InvoiceApplicationResponse): Promise<VueWrapper> => {
  invoiceApi.getInvoiceApplication.mockResolvedValue(data)
  const wrapper = mount(InvoiceDetailSheet, {
    props: { visible: true, invoiceId: 18 },
    global: { stubs: { DetailSheetSurface: surfaceStub, FilePreviewDialog: true, Dialog: true } },
  })
  mounted.push(wrapper)
  await flushPromises()
  return wrapper
}
/** 卡片标题，不带后面的数量和状态徽标 */
const titles = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('.grp__title > span:not(.grp__icon)').map((title) => title.text().split(' ·')[0] ?? '')
const cell = (wrapper: VueWrapper, label: string): string =>
  wrapper.findAll('.strip__cell').map((item) => item.text()).find((text) => text.startsWith(label)) ?? ''
const entries = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('[data-testid="invoice-reissue-entry"]').map((entry) => entry.get('.rec__name').text())
const buttonLabels = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('button').map((item) => item.attributes('aria-label') ?? item.text())

describe('InvoiceDetailSheet reissue and red offset (desktop)', () => {
  beforeEach(() => {
    // jsdom 没有这个方法；抽屉关闭时会用它释放预览地址
    window.URL.revokeObjectURL = vi.fn()
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === '(min-width: 1280px)', media: query, onchange: null,
      addListener: vi.fn(), removeListener: vi.fn(),
      addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
    }))
    for (const create of [files.createInvoiceFileObjectUrl, files.createInvoiceReissueFileObjectUrl, files.createInvoiceRedOffsetFileObjectUrl]) {
      create.mockResolvedValue('blob:file')
    }
  })

  afterEach(async () => {
    while (mounted.length > 0) mounted.pop()?.unmount()
    await flushPromises()
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('an ordinary issued invoice shows only its own facts and both file buttons', async () => {
    const wrapper = await open(invoice())
    expect(titles(wrapper)).toEqual(['发票文件', '开票信息', '审批进度', '档案'])
    expect(cell(wrapper, '发票号码')).toBe('发票号码BLUE-001')
    expect(buttonLabels(wrapper)).toEqual(expect.arrayContaining(['预览INV-2026-0412.pdf', '下载INV-2026-0412.pdf', '复制全部开票信息']))
    for (const foreign of ['商品明细', '关联金额', '星衡年度授权合同', '回款阶段']) expect(wrapper.text()).not.toContain(foreign)
    const billing = wrapper.findAll('section.grp').find((section) => section.text().startsWith('开票信息'))
    expect(billing?.findAll('.fields__label').map((label) => label.text()))
      .toEqual(['抬头', '抬头类型', '纳税人识别号', '电话', '开户银行', '银行账号', '地址'])
  })

  it('reissued twice: the valid one is open and numbered everywhere, the earlier one is folded, the original cannot be downloaded', async () => {
    const wrapper = await open(invoice({
      reissue_applications: [reissue(1), reissue(2)],
      reissue_status: 'REISSUED',
      invoice_effective_status: 'REISSUED',
      current_invoice_number: 'NEW-002',
    } as Partial<InvoiceApplicationResponse>))

    expect(titles(wrapper)).toEqual(['重开记录', '发票重开审批进度', '原发票文件', '原开票信息', '审批进度', '档案'])
    expect(entries(wrapper)).toEqual(['第 2 次 · 当前有效'])
    expect(cell(wrapper, '发票号码')).toBe('发票号码NEW-002当前有效')
    expect(buttonLabels(wrapper)).toEqual(expect.arrayContaining(['下载新发票-第2次.pdf', '下载红字发票-第2次.pdf', '不能下载']))
    expect(wrapper.text()).toContain('原蓝字发票已红冲，不能下载')
    expect(buttonLabels(wrapper)).not.toContain('下载原蓝字发票.pdf')

    await wrapper.get('[data-testid="detail-more-bar"]').trigger('click')
    expect(entries(wrapper)).toEqual(['第 2 次 · 当前有效', '第 1 次 · 已被下一次红冲'])

    await wrapper.get('[aria-label="下载新发票-第2次.pdf"]').trigger('click')
    await flushPromises()
    expect(files.downloadInvoiceReissueFile.mock.calls[0]?.slice(0, 2)).toEqual([2, 'new'])
  })

  it('a reissue in progress is open together with the one still valid, and offers 完成重开 on its own row', async () => {
    const wrapper = await open(invoice({
      reissue_applications: [
        reissue(1),
        reissue(2, {
          status: 'APPROVED',
          red_invoice_file_path: null,
          new_invoice_file_path: null,
          red_invoice_number: null,
          new_invoice_number: null,
          completed_time: null,
        }),
      ],
      reissue_status: 'REISSUE_PENDING',
      invoice_effective_status: 'REISSUED',
      current_invoice_number: 'NEW-001',
    } as Partial<InvoiceApplicationResponse>))

    expect(entries(wrapper)).toEqual(['第 2 次 · 重开处理中', '第 1 次 · 当前有效'])
    expect(wrapper.find('[data-testid="detail-more-bar"]').exists()).toBe(false)
    expect(cell(wrapper, '发票号码')).toContain('NEW-001')
    const pending = wrapper.findAll('[data-testid="invoice-reissue-entry"]')[0]
    expect(pending?.findAll('button').some((item) => item.text() === '完成重开')).toBe(true)
  })

  it('red offset by hand: the red invoice is on top and the original is blocked', async () => {
    const wrapper = await open(invoice({
      invoice_effective_status: 'RED_OFFSET',
      red_offsets: [{
        id: 3,
        invoice_application_id: 18,
        source_type: 'MANUAL',
        reissue_application_id: null,
        red_invoice_file_path: 'invoices/red-offset-3.pdf',
        red_invoice_number: 'RED-3',
        reason: '客户退订',
        created_by: 'u-3',
        created_by_name: '赵敏',
        red_offset_time: '2026-10-19T09:00:00',
        created_time: '2026-10-19T09:00:00',
        last_modified_time: '2026-10-19T09:00:00',
      }],
    } as Partial<InvoiceApplicationResponse>))

    expect(titles(wrapper)[0]).toBe('冲红记录')
    expect(wrapper.get('[data-testid="invoice-red-offset-entry"]').text()).toContain('客户退订')
    expect(buttonLabels(wrapper)).toEqual(expect.arrayContaining(['下载冲红记录-3-红字发票.pdf', '不能下载']))
  })
})
