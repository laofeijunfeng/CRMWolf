import { mount, type VueWrapper } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CustomerLicenseCell from '../CustomerLicenseCell.vue'
import type { CustomerLicenseItem } from '@/utils/licenseStatus'

const today = new Date('2026-12-16T12:00:00')

const item = (overrides: Partial<CustomerLicenseItem>): CustomerLicenseItem => ({
  license_type: 'OFFICIAL',
  is_permanent: false,
  expiry_date: '2027-06-30',
  product_name: '数据平台',
  authorized_users: 50,
  application_count: 0,
  ...overrides
})

const lines = (wrapper: VueWrapper): string[] =>
  wrapper.findAll('.customer-license-cell__line, .customer-license-cell__rest').map((node) =>
    node.element.children.length > 0
      ? Array.from(node.element.children, (child) => child.textContent?.trim() ?? '').join(' ')
      : (node.text().trim() ?? '')
  )

describe('CustomerLicenseCell', () => {
  it('shows the most urgent product first with its countdown right-aligned and colored', () => {
    const wrapper = mount(CustomerLicenseCell, {
      props: {
        today,
        licenses: [
          item({ license_type: 'TRIAL', expiry_date: '2026-12-28', authorized_users: 10, product_public_id: 'a', product_name: '协同办公' }),
          item({ is_permanent: true, expiry_date: null, product_public_id: 'b', product_name: '数据平台' })
        ]
      }
    })
    expect(lines(wrapper)).toEqual(['协同办公 试用 剩 12 天', '数据平台 正式 永久'])
    expect(wrapper.findAll('.customer-license-cell__value')[0]?.attributes('data-tone')).toBe('warning')
    expect(wrapper.findAll('.customer-license-cell__value')[1]?.attributes('data-tone')).toBe('neutral')
  })

  it('writes the user count as the second line when there is exactly one product', () => {
    const wrapper = mount(CustomerLicenseCell, { props: { today, licenses: [item({ authorized_users: 40 })] } })
    expect(lines(wrapper)).toEqual(['数据平台 正式 2027-06-30', '40 人'])
  })

  it('summarizes the rest in one sentence from three products on', () => {
    const licenses = Array.from({ length: 10 }, (_, index) =>
      item({ product_public_id: `p${index}`, product_name: `产品${index}`, expiry_date: '2027-06-30' })
    )
    licenses[0] = item({ product_public_id: 'p0', product_name: '数据平台', expiry_date: '2026-12-11' })
    licenses[1] = item({ license_type: 'TRIAL', product_public_id: 'p1', product_name: '云盘', expiry_date: '2027-01-05' })
    const wrapper = mount(CustomerLicenseCell, { props: { today, licenses } })
    expect(lines(wrapper)).toEqual(['数据平台 正式 已过期 5 天', '其余 9 个，最早 剩 20 天'])
  })

  it('writes 未授权 and a dash when nothing is licensed', () => {
    const wrapper = mount(CustomerLicenseCell, {
      props: { today, licenses: [item({ license_type: null, expiry_date: null, authorized_users: null })] }
    })
    expect(lines(wrapper)).toEqual(['未授权', '—'])
    const empty = mount(CustomerLicenseCell, { props: { today, licenses: [] } })
    expect(lines(empty)).toEqual(['未授权', '—'])
  })
})
