import { defineComponent, h, nextTick, ref, type Ref, type VNode } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PaymentPlanFormDialog from '../PaymentPlanFormDialog.vue'
import contractApi from '@/api/contract'
import type { ContractListResponse, ContractResponse } from '@/api/contract'
import customerApi from '@/api/customer'
import { opportunityApi, type Opportunity } from '@/api/opportunity'
import paymentApi, { type PaymentPlanResponse } from '@/api/payment'
import { formatCurrency } from '@/utils/format'
import type { CommandExecutionResponse } from '@/api/command'
const { toastWarning, pollCommandStatus, getCommandStatus } = vi.hoisted(() => ({
  toastWarning: vi.fn<(title: string, options?: { description?: string }) => void>(),
  pollCommandStatus: vi.fn(),
  getCommandStatus: vi.fn(),
}))
vi.mock('vue-sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: toastWarning } }))
vi.mock('@/api/command', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/command')>()),
  pollCommandStatus,
  getCommandStatus,
}))
vi.mock('vue-router', () => ({
  useRouter: (): { resolve: (to: unknown) => { href: string } } => ({
    resolve: (): { href: string } => ({ href: '/resolved' }),
  }),
}))

/** 新建走命令契约：接口返回命令结果，建成的记录在 data 里。 */
const createdCommand = (data: unknown): CommandExecutionResponse => ({
  operation_id: 'op_1',
  status: 'SUCCEEDED',
  command_type: 'PAYMENT_PLAN_CREATE',
  resource: null,
  data,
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

const passthrough = defineComponent({
  inheritAttrs: false,
  setup(_, { slots }): () => VNode {
    return () => h('div', slots['default']?.())
  },
})

const InputStub = defineComponent({
  inheritAttrs: false,
  props: {
    modelValue: { type: [String, Number], default: '' },
    error: { type: String, default: '' },
    helperText: { type: String, default: '' },
  },
  emits: ['update:modelValue'],
  setup(props, { emit, attrs }): () => VNode {
    return () => h('div', [
      h('input', {
        ...attrs,
        value: props.modelValue,
        onInput: (event: Event) => emit(
          'update:modelValue',
          (event.target as HTMLInputElement).value,
        ),
      }),
      props.error !== ''
        ? h('p', { 'data-testid': `${String(attrs['id'])}-error` }, props.error)
        : props.helperText !== ''
          ? h('p', { 'data-testid': `${String(attrs['id'])}-helper` }, props.helperText)
          : null,
    ])
  },
})

const DateFieldStub = defineComponent({
  inheritAttrs: false,
  props: { modelValue: { type: [String, Date], default: null } },
  emits: ['update:modelValue'],
  setup(props, { emit, attrs }): () => VNode {
    return () => h('input', {
      ...attrs,
      value: props.modelValue instanceof Date
        ? `${props.modelValue.getFullYear()}-${String(props.modelValue.getMonth() + 1).padStart(2, '0')}-${String(props.modelValue.getDate()).padStart(2, '0')}`
        : '',
      onInput: () => emit('update:modelValue', new Date(2026, 8, 4)),
    })
  },
})

const ButtonStub = defineComponent({
  inheritAttrs: false,
  setup(_, { slots, attrs }): () => VNode {
    return () => h('button', attrs, slots['default']?.())
  },
})

const formStubs = {
  DialogContent: passthrough,
  DialogHeader: passthrough,
  DialogTitle: passthrough,
  DialogDescription: passthrough,
  DialogFooter: passthrough,
  InputField: InputStub,
  DateField: DateFieldStub,
  TextareaField: InputStub,
  Button: ButtonStub,
}

async function fillAndSubmit(wrapper: ReturnType<typeof mount<typeof PaymentPlanFormDialog>>): Promise<void> {
  await wrapper.find('#payment-plan-stage').setValue('首付款')
  await wrapper.find('#payment-plan-amount').setValue('100')
  await wrapper.find('#payment-plan-due-date').setValue('2026-09-04')
  await wrapper.find('form').trigger('submit')
  await flushPromises()
}

function contractFixture(): ContractResponse {
  return {
    id: 1,
    contract_number: 'CT-2026-001',
    contract_name: '合同',
    customer_id: 'customer-1',
    opportunity_id: null,
    signing_contact_id: 1,
    user_count: 10,
    total_amount: '40000',
    license_type: 'SUBSCRIPTION',
    subscription_years: 1,
    standard_unit_price: '4000',
    status: 'SIGNED',
    signing_date: '2026-08-01',
    effective_date: '2026-08-01',
    expiry_date: '2027-08-01',
    owner_id: 'user-1',
    creator_id: 'user-1',
    created_time: '2026-08-01T00:00:00.000Z',
    last_modified_time: '2026-08-01T00:00:00.000Z',
  }
}

describe('PaymentPlanFormDialog', () => {
  beforeEach(() => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([])
    vi.spyOn(contractApi, 'getContract').mockResolvedValue(contractFixture())
    vi.spyOn(customerApi, 'getCustomers').mockResolvedValue([])
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('does not reopen after a successful create when the parent controls open state', async () => {
    vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 1 }]))

    const open = ref(true)
    const Parent = defineComponent({
      components: { PaymentPlanFormDialog },
      setup: () => ({ open }),
      template: '<PaymentPlanFormDialog v-model:open="open" mode="create" :fixed-contract="{ id: 1, contract_name: \'合同\', total_amount: 100 }" />',
    })
    const wrapper = mount(Parent, { global: { stubs: formStubs } })
    const dialog = wrapper.findComponent(PaymentPlanFormDialog)

    await fillAndSubmit(dialog)
    await nextTick()

    expect(open.value).toBe(false)
    expect(dialog.props('open')).toBe(false)
    wrapper.unmount()
  })

  it('emits an object-level success outcome after create', async () => {
    vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 1 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 100 },
      },
      global: { stubs: formStubs },
    })

    await fillAndSubmit(wrapper)

    expect(wrapper.emitted('success')).toEqual([[{
      entityType: 'payment-plan',
      entityId: 1,
      operation: 'create',
      outcome: 'success',
      stateSyncRequested: true,
    }]])
    wrapper.unmount()
  })

  it('ignores a stale open event while the successful save close is pending', async () => {
    vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 1 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 100 },
      },
      global: { stubs: formStubs },
    })

    await fillAndSubmit(wrapper)
    const vm = wrapper.vm as unknown as { handleOpenChange: (open: boolean) => void }
    vm.handleOpenChange(true)

    expect(wrapper.emitted('update:open')).toEqual([[false]])
    wrapper.unmount()
  })

  it('ignores a stale open event after the parent has applied the successful close', async () => {
    vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 1 }]))

    const open = ref(true)
    const Parent = defineComponent({
      components: { PaymentPlanFormDialog },
      setup: (): { open: typeof open } => ({ open }),
      template: '<PaymentPlanFormDialog v-model:open="open" mode="create" :fixed-contract="{ id: 1, contract_name: \'合同\', total_amount: 100 }" />',
    })
    const wrapper = mount(Parent, { global: { stubs: formStubs } })
    const dialog = wrapper.findComponent(PaymentPlanFormDialog)

    await fillAndSubmit(dialog)
    await nextTick()
    expect(open.value).toBe(false)

    const vm = dialog.vm as unknown as { handleOpenChange: (open: boolean) => void }
    vm.handleOpenChange(true)
    await nextTick()

    expect(open.value).toBe(false)
    expect(dialog.props('open')).toBe(false)

    open.value = true
    await nextTick()
    expect(dialog.props('open')).toBe(true)
    wrapper.unmount()
  })

  function existingPlan(amount: number, id = 9): PaymentPlanResponse {
    return {
      id,
      contract_id: 1,
      stage_name: '一期',
      planned_amount: amount,
      due_date: '2026-08-01',
      status: 'PENDING',
      payment_records: [],
      created_time: '2026-08-01T00:00:00.000Z',
      last_modified_time: '2026-08-01T00:00:00.000Z',
    }
  }

  it('prefills remaining allocatable amount after existing plans load', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([existingPlan(12000)])
    vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 2 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('28000')
    expect(wrapper.get('[data-testid="payment-plan-amount-helper"]').text()).toBe(
      `还可分配 ${formatCurrency(28000)}`,
    )
    wrapper.unmount()
  })

  it('shows an over-cap field error on input and does not submit', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([existingPlan(12000)])
    const createSpy = vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 2 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    await wrapper.get('#payment-plan-amount').setValue('30000')
    await nextTick()

    expect(wrapper.get('[data-testid="payment-plan-amount-error"]').text()).toBe(
      `回款计划合计不能超过合同金额 ${formatCurrency(40000)}，当前还可分配 ${formatCurrency(28000)}`,
    )

    await wrapper.get('#payment-plan-stage').setValue('二期')
    await wrapper.get('#payment-plan-due-date').setValue('2026-09-04')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(createSpy).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('clears the over-cap error and submits the remaining amount', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([existingPlan(12000)])
    const createSpy = vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 2 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    await wrapper.get('#payment-plan-amount').setValue('30000')
    await nextTick()
    await wrapper.get('#payment-plan-amount').setValue('28000')
    await nextTick()
    expect(wrapper.find('[data-testid="payment-plan-amount-error"]').exists()).toBe(false)

    await wrapper.get('#payment-plan-stage').setValue('二期')
    await wrapper.get('#payment-plan-due-date').setValue('2026-09-04')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(createSpy).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not flag an already-over contract when lowering the edited plan', async () => {
    const current = existingPlan(12000, 1)
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([
      current,
      existingPlan(30000, 2),
    ])
    const updateSpy = vi.spyOn(paymentApi, 'updatePaymentPlan').mockResolvedValue({
      ...current,
      planned_amount: 11000,
    } as PaymentPlanResponse)

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'edit',
        plan: current,
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="payment-plan-amount-error"]').exists()).toBe(false)

    await wrapper.get('#payment-plan-amount').setValue('13000')
    await nextTick()
    expect(wrapper.get('[data-testid="payment-plan-amount-error"]').text()).toContain('不能超过合同金额')

    await wrapper.get('#payment-plan-amount').setValue('11000')
    await nextTick()
    expect(wrapper.find('[data-testid="payment-plan-amount-error"]').exists()).toBe(false)

    await wrapper.get('#payment-plan-stage').setValue('一期')
    await wrapper.get('#payment-plan-due-date').setValue('2026-09-04')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateSpy).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('skips over-cap errors when existing plans fail to load and still submits', async () => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockRejectedValue(new Error('network'))
    const createSpy = vi.spyOn(paymentApi, 'createPaymentPlans').mockResolvedValue(createdCommand([{ id: 2 }]))

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('[data-testid="payment-plan-amount-error"]').exists()).toBe(false)

    await fillAndSubmit(wrapper)
    expect(createSpy).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('loads contract total when editing without a fixed contract', async () => {
    const current = existingPlan(12000, 1)
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([current])

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'edit',
        plan: current,
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect(contractApi.getContract).toHaveBeenCalledWith(1)
    expect(wrapper.get('[data-testid="payment-plan-amount-helper"]').text()).toContain(
      formatCurrency(40000),
    )
    wrapper.unmount()
  })

  it('reloads plans and re-prefills remaining when reopening create on the same contract', async () => {
    const getPlans = vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([existingPlan(12000)])

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: { id: 1, contract_name: '合同', total_amount: 40000 },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('28000')
    expect(getPlans).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ open: false })
    await flushPromises()

    getPlans.mockResolvedValue([existingPlan(12000), existingPlan(28000, 10)])
    await wrapper.setProps({ open: true })
    await flushPromises()

    expect(getPlans).toHaveBeenCalledTimes(2)
    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('')
    expect(wrapper.get('[data-testid="payment-plan-amount-helper"]').text()).toBe(
      `还可分配 ${formatCurrency(0)}`,
    )
    wrapper.unmount()
  })


  it('prefills the plan date from the opportunity expected close date on create', async () => {
    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
        fixedContract: {
          id: 1,
          contract_name: '合同',
          total_amount: 40000,
          expected_closing_date: '2026-11-15',
        },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-due-date').element as HTMLInputElement).value).toBe('2026-11-15')
    wrapper.unmount()
  })

  it('keeps an existing plan date when editing', async () => {
    const current = existingPlan(12000, 1)
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([current])

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'edit',
        plan: current,
        fixedContract: {
          id: 1,
          contract_name: '合同',
          total_amount: 40000,
          expected_closing_date: '2026-11-15',
        },
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-due-date').element as HTMLInputElement).value).toBe('2026-08-01')
    wrapper.unmount()
  })

  it('loads the opportunity close date when the selected contract only has an opportunity id', async () => {
    vi.spyOn(contractApi, 'getCustomerContracts').mockResolvedValue([{
      id: 1,
      contract_name: '合同',
      total_amount: '40000',
      opportunity_id: 'opp-1',
    } as ContractListResponse])
    vi.spyOn(opportunityApi, 'getOpportunity').mockResolvedValue({
      expected_closing_date: '2026-11-15',
    } as Opportunity)

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'create',
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      form: { customerId: string; contractId: string }
      fetchContracts: (customerId?: string) => Promise<void>
    }
    vm.form.customerId = 'customer-1'
    await vm.fetchContracts('customer-1')
    vm.form.contractId = '1'
    await flushPromises()

    expect(opportunityApi.getOpportunity).toHaveBeenCalledWith('opp-1')
    expect((wrapper.get('#payment-plan-due-date').element as HTMLInputElement).value).toBe('2026-11-15')
    wrapper.unmount()
  })

  it('does not leak list-page edit contract total into a later create', async () => {
    const current = existingPlan(12000, 1)
    vi.spyOn(paymentApi, 'getPaymentPlans')
      .mockResolvedValueOnce([current])
      .mockResolvedValue([])

    const wrapper = mount(PaymentPlanFormDialog, {
      props: {
        open: true,
        mode: 'edit',
        plan: current,
      },
      global: { stubs: formStubs },
    })
    await flushPromises()

    expect(contractApi.getContract).toHaveBeenCalledWith(1)
    expect(wrapper.get('[data-testid="payment-plan-amount-helper"]').text()).toContain(
      formatCurrency(40000),
    )

    await wrapper.setProps({ open: false })
    await flushPromises()

    await wrapper.setProps({
      open: true,
      mode: 'create',
      plan: null,
      fixedContract: null,
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('[data-testid="payment-plan-amount-helper"]').exists()).toBe(false)

    await wrapper.setProps({
      fixedContract: { id: 2, contract_name: '另一合同', total_amount: 100 },
    })
    await flushPromises()

    expect((wrapper.get('#payment-plan-amount').element as HTMLInputElement).value).toBe('100')
    expect(wrapper.get('[data-testid="payment-plan-amount-helper"]').text()).toBe(
      `还可分配 ${formatCurrency(100)}`,
    )
    wrapper.unmount()
  })
})

describe('PaymentPlanFormDialog create outcome', () => {
  const networkError = (): Error & { code: string } => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' })
  const mountWithParent = (): { open: Ref<boolean>; dialog: ReturnType<typeof mount<typeof PaymentPlanFormDialog>> } => {
    const open = ref(true)
    const Parent = defineComponent({
      components: { PaymentPlanFormDialog },
      setup: () => ({ open }),
      template: '<PaymentPlanFormDialog v-model:open="open" mode="create" :fixed-contract="{ id: 1, contract_name: \'合同\', total_amount: 100 }" />',
    })
    const wrapper = mount(Parent, { global: { stubs: formStubs } })
    return { open, dialog: wrapper.findComponent(PaymentPlanFormDialog) as ReturnType<typeof mount<typeof PaymentPlanFormDialog>> }
  }

  beforeEach(() => {
    vi.spyOn(paymentApi, 'getPaymentPlans').mockResolvedValue([])
    vi.spyOn(contractApi, 'getContract').mockResolvedValue(contractFixture())
    vi.spyOn(customerApi, 'getCustomers').mockResolvedValue([])
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.mocked(pollCommandStatus).mockReset()
  })

  it('reads the first batch by its operation after a lost response and never creates twice', async () => {
    const createPlans = vi.spyOn(paymentApi, 'createPaymentPlans').mockRejectedValueOnce(networkError())
    vi.mocked(pollCommandStatus).mockResolvedValueOnce(createdCommand([{ id: 1 }]))
    const { open, dialog } = mountWithParent()

    await fillAndSubmit(dialog)

    const operationId = createPlans.mock.calls[0]?.[2]?.operationId
    expect(operationId).toMatch(/^op_/)
    expect(pollCommandStatus).toHaveBeenCalledWith(operationId, expect.anything())
    expect(createPlans).toHaveBeenCalledTimes(1)
    expect(open.value).toBe(false)
  })

  it('keeps the form and the same operation while the outcome stays unknown', async () => {
    const createPlans = vi.spyOn(paymentApi, 'createPaymentPlans')
      .mockRejectedValueOnce(networkError())
      .mockResolvedValue(createdCommand([{ id: 1 }]))
    vi.mocked(pollCommandStatus).mockResolvedValueOnce(createdCommand([]) as CommandExecutionResponse)
    vi.mocked(pollCommandStatus).mockResolvedValueOnce({ ...createdCommand([]), status: 'PENDING', data: null })
    const { open, dialog } = mountWithParent()

    await fillAndSubmit(dialog)

    expect(toastWarning).toHaveBeenCalledTimes(1)
    expect(toastWarning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(toastWarning.mock.calls[0]?.[1]?.description).toContain('新建回款计划')
    expect(open.value).toBe(true)
    // The next submit carries the same operation, so the server answers from its record instead of writing again.
    await fillAndSubmit(dialog)
    const operations = createPlans.mock.calls.map(call => call[2]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    expect(open.value).toBe(false)
  })

  it('stays unknown and keeps the operation when the earlier result cannot be read just now', async () => {
    const reused = Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true as const,
      response: { status: 409, data: { detail: { operation_id: 'op_lost', message: '幂等键已用于其他请求' } } },
    })
    const createPlans = vi.spyOn(paymentApi, 'createPaymentPlans')
      .mockRejectedValueOnce(reused)
      .mockResolvedValue(createdCommand([{ id: 1 }]))
    vi.mocked(getCommandStatus).mockRejectedValueOnce(new Error('Network Error'))
    vi.mocked(pollCommandStatus).mockResolvedValue(createdCommand([{ id: 1 }]))
    const { open, dialog } = mountWithParent()

    await fillAndSubmit(dialog)

    // A refused submit is never reported as this attempt's success; the next one carries the same operation.
    expect(toastWarning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(open.value).toBe(true)
    await fillAndSubmit(dialog)
    const operations = createPlans.mock.calls.map(call => call[2]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
  })

  it('keeps the operation when the server definitely refuses the create', async () => {
    const refused = Object.assign(new Error('Request failed with status code 400'), {
      isAxiosError: true as const, response: { status: 400, data: { detail: '阶段名称重复' } },
    })
    const createPlans = vi.spyOn(paymentApi, 'createPaymentPlans')
      .mockRejectedValueOnce(refused)
      .mockResolvedValue(createdCommand([{ id: 1 }]))
    const { open, dialog } = mountWithParent()

    await fillAndSubmit(dialog)
    expect(open.value).toBe(true)

    // Nothing landed under the operation, so the retry under it is a fresh attempt.
    await fillAndSubmit(dialog)
    const operations = createPlans.mock.calls.map(call => call[2]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    expect(open.value).toBe(false)
  })

  it('says the earlier submit already created plans and keeps this edit unsaved', async () => {
    const reused = Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true as const,
      response: { status: 409, data: { detail: { operation_id: 'op_lost', message: '幂等键已用于其他请求' } } },
    })
    const createPlans = vi.spyOn(paymentApi, 'createPaymentPlans')
      .mockRejectedValueOnce(reused)
      .mockResolvedValue(createdCommand([{ id: 1 }]))
    vi.mocked(getCommandStatus).mockResolvedValueOnce(createdCommand([{ id: 1 }]))
    const { open, dialog } = mountWithParent()

    await fillAndSubmit(dialog)

    // The server refused this content and named the batch the operation already wrote; that batch is
    // spelled out and this edit is neither reported as created nor written under the same operation.
    expect(getCommandStatus).toHaveBeenCalledWith('op_lost')
    expect(toastWarning.mock.calls[0]?.[0]).toBe('上次提交已经创建，这次修改的内容没有保存')
    expect(open.value).toBe(true)
    await fillAndSubmit(dialog)
    const operations = createPlans.mock.calls.map(call => call[2]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).not.toBe(operations[0])
  })
})
