import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, type Component, type VNode } from 'vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import { LicenseType, OpportunityStatus, PurchaseType, type Opportunity } from '@/api/opportunity'
import type { ProductModuleResponse, ProductResponse } from '@/schemas/product'
import { formatLocalDate } from '@/utils/format'

const customerApi = vi.hoisted(() => ({
  getCustomers: vi.fn(),
  getCustomerDetail: vi.fn(),
  getCustomerTradeParties: vi.fn(),
}))

const procurementApi = vi.hoisted(() => ({
  getProcurementMethodOptions: vi.fn(),
}))

const productApi = vi.hoisted(() => ({
  list: vi.fn(),
}))

const opportunityApi = vi.hoisted(() => ({
  createOpportunity: vi.fn(),
  updateOpportunity: vi.fn(),
}))

vi.mock('@/api/customer', () => ({ default: customerApi }))
vi.mock('@/api/procurement', () => ({ default: procurementApi }))
vi.mock('@/api/product', () => ({ default: productApi }))
vi.mock('@/api/opportunity', () => ({
  opportunityApi,
  LicenseType: { SUBSCRIPTION: 'SUBSCRIPTION', PERPETUAL: 'PERPETUAL' },
  PurchaseType: { NEW: 'NEW', RENEWAL: 'RENEWAL', EXPANSION: 'EXPANSION' },
  OpportunityStatus: { FOLLOW_UP: 0, WON: 1, LOST: 2 },
}))
vi.mock('@/stores/user', () => ({ useUserStore: (): { userInfo: { id: number; name: string } } => ({ userInfo: { id: 9, name: '当前销售' } }) }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

function passthrough(name: string): Component {
  return defineComponent({
    name,
    setup(_, { slots }): () => VNode {
      return () => h('div', slots['default']?.())
    },
  })
}

vi.mock('@/components/ui/dialog', () => ({
  Dialog: defineComponent({
    name: 'UiDialog',
    props: { open: Boolean },
    emits: ['update:open'],
    setup(props, { slots }): () => VNode | null {
      return () => props.open ? h('section', { role: 'dialog' }, slots['default']?.()) : null
    },
  }),
  DialogContent: passthrough('UiDialogContent'),
  DialogHeader: passthrough('UiDialogHeader'),
  DialogTitle: passthrough('UiDialogTitle'),
  DialogDescription: passthrough('UiDialogDescription'),
  DialogFooter: passthrough('UiDialogFooter'),
}))

vi.mock('@/components/ui/button', () => ({
  Button: defineComponent({
    name: 'UiButton',
    props: {
      type: { type: String, default: 'button' },
    },
    setup(props, { slots }): () => VNode {
      return () => h('button', { type: props.type ?? 'button' }, slots['default']?.())
    },
  }),
}))

vi.mock('@/components/crmwolf', () => {
  const field = (name: string): Component => defineComponent({
    name,
    inheritAttrs: false,
    props: {
      modelValue: { type: [String, Number, Object, Date], default: '' },
      options: { type: Array, default: () => [] },
      id: { type: String, default: '' },
      readonly: { type: Boolean, default: false },
      controlClass: { type: String, default: '' },
    },
    emits: ['update:modelValue'],
    setup(props, { emit, attrs, slots }): () => VNode {
      const normalizedValue = props.modelValue instanceof Date
        ? formatLocalDate(props.modelValue)
        : String(props.modelValue ?? '')
      return () => h('div', { 'data-field-id': props.id, 'data-control-class': props.controlClass }, [
        slots['label-action']?.(),
        h('input', {
          ...attrs,
          id: props.id,
          readonly: props.readonly,
          value: normalizedValue,
          onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
        }),
      ])
    },
  })

  return {
    DateField: field('DateField'),
    InputField: field('InputField'),
    SearchableSelectField: field('SearchableSelectField'),
    SelectField: field('SelectField'),
    FieldHelpTip: defineComponent({
      name: 'FieldHelpTip',
      setup(_, { slots }): () => VNode {
        return () => h('span', { 'data-field-help': '' }, slots['default']?.())
      },
    }),
    SegmentedChoiceControl: defineComponent({
      name: 'SegmentedChoiceControl',
      props: {
        modelValue: { type: String, default: '' },
        options: { type: Array, default: () => [] },
      },
      emits: ['update:modelValue'],
      setup(props, { emit }): () => VNode {
        return () => h('div', { 'data-testid': 'selected-product', 'data-value': props.modelValue },
          (props.options as { value: string; label: string }[]).map(option => h('button', {
            type: 'button',
            onClick: () => emit('update:modelValue', option.value),
          }, option.label)),
        )
      },
    }),
    MultiSelect: defineComponent({
      name: 'MultiSelect',
      props: {
        modelValue: { type: Array, default: () => [] },
        options: { type: Array, default: () => [] },
      },
      emits: ['update:modelValue'],
      setup(props): () => VNode {
        return () => h('div', { 'data-testid': 'selected-modules' }, (props.modelValue as string[]).join(','))
      },
    }),
  }
})

const productModule = (publicId: string, name: string, isActive = true): ProductModuleResponse => ({
  id: publicId,
  public_id: publicId,
  name,
  description: null,
  module_role: 'BASE',
  is_active: isActive,
  sort_order: 0,
  created_by: 'u',
  updated_by: null,
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
})

const productResponse = (publicId: string, name: string, modules: ProductModuleResponse[], isActive = true): ProductResponse => ({
  id: publicId,
  public_id: publicId,
  name,
  description: null,
  is_active: isActive,
  created_by: 'u',
  updated_by: null,
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
  modules,
})

const copySourceFixture = (overrides: Partial<Opportunity> = {}): Opportunity => ({
  id: 'opp_99',
  public_id: 'opp_99',
  opportunity_number: 'OPP-099',
  opportunity_name: '星辰科技 CRM 增购',
  customer_id: 'cus_42',
  customer_name: '星辰科技',
  procurement_method_id: 7,
  product_public_id: 'prd_crm',
  product_name: 'CRM',
  product_module_public_ids: ['prm_crm_base', 'prm_crm_bi'],
  product_modules: [
    { public_id: 'prm_crm_base', name: '基础版', module_role: 'BASE' },
    { public_id: 'prm_crm_bi', name: 'BI 报表', module_role: 'ADD_ON' },
  ],
  total_amount: 180000,
  user_count: 50,
  unit_price: 3600,
  license_type: LicenseType.SUBSCRIPTION,
  subscription_years: 2,
  purchase_type: PurchaseType.EXPANSION,
  decision_maker_count: null,
  expected_closing_date: '2025-01-15',
  procurement_stage_id: null,
  win_probability: 100,
  owner_id: '9',
  creator_id: '9',
  status: OpportunityStatus.WON,
  approval_phase: 'approved',
  created_time: '2025-01-01T00:00:00.000Z',
  updated_time: '2025-01-01T00:00:00.000Z',
  version: 1,
  ...overrides,
})

describe('OpportunityFormDialog copy mode', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-08-01T10:00:00.000Z'))
    vi.clearAllMocks()
    customerApi.getCustomers.mockResolvedValue({ items: [{ id: 'cus_42', account_name: '星辰科技' }] })
    customerApi.getCustomerTradeParties.mockResolvedValue([])
    procurementApi.getProcurementMethodOptions.mockResolvedValue([{ id: 7, name: '直接采购', description: null }])
    productApi.list.mockResolvedValue([
      productResponse('prd_crm', 'CRM', [
        productModule('prm_crm_base', '基础版', true),
        productModule('prm_crm_bi', 'BI 报表', true),
      ], true),
    ])
    opportunityApi.createOpportunity.mockResolvedValue({ id: 'opp_new' })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('prefills fields from copySource, resets expected_closing_date to +30d, and creates a new opportunity on submit', async () => {
    const wrapper = mount(OpportunityFormDialog, {
      props: {
        open: true,
        copySource: copySourceFixture(),
      },
    })

    await flushPromises()
    await nextTick()

    expect(wrapper.get('[data-testid="opportunity-copy-source-banner"]').text()).toContain('星辰科技 CRM 增购（opp_99）')
    expect(wrapper.get('[data-testid="opportunity-copy-source-banner"]').text()).toContain('历史进度/审批/合同/回款不带入')
    expect(wrapper.find('[data-testid="opportunity-copy-disabled-catalog-alert"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="copy-expected-closing-date-hint"]').text()).toContain('已重置为 30 天后')

    const expectedDate = formatLocalDate(new Date('2026-08-31T10:00:00.000Z'))
    expect((wrapper.get('#opportunity-expected-closing-date').element as HTMLInputElement).value).toBe(expectedDate)
    expect(wrapper.get('[data-testid="selected-product"]').attributes('data-value')).toBe('prd_crm')
    expect(wrapper.get('[data-testid="selected-modules"]').text()).toBe('prm_crm_base,prm_crm_bi')
    expect((wrapper.get('#opportunity-total-amount').element as HTMLInputElement).value).toBe('180000')
    expect((wrapper.get('#opportunity-user-count').element as HTMLInputElement).value).toBe('50')

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(opportunityApi.createOpportunity).toHaveBeenCalledTimes(1)
    })
    expect(opportunityApi.updateOpportunity).not.toHaveBeenCalled()
    expect(opportunityApi.createOpportunity).toHaveBeenCalledWith(expect.objectContaining({
      customer_id: 'cus_42',
      product_public_id: 'prd_crm',
      product_module_public_ids: ['prm_crm_base', 'prm_crm_bi'],
      total_amount: 180000,
      user_count: 50,
      license_type: LicenseType.SUBSCRIPTION,
      subscription_years: 2,
      purchase_type: PurchaseType.EXPANSION,
      expected_closing_date: expectedDate,
      procurement_method_id: 7,
    }))
  })

  it('locks customer field when customerLocked is true', async () => {
    const wrapper = mount(OpportunityFormDialog, {
      props: {
        open: true,
        customerId: 'cus_42',
        customerName: '星辰科技',
        customerLocked: true,
        copySource: copySourceFixture(),
      },
    })

    await flushPromises()
    await nextTick()

    const lockedInput = wrapper.get('#opportunity-customer-locked').element as HTMLInputElement
    expect(lockedInput.readOnly).toBe(true)
    expect(lockedInput.value).toBe('星辰科技')
    expect(wrapper.find('#opportunity-customer').exists()).toBe(false)
  })

  it('clears product and modules and shows warning alert when source product is inactive', async () => {
    productApi.list.mockResolvedValue([
      productResponse('prd_crm', 'CRM', [productModule('prm_crm_base', '基础版', true)], false),
      productResponse('prd_oa', 'OA', [productModule('prm_oa_base', '基础版', true)], true),
    ])

    const wrapper = mount(OpportunityFormDialog, {
      props: {
        open: true,
        copySource: copySourceFixture(),
      },
    })

    await flushPromises()
    await nextTick()

    expect(wrapper.get('[data-testid="opportunity-copy-disabled-catalog-alert"]').text()).toContain('原商机的产品或模块已停用，请重新选择')
    expect(wrapper.get('[data-testid="selected-product"]').attributes('data-value')).toBe('')
    expect(wrapper.get('[data-testid="selected-modules"]').text()).toBe('')
  })

  it('keeps active modules and shows warning alert when some source modules are inactive', async () => {
    productApi.list.mockResolvedValue([
      productResponse('prd_crm', 'CRM', [
        productModule('prm_crm_base', '基础版', true),
        productModule('prm_crm_bi', 'BI 报表', false),
      ], true),
    ])

    const wrapper = mount(OpportunityFormDialog, {
      props: {
        open: true,
        copySource: copySourceFixture(),
      },
    })

    await flushPromises()
    await nextTick()

    expect(wrapper.get('[data-testid="opportunity-copy-disabled-catalog-alert"]').text()).toContain('原商机的产品或模块已停用，请重新选择')
    expect(wrapper.get('[data-testid="selected-product"]').attributes('data-value')).toBe('prd_crm')
    expect(wrapper.get('[data-testid="selected-modules"]').text()).toBe('prm_crm_base')
  })
})
