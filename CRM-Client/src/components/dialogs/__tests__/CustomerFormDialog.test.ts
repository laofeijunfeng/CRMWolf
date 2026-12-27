import { defineComponent, h, nextTick, type VNode } from 'vue'
import { shallowMount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CustomerFormDialog from '../CustomerFormDialog.vue'
import FormErrorSummary from '@/components/crmwolf/FormErrorSummary.vue'
import customerApi, { type CustomerDetailResponse } from '@/api/customer'
import procurementApi from '@/api/procurement'
import { acquisitionSourceApi } from '@/api/acquisition-source'
import { customerCreateSchema, customerEditSchema, customerFormSchema } from '@/schemas/customer-form'
import type * as ConfirmDialogModule from '@/utils/confirmDialog'
import type * as CommandModule from '@/api/command'
import { getCommandStatus, pollCommandStatus, type CommandExecutionResponse } from '@/api/command'

const { confirmDiscardChanges } = vi.hoisted(() => ({
  confirmDiscardChanges: vi.fn<(kind?: 'close' | 'leave') => Promise<boolean>>(),
}))
const { toastSuccess, toastWarning } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastWarning: vi.fn<(title: string, options?: { description?: string }) => void>(),
}))
vi.mock('vue-sonner', () => ({ toast: { success: toastSuccess, error: vi.fn(), warning: toastWarning } }))
vi.mock('@/api/command', async (importOriginal) => ({
  ...(await importOriginal<typeof CommandModule>()),
  pollCommandStatus: vi.fn(),
  getCommandStatus: vi.fn(),
}))
vi.mock('vue-router', () => ({
  useRouter: (): { resolve: (to: unknown) => { href: string } } => ({
    resolve: (): { href: string } => ({ href: '/resolved' }),
  }),
}))
vi.mock('@/utils/confirmDialog', async (importOriginal) => {
  const actual = await importOriginal<typeof ConfirmDialogModule>()
  return { ...actual, confirmDiscardChanges }
})
vi.mock('@/api/product', () => ({
  default: {
    list: vi.fn().mockResolvedValue([
      {
        id: 'prd_crm',
        public_id: 'prd_crm',
        name: 'CRM',
        description: null,
        is_active: true,
        created_by: 'u',
        updated_by: null,
        created_time: '2026-01-01T00:00:00',
        updated_time: '2026-01-01T00:00:00',
        modules: [],
      },
    ]),
  },
}))
Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
  configurable: true,
  writable: true,
  value: vi.fn(),
})

const DialogSlotStub = defineComponent({
  inheritAttrs: false,
  setup(_, { slots }): () => VNode {
    return () => h('div', slots['default']?.())
  },
})
const DialogPartStub = defineComponent({
  inheritAttrs: false,
  setup(_, { attrs, slots }): () => VNode {
    return () => h('div', attrs, slots['default']?.())
  },
})
const IndustryHierarchySelectFieldStub = defineComponent({
  name: 'IndustryHierarchySelectField',
  inheritAttrs: false,
  props: {
    id: { type: String, required: true },
    modelValue: { type: String, default: '' },
    label: { type: String, default: '' },
    error: { type: String, default: '' },
    disabled: { type: Boolean, default: false },
    retainedIndustryInfo: { type: Object, default: null },
  },
  emits: ['update:modelValue'],
  setup(props): () => VNode {
    return () => {
      const retained = props.retainedIndustryInfo
      const retainedName = retained !== null && typeof retained === 'object' && 'name' in retained && typeof retained['name'] === 'string' ? retained['name'] : ''
      return h('div', [
        props.label === '' ? null : h('span', props.label),
        h('button', {
          id: props.id,
          type: 'button',
          role: 'combobox',
          disabled: props.disabled,
          'aria-invalid': props.error !== '' ? 'true' : 'false',
          'aria-describedby': props.error !== '' ? `${props.id}-error` : undefined,
        }, `${props.modelValue}${retainedName === '' ? '' : ` ${retainedName}`}`),
      ])
    }
  },
})

const InputFieldStub = defineComponent({
  name: 'InputField',
  inheritAttrs: false,
  props: {
    id: { type: String, required: true },
    modelValue: { type: [String, Number], default: '' },
    label: { type: String, default: '' },
    disabled: { type: Boolean, default: false },
    error: { type: String, default: '' },
  },
  emits: ['update:modelValue'],
  setup(props, { emit }): () => VNode {
    return () => h('div', [
      props.label === '' ? null : h('span', props.label),
      h('input', {
        id: props.id,
        value: String(props.modelValue ?? ''),
        disabled: props.disabled,
        'aria-invalid': props.error !== '' ? 'true' : 'false',
        onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
      }),
      props.error === '' ? null : h('p', { id: `${props.id}-error` }, props.error),
    ])
  },
})

const SelectFieldStub = defineComponent({
  name: 'SelectField',
  inheritAttrs: false,
  props: {
    id: { type: String, required: true },
    modelValue: { type: [String, Number], default: '' },
    label: { type: String, default: '' },
    options: { type: Array, default: () => [] },
    disabled: { type: Boolean, default: false },
    ariaLabel: { type: String, default: '' },
  },
  emits: ['update:modelValue'],
  setup(props, { emit }): () => VNode {
    return () => h('div', [
      props.label === '' ? null : h('span', props.label),
      h('button', {
        id: props.id,
        type: 'button',
        disabled: props.disabled,
        'aria-label': props.ariaLabel || undefined,
        onClick: () => {
          const options = props.options as { value?: string | number }[]
          emit('update:modelValue', options[1]?.value ?? options[0]?.value ?? '')
        },
      }, String(props.modelValue ?? '')),
    ])
  },
})

const DateFieldStub = defineComponent({
  name: 'DateField',
  inheritAttrs: false,
  props: {
    id: { type: String, required: true },
    label: { type: String, default: '' },
    modelValue: { type: Date, default: null },
    disabled: { type: Boolean, default: false },
  },
  emits: ['update:modelValue'],
  setup(props, { emit }): () => VNode {
    return () => h('div', [
      props.label === '' ? null : h('span', props.label),
      h('button', {
        id: props.id,
        type: 'button',
        disabled: props.disabled,
        onClick: () => emit('update:modelValue', new Date('2026-12-31T00:00:00')),
      }, props.modelValue === null ? '' : props.modelValue.toISOString()),
    ])
  },
})

const MoreInfoCollapsibleStub = defineComponent({
  name: 'MoreInfoCollapsible',
  inheritAttrs: false,
  props: { open: { type: Boolean, default: false } },
  emits: ['update:open'],
  setup(props, { emit, slots }): () => VNode {
    return () => h('div', {
      onClick: (event: MouseEvent) => {
        const target = event.target instanceof HTMLElement ? event.target : null
        if (target?.closest('#customer-more-info-trigger') !== null) emit('update:open', !props.open)
      },
    }, slots['default']?.())
  },
})
const customerDetail: CustomerDetailResponse = {
  id: 'customer-1',
  public_id: 'CUS-001',
  account_name: '测试客户',
  industry: null,
  city: '上海',
  address: '测试地址',
  company_scale: 'small',
  source: null,
  status: 1,
  owner_id: '1',
  source_lead_id: null,
  default_procurement_method_id: 1,
  loss_reason: null,
  return_reason: null,
  returned_time: null,
  creator_id: '1',
  created_time: '2026-09-04T00:00:00Z',
  last_modified_time: '2026-09-04T00:00:00Z',
  version: 3,
  license_expiry_date: null,
  license_is_permanent: false,
  license_authorized_users: null,
  license_type: null,
  contacts: [],
  product_public_id: 'prd_crm',
  product_name: 'CRM',
  products: [{ public_id: 'prd_crm', name: 'CRM' }],
}

/** CRM-298：客户唯一的手填授权行，表单里的授权块编辑的就是它。 */
const manualLicense = {
  source: 'MANUAL',
  license_type: 'OFFICIAL',
  is_permanent: false,
  expiry_date: '2027-01-01',
  authorized_users: 50,
  issued_on: null,
  application_count: 0,
  product_public_id: 'prd_crm',
  product_name: 'CRM',
}

describe('CustomerFormDialog edit initialization', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('uses the prefetched customer and avoids a second detail-loading transition', async () => {
    const getCustomerDetail = vi.spyOn(customerApi, 'getCustomerDetail')
      .mockRejectedValue(new Error('detail should not be requested when prefetched'))
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])

    const wrapper = shallowMount(CustomerFormDialog, {
      global: {
        stubs: {
          Dialog: DialogSlotStub,
          DialogContent: DialogSlotStub,
        },
      },
      props: {
        open: true,
        mode: 'edit',
        customerId: customerDetail.id,
        customer: customerDetail,
      },
    })
    await nextTick()

    expect(getCustomerDetail).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('retries loading customer details after the initial request fails', async () => {
    const getCustomerDetail = vi.spyOn(customerApi, 'getCustomerDetail')
      .mockRejectedValueOnce(new Error('initial load failed'))
      .mockResolvedValueOnce(customerDetail)
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])

    const wrapper = shallowMount(CustomerFormDialog, {
      global: {
        stubs: {
          Dialog: DialogSlotStub,
          DialogContent: DialogSlotStub,
        },
      },
      props: {
        open: true,
        mode: 'edit',
        customerId: customerDetail.id,
      },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as { retryCustomerDetail: () => void }
    vm.retryCustomerDetail()
    await flushPromises()

    expect(getCustomerDetail).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
})
  it('forwards detail industry_info to the retained industry selector', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const customer = { ...customerDetail, industry: 'legacy.industry', industry_info: { code: 'legacy.industry', name: '传统 / 已停用' } }
    const wrapper = shallowMount(CustomerFormDialog, {
      global: { stubs: { Dialog: DialogSlotStub, DialogContent: DialogSlotStub, FormCollapsibleSection: false, Collapsible: MoreInfoCollapsibleStub, CollapsibleTrigger: defineComponent({ template: '<slot />' }), CollapsibleContent: defineComponent({ template: '<div><slot /></div>' }), IndustryHierarchySelectField: IndustryHierarchySelectFieldStub } },
      props: { open: true, mode: 'edit', customerId: customer.id, customer },
    })
    await flushPromises()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await nextTick()
    expect(wrapper.get('#customer-industry').text()).toContain('传统 / 已停用')
    wrapper.unmount()
  })



describe('CustomerFormDialog product schema', () => {
  it('requires product_public_id on create, form, and edit schemas', () => {
    const missing = {
      account_name: '新客户',
      city: '上海',
      company_scale: '1-50人' as const,
      source_public_id: 'source-1',
      default_procurement_method_id: 1,
      contact_name: '张三',
      contact_mobile: '13800138000',
      contact_position: '经理',
      contact_gender: '男' as const,
    }
    expect(customerCreateSchema.safeParse(missing).success).toBe(false)
    expect(customerFormSchema.safeParse({
      account_name: '新客户',
      city: '上海',
      company_scale: '1-50人',
      source_public_id: 'source-1',
      default_procurement_method_id: 1,
    }).success).toBe(false)
    expect(customerEditSchema.safeParse({
      account_name: '新客户',
      city: '上海',
    }).success).toBe(false)
    expect(customerCreateSchema.safeParse({ ...missing, product_public_id: 'prd_crm' }).success).toBe(true)
  })

  it('accepts an empty authorized user count and rejects zero, decimals, and padded integers', () => {
    const base = {
      account_name: '新客户',
      city: '上海',
      company_scale: '1-50人' as const,
      source_public_id: 'source-1',
      product_public_id: 'prd_crm',
      default_procurement_method_id: 1,
      contact_name: '张三',
      contact_mobile: '13800138000',
      contact_position: '经理',
      contact_gender: '男' as const,
    }
    expect(customerCreateSchema.safeParse({ ...base, license_authorized_users: '50' }).success).toBe(true)
    expect(customerCreateSchema.safeParse({ ...base, license_authorized_users: '' }).success).toBe(true)
    for (const value of ['0', '1.5', '-1', '50.0', '050', '+50', '1e2']) {
      const result = customerCreateSchema.safeParse({ ...base, license_authorized_users: value })
      expect(result.success).toBe(false)
      if (!result.success) {
        expect(result.error.issues.some((issue) => issue.message === '请输入大于 0 的整数')).toBe(true)
      }
    }
  })
})
describe('CustomerFormDialog mode transitions', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('does not show stale contact validation errors after switching from create to edit', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])

    const wrapper = shallowMount(CustomerFormDialog, {
      global: {
        stubs: {
          Dialog: DialogSlotStub,
          DialogContent: DialogSlotStub,
        },
      },
      props: {
        open: true,
        mode: 'create',
      },
    })

    await nextTick()
    await (wrapper.vm as unknown as { setFieldError: (field: string, message: string) => void }).setFieldError('contact_gender', '请选择性别')
    await nextTick()
    const errorSummary = wrapper.findComponent(FormErrorSummary)
    expect(errorSummary.props('items')).toEqual(expect.arrayContaining([
      expect.objectContaining({ field: 'contact_gender', label: '性别', message: '请选择性别' }),
    ]))

    await wrapper.setProps({ open: false })
    await wrapper.setProps({
      open: true,
      mode: 'edit',
      customerId: customerDetail.id,
      customer: customerDetail,
    })
    await flushPromises()

    expect(errorSummary.props('items')).not.toEqual(expect.arrayContaining([
      expect.objectContaining({ field: 'contact_gender', label: '性别' }),
    ]))

    wrapper.unmount()
  })
  it('clears ordinary field errors when switching customers', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])

    const customerA = { ...customerDetail, id: 'customer-a' }
    const customerB = { ...customerDetail, id: 'customer-b', city: '北京' }
    const wrapper = shallowMount(CustomerFormDialog, {
      global: {
        stubs: {
          Dialog: DialogSlotStub,
          DialogContent: DialogSlotStub,
        },
      },
      props: { open: true, mode: 'edit', customerId: customerA.id, customer: customerA },
    })
    await flushPromises()

    interface FormState {
      setFieldError: (field: string, message: string) => void
      errors: Record<string, string | undefined>
      submitError: unknown
    }
    const formState = wrapper.vm as unknown as FormState
    formState.setFieldError('city', '请输入所在城市')
    formState.setFieldError('industry', '行业代码无效')
    formState.submitError = { kind: 'conflict', description: '旧客户冲突' }
    await nextTick()
    expect(formState.errors['city']).toBe('请输入所在城市')
    expect(formState.errors['industry']).toBe('行业代码无效')

    await wrapper.setProps({ customerId: customerB.id, customer: customerB })
    await flushPromises()

    expect(formState.errors['city']).toBeUndefined()
    expect(formState.errors['industry']).toBeUndefined()
    expect(formState.submitError).toBeNull()
    wrapper.unmount()
  })
  it('clears optional profile fields when switching to a customer without them', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])

    const customerA = {
      ...customerDetail,
      id: 'customer-a',
      company_scale: '1-50人',
      source_info: { public_id: 'source-a', name: '来源 A', is_active: true },
      default_procurement_method_id: 8,
    }
    const customerB = {
      ...customerDetail,
      id: 'customer-b',
      company_scale: null,
      source_info: null,
      default_procurement_method_id: null,
      product_public_id: null,
      product_name: null,
      products: [],
    }
    const wrapper = shallowMount(CustomerFormDialog, {
      global: { stubs: { Dialog: DialogSlotStub, DialogContent: DialogSlotStub } },
      props: { open: true, mode: 'edit', customerId: customerA.id, customer: customerA },
    })
    await flushPromises()
    const initialValues = (wrapper.vm as unknown as { values: Record<string, unknown> }).values
    expect(initialValues['product_public_id']).toBe('prd_crm')
    expect(initialValues['company_scale']).toBe('1-50人')
    expect(initialValues['source_public_id']).toBe('source-a')
    expect(initialValues['default_procurement_method_id']).toBe(8)
    await wrapper.setProps({ customerId: customerB.id, customer: customerB })
    await flushPromises()
    const switchedValues = (wrapper.vm as unknown as { values: Record<string, unknown> }).values
    expect(switchedValues['company_scale']).toBeUndefined()
    expect(switchedValues['source_public_id']).toBeUndefined()
    expect(switchedValues['product_public_id']).toBe('')
    expect(switchedValues['default_procurement_method_id']).toBeUndefined()
    wrapper.unmount()
  })
  it('allows editing another field when legacy profile fields are unset', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, city: '北京', version: 4 })
    const legacyCustomer = { ...customerDetail, company_scale: null, source_info: null, default_procurement_method_id: null }
    const wrapper = shallowMount(CustomerFormDialog, {
      global: { stubs: { Dialog: DialogSlotStub, DialogContent: DialogSlotStub } },
      props: { open: true, mode: 'edit', customerId: legacyCustomer.id, customer: legacyCustomer },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
    }
    vm.setValues({ city: '北京' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()

    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      city: '北京',
    })
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })
  it('preserves an unknown legacy company scale while saving another field', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, city: '北京', version: 4 })
    const legacyCustomer = { ...customerDetail, company_scale: 'small' }
    const wrapper = shallowMount(CustomerFormDialog, {
      global: { stubs: { Dialog: DialogSlotStub, DialogContent: DialogSlotStub } },
      props: { open: true, mode: 'edit', customerId: legacyCustomer.id, customer: legacyCustomer },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      values: Record<string, unknown>
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
    }
    expect(vm.values['company_scale']).toBe('small')
    vm.setValues({ city: '北京' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()

    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      city: '北京',
    })
    wrapper.unmount()
  })
})
 
describe('CustomerFormDialog progressive edit sections', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const dialogStubs = {
    Dialog: DialogSlotStub,
    DialogContent: DialogSlotStub,
    DialogFooter: DialogSlotStub,
    DialogHeader: DialogPartStub,
    DialogTitle: DialogPartStub,
    DialogDescription: DialogPartStub,
    FormCollapsibleSection: false,
    Collapsible: MoreInfoCollapsibleStub,
    CollapsibleTrigger: defineComponent({ template: '<slot />' }),
    CollapsibleContent: defineComponent({ template: '<div><slot /></div>' }),
    IndustryHierarchySelectField: IndustryHierarchySelectFieldStub,
    SelectField: SelectFieldStub,
    DateField: DateFieldStub,
    InputField: InputFieldStub,
    Button: defineComponent({ inheritAttrs: false, template: '<button v-bind="$attrs"><slot /></button>' }),
    Field: defineComponent({ setup(_, { slots }): () => VNode { return () => h('div', slots['default']?.({ value: undefined, handleChange: () => undefined })) } }),
  }
  const mountEdit = (customer: CustomerDetailResponse = { ...customerDetail, company_scale: '1-50人', source_info: { public_id: 'source-1', name: '来源', is_active: true } }): VueWrapper<InstanceType<typeof CustomerFormDialog>> => shallowMount(CustomerFormDialog, {
    global: { stubs: dialogStubs },
    props: {
      open: true,
      mode: 'edit',
      customerId: customer.id,
      customer,
    },
    attachTo: document.body,
  })
  const mountCreate = (): VueWrapper<InstanceType<typeof CustomerFormDialog>> => shallowMount(CustomerFormDialog, {
    global: { stubs: dialogStubs },
    props: { open: true, mode: 'create' },
    attachTo: document.body,
  })

  it('renders the more-information trigger collapsed in create and edit modes', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const createWrapper = mountCreate()
    const editWrapper = mountEdit()
    await flushPromises()
    expect(createWrapper.get('#customer-more-info-trigger').attributes('aria-expanded')).toBe('false')
    expect(createWrapper.get('#customer-more-info-trigger').attributes('aria-controls')).toBe('customer-more-info-content')
    expect(editWrapper.get('#customer-more-info-trigger').attributes('aria-expanded')).toBe('false')
    expect(editWrapper.get('#customer-more-info-trigger').attributes('aria-controls')).toBe('customer-more-info-content')
    createWrapper.unmount()
    editWrapper.unmount()
  })
  it('places create contact fields above the more-information trigger', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountCreate()
    await flushPromises()
    const contact = wrapper.get('#customer-contact-name').element
    const trigger = wrapper.get('#customer-more-info-trigger').element
    expect(Boolean(contact.compareDocumentPosition(trigger) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
    wrapper.unmount()
  })

  it('does not render contact fields in edit mode', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountEdit()
    await flushPromises()
    expect(wrapper.find('#customer-contact-name').exists()).toBe(false)
    expect(wrapper.find('#customer-more-info-trigger').exists()).toBe(true)
    wrapper.unmount()
  })

  it('keeps more-information layout classes on an inner wrapper', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountCreate()
    await flushPromises()
    const content = wrapper.get('#customer-more-info-content')
    expect(content.classes()).not.toContain('grid')
    expect(content.find('.grid').exists()).toBe(true)
    wrapper.unmount()
  })


  it('saves an industry-only edit through the ordinary dirty-diff update', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    vi.spyOn(customerApi, 'getIndustryHierarchy').mockResolvedValue({})
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, industry: 'finance.securities', version: 4 })
    const wrapper = mountEdit()
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      industryValue: string
      onSubmit: (event: Event) => Promise<void>
    }
    vm.industryValue = 'finance.securities'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()

    expect(updateCustomer).toHaveBeenCalledWith('customer-1', expect.objectContaining({
      expected_version: 3,
      industry: 'finance.securities',
    }))
    expect(updateCustomer.mock.calls[0]?.[1]).not.toHaveProperty('license_type')
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    expect(wrapper.emitted('success')).toHaveLength(1)
    expect(wrapper.emitted('refresh')).toBeUndefined()
  })


  it('treats null industry and empty industry baseline as unchanged', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountEdit({ ...customerDetail, industry: null })
    await flushPromises()
    const vm = wrapper.vm as unknown as { industryValue: string; industryBaseline: string | null; handleCancel: () => void }
    expect(vm.industryValue).toBe('')
    expect(vm.industryBaseline).toBe('')
    confirmDiscardChanges.mockClear()
    vm.handleCancel()
    await flushPromises()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('closes and emits success for a clean ordinary save', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
    const wrapper = mountEdit()
    await flushPromises()
    await (wrapper.vm as unknown as { onSubmit: (event: Event) => Promise<void> }).onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })

  it('saves dirty license values through the ordinary PUT and closes', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, account_name: '更新客户', license_type: 'TRIAL', license_expiry_date: '2026-12-31', version: 4 })
    const updateLicense = vi.spyOn(customerApi, 'updateCustomerLicenseSnapshot')
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseProductValue: string
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseTypeValue = 'TRIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.licenseProductValue = 'prd_crm'
    vm.setValues({ account_name: '更新客户' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateLicense).not.toHaveBeenCalled()
    // CRM-298：手填授权记在产品名下，所以新建的手填授权要带上产品
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      account_name: '更新客户',
      license_type: 'TRIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: false,
      license_product_public_id: 'prd_crm',
    })
    expect(wrapper.emitted('refresh')).toBeUndefined()
    expect(wrapper.emitted('success')).toHaveLength(1)
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

  it('saves an official permanent license with a null date and resets permanent when switching to trial', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, license_type: 'OFFICIAL', license_is_permanent: true, version: 4 })
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseIsPermanentValue: boolean
      licenseProductValue: string
      handleLicenseTypeChange: (value: string) => void
      handleLicensePermanentChange: (value: boolean) => void
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseProductValue = 'prd_crm'
    vm.handleLicenseTypeChange('OFFICIAL')
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.handleLicensePermanentChange(true)
    expect(vm.licenseExpiryDateValue).toBeNull()

    vm.handleLicenseTypeChange('TRIAL')
    expect(vm.licenseIsPermanentValue).toBe(false)

    vm.handleLicenseTypeChange('OFFICIAL')
    vm.handleLicensePermanentChange(true)
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: null,
      license_is_permanent: true,
      license_product_public_id: 'prd_crm',
    })
    wrapper.unmount()
  })

  it('rejects a permanent flag on a trial license', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseIsPermanentValue: boolean
      errors: Record<string, string | undefined>
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseTypeValue = 'TRIAL'
    vm.licenseIsPermanentValue = true
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).not.toHaveBeenCalled()
    expect(vm.errors['license_is_permanent']).toBe('试用授权必须填写到期日，不能设为永久。')
    wrapper.unmount()
  })

  it('expands more information before focusing the rendered industry control on error', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as { setFieldError: (field: string, message: string) => void; focusFirstError: () => Promise<void>; moreInfoOpen: boolean }
    vm.setFieldError('industry', '请选择行业')
    await nextTick()
    const industryControl = document.querySelector('#customer-industry')
    expect(industryControl).toBeInstanceOf(HTMLElement)
    if (!(industryControl instanceof HTMLElement)) throw new Error('industry control was not rendered')
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    await vm.focusFirstError()
    expect(vm.moreInfoOpen).toBe(true)
    expect(focus).toHaveBeenCalledWith({ preventScroll: true })
    expect(focus.mock.instances).toContain(industryControl)
    expect(wrapper.get('#customer-industry').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#customer-industry').attributes('aria-describedby')).toBe('customer-industry-error')
    wrapper.unmount()
  })

  it('tracks ordinary submit as the only writeSubmitting state', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountEdit()
    const vm = wrapper.vm as unknown as { writeSubmitting: boolean; submitting: boolean }
    await flushPromises()
    expect(vm.writeSubmitting).toBe(false)
    vm.submitting = true
    await nextTick()
    expect(vm.writeSubmitting).toBe(true)
    wrapper.unmount()
  })

  it('blocks save when license expiry is set without a type', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseExpiryDateValue: string | null
      onSubmit: (event: Event) => Promise<void>
      errors: Record<string, string | undefined>
    }
    vm.licenseExpiryDateValue = '2026-12-31'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).not.toHaveBeenCalled()
    expect(vm.errors['license_expiry_date']).toBe('授权到期日期不为空时必须选择授权类型')
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })

  it('blocks a changed hand-typed license that has no product', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseTypeValue = 'TRIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="customer-license-product-error"]').text()).toBe('手填授权需要选择产品')
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })

  it('lets an untouched legacy license without a product save other fields', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({ ...customerDetail, account_name: '更新客户', version: 4 })
    const wrapper = mountEdit({
      ...customerDetail,
      licenses: [{ ...manualLicense, license_type: 'TRIAL' as const, expiry_date: '2026-12-31', product_public_id: null, product_name: null }],
    })
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
    }
    vm.setValues({ account_name: '更新客户' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', { expected_version: 3, account_name: '更新客户' })
    wrapper.unmount()
  })

  it('counts authorized users in the more-information total', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      industryValue: string
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseAuthorizedUsersValue: string
    }
    vm.industryValue = 'internet'
    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2027-09-01'
    vm.licenseAuthorizedUsersValue = '50'
    await nextTick()
    expect(wrapper.text()).toContain('已填 4 项')
    expect(wrapper.text()).toContain('授权人数')
    wrapper.unmount()
  })

  it('saves a changed authorized user count without resending the license pair', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({
      ...customerDetail,
      company_scale: '1-50人',
      license_authorized_users: 80,
      version: 4,
    })
    const wrapper = mountEdit({
      ...customerDetail,
      company_scale: '1-50人',
      source_info: { public_id: 'source-1', name: '来源', is_active: true },
      license_authorized_users: 50,
      // CRM-298：表单里的授权块编辑的是手填授权行
      licenses: [manualLicense],
    })
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseAuthorizedUsersValue: string
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseAuthorizedUsersValue = '80'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      license_authorized_users: 80,
    })
    wrapper.unmount()
  })

  it('clears an authorized user count without changing the license pair', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockResolvedValue({
      ...customerDetail,
      company_scale: '1-50人',
      license_type: 'TRIAL',
      license_expiry_date: '2026-12-31',
      license_authorized_users: null,
      version: 4,
    })
    const wrapper = mountEdit({
      ...customerDetail,
      company_scale: '1-50人',
      source_info: { public_id: 'source-1', name: '来源', is_active: true },
      license_type: 'TRIAL',
      license_expiry_date: '2026-12-31',
      license_authorized_users: 50,
      licenses: [manualLicense],
    })
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseAuthorizedUsersValue: string
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseAuthorizedUsersValue = ''
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      license_authorized_users: null,
    })
    wrapper.unmount()
  })

  it.each(['0', '1.5', '-1'])('keeps the dialog open when authorized users is %s', async (value) => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
    const wrapper = mountEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseAuthorizedUsersValue: string
      onSubmit: (event: Event) => Promise<void>
      errors: Record<string, string | undefined>
    }
    vm.licenseAuthorizedUsersValue = value
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).not.toHaveBeenCalled()
    expect(vm.errors['license_authorized_users']).toBe('请输入大于 0 的整数')
    expect(wrapper.get('#customer-license-authorized-users-error').text()).toBe('请输入大于 0 的整数')
    expect(vm.licenseAuthorizedUsersValue).toBe(value)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })

  it('rejects an authorized user count without a license on create', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const createCustomer = vi.spyOn(customerApi, 'createCustomer').mockResolvedValue({
      operation_id: 'op_customer_1',
      status: 'SUCCEEDED',
      command_type: 'CUSTOMER_CREATE',
      resource: null,
      data: { ...customerDetail, id: 'customer-new', license_authorized_users: 50 },
      effects: [],
      next_actions: [],
      retryable: false,
      queryable: true,
      error: null,
      correlation_id: null,
      created_time: '2026-01-01T00:00:00Z',
      updated_time: '2026-01-01T00:00:00Z',
      completed_time: null,
    })
    const wrapper = mountCreate()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      licenseAuthorizedUsersValue: string
      errors: Record<string, string | undefined>
      onSubmit: (event: Event) => Promise<void>
    }
    vm.setValues({
      account_name: '新客户',
      city: '瑞安',
      company_scale: '1-50人',
      source_public_id: 'source-1',
      product_public_id: 'prd_crm',
      default_procurement_method_id: 1,
      contact_name: '张三',
      contact_mobile: '13800138000',
      contact_position: '经理',
      contact_gender: '男',
    })
    vm.licenseAuthorizedUsersValue = '50'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    // CRM-298：授权人数依附于手填授权，只填人数没有可记录的对象
    expect(createCustomer).not.toHaveBeenCalled()
    expect(vm.errors['license_authorized_users']).toBe('手填授权需要先填写授权类型和到期日')
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })


  describe('CustomerFormDialog · create outcome the page could not see', () => {
    const fillCreateForm = async (wrapper: VueWrapper<InstanceType<typeof CustomerFormDialog>>): Promise<void> => {
      await flushPromises()
      const vm = wrapper.vm as unknown as {
        setValues: (values: Record<string, unknown>) => void
        onSubmit: (event: Event) => Promise<void>
      }
      vm.setValues({
        account_name: '新客户',
        city: '瑞安',
      company_scale: '1-50人',
        source_public_id: 'source-1',
        product_public_id: 'prd_crm',
        default_procurement_method_id: 1,
        contact_name: '张三',
        contact_mobile: '13800000000',
        contact_position: '经理',
        contact_gender: '男',
      })
      await vm.onSubmit(new Event('submit'))
      await flushPromises()
    }

    const stubOptions = (): void => {
      vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
      vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    }

    const networkError = (): Error & { code: string } => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' })
    const created = (overrides: Partial<CommandExecutionResponse> = {}): CommandExecutionResponse => ({
      operation_id: 'op_lost', status: 'SUCCEEDED', command_type: 'CUSTOMER_CREATE', resource: null,
      data: { ...customerDetail, id: 'customer-new' }, effects: [], next_actions: [], retryable: false, queryable: true,
      error: null, correlation_id: null, created_time: '2026-01-01T00:00:00Z', updated_time: '2026-01-01T00:00:00Z',
      ...overrides,
    })

    it('reads the first result by its operation after a lost response and never creates twice', async () => {
      stubOptions()
      const createCustomer = vi.spyOn(customerApi, 'createCustomer').mockRejectedValueOnce(networkError())
      vi.mocked(pollCommandStatus).mockResolvedValueOnce(created())
      const wrapper = mountCreate()

      await fillCreateForm(wrapper)

      const operationId = vi.mocked(createCustomer).mock.calls[0]?.[1]?.operationId
      expect(operationId).toMatch(/^op_/)
      expect(pollCommandStatus).toHaveBeenCalledWith(operationId, expect.anything())
      expect(createCustomer).toHaveBeenCalledTimes(1)
      expect(wrapper.emitted('success')?.[0]?.[0]).toMatchObject({
        entityType: 'customer', entityId: 'customer-new', operation: 'create', outcome: 'success',
      })
      wrapper.unmount()
    })

    it('keeps the form and the same operation while the outcome stays unknown', async () => {
      stubOptions()
      const createCustomer = vi.spyOn(customerApi, 'createCustomer')
        .mockRejectedValueOnce(networkError())
        .mockResolvedValue(created())
      vi.mocked(pollCommandStatus).mockResolvedValueOnce(created({ status: 'PENDING', data: null }))
      const wrapper = mountCreate()

      await fillCreateForm(wrapper)

      expect(toastWarning).toHaveBeenCalledTimes(1)
    expect(toastWarning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(toastWarning.mock.calls[0]?.[1]?.description).toContain('新建客户')
      expect(wrapper.emitted('success')).toBeUndefined()
      expect(wrapper.emitted('update:open')).toBeUndefined()
      // The next submit carries the same operation, so the server answers from its record instead of writing again.
      await fillCreateForm(wrapper)
      const operations = vi.mocked(createCustomer).mock.calls.map(call => call[1]?.operationId)
      expect(operations).toHaveLength(2)
      expect(operations[1]).toBe(operations[0])
      wrapper.unmount()
    })

  it('stays unknown and keeps the operation when the earlier result cannot be read just now', async () => {
    stubOptions()
    const reused = Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true as const,
      response: { status: 409, data: { detail: { operation_id: 'op_lost', message: '幂等键已用于其他请求' } } },
    })
    const createCustomer = vi.spyOn(customerApi, 'createCustomer')
      .mockRejectedValueOnce(reused)
      .mockResolvedValueOnce(created())
    vi.mocked(getCommandStatus).mockRejectedValueOnce(new Error('Network Error'))
    vi.mocked(pollCommandStatus).mockResolvedValue(created())
    const wrapper = mountCreate()

    await fillCreateForm(wrapper)

    // A refused submit is never reported as this attempt's success; the next one carries the same operation.
    expect(toastWarning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(wrapper.emitted('success')).toBeUndefined()
    await fillCreateForm(wrapper)
    const operations = createCustomer.mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    wrapper.unmount()
  })

  it('keeps the operation when the server definitely refuses the create', async () => {
    stubOptions()
    const refused = Object.assign(new Error('Request failed with status code 400'), {
      isAxiosError: true as const, response: { status: 400, data: { detail: '客户名称已存在' } },
    })
    const createCustomer = vi.spyOn(customerApi, 'createCustomer')
      .mockRejectedValueOnce(refused)
      .mockResolvedValue(created())
    const wrapper = mountCreate()

    await fillCreateForm(wrapper)
    expect(wrapper.emitted('success')).toBeUndefined()

    // Nothing landed under the operation, so the retry under it is a fresh attempt.
    await fillCreateForm(wrapper)
    const operations = createCustomer.mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })

  it('says the earlier submit already created a customer and keeps this edit unsaved', async () => {
    stubOptions()
    const reused = Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true as const,
      response: { status: 409, data: { detail: { operation_id: 'op_lost', message: '幂等键已用于其他请求' } } },
    })
    const createCustomer = vi.spyOn(customerApi, 'createCustomer')
      .mockRejectedValueOnce(reused)
      .mockResolvedValueOnce(created())
    vi.mocked(getCommandStatus).mockResolvedValueOnce(created())
    const wrapper = mountCreate()

    await fillCreateForm(wrapper)

    // The server refused this content and named the record the operation already wrote; that record is
    // spelled out and this edit is neither reported as created nor written under the same operation.
    expect(getCommandStatus).toHaveBeenCalledWith('op_lost')
    expect(toastWarning.mock.calls[0]?.[0]).toBe('上次提交已经创建，这次修改的内容没有保存')
    expect(wrapper.emitted('success')).toBeUndefined()
    await fillCreateForm(wrapper)
    const operations = createCustomer.mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).not.toBe(operations[0])
    wrapper.unmount()
  })
  })

})
describe('CustomerFormDialog recovery and close guards', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const mountRecoveryEdit = (customer: CustomerDetailResponse = { ...customerDetail, company_scale: '1-50人', source_info: { public_id: 'source-1', name: '来源', is_active: true } }): VueWrapper<InstanceType<typeof CustomerFormDialog>> => shallowMount(CustomerFormDialog, {
    global: {
      stubs: {
        Dialog: DialogSlotStub,
        DialogContent: DialogSlotStub,
        DialogFooter: DialogSlotStub,
        FormCollapsibleSection: false,
        Collapsible: MoreInfoCollapsibleStub,
        CollapsibleTrigger: defineComponent({ template: '<slot />' }),
        CollapsibleContent: defineComponent({ template: '<div><slot /></div>' }),
        Field: defineComponent({ setup(_, { slots }): () => VNode { return () => h('div', slots['default']?.({ value: undefined, handleChange: () => undefined })) } }),
        IndustryHierarchySelectField: IndustryHierarchySelectFieldStub,
        SelectField: SelectFieldStub,
        DateField: DateFieldStub,
        InputField: InputFieldStub,
        Button: defineComponent({ inheritAttrs: false, template: '<button v-bind="$attrs"><slot /></button>' }),
      },
    },
    props: { open: true, mode: 'edit', customerId: customer.id, customer },
  })
    it('disables only industry after hierarchy loading failure and retries successfully', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const getHierarchy = vi.spyOn(customerApi, 'getIndustryHierarchy')
      .mockRejectedValueOnce(new Error('hierarchy failed'))
      .mockResolvedValueOnce({ manufacturing: { name: '制造业', children: [] } })
    const wrapper = mountRecoveryEdit()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await flushPromises()
    expect(wrapper.get('#customer-industry').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#customer-industry').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#customer-account-name').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-city').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-company-scale').attributes('disabled')).toBe('false')
    expect(wrapper.get('#customer-source').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-procurement-method').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-address').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-more-info-trigger').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-license-type').attributes('disabled')).toBe('false')
    expect(wrapper.get('#customer-license-expiry-date').attributes('disabled')).toBeUndefined()
    await wrapper.findAll('button').find((button) => button.text() === '重试')?.trigger('click')
    await flushPromises()
    expect(getHierarchy).toHaveBeenCalledTimes(2)
    expect(wrapper.get('#customer-industry').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#customer-industry').attributes('aria-invalid')).toBe('false')
    wrapper.unmount()
  })

  it('keeps entered values and the dialog open after ordinary PUT failure', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    vi.spyOn(customerApi, 'updateCustomer').mockRejectedValue(new Error('update failed'))
    const wrapper = mountRecoveryEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      values: Record<string, unknown>
      onSubmit: (event: Event) => Promise<void>
    }
    vm.setValues({ account_name: '当前输入' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(vm.values['account_name']).toBe('当前输入')
    expect(wrapper.props('open')).toBe(true)
    wrapper.unmount()
  })
  it('keeps entered license values, dialog open, and error after ordinary PUT failure', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockRejectedValue(new Error('update failed'))
    const updateLicense = vi.spyOn(customerApi, 'updateCustomerLicenseSnapshot')
    const wrapper = mountRecoveryEdit()
    await flushPromises()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseProductValue: string
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.licenseProductValue = 'prd_crm'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()

    expect(updateLicense).not.toHaveBeenCalled()
    expect(updateCustomer).toHaveBeenCalledWith('customer-1', {
      expected_version: 3,
      license_type: 'OFFICIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: false,
      license_product_public_id: 'prd_crm',
    })
    expect(wrapper.props('open')).toBe(true)
    expect(wrapper.get('#customer-license-type').attributes('modelvalue')).toBe('OFFICIAL')
    expect(vm.licenseExpiryDateValue).toBe('2026-12-31')
    expect(wrapper.find('[role="alert"]').text()).toContain('请重试')
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })
  it('offers recovery, applies latest values, and retries with refreshed version while preserving input', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const latest = { ...customerDetail, license_type: 'TRIAL' as const, license_expiry_date: '2027-01-01', version: 11 }
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce({ ...latest, license_type: 'OFFICIAL' as const, license_expiry_date: '2026-12-31', version: 12 })
    const updateLicense = vi.spyOn(customerApi, 'updateCustomerLicenseSnapshot')
    const getDetail = vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(latest)
    const wrapper = mountRecoveryEdit({ ...customerDetail, version: 10 })
    await flushPromises()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseProductValue: string
      onSubmit: (event: Event) => Promise<void>
      loadedVersion: number | null
    }
    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.licenseProductValue = 'prd_crm'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(wrapper.text()).toContain('其他人可能已经修改了该对象')
    expect(wrapper.findAll('button').find((button) => button.text() === '使用最新数据')).toBeDefined()

    await wrapper.findAll('button').find((button) => button.text() === '使用最新数据')?.trigger('click')
    await flushPromises()
    expect(getDetail).toHaveBeenCalled()
    expect(vm.licenseTypeValue).toBe('TRIAL')
    expect(vm.licenseExpiryDateValue).toBe('2027-01-01')
    expect(vm.loadedVersion).toBe(11)

    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.licenseProductValue = 'prd_crm'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '保留当前输入并继续编辑')?.trigger('click')
    await flushPromises()
    expect(vm.licenseTypeValue).toBe('OFFICIAL')
    expect(vm.licenseExpiryDateValue).toBe('2026-12-31')
    expect(vm.licenseProductValue).toBe('prd_crm')
    expect(vm.loadedVersion).toBe(11)
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateLicense).not.toHaveBeenCalled()
    expect(updateCustomer).toHaveBeenLastCalledWith('customer-1', {
      expected_version: 11,
      license_type: 'OFFICIAL',
      license_expiry_date: '2026-12-31',
      license_is_permanent: false,
      license_product_public_id: 'prd_crm',
    })
    wrapper.unmount()
  })
  it('refreshes retained industry details when preserving input after a conflict', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const initial = {
      ...customerDetail,
      industry: 'legacy.industry',
      industry_info: { code: 'legacy.industry', name: '旧行业 / 已停用' },
      version: 10,
    }
    const latest = {
      ...initial,
      industry_info: { code: 'legacy.industry', name: '新行业 / 已停用' },
      version: 11,
    }
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
      .mockRejectedValueOnce({ response: { status: 409 } })
    const updateLicense = vi.spyOn(customerApi, 'updateCustomerLicenseSnapshot')
    const getDetail = vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(latest)
    const wrapper = mountRecoveryEdit(initial)
    await flushPromises()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      licenseProductValue: string
      onSubmit: (event: Event) => Promise<void>
    }
    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    vm.licenseProductValue = 'prd_crm'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '保留当前输入并继续编辑')?.trigger('click')
    await flushPromises()

    expect(updateLicense).not.toHaveBeenCalled()
    expect(updateCustomer).toHaveBeenCalledTimes(1)
    expect(getDetail).toHaveBeenCalledTimes(1)
    expect(wrapper.get('#customer-industry').text()).toContain('新行业 / 已停用')
    wrapper.unmount()
  })

  it('preserves dirty more-information values across a 409 recovery', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    vi.spyOn(customerApi, 'updateCustomer').mockRejectedValue({ response: { status: 409 } })
    vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue({
      ...customerDetail,
      version: 11,
      city: '深圳',
      status: 0,
      industry: 'finance_securities',
      license_type: 'TRIAL',
      license_expiry_date: '2027-01-01',
    })
    const wrapper = mountRecoveryEdit({ ...customerDetail, version: 10, status: 0 })
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      industryValue: string
      licenseTypeValue: 'TRIAL' | 'OFFICIAL' | null
      licenseExpiryDateValue: string | null
      onSubmit: (event: Event) => Promise<void>
    }
    vm.setValues({ account_name: '当前输入' })
    vm.industryValue = 'internet_saas'
    vm.licenseTypeValue = 'OFFICIAL'
    vm.licenseExpiryDateValue = '2026-12-31'
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '保留当前输入并继续编辑')?.trigger('click')
    await flushPromises()
    expect(vm.industryValue).toBe('internet_saas')
    expect(vm.licenseTypeValue).toBe('OFFICIAL')
    expect(vm.licenseExpiryDateValue).toBe('2026-12-31')
    wrapper.unmount()
  })


  it('keeps ordinary profile dirty state after preserving input through a conflict', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer').mockRejectedValueOnce({ response: { status: 409 } })
    const latest = { ...customerDetail, account_name: '其他人修改', version: 11 }
    const getDetail = vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(latest)
    const wrapper = mountRecoveryEdit({ ...customerDetail, company_scale: '1-50人', source_info: { public_id: 'source-1', name: '来源', is_active: true }, version: 10 })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
      handleCancel: () => void
    }
    vm.setValues({ account_name: '当前输入' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalled()
    await wrapper.findAll('button').find((button) => button.text() === '保留当前输入并继续编辑')?.trigger('click')
    await flushPromises()
    expect(getDetail).toHaveBeenCalledTimes(1)

    confirmDiscardChanges.mockClear().mockResolvedValue(false)
    vm.handleCancel()
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    wrapper.unmount()
  })
  it('merges an untouched industry from latest data when preserving ordinary input', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const updateCustomer = vi.spyOn(customerApi, 'updateCustomer')
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce({ ...customerDetail, account_name: '当前输入', industry: 'finance.securities', version: 12 })
    const latest = { ...customerDetail, account_name: '其他人修改', city: '深圳', industry: 'finance.securities', version: 11 }
    const getDetail = vi.spyOn(customerApi, 'getCustomerDetail').mockResolvedValue(latest)
    const wrapper = mountRecoveryEdit({ ...customerDetail, industry: 'internet.enterprise', version: 10 })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      values: Record<string, unknown>
      industryValue: string
      setValues: (values: Record<string, unknown>) => void
      onSubmit: (event: Event) => Promise<void>
      refreshConflict: (preserveInput: boolean) => Promise<void>
    }
    vm.setValues({ account_name: '当前输入' })
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledTimes(1)
    expect(updateCustomer).toHaveBeenLastCalledWith('customer-1', {
      expected_version: 10,
      account_name: '当前输入',
    })
    await vm.refreshConflict(true)
    await flushPromises()
    expect(vm.values['city']).toBe('深圳')
    expect(vm.industryValue).toBe('finance.securities')
    expect(vm.values['account_name']).toBe('当前输入')
    await vm.onSubmit(new Event('submit'))
    await flushPromises()
    expect(updateCustomer).toHaveBeenCalledTimes(2)
    expect(updateCustomer.mock.calls[1]?.[1]).toEqual({
      expected_version: 11,
      account_name: '当前输入',
    })

    expect(getDetail).toHaveBeenCalledTimes(1)
    expect(updateCustomer).toHaveBeenLastCalledWith('customer-1', {
      expected_version: 11,
      account_name: '当前输入',
    })
    wrapper.unmount()
  })
      it('shows the explicit authorization side-effect warning', async () => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountRecoveryEdit()
    await flushPromises()
    await wrapper.get('#customer-more-info-trigger').trigger('click')
    await nextTick()
    expect(wrapper.text()).toContain('手填的授权记在这个产品名下，不创建 License 申请、不发起审批，也不修改正式 License 记录。')
    wrapper.unmount()
  })

    it.each([
    ['ordinary profile', (vm: { setValues: (values: Record<string, unknown>) => void; licenseTypeValue: string | null }): void => { vm.setValues({ account_name: '已修改' }) }],
    ['inline license', (vm: { setValues: (values: Record<string, unknown>) => void; licenseTypeValue: string | null }): void => { vm.licenseTypeValue = 'TRIAL' }],
  ])('invokes discard guard for %s dirty close attempts', async (_label, dirty) => {
    vi.spyOn(procurementApi, 'getProcurementMethodOptions').mockResolvedValue([])
    vi.spyOn(acquisitionSourceApi, 'listOptions').mockResolvedValue([])
    const wrapper = mountRecoveryEdit()
    await flushPromises()
    const vm = wrapper.vm as unknown as { setValues: (values: Record<string, unknown>) => void; licenseTypeValue: string | null; handleCancel: () => void }
    dirty(vm)
    confirmDiscardChanges.mockClear().mockResolvedValue(true)
    vm.handleCancel()
    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect(wrapper.emitted('update:open')).toBeUndefined()
    await flushPromises()
    expect(wrapper.emitted('update:open')).toContainEqual([false])
    wrapper.unmount()
  })

})
