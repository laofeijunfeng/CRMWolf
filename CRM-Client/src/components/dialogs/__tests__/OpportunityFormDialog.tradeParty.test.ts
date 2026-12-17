import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, nextTick, type Component, type VNode } from 'vue'
import OpportunityFormDialog from '@/components/dialogs/OpportunityFormDialog.vue'
import { LicenseType, PurchaseType, type Opportunity } from '@/api/opportunity'
import type { ProductModuleResponse, ProductResponse } from '@/schemas/product'
import type { TradePartyResponse } from '@/api/customer'
import { formatLocalDate } from '@/utils/format'
import { confirmDialog } from '@/utils/confirmDialog'
import { toast } from 'vue-sonner'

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
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() } }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog: vi.fn(), confirmDelete: vi.fn(), confirmDiscardChanges: vi.fn() }))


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
    props: { type: { type: String, default: 'button' } },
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
      return () => {
        const normalizedValue = props.modelValue instanceof Date
          ? formatLocalDate(props.modelValue)
          : String(props.modelValue ?? '')
        return h('div', { 'data-field-id': props.id, 'data-control-class': props.controlClass }, [
          slots['label-action']?.(),
          h('input', {
            ...attrs,
            id: props.id,
            readonly: props.readonly,
            value: normalizedValue,
            onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
          }),
        ])
      }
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
      props: { modelValue: { type: String, default: '' }, options: { type: Array, default: () => [] } },
      emits: ['update:modelValue'],
      setup(props): () => VNode {
        return () => h('div', { 'data-testid': 'selected-product', 'data-value': props.modelValue })
      },
    }),
    MultiSelect: defineComponent({
      name: 'MultiSelect',
      props: { modelValue: { type: Array, default: () => [] }, options: { type: Array, default: () => [] } },
      emits: ['update:modelValue'],
      setup(props): () => VNode {
        return () => h('div', { 'data-testid': 'selected-modules' }, (props.modelValue as string[]).join(','))
      },
    }),
  }
})

const productModule = (publicId: string, name: string): ProductModuleResponse => ({
  id: publicId,
  public_id: publicId,
  name,
  description: null,
  module_role: 'BASE',
  is_active: true,
  sort_order: 0,
  created_by: 'u',
  updated_by: null,
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
})

const productResponse = (publicId: string, name: string, modules: ProductModuleResponse[]): ProductResponse => ({
  id: publicId,
  public_id: publicId,
  name,
  description: null,
  is_active: true,
  created_by: 'u',
  updated_by: null,
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
  modules,
})

const tradeParty = (id: number, customerId: string, name: string, isDefault: boolean): TradePartyResponse => ({
  id,
  is_default: isDefault,
  invoice_title_count: 1,
  trade_party: {
    id: customerId,
    public_id: customerId,
    account_name: name,
    city: '上海',
    derived_status: 'won',
    derived_status_label: '已赢单',
    license_type: null,
    license_expiry_date: null,
    license_is_permanent: false,
    license_status: 'none',
    license_product_count: 0,
  },
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
})

/** 蓝湖科技默认走云启信息；新客户默认走它的代理商。 */
const tradePartiesByCustomer: Record<string, TradePartyResponse[]> = {
  cus_a: [tradeParty(1, 'cus_b', '云启信息', true), tradeParty(2, 'cus_c', '上海云启数码', false)],
  cus_d: [tradeParty(3, 'cus_e', '另一家代理商', true), tradeParty(4, 'cus_c', '上海云启数码', false)],
  cus_f: [tradeParty(5, 'cus_e', '另一家代理商', true)],
}

const input = (wrapper: VueWrapper, selector: string): HTMLInputElement =>
  wrapper.get(selector).element as HTMLInputElement

const typeInto = async (wrapper: VueWrapper, selector: string, value: string): Promise<void> => {
  await wrapper.get(selector).setValue(value)
  await flushPromises()
  await nextTick()
}

describe('OpportunityFormDialog trade party', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    customerApi.getCustomers.mockResolvedValue({ items: [
      { id: 'cus_a', account_name: '蓝湖科技' },
      { id: 'cus_d', account_name: '新客户' },
      { id: 'cus_f', account_name: '第三个客户' },
    ] })
    customerApi.getCustomerDetail.mockImplementation(async (customerId: string) => ({
      id: customerId,
      account_name: customerId === 'cus_a' ? '蓝湖科技' : customerId === 'cus_d' ? '新客户' : '没有代理商的客户',
      default_procurement_method_id: 7,
      product_public_id: 'prd_crm',
      default_opportunity: null,
    }))
    customerApi.getCustomerTradeParties.mockImplementation(async (customerId: string) => tradePartiesByCustomer[customerId] ?? [])
    procurementApi.getProcurementMethodOptions.mockResolvedValue([{ id: 7, name: '直接采购', description: null }])
    productApi.list.mockResolvedValue([
      productResponse('prd_crm', 'CRM', [productModule('prm_crm_base', '基础版')]),
    ])
    opportunityApi.createOpportunity.mockResolvedValue({ id: 'opp_new' })
  })

  it('brings out the customer default trade party and sends it on create', async () => {
    const wrapper = mount(OpportunityFormDialog, {
      props: { open: true, customerId: 'cus_a', customerName: '蓝湖科技', customerLocked: true },
    })
    await flushPromises()
    await nextTick()

    await flushPromises(); await nextTick(); await flushPromises()
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_b')
    expect(wrapper.get('[data-field-help]').text()).toBe('默认带出所属客户的默认交易主体；在这里修改只影响这一单。')

    await typeInto(wrapper, '#opportunity-total-amount', '1000')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(opportunityApi.createOpportunity).toHaveBeenCalledTimes(1)
    })
    expect(opportunityApi.createOpportunity).toHaveBeenCalledWith(expect.objectContaining({
      customer_id: 'cus_a',
      trade_party_customer_id: 'cus_b',
    }))
  })

  it('sends null (the customer itself) when the customer has no trade party', async () => {
    const wrapper = mount(OpportunityFormDialog, {
      props: { open: true, customerId: 'cus_g', customerName: '没有代理商的客户', customerLocked: true },
    })
    await flushPromises()
    await nextTick()
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_g')

    await typeInto(wrapper, '#opportunity-total-amount', '1000')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(opportunityApi.createOpportunity).toHaveBeenCalledTimes(1)
    })
    expect(opportunityApi.createOpportunity).toHaveBeenCalledWith(expect.objectContaining({
      customer_id: 'cus_g',
      trade_party_customer_id: null,
    }))
  })

  it('re-derives the new customer default when the trade party was never touched', async () => {
    const wrapper = mount(OpportunityFormDialog, { props: { open: true } })
    await flushPromises()
    await nextTick()

    await typeInto(wrapper, '#opportunity-customer', 'cus_a')
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_b')

    await typeInto(wrapper, '#opportunity-customer', 'cus_d')
    expect(confirmDialog).not.toHaveBeenCalled()
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_e')
  })

  it('falls back with a notice when the hand-picked trade party is not configured for the new customer', async () => {
    const wrapper = mount(OpportunityFormDialog, { props: { open: true } })
    await flushPromises()
    await nextTick()

    await typeInto(wrapper, '#opportunity-customer', 'cus_a')
    await typeInto(wrapper, '#opportunity-trade-party', 'cus_c')
    await typeInto(wrapper, '#opportunity-customer', 'cus_f')

    expect(confirmDialog).not.toHaveBeenCalled()
    expect(toast.warning).toHaveBeenCalledWith('新客户没有配置交易主体「上海云启数码」，这一单将改用新客户的默认交易主体。')
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_e')
  })

  it('asks before keeping a hand-picked trade party after switching the customer', async () => {
    vi.mocked(confirmDialog).mockResolvedValue(true)
    const wrapper = mount(OpportunityFormDialog, { props: { open: true } })
    await flushPromises()
    await nextTick()

    await typeInto(wrapper, '#opportunity-customer', 'cus_a')
    await typeInto(wrapper, '#opportunity-trade-party', 'cus_c')
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_c')

    await typeInto(wrapper, '#opportunity-customer', 'cus_d')
    expect(confirmDialog).toHaveBeenCalledWith(
      '所属客户已改为「新客户」，这一单仍使用你单独选择的交易主体「上海云启数码」。',
      '保留交易主体？',
      { confirmText: '保留', cancelText: '用新客户默认' },
    )
    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_c')
  })

  it('falls back to the new customer default when the user declines keeping it', async () => {
    vi.mocked(confirmDialog).mockResolvedValue(false)
    const wrapper = mount(OpportunityFormDialog, { props: { open: true } })
    await flushPromises()
    await nextTick()

    await typeInto(wrapper, '#opportunity-customer', 'cus_a')
    await typeInto(wrapper, '#opportunity-trade-party', 'cus_c')
    await typeInto(wrapper, '#opportunity-customer', 'cus_d')

    expect(input(wrapper, '#opportunity-trade-party').value).toBe('cus_e')
  })

  it('keeps a hidden trade party untouched in edit mode', async () => {
    const opportunity: Opportunity = {
      id: 'opp_1', public_id: 'opp_1', opportunity_number: 'OPP-001', opportunity_name: '蓝湖采购',
      customer_id: 'cus_a', trade_party_customer_id: null, trade_party_name: null, trade_party_hidden: true,
      procurement_method_id: 7, product_public_id: 'prd_crm', product_module_public_ids: ['prm_crm_base'],
      total_amount: 1000, user_count: 10, unit_price: 100, license_type: LicenseType.SUBSCRIPTION,
      subscription_years: 1, purchase_type: PurchaseType.NEW, decision_maker_count: null,
      expected_closing_date: '2026-03-31', procurement_stage_id: null, win_probability: 50,
      owner_id: '9', creator_id: '9', status: 0, approval_phase: 'draft',
      created_time: '2026-01-01T00:00:00.000Z', updated_time: '2026-01-01T00:00:00.000Z', version: 1,
    }
    opportunityApi.updateOpportunity.mockResolvedValue({ id: 'opp_1' })
    const wrapper = mount(OpportunityFormDialog, {
      props: { open: true, opportunity, customerId: 'cus_a', customerName: '蓝湖科技', customerLocked: true },
    })
    await flushPromises()
    await nextTick()

    expect(wrapper.find('#opportunity-trade-party').exists()).toBe(false)
    expect(input(wrapper, '#opportunity-trade-party-hidden').value).toBe('无权查看')

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(opportunityApi.updateOpportunity).toHaveBeenCalledTimes(1)
    })
    expect(opportunityApi.updateOpportunity.mock.calls[0]?.[1]).not.toHaveProperty('trade_party_customer_id')
  })
})
