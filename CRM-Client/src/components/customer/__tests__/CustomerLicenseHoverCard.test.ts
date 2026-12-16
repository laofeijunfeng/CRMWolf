import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { h, type Component } from 'vue'
import CustomerLicenseCell from '../CustomerLicenseCell.vue'
import CustomerLicenseHoverCard from '../CustomerLicenseHoverCard.vue'
import type { CustomerLicenseItem } from '@/utils/licenseStatus'

const today = new Date('2026-12-16T12:00:00')

const item = (index: number, overrides: Partial<CustomerLicenseItem> = {}): CustomerLicenseItem => ({
  product_public_id: `prd_${index}`,
  product_name: index === 0 ? '协同办公' : index === 1 ? '数据平台' : `产品${index}`,
  license_type: 'OFFICIAL',
  is_permanent: false,
  expiry_date: '2027-06-30',
  authorized_users: 50,
  issued_on: '2026-06-30',
  application_count: 0,
  ...overrides
})

const mounted: VueWrapper[] = []
afterEach(() => {
  mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  document.body.innerHTML = ''
})

describe('CustomerLicenseHoverCard', () => {
  it('wraps the ledger cell in a focusable trigger that does not bubble clicks to the row', async () => {
    const wrapper = mount(CustomerLicenseHoverCard, {
      props: { customerName: '云启', licenses: [item(0)], today },
      slots: { trigger: (): Component => h(CustomerLicenseCell, { licenses: [item(0)], today }) },
      attachTo: document.body
    })
    mounted.push(wrapper)
    const trigger = wrapper.get('[data-testid="customer-license-hover-trigger"]')
    expect(trigger.element.tagName).toBe('BUTTON')
    expect(trigger.find('[data-testid="customer-license-cell"]').exists()).toBe(true)
    const rowClick = vi.fn()
    ;(wrapper.element as HTMLElement).parentElement?.addEventListener('click', rowClick)
    await trigger.trigger('click')
    expect(rowClick).not.toHaveBeenCalled()
  })

  it('lists at most three products, states how many are folded and opens the customer detail on view-all', async () => {
    const licenses = Array.from({ length: 10 }, (_, index) => item(index))
    licenses[0] = item(0, { license_type: 'TRIAL', expiry_date: '2026-12-28', authorized_users: 10 })
    const wrapper = mount(CustomerLicenseHoverCard, {
      props: { customerName: '蓝湖科技', licenses, today },
      attachTo: document.body
    })
    mounted.push(wrapper)
    const vm = wrapper.vm as unknown as { open: boolean }
    vm.open = true
    await flushPromises()

    const body = document.body.textContent ?? ''
    expect(body).toContain('共 10 个产品')
    expect(body).toContain('只列最紧急的 3 个 · 其余 7 个授权正常')
    expect(body).toContain('查看全部 10 个')
    expect(document.body.querySelectorAll('[data-testid^="customer-license-hover-row-"]')).toHaveLength(3)
    expect(body).toContain('剩 12 天')

    const viewAll = Array.from(document.body.querySelectorAll('button')).find((button) => (button.textContent ?? '').includes('查看全部 10 个'))
    expect(viewAll).toBeDefined()
    viewAll?.click()
    await flushPromises()
    expect(wrapper.emitted('view-all')).toHaveLength(1)
    expect(vm.open).toBe(false)
  })
})
