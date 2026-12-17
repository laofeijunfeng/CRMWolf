import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import CustomerRelationDialog from '@/components/dialogs/CustomerRelationDialog.vue'
import customerApi, {
  type CustomerDetailResponse,
  type CustomerRelationResponse,
  type RelatedCustomerSummary,
} from '@/api/customer'
import { usePermissionStore } from '@/stores/permissions'

vi.mock('@/api/customer', () => ({
  default: {
    searchRelationCandidates: vi.fn(),
    createCustomerRelation: vi.fn(),
    updateCustomerRelation: vi.fn(),
  },
}))

vi.mock('vue-sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}))

const mockCurrentCustomer = {
  id: 'cust-a',
  account_name: '原签约科技有限公司',
  city: '杭州',
  product_public_id: 'prod-1',
  industry: '互联网/软件',
} as unknown as CustomerDetailResponse
const mockCandidate: RelatedCustomerSummary = {
  id: 'cust-b',
  public_id: 'cust-b',
  account_name: '新签约智云有限公司',
  city: '上海',
  derived_status: 'ACTIVE',
  derived_status_label: '活跃',
  license_type: 'OFFICIAL',
  license_expiry_date: '2027-12-31',
  license_is_permanent: false,
  license_status: 'official',
  license_product_count: 0,
}

const mockCreatedRelation: CustomerRelationResponse = {
  id: 101,
  relation_type: 'ENTITY_CHANGE',
  direction: 'NEW_ENTITY',
  remark: '2026年主体切换',
  created_time: '2026-12-03T12:00:00',
  updated_time: '2026-12-03T12:00:00',
  related_customer: mockCandidate,
}

const DialogStub = {
  name: 'Dialog',
  props: ['open'],
  template: '<div v-if="open" data-test="dialog-root"><slot /></div>',
}

const CustomerFormDialogStub = {
  name: 'CustomerFormDialog',
  props: ['open', 'mode', 'elevated', 'prefill'],
  emits: ['update:open', 'success'],
  template: '<div v-if="open" data-test="nested-customer-form" />',
}

function mountDialog(
  props: Record<string, unknown>,
  permissions: string[] = ['customer:create'],
): VueWrapper {
  const pinia = createPinia()
  setActivePinia(pinia)
  const permissionStore = usePermissionStore()
  vi.spyOn(permissionStore, 'hasPermission').mockImplementation(
    (code: string): boolean => permissions.includes(code),
  )

  return mount(CustomerRelationDialog, {
    props: {
      open: true,
      customerId: 'cust-a',
      currentCustomer: mockCurrentCustomer,
      ...props,
    },
    global: {
      plugins: [pinia],
      stubs: {
        Dialog: DialogStub,
        DialogContent: { template: '<div><slot /></div>' },
        DialogHeader: { template: '<div><slot /></div>' },
        DialogTitle: { template: '<h2><slot /></h2>' },
        DialogDescription: { template: '<p><slot /></p>' },
        DialogFooter: { template: '<div><slot /></div>' },
        CustomerFormDialog: CustomerFormDialogStub,
      },
    },
  })
}

describe('CustomerRelationDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(customerApi.searchRelationCandidates).mockResolvedValue([mockCandidate])
    vi.mocked(customerApi.createCustomerRelation).mockResolvedValue(mockCreatedRelation)
    vi.mocked(customerApi.updateCustomerRelation).mockResolvedValue(mockCreatedRelation)
  })

  it('creates a relation with selected direction, candidate, and remark', async () => {
    const wrapper = mountDialog({})
    await flushPromises()

    expect(customerApi.searchRelationCandidates).toHaveBeenCalledWith('cust-a', { limit: 20 })

    const newEntityRadio = wrapper.findAll('button[role="radio"]').find(btn => btn.text().includes('新签约主体'))
    expect(newEntityRadio).toBeDefined()
    if (newEntityRadio) await newEntityRadio.trigger('click')

    const searchInput = wrapper.get('#relation-customer-search')
    await searchInput.trigger('focus')
    await wrapper.get('.customer-relation-dropdown__item').trigger('click')

    expect(wrapper.text()).toContain('当前客户（原签约科技有限公司）将显示：新签约主体 · 新签约智云有限公司')
    expect(wrapper.text()).toContain('对方客户（新签约智云有限公司）将自动显示：原签约主体 · 原签约科技有限公司')

    await wrapper.get('#relation-remark').setValue('2026年主体切换')
    const submitBtn = wrapper.findAll('button').find(btn => btn.text() === '确认关联')
    expect(submitBtn).toBeDefined()
    if (submitBtn) await submitBtn.trigger('click')
    await flushPromises()

    expect(customerApi.createCustomerRelation).toHaveBeenCalledWith('cust-a', {
      related_customer_id: 'cust-b',
      direction: 'NEW_ENTITY',
      remark: '2026年主体切换',
    })
    expect(wrapper.emitted('success')?.[0]).toEqual([mockCreatedRelation])
  })

  it('gates 新建客户并关联 on customer:create and prefills entity-change fields', async () => {
    const withoutPerm = mountDialog({}, [])
    await flushPromises()
    await withoutPerm.get('#relation-customer-search').trigger('focus')
    expect(withoutPerm.text()).not.toContain('新建客户并关联')

    const withPerm = mountDialog({}, ['customer:create'])
    await flushPromises()

    const newEntityRadio = withPerm.findAll('button[role="radio"]').find(btn => btn.text().includes('新签约主体'))
    expect(newEntityRadio).toBeDefined()
    if (newEntityRadio) await newEntityRadio.trigger('click')

    const searchInput = withPerm.get('#relation-customer-search')
    await searchInput.trigger('focus')
    await searchInput.setValue('未来新主体')

    const createBtn = withPerm.findAll('button').find(btn => btn.text().includes('新建客户并关联'))
    expect(createBtn).toBeDefined()
    if (createBtn) await createBtn.trigger('click')

    const nestedForm = withPerm.findComponent(CustomerFormDialogStub)
    expect(nestedForm.props('open')).toBe(true)
    expect(nestedForm.props('elevated')).toBe(true)
    expect(nestedForm.props('prefill')).toEqual({
      account_name: '未来新主体',
      city: '杭州',
      product_public_id: 'prod-1',
      industry: '互联网/软件',
    })
  })

  it('updates remark in edit mode', async () => {
    const wrapper = mountDialog({ relation: mockCreatedRelation })
    await flushPromises()

    expect(wrapper.text()).toContain('编辑关联备注')
    await wrapper.get('#relation-remark').setValue('更新后的备注')
    const saveBtn = wrapper.findAll('button').find(btn => btn.text() === '保存备注')
    expect(saveBtn).toBeDefined()
    if (saveBtn) await saveBtn.trigger('click')
    await flushPromises()

    expect(customerApi.updateCustomerRelation).toHaveBeenCalledWith('cust-a', 101, {
      remark: '更新后的备注',
    })
    expect(wrapper.emitted('success')?.[0]).toEqual([mockCreatedRelation])
  })

  it('sends q query parameter when searching relation candidates', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = mountDialog({})
      await flushPromises()
      vi.mocked(customerApi.searchRelationCandidates).mockClear()

      const searchInput = wrapper.get('#relation-customer-search')
      await searchInput.setValue(' 华米 ')
      await vi.advanceTimersByTimeAsync(250)
      await flushPromises()

      expect(customerApi.searchRelationCandidates).toHaveBeenCalledWith('cust-a', {
        q: '华米',
        limit: 20,
      })
    } finally {
      vi.useRealTimers()
    }
  })
})
