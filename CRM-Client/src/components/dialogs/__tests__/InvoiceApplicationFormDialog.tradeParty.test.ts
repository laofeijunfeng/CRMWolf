import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, type Component, type VNode } from 'vue'
import InvoiceApplicationFormDialog from '@/components/dialogs/InvoiceApplicationFormDialog.vue'
import InvoiceTitleFormDialog from '@/components/dialogs/InvoiceTitleFormDialog.vue'
import type { ContractListResponse } from '@/api/contract'
import type { InvoiceTitleResponse } from '@/api/invoice'
import type { PaymentPlanResponse } from '@/api/payment'
import { toast } from 'vue-sonner'

const contractApi = vi.hoisted(() => ({ getCustomerContracts: vi.fn() }))
const invoiceApi = vi.hoisted(() => ({
  getInvoiceTitles: vi.fn(),
  createInvoiceApplication: vi.fn(),
  updateInvoiceApplication: vi.fn(),
}))
const paymentApi = vi.hoisted(() => ({ getPaymentPlans: vi.fn() }))
const customerApi = vi.hoisted(() => ({ getCustomers: vi.fn() }))
const approvalGenericApi = vi.hoisted(() => ({ submitApproval: vi.fn() }))

vi.mock('@/api/contract', () => ({ default: contractApi }))
vi.mock('@/api/invoice', () => ({ default: invoiceApi }))
vi.mock('@/api/payment', () => ({ default: paymentApi }))
vi.mock('@/api/customer', () => ({ default: customerApi }))
vi.mock('@/api/approvalGeneric', () => ({ default: approvalGenericApi }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() } }))
vi.mock('@/composables/useDialogCloseGuard', () => ({
  useDialogCloseGuard: (): unknown => ({
    handleParentClose: (): boolean => false,
    reset: vi.fn(),
    approveClose: vi.fn(),
    handleOpenChange: vi.fn(),
    requestClose: vi.fn(),
  }),
}))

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
    props: { type: { type: String, default: 'button' }, disabled: Boolean },
    setup(props, { slots }): () => VNode {
      return () => h('button', { type: props.type ?? 'button', disabled: props.disabled }, slots['default']?.())
    },
  }),
}))

vi.mock('@/components/ui/skeleton', () => ({ Skeleton: { template: '<div />' } }))

vi.mock('@/components/invoice/InvoiceTypeSegmentedControl.vue', () => ({
  default: { props: ['modelValue'], template: '<div data-testid="invoice-type" />' },
}))

vi.mock('@/components/dialogs/InvoiceTitleFormDialog.vue', () => ({
  default: defineComponent({
    name: 'InvoiceTitleFormDialog',
    props: { customerId: { type: String, default: '' }, open: Boolean },
    emits: ['success'],
    setup(props): () => VNode {
      return () => h('div', { 'data-testid': 'invoice-title-form-dialog', 'data-customer-id': props.customerId })
    },
  }),
}))

vi.mock('@/components/crmwolf', () => {
  const selectField = defineComponent({
    name: 'SelectField',
    inheritAttrs: false,
    props: {
      modelValue: { type: [String, Number], default: '' },
      options: { type: Array, default: () => [] },
      id: { type: String, default: '' },
      addActionLabel: { type: String, default: '' },
      error: { type: String, default: '' },
      placeholder: { type: String, default: '' },
    },
    emits: ['update:modelValue', 'add'],
    setup(props, { emit }): () => VNode {
      return () => h('div', { 'data-field-id': props.id }, [
        h('input', {
          id: props.id,
          value: String(props.modelValue ?? ''),
          placeholder: props.placeholder,
          onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
        }),
        props.addActionLabel !== ''
          ? h('button', { type: 'button', 'data-testid': `${props.id}-add`, onClick: () => emit('add') }, props.addActionLabel)
          : null,
        props.error !== '' ? h('p', { role: 'alert', 'data-testid': `${props.id}-error` }, props.error) : null,
      ])
    },
  })
  return {
    InputField: defineComponent({
      name: 'InputField',
      inheritAttrs: false,
      props: {
        modelValue: { type: [String, Number], default: '' },
        id: { type: String, default: '' },
        label: { type: String, default: '' },
      },
      emits: ['update:modelValue'],
      setup(props, { emit }): () => VNode {
        return () => h('input', {
          id: props.id,
          'data-label': props.label,
          value: String(props.modelValue ?? ''),
          onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
        })
      },
    }),
    SearchableSelectField: selectField,
    SelectField: selectField,
    TextareaField: defineComponent({
      name: 'TextareaField',
      props: { modelValue: { type: String, default: '' }, id: { type: String, default: '' } },
      emits: ['update:modelValue'],
      setup(props): () => VNode {
        return () => h('textarea', { id: props.id, value: props.modelValue })
      },
    }),
    CopyableText: defineComponent({
      name: 'CopyableText',
      props: { value: { type: String, default: '' }, label: { type: String, default: '' } },
      setup(props): () => VNode {
        return () => h('button', { type: 'button', 'data-testid': 'copyable', 'data-label': props.label }, props.value)
      },
    }),
    SelectionSummary: defineComponent({
      name: 'SelectionSummary',
      props: { items: { type: Array, default: () => [] } },
      setup(props, { slots }): () => VNode {
        return () => h('dl', { 'data-testid': 'selection-summary' },
          (props.items as { key: string; label: string; value: string }[]).map(item => h('div', { 'data-summary-key': item.key }, [
            h('dt', item.label),
            h('dd', slots[`value-${item.key}`]?.({ item }) ?? item.value),
          ])),
        )
      },
    }),
  }
})

const contract = (overrides: Partial<ContractListResponse> = {}): ContractListResponse => ({
  id: 7, contract_number: 'HT2026-0087', contract_name: '云启信息技术年度采购合同', customer_id: 'cus_a',
  trade_party_customer_id: 'cus_b', trade_party_name: '云启信息', trade_party_hidden: false,
  opportunity_id: null, signing_contact_id: 1, user_count: 120, total_amount: '860000',
  license_type: 'SUBSCRIPTION', subscription_years: 3, standard_unit_price: '7166.67', status: 'SIGNED',
  signing_date: '2026-03-12', effective_date: '2026-03-18', expiry_date: '2029-03-17',
  owner_id: '1', creator_id: '1', created_time: '2026-03-12T00:00:00Z', last_modified_time: '2026-03-12T00:00:00Z',
  ...overrides,
})

const plan = (): PaymentPlanResponse => ({
  id: 1, contract_id: 7, plan_number: 'PP-1', stage_name: '首付款', planned_amount: 258000, due_date: '2026-03-18',
  status: 'PENDING', created_time: '2026-03-12T00:00:00Z', last_modified_time: '2026-03-12T00:00:00Z',
  paid_amount: 0, remaining_amount: 258000, payment_records: [], contract_name: '云启信息技术年度采购合同',
  customer_id: 'cus_a', customer_name: '蓝湖科技', trade_party_name: '云启信息',
  is_invoiced: false, invoice_count: 0, invoiced_amount: 0,
})

const agentTitle = (): InvoiceTitleResponse => ({
  id: 2, customer_id: 'cus_b', title_type: 'COMPANY', title: '云启信息技术有限公司',
  taxpayer_id: '91310115MA1K2X8Q3B', bank_name: '招商银行上海张江支行', bank_account: '1219 0786 3410 001',
  address: '上海市浦东新区张江路88号6层', phone: '021-6888 1200', is_default: true,
  created_time: '2026-03-12T00:00:00Z', last_modified_time: '2026-03-12T00:00:00Z',
})

interface DialogProps {
  open: boolean
  mode: 'create' | 'edit'
  fixedCustomer: { id: string; account_name: string }
  fixedContractId: number
  canCreateInvoiceTitle: boolean
}

const wrappers: VueWrapper[] = []
const renderDialog = async (): Promise<VueWrapper> => {
  const props: DialogProps = {
    open: true,
    mode: 'create',
    fixedCustomer: { id: 'cus_a', account_name: '蓝湖科技' },
    fixedContractId: 7,
    canCreateInvoiceTitle: true,
  }
  const wrapper = mount(InvoiceApplicationFormDialog, { props })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  contractApi.getCustomerContracts.mockResolvedValue([contract()])
  paymentApi.getPaymentPlans.mockResolvedValue([plan()])
  approvalGenericApi.submitApproval.mockResolvedValue({ approval_id: 3, status: 'PENDING' })
  invoiceApi.createInvoiceApplication.mockResolvedValue({ id: 11 })
})
afterEach(() => wrappers.splice(0).forEach(wrapper => wrapper.unmount()))

describe('InvoiceApplicationFormDialog trade party titles', () => {
  it('lists only the trade party titles and blocks submission when it has none', async () => {
    invoiceApi.getInvoiceTitles.mockResolvedValue({ invoice_titles: [] })
    const wrapper = await renderDialog()

    expect(invoiceApi.getInvoiceTitles).toHaveBeenCalledTimes(1)
    expect(invoiceApi.getInvoiceTitles).toHaveBeenCalledWith('cus_b')
    expect(wrapper.get('[data-testid="invoice-application-title-error"]').text()).toBe('该交易主体还没有开票抬头，请先添加。')
    expect(wrapper.get('[data-testid="invoice-application-title-add"]').text()).toBe('新增发票抬头')
    expect(wrapper.get('[data-testid="invoice-title-form-dialog"]').attributes('data-customer-id')).toBe('cus_b')

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(invoiceApi.createInvoiceApplication).not.toHaveBeenCalled()
  })

  it('selects the newly added title and submits with the trade party title', async () => {
    invoiceApi.getInvoiceTitles.mockResolvedValue({ invoice_titles: [] })
    const wrapper = await renderDialog()

    const titleForm = wrapper.findComponent(InvoiceTitleFormDialog).vm as unknown as {
      $emit: (event: 'success', title: InvoiceTitleResponse) => void
    }
    titleForm.$emit('success', agentTitle())
    await flushPromises()
    expect((wrapper.get('#invoice-application-title').element as HTMLInputElement).value).toBe('2')
    expect(wrapper.find('[data-testid="invoice-application-title-error"]').exists()).toBe(false)

    await wrapper.get('#invoice-application-plan').setValue('1')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      expect(invoiceApi.createInvoiceApplication).toHaveBeenCalledTimes(1)
    })
    expect(invoiceApi.createInvoiceApplication).toHaveBeenCalledWith(expect.objectContaining({
      payment_plan_id: 1,
      invoice_title_id: 2,
    }))

    // 摘要卡：抬头信息 + 交易主体名称，六个字段可复制
    expect(wrapper.get('[data-testid="invoice-title-summary"]').text()).toContain('抬头信息')
    expect(wrapper.get('[data-testid="invoice-title-summary"]').text()).toContain('云启信息')
    expect(wrapper.findAll('[data-summary-key]').map(item => item.text())).toEqual([
      '开票抬头云启信息技术有限公司',
      '纳税人识别号91310115MA1K2X8Q3B',
      '开户行招商银行上海张江支行',
      '开户账号1219 0786 3410 001',
      '开票地址上海市浦东新区张江路88号6层',
      '电话021-6888 1200',
    ])
    expect(wrapper.findAll('[data-testid="copyable"]')).toHaveLength(6)
    expect(toast.warning).not.toHaveBeenCalled()
  })

  it('falls back to the customer titles when the contract has no trade party', async () => {
    contractApi.getCustomerContracts.mockResolvedValue([
      contract({ trade_party_customer_id: null, trade_party_name: null }),
    ])
    invoiceApi.getInvoiceTitles.mockResolvedValue({ invoice_titles: [] })
    const wrapper = await renderDialog()

    expect(invoiceApi.getInvoiceTitles).toHaveBeenCalledTimes(1)
    expect(invoiceApi.getInvoiceTitles).toHaveBeenCalledWith('cus_a')
    // 合同没指定主体时交易主体就是客户自己，客户也没有抬头同样拦
    expect(wrapper.get('[data-testid="invoice-application-title-error"]').text()).toBe('该交易主体还没有开票抬头，请先添加。')
  })

  it('refuses to list titles when the trade party is hidden from the viewer', async () => {
    contractApi.getCustomerContracts.mockResolvedValue([
      contract({ trade_party_customer_id: null, trade_party_name: null, trade_party_hidden: true }),
    ])
    const wrapper = await renderDialog()

    expect(invoiceApi.getInvoiceTitles).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="invoice-application-title-error"]').text()).toBe('无权查看交易主体的开票抬头')
    expect(wrapper.find('[data-testid="invoice-application-title-add"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="invoice-title-form-dialog"]').exists()).toBe(false)

    await wrapper.get('#invoice-application-plan').setValue('1')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(invoiceApi.createInvoiceApplication).not.toHaveBeenCalled()
  })
})
