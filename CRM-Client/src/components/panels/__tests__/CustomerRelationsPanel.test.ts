import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CustomerRelationsPanel from '@/components/panels/CustomerRelationsPanel.vue'
import type { CustomerRelationResponse } from '@/api/customer'

const sampleRelation: CustomerRelationResponse = {
  id: 42,
  relation_type: 'GROUP_SUBSIDIARY',
  direction: 'SUBSIDIARY',
  remark: '华东大区主签约实体',
  created_time: '2026-12-01T10:00:00',
  updated_time: '2026-12-01T10:00:00',
  related_customer: {
    id: 'cust-sub-1',
    public_id: 'cust-sub-1',
    account_name: '华科智云上海有限公司',
    city: '上海',
    derived_status: 'ACTIVE',
    derived_status_label: '活跃',
    license_type: 'OFFICIAL',
    license_expiry_date: '2027-08-31',
    license_is_permanent: false,
    license_status: 'official',
    license_product_count: 0,
  },
}

describe('CustomerRelationsPanel', () => {
  it('shrinks to its header line when there are no relations and still offers 添加关联客户', async () => {
    const wrapper = mount(CustomerRelationsPanel, {
      props: { relations: [] },
    })
    expect(wrapper.get('[role="status"]').text()).toBe('还没有关联客户')
    expect(wrapper.find('.grp__body').exists()).toBe(false)

    const add = wrapper.findAll('button').find(button => button.text() === '添加关联客户')
    if (add === undefined) throw new Error('Expected the add button')
    await add.trigger('click')
    expect(wrapper.emitted('add')).toHaveLength(1)
  })

  it('renders relation row details, accessible action buttons, and emits events', async () => {
    const wrapper = mount(CustomerRelationsPanel, {
      props: { relations: [sampleRelation] },
    })

    expect(wrapper.get('h3').text()).toContain('关联客户')
    expect(wrapper.get('[data-testid="customer-relations-count"]').text()).toBe('1')
    expect(wrapper.text()).not.toContain('还没有关联客户')
    expect(wrapper.text()).toContain('子公司')
    expect(wrapper.text()).toContain('华科智云上海有限公司')
    expect(wrapper.text()).toContain('正式授权 · 到期 2027-08-31 · 上海')
    expect(wrapper.text()).toContain('备注：华东大区主签约实体')

    const nameLink = wrapper.findAll('button').find(button => button.text() === '华科智云上海有限公司')
    if (nameLink === undefined) throw new Error('Expected the customer name to be a link')
    await nameLink.trigger('click')
    expect(wrapper.emitted('view-customer')).toEqual([['cust-sub-1']])

    const editBtn = wrapper.get('button[aria-label="编辑与 华科智云上海有限公司 的关联备注"]')
    await editBtn.trigger('click')
    expect(wrapper.emitted('edit')?.[0]).toEqual([sampleRelation])

    const deleteBtn = wrapper.get('button[aria-label="解除与 华科智云上海有限公司 的关联"]')
    await deleteBtn.trigger('click')
    expect(wrapper.emitted('delete')?.[0]).toEqual([sampleRelation])
  })

  it('hides mutation actions and link button in read-only mode', () => {
    const wrapper = mount(CustomerRelationsPanel, {
      props: {
        relations: [sampleRelation],
        showAdd: false,
        canEdit: false,
        canDelete: false,
        canNavigate: false,
      },
    })

    expect(wrapper.text()).not.toContain('添加关联')
    expect(wrapper.text()).toContain('华科智云上海有限公司')
    expect(wrapper.findAll('button').some(button => button.text() === '华科智云上海有限公司')).toBe(false)
    expect(wrapper.find('button[aria-label*="编辑与"]').exists()).toBe(false)
    expect(wrapper.find('button[aria-label*="解除与"]').exists()).toBe(false)
  })
})
