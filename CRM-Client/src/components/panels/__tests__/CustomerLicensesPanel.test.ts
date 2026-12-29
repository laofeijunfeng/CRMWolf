import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LicenseApplication } from '@/schemas/licenseApplication'
import CustomerLicensesPanel from '../CustomerLicensesPanel.vue'
import type { CustomerDetailLicenseItem } from '@/utils/licenseStatus'

const { list, exportDocument, downloadBlob } = vi.hoisted(() => ({
  list: vi.fn(),
  exportDocument: vi.fn(),
  downloadBlob: vi.fn(),
}))

vi.mock('@/api/licenseApplication', () => ({
  default: { list, exportDocument }
}))
vi.mock('@/utils/downloadBlob', () => ({
  downloadBlob
}))
const today = new Date('2026-12-16T12:00:00')

const item = (index: number, overrides: Partial<CustomerDetailLicenseItem> = {}): CustomerDetailLicenseItem => ({
  product_public_id: `prd_${index}`,
  product_name: index === 0 ? '数据平台' : index === 1 ? '云盘' : `产品${index}`,
  license_type: 'OFFICIAL',
  is_permanent: false,
  expiry_date: '2027-06-30',
  authorized_users: 50,
  issued_on: '2026-06-30',
  source: 'APPLICATION',
  application_count: 1,
  product_is_active: true,
  renewal_opportunity: null,
  ...overrides
})

const application = (id: number, productPublicId: string | null, overrides: Partial<LicenseApplication> = {}): LicenseApplication => ({
  id,
  team_id: 1,
  application_number: `LIC-2026-00${id}`,
  customer_id: 'cus_1',
  deployment_info_id: null,
  contract_id: null,
  opportunity_id: null,
  product_public_id: productPublicId,
  product_name: productPublicId,
  authorized_users: 10,
  expiry_date: '2027-06-30',
  is_permanent: false,
  enterprise_id: null,
  supported_modules: null,
  server_license_code: null,
  client_license_code: null,
  remark: null,
  license_code: null,
  status: 'ISSUED',
  approval_phase: 'approved',
  applicant_id: '1',
  approver_id: null,
  approved_time: null,
  approval_id: null,
  created_time: '2026-06-30T00:00:00Z',
  last_modified_time: '2026-06-30T00:00:00Z',
  customer_name: '客户',
  deployment_name: '生产环境',
  contract_name: null,
  license_type: 'OFFICIAL',
  ...overrides
}) as LicenseApplication

const mountPanel = (
  licenses: CustomerDetailLicenseItem[],
  canCreateOpportunity = true,
  customerName: string | null = '星云制造科技有限公司',
): VueWrapper =>
  mount(CustomerLicensesPanel, {
    props: {
      customerId: 'cus_1',
      customerName,
      licenses,
      canCreateOpportunity,
      canEditCustomer: true,
      today
    }
  })
const cards = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('[data-testid^="customer-license-card-"]').map((card) => (card.attributes('data-testid') ?? '').replace('customer-license-card-', ''))

describe('CustomerLicensesPanel layout', () => {
  it('lays one card full width, two cards half each and three cards a third each', () => {
    const single = mountPanel([item(0)])
    expect(single.find('.customer-licenses-board__tray').classes()).toContain('is-wide')
    expect(single.text()).toContain('授权人数')
    single.unmount()

    const pair = mountPanel([item(0), item(1)])
    expect(pair.find('.customer-licenses-board__tray').classes()).toContain('is-half')
    pair.unmount()

    const triple = mountPanel([item(0), item(1), item(2)])
    expect(triple.findAll('.customer-licenses-board__tray')).toHaveLength(1)
    expect(triple.find('.customer-licenses-board__tray').classes()).toContain('is-third')
  })

  it('fills three per row and lets the last lone card span the row', async () => {
    const wrapper = mountPanel([item(0), item(1), item(2), item(3)])
    await wrapper.get('[data-testid="customer-licenses-expand"]').trigger('click')
    const trays = wrapper.findAll('.customer-licenses-board__tray')
    expect(trays.map((tray) => tray.classes())).toEqual([expect.arrayContaining(['is-third']), expect.arrayContaining(['is-wide'])])
    wrapper.unmount()
  })
})

describe('CustomerLicensesPanel collapsing', () => {
  it('shows only the three most urgent cards and folds the rest into one line', async () => {
    const licenses = Array.from({ length: 10 }, (_, index) => item(index))
    licenses[0] = item(0, { expiry_date: '2026-12-11', authorized_users: 120 })
    licenses[1] = item(1, { expiry_date: '2027-01-05', authorized_users: 60 })
    licenses[2] = item(2, { license_type: 'TRIAL', expiry_date: '2027-01-11', authorized_users: 10 })
    licenses[3] = item(3, { expiry_date: '2027-03-31' })
    const wrapper = mountPanel(licenses)

    expect(cards(wrapper)).toEqual(['prd_0', 'prd_1', 'prd_2'])
    expect(wrapper.get('[data-testid="customer-licenses-rest"]').text()).toContain('其余 7 个授权正常 · 最早 2027-03-31 到期')
    expect(wrapper.get('[data-testid="customer-licenses-count"]').text()).toBe('10')

    await wrapper.get('[data-testid="customer-licenses-expand"]').trigger('click')
    expect(cards(wrapper)).toHaveLength(10)
    expect(wrapper.find('[data-testid="customer-licenses-rest"]').exists()).toBe(false)

    await wrapper.get('[data-testid="customer-licenses-collapse"]').trigger('click')
    expect(cards(wrapper)).toEqual(['prd_0', 'prd_1', 'prd_2'])
    wrapper.unmount()
  })

  it('calls out hidden licenses that still need attention', () => {
    // 后端已按紧急度排好序：需要关注的那条排在折起部分的最前面
    const licenses = [
      item(0, { expiry_date: '2026-12-10' }),
      item(1, { expiry_date: '2026-12-12' }),
      item(2, { expiry_date: '2026-12-14' }),
      item(3, { expiry_date: '2026-12-20' }),
      item(4, { expiry_date: '2028-01-01' })
    ]
    const wrapper = mountPanel(licenses)
    expect(wrapper.get('[data-testid="customer-licenses-rest"]').text()).toContain('其余 2 个中 1 个需要关注 · 最早 2026-12-20 到期')
    wrapper.unmount()
  })
})

describe('CustomerLicensesPanel records', () => {
  beforeEach(() => {
    list.mockReset()
    exportDocument.mockReset()
    downloadBlob.mockReset()
  })
  it('expands one product\'s records under its card and collapses them when another opens or it is clicked again', async () => {
    list.mockResolvedValue([
      application(3, 'prd_1'),
      application(2, 'prd_0'),
      application(1, 'prd_0', { status: 'REJECTED', expiry_date: '2026-11-30', contract_name: 'HT-2025-088' })
    ])
    const wrapper = mountPanel([item(0, { application_count: 2 }), item(1, { application_count: 1 })])

    expect(list).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="customer-license-records-toggle-prd_0"]').trigger('click')
    await flushPromises()
    expect(list).toHaveBeenCalledTimes(1)
    const first = wrapper.get('[data-testid="customer-license-records-prd_0"]')
    expect(first.text()).toContain('申请记录 · 数据平台')
    expect(first.findAll('[data-testid^="customer-license-record-"]').map((row) => row.attributes('data-testid'))).toEqual([
      'customer-license-record-2',
      'customer-license-record-1'
    ])
    expect(first.text()).toContain('HT-2025-088')
    expect(first.text()).toContain('生产环境')

    await wrapper.get('[data-testid="customer-license-records-toggle-prd_1"]').trigger('click')
    expect(wrapper.find('[data-testid="customer-license-records-prd_0"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-license-records-prd_1"]').text()).toContain('申请记录 · 云盘')

    await wrapper.get('[data-testid="customer-license-records-toggle-prd_1"]').trigger('click')
    expect(wrapper.find('[data-testid="customer-license-records-prd_1"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows an error state when the records cannot be loaded', async () => {
    list.mockRejectedValue(new Error('network'))
    const wrapper = mountPanel([item(0)])
    await wrapper.get('[data-testid="customer-license-records-toggle-prd_0"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="customer-license-records-prd_0"]').text()).toContain('重试')
    wrapper.unmount()
  })

  it('downloads an issued record with the unified customer filename instead of application number', async () => {
    const blob = new Blob(['docx'])
    const encoded = encodeURIComponent('私有化部署License-星云制造科技有限公司_20261229.docx')
    exportDocument.mockResolvedValue({
      blob,
      contentDisposition: `attachment; filename="License-_20261229.docx"; filename*=UTF-8''${encoded}`
    })
    list.mockResolvedValue([
      application(2, 'prd_0', { customer_name: '星云制造科技有限公司', status: 'ISSUED' }),
      application(1, 'prd_0', { customer_name: '星云制造科技有限公司', status: 'DRAFT' })
    ])
    const wrapper = mountPanel([item(0, { application_count: 2 })])

    await wrapper.get('[data-testid="customer-license-records-toggle-prd_0"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="下载 LIC-2026-001"]').exists()).toBe(false)

    await wrapper.get('[aria-label="下载 LIC-2026-002"]').trigger('click')
    await flushPromises()

    expect(exportDocument).toHaveBeenCalledWith(2)
    expect(downloadBlob).toHaveBeenCalledWith(blob, '私有化部署License-星云制造科技有限公司_20261229.docx')
    wrapper.unmount()
  })
})

describe('CustomerLicensesPanel renewal', () => {
  it('offers 发起续费 only for a licensed active product without an open renewal opportunity', async () => {
    const wrapper = mountPanel([
      item(0),
      item(1, { renewal_opportunity: { id: 'opp_1', name: '续费', stage_name: '签约中' } }),
      item(2, { license_type: null, expiry_date: null, authorized_users: null, issued_on: null, application_count: 0 })
    ])
    expect(wrapper.find('[data-testid="customer-license-renew-prd_0"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="customer-license-renew-prd_1"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-license-card-prd_1"]').text()).toContain('签约中')
    const unlicensed = wrapper.get('[data-testid="customer-license-card-prd_2"]')
    expect(unlicensed.text()).toContain('还没有授权')
    expect(unlicensed.text()).toContain('在业务旅程里申请')
    expect(wrapper.find('[data-testid="customer-license-renew-prd_2"]').exists()).toBe(false)

    await wrapper.get('[data-testid="customer-license-renew-prd_0"]').trigger('click')
    expect(wrapper.emitted('renew')?.[0]).toEqual([expect.objectContaining({ product_public_id: 'prd_0' })])
    wrapper.unmount()
  })

  it('does not offer 发起续费 on a permanent license', () => {
    const wrapper = mountPanel([item(0, { is_permanent: true, expiry_date: null })])
    expect(wrapper.find('[data-testid="customer-license-renew-prd_0"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-license-card-prd_0"]').text()).toContain('永久有效')
    wrapper.unmount()
  })

  it('hides 发起续费 when the user cannot create opportunities and points an unspecified manual license at the customer form', async () => {
    const wrapper = mountPanel([item(0), { ...item(9), product_public_id: null, product_name: null, source: 'MANUAL' }], false)
    expect(wrapper.find('[data-testid="customer-license-renew-prd_0"]').exists()).toBe(false)
    const unspecified = wrapper.get('[data-testid="customer-license-card-unspecified"]')
    expect(unspecified.text()).toContain('未指定产品')
    expect(unspecified.text()).toContain('手工登记的授权，没有填产品')
    await wrapper.get('[data-testid="customer-license-specify-product"]').trigger('click')
    expect(wrapper.emitted('edit-customer')).toHaveLength(1)
    wrapper.unmount()
  })
})
