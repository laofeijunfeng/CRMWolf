import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { h, nextTick } from 'vue'
import PaperList from '@/components/ui/detail-sheet/PaperList.vue'
import CustomerLicensesPane from '@/components/panels/CustomerLicensesPane.vue'
import type { CustomerDetailLicenseItem } from '@/utils/licenseStatus'

const licenseApplicationApi = vi.hoisted(() => ({ list: vi.fn(), exportDocument: vi.fn() }))
const downloadBlob = vi.hoisted(() => vi.fn())
vi.mock('@/api/licenseApplication', () => ({ default: licenseApplicationApi }))
vi.mock('@/utils/downloadBlob', () => ({ downloadBlob }))

vi.mock('@/components/ui/tooltip', () => ({
  Tooltip: { setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.content?.()]) },
  TooltipTrigger: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
  TooltipContent: { setup: (_, { slots }) => () => h('span', slots.default?.()) },
  TooltipProvider: { setup: (_, { slots }) => () => h('div', slots.default?.()) },
}))
vi.mock('@/composables/useMobileViewport', () => ({ useMobileViewport: () => false }))

const stubs = {
  CopyableText: { props: { value: String, label: String, mono: Boolean }, setup: (props) => () => h('button', { class: 'copyable', type: 'button' }, props.value) },
  FieldHelpTip: { setup: () => () => null },
}

describe('PaperList expansion', () => {
  it('renders the row-expand block only for the expanded row and marks that row aria-expanded', async () => {
    const wrapper = mount(PaperList, {
      props: {
        columns: [{ key: 'a', label: 'A', width: '1fr' }],
        items: [{ id: 'x' }, { id: 'y' }],
        interactive: true,
        expandedId: 'x',
      },
      slots: { row: () => h('span', 'row'), 'row-expand': ({ item }) => h('div', { class: 'expand' }, `expand ${item.id}`) },
    })
    expect(wrapper.findAll('.plist__expander')).toHaveLength(2)
    expect(wrapper.findAll('.expand')).toHaveLength(1)
    expect(wrapper.get('.expand').text()).toBe('expand x')
    expect(wrapper.get('[data-paper-row-id="x"]').attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('[data-paper-row-id="y"]').attributes('aria-expanded')).toBe('false')
    // 收起的那一块不可聚焦
    expect(wrapper.findAll('.plist__expander-inner')[1]?.attributes('inert')).toBe('true')

    await wrapper.setProps({ expandedId: 'y' })
    expect(wrapper.get('.expand').text()).toBe('expand y')
    wrapper.unmount()
  })

  it('renders no expander at all without the row-expand slot', () => {
    const wrapper = mount(PaperList, {
      props: { columns: [{ key: 'a', label: 'A', width: '1fr' }], items: [{ id: 'x' }] },
      slots: { row: () => h('span', 'row') },
    })
    expect(wrapper.find('.plist__expander').exists()).toBe(false)
    wrapper.unmount()
  })
})

const license = (overrides: Partial<CustomerDetailLicenseItem> = {}): CustomerDetailLicenseItem => ({
  product_public_id: 'prd_hifox',
  product_name: 'Hifox',
  license_type: 'OFFICIAL',
  license_is_permanent: false,
  expiry_date: '2099-11-01',
  authorized_users: 100,
  issued_on: '2026-11-03',
  product_is_active: true,
  ...overrides,
})

describe('CustomerLicensesPane', () => {
  it('expands a product row in place, reads the records once and keeps them when another row opens', async () => {
    licenseApplicationApi.list.mockReset().mockResolvedValue([
      { id: 1, product_public_id: 'prd_hifox', application_number: 'LIC-1', license_type: 'OFFICIAL', authorized_users: 100, expiry_date: null, is_permanent: true, status: 'ISSUED', deployment_name: '生产', contract_name: '合同 A' },
      { id: 2, product_public_id: 'prd_apifox', application_number: 'LIC-2', license_type: 'TRIAL', authorized_users: 1, expiry_date: '2027-01-01', is_permanent: false, status: 'DRAFT', deployment_name: null, contract_name: null },
    ])
    const wrapper = mount(CustomerLicensesPane, {
      props: { customerId: 'cus_1', licenses: [license(), license({ product_public_id: 'prd_apifox', product_name: 'Apifox' })], canCreateOpportunity: false, canEditCustomer: false, today: new Date('2026-12-20') },
      global: { stubs },
    })
    expect(wrapper.findAll('.plist__row')).toHaveLength(2)
    expect(wrapper.get('[data-paper-row-id="prd_hifox"]').text()).toContain('Hifox')
    expect(wrapper.get('[data-paper-row-id="prd_hifox"]').text()).toContain('有效')

    await wrapper.get('[data-paper-row-id="prd_hifox"]').trigger('click')
    await flushPromises()
    expect(licenseApplicationApi.list).toHaveBeenCalledTimes(1)
    const records = wrapper.get('[data-testid="customer-license-records-prd_hifox"]')
    expect(records.text()).toContain('申请记录 · Hifox')
    expect(records.text()).toContain('LIC-1')
    expect(records.text()).not.toContain('LIC-2')

    await wrapper.get('[data-paper-row-id="prd_apifox"]').trigger('click')
    await flushPromises()
    expect(licenseApplicationApi.list).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="customer-license-records-prd_hifox"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="customer-license-records-prd_apifox"]').text()).toContain('LIC-2')
    wrapper.unmount()
  })

  it('downloads an expanded issued license record with the unified naming format and customer fallback', async () => {
    const blob = new Blob(['docx'])
    downloadBlob.mockReset()
    licenseApplicationApi.exportDocument.mockReset().mockResolvedValue({ blob, contentDisposition: null })
    licenseApplicationApi.list.mockReset().mockResolvedValue([
      { id: 1, product_public_id: 'prd_hifox', application_number: 'LIC-1', license_type: 'OFFICIAL', authorized_users: 100, expiry_date: null, is_permanent: true, status: 'ISSUED', customer_name: null, deployment_name: '生产', contract_name: '合同 A' },
    ])
    const wrapper = mount(CustomerLicensesPane, {
      props: { customerId: 'cus_1', customerName: '星云/制造:科技*有限公司', licenses: [license()], canCreateOpportunity: false, canEditCustomer: false, today: new Date('2026-12-20') },
      global: { stubs },
    })

    await wrapper.get('[data-paper-row-id="prd_hifox"]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="下载 LIC-1"]').trigger('click')
    await flushPromises()

    expect(licenseApplicationApi.exportDocument).toHaveBeenCalledWith(1)
    expect(downloadBlob).toHaveBeenCalledWith(blob, expect.stringMatching(/^私有化部署License-星云制造科技有限公司_\d{8}\.docx$/))
    wrapper.unmount()
  })

  it('offers 发起续费 only for a renewable active product and edit-customer for an unspecified manual license', async () => {
    const wrapper = mount(CustomerLicensesPane, {
      props: {
        customerId: 'cus_1',
        canCreateOpportunity: true,
        canEditCustomer: true,
        today: new Date('2026-12-20'),
        licenses: [
          license(),
          license({ product_public_id: 'prd_perm', product_name: '永久', license_is_permanent: true, expiry_date: null }),
          license({ product_public_id: null, product_name: null }),
          license({ product_public_id: 'prd_stage', product_name: '在途', renewal_opportunity: { stage_name: '方案沟通' } as never }),
        ],
      },
      global: { stubs },
    })
    const row = (id: string) => wrapper.get(`[data-paper-row-id="${id}"]`)
    expect(row('prd_hifox').find('[aria-label="为 Hifox 发起续费"]').exists()).toBe(true)
    expect(row('prd_perm').find('[aria-label^="为"]').exists()).toBe(false)
    expect(row('prd_stage').find('[aria-label^="为"]').exists()).toBe(false)
    expect(row('prd_stage').text()).toContain('方案沟通')
    expect(row('unspecified').find('[aria-label="手工登记的授权，去编辑客户"]').exists()).toBe(true)

    await row('prd_hifox').get('[aria-label="为 Hifox 发起续费"]').trigger('click')
    expect(wrapper.emitted('renew')?.[0]?.[0]).toMatchObject({ product_public_id: 'prd_hifox' })
    // 行尾按钮不冒泡成「展开」
    expect(wrapper.emitted('row-click')).toBeUndefined()
    wrapper.unmount()
  })
})
