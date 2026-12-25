import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CommandExecutionResponse } from '@/api/command'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import LeadFormDialog from '@/components/LeadFormDialog.vue'
import { leadSchema } from '@/schemas/lead-form'
import { leadApi } from '@/api/lead'
import { acquisitionSourceApi } from '@/api/acquisition-source'
import productApi from '@/api/product'
import { usePermissionStore } from '@/stores/permissions'
import type { ProductResponse } from '@/schemas/product'
import { confirmDiscardChanges } from '@/utils/confirmDialog'

const toast = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
  info: vi.fn(),
  warning: vi.fn<(title: string, options?: { description?: string }) => void>(),
}))
const { pollCommandStatus, getCommandStatus } = vi.hoisted(() => ({ pollCommandStatus: vi.fn(), getCommandStatus: vi.fn() }))
vi.mock('@/api/command', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/command')>()),
  pollCommandStatus,
  getCommandStatus,
}))
vi.mock('vue-router', () => ({
  useRouter: (): { resolve: (to: unknown) => { href: string } } => ({
    resolve: (to: unknown): { href: string } => ({
      href: typeof to === 'object' && to !== null && 'name' in to ? `/${String(to.name).toLowerCase()}` : '/resolved',
    }),
  }),
}))

vi.mock('vue-sonner', () => ({ toast }))

vi.mock('@/api/lead', () => ({
  leadApi: {
    createLead: vi.fn(),
    updateLead: vi.fn(),
    getLeadDetail: vi.fn(),
  },
}))

vi.mock('@/api/acquisition-source', () => ({
  acquisitionSourceApi: {
    listOptions: vi.fn(),
  },
}))

vi.mock('@/api/product', () => ({
  default: {
    list: vi.fn(),
  },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDiscardChanges: vi.fn(),
}))

const product = (publicId: string, name: string): ProductResponse => ({
  id: publicId,
  public_id: publicId,
  name,
  description: null,
  is_active: true,
  created_by: 'u',
  updated_by: null,
  created_time: '2026-01-01T00:00:00',
  updated_time: '2026-01-01T00:00:00',
  modules: [
    {
      id: `${publicId}-base`,
      public_id: `${publicId}-base`,
      name: '基础模块',
      description: null,
      module_role: 'BASE',
      is_active: true,
      sort_order: 0,
      created_by: 'u',
      updated_by: null,
      created_time: '2026-01-01T00:00:00',
      updated_time: '2026-01-01T00:00:00',
    },
  ],
})

const setPermissions = (codes: string[]): void => {
  const store = usePermissionStore()
  store.loadState = 'ready'
  store.permissions = codes.map((code, index) => ({
    id: index + 1,
    code,
    name: code,
    resource: code.split(':')[0] ?? code,
    action: code.split(':')[1] ?? '',
    is_active: true,
  }))
}

describe('LeadFormDialog product field', () => {
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('requires product_public_id on the lead form schema', () => {
    const result = leadSchema.safeParse({
      lead_name: '飞驰科技',
      source_public_id: 'source-1',
      city: '上海',
      contact_name: '张三',
      contact_phone: '13800138000',
    })
    expect(result.success).toBe(false)
    if (result.success) return
    expect(result.error.flatten().fieldErrors.product_public_id).toContain('请选择产品')
  })

  it('renders the product picker next to 线索来源 without module checkboxes and submits product_public_id', async () => {
    setActivePinia(createPinia())
    setPermissions(['product:view'])
    vi.mocked(acquisitionSourceApi.listOptions).mockResolvedValue([
      { public_id: 'source-1', name: '官网', code: 'WEB', is_system: true, is_active: true, sort_order: 1 },
    ])
    vi.mocked(productApi.list).mockResolvedValue([product('prd_crm', 'CRM'), product('prd_oa', 'OA')])
    vi.mocked(leadApi.createLead).mockResolvedValue({
      operation_id: 'op_lead_1',
      status: 'SUCCEEDED',
      command_type: 'LEAD_CREATE',
      resource: null,
      data: {
        id: 'lead-1',
        public_id: 'LEAD-001',
        lead_name: '飞驰科技',
        source: '官网',
        city: '上海',
        contact_name: '张三',
        contact_phone: '13800138000',
        status: 0,
        creator_id: 'u',
        created_time: '2026-01-01T00:00:00Z',
        last_modified_time: '2026-01-01T00:00:00Z',
        version: 1,
      },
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

    const wrapper = mount(LeadFormDialog, {
      props: { open: true, mode: 'create' },
      global: {
        stubs: {
          DialogContent: {
            inheritAttrs: false,
            template: '<div v-bind="$attrs"><slot /></div>',
          },
          DialogHeader: { template: '<div><slot /></div>' },
          DialogTitle: { template: '<h2><slot /></h2>' },
          DialogFooter: { template: '<div><slot /></div>' },
          RouterLink: true,
        },
      },
    })
    await flushPromises()
    await nextTick()

    expect(wrapper.text()).toContain('线索来源')
    expect(wrapper.findComponent({ name: 'ProductIntentPicker' }).exists()).toBe(true)
    expect(wrapper.text()).not.toContain('基础模块')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.find('.sm\\:col-span-2').exists()).toBe(true)

    await wrapper.get('#lead-name').setValue('飞驰科技')
    await wrapper.get('#lead-city').setValue('上海')
    await wrapper.get('#lead-contact-name').setValue('张三')
    await wrapper.get('#lead-contact-phone').setValue('13800138000')
    interface ModelEmitter {
      $emit: (event: 'update:modelValue', value: string) => void
    }
    const sourceSelect = wrapper.findComponent({ name: 'SelectField' })
    ;(sourceSelect.vm as unknown as ModelEmitter).$emit('update:modelValue', 'source-1')
    const picker = wrapper.findComponent({ name: 'ProductIntentPicker' })
    ;(picker.vm as unknown as ModelEmitter).$emit('update:modelValue', 'prd_crm')
    await nextTick()

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    // The create carries the operation the dialog will query after a lost response.
    expect(leadApi.createLead).toHaveBeenCalledTimes(1)
    const firstCall = vi.mocked(leadApi.createLead).mock.calls[0]
    expect(firstCall?.[0]).toMatchObject({
      lead_name: '飞驰科技',
      source_public_id: 'source-1',
      product_public_id: 'prd_crm',
    })
    expect(firstCall?.[1]?.operationId).toMatch(/^op_/)
    wrapper.unmount()
  })

  it('includes product_public_id when updating an existing lead', async () => {
    setActivePinia(createPinia())
    setPermissions(['product:view'])
    vi.mocked(acquisitionSourceApi.listOptions).mockResolvedValue([
      { public_id: 'source-1', name: '官网', code: 'WEB', is_system: true, is_active: true, sort_order: 1 },
    ])
    vi.mocked(productApi.list).mockResolvedValue([product('prd_crm', 'CRM'), product('prd_oa', 'OA')])
    vi.mocked(leadApi.getLeadDetail).mockResolvedValue({
      id: 'lead-1',
      public_id: 'LEAD-001',
      lead_name: '飞驰科技',
      source: '官网',
      source_info: { public_id: 'source-1', name: '官网', is_active: true },
      city: '上海',
      contact_name: '张三',
      contact_phone: '13800138000',
      status: 0,
      creator_id: 'u',
      created_time: '2026-01-01T00:00:00Z',
      last_modified_time: '2026-01-01T00:00:00Z',
      version: 1,
      follow_ups: [],
    })
    vi.mocked(leadApi.updateLead).mockResolvedValue({
      id: 'lead-1',
      public_id: 'LEAD-001',
      lead_name: '飞驰科技',
      source: '官网',
      city: '上海',
      contact_name: '张三',
      contact_phone: '13800138000',
      status: 0,
      creator_id: 'u',
      created_time: '2026-01-01T00:00:00Z',
      last_modified_time: '2026-01-01T00:00:00Z',
      version: 2,
    })

    const wrapper = mount(LeadFormDialog, {
      props: { open: true, mode: 'edit', leadId: 'lead-1' },
      global: {
        stubs: {
          DialogContent: {
            inheritAttrs: false,
            template: '<div v-bind="$attrs"><slot /></div>',
          },
          DialogHeader: { template: '<div><slot /></div>' },
          DialogTitle: { template: '<h2><slot /></h2>' },
          DialogFooter: { template: '<div><slot /></div>' },
          RouterLink: true,
        },
      },
    })
    await flushPromises()
    await nextTick()

    const picker = wrapper.findComponent({ name: 'ProductIntentPicker' })
    ;(picker.vm as unknown as { $emit: (event: 'update:modelValue', value: string) => void }).$emit(
      'update:modelValue',
      'prd_oa',
    )
    await nextTick()
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(leadApi.updateLead).toHaveBeenCalledWith(
      'lead-1',
      expect.objectContaining({
        product_public_id: 'prd_oa',
      }),
    )
    wrapper.unmount()
  })

  it('asks the shared discard confirm before closing after the user typed, and stays open when declined', async () => {
    setActivePinia(createPinia())
    setPermissions(['product:view'])
    vi.mocked(acquisitionSourceApi.listOptions).mockResolvedValue([])
    vi.mocked(productApi.list).mockResolvedValue([])

    const wrapper = mount(LeadFormDialog, {
      props: { open: true, mode: 'create' },
      global: {
        stubs: {
          DialogContent: { template: '<div><slot /></div>' },
          DialogHeader: { template: '<div><slot /></div>' },
          DialogTitle: { template: '<h2><slot /></h2>' },
          DialogFooter: { template: '<div><slot /></div>' },
          RouterLink: true,
        },
      },
    })
    await flushPromises()
    const cancelButton = wrapper.findAll('button').find((button) => button.text() === '取消')
    if (!cancelButton) throw new Error('cancel button not rendered')

    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:open')).toEqual([[false]])

    await wrapper.get('#lead-name').setValue('飞驰科技')
    await flushPromises()

    vi.mocked(confirmDiscardChanges).mockResolvedValueOnce(false)
    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('update:open')).toEqual([[false]])

    vi.mocked(confirmDiscardChanges).mockResolvedValueOnce(true)
    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('update:open')).toEqual([[false], [false]])
    wrapper.unmount()
  })
})

describe('LeadFormDialog create outcome', () => {
  const networkError = (): Error & { code: string } => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' })
  const succeeded = (overrides: Partial<CommandExecutionResponse> = {}): CommandExecutionResponse => ({
    operation_id: 'op_lead_lost', status: 'SUCCEEDED', command_type: 'LEAD_CREATE', resource: null,
    data: { id: 'lead-1', public_id: 'LEAD-001' }, effects: [], next_actions: [], retryable: false, queryable: true,
    error: null, correlation_id: null, created_time: '2026-01-01T00:00:00Z', updated_time: '2026-01-01T00:00:00Z',
    completed_time: null, ...overrides,
  })

  beforeEach(() => {
    vi.mocked(leadApi.createLead).mockClear()
    vi.mocked(pollCommandStatus).mockReset()
    vi.mocked(getCommandStatus).mockReset()
    toast.warning.mockClear()
    toast.success.mockClear()
  })

  /** A create-mode dialog with every required field filled, the way the sales rep leaves it before pressing submit. */
  const openAndFill = async (): Promise<VueWrapper<InstanceType<typeof LeadFormDialog>>> => {
    setActivePinia(createPinia())
    setPermissions(['product:view'])
    vi.mocked(acquisitionSourceApi.listOptions).mockResolvedValue([
      { public_id: 'source-1', name: '官网', code: 'WEB', is_system: true, is_active: true, sort_order: 1 },
    ])
    vi.mocked(productApi.list).mockResolvedValue([product('prd_crm', 'CRM')])
    const wrapper = mount(LeadFormDialog, {
      props: { open: true, mode: 'create' },
      global: { stubs: { DialogContent: { inheritAttrs: false, template: '<div v-bind="$attrs"><slot /></div>' } } },
    })
    await flushPromises()
    await nextTick()
    await wrapper.get('#lead-name').setValue('飞驰科技')
    await wrapper.get('#lead-city').setValue('上海')
    await wrapper.get('#lead-contact-name').setValue('张三')
    await wrapper.get('#lead-contact-phone').setValue('13800000000')
    interface ModelEmitter { $emit: (event: 'update:modelValue', value: string) => void }
    ;(wrapper.findComponent({ name: 'SelectField' }).vm as unknown as ModelEmitter).$emit('update:modelValue', 'source-1')
    ;(wrapper.findComponent({ name: 'ProductIntentPicker' }).vm as unknown as ModelEmitter).$emit('update:modelValue', 'prd_crm')
    await nextTick()
    return wrapper
  }

  const submit = async (wrapper: VueWrapper<InstanceType<typeof LeadFormDialog>>): Promise<void> => {
    await wrapper.get('form').trigger('submit')
    await flushPromises()
  }

  it('reads the first result by its operation after a lost response and never creates twice', async () => {
    vi.mocked(leadApi.createLead).mockRejectedValueOnce(networkError())
    vi.mocked(pollCommandStatus).mockResolvedValueOnce(succeeded())
    const wrapper = await openAndFill()

    await submit(wrapper)

    const operationId = vi.mocked(leadApi.createLead).mock.calls[0]?.[1]?.operationId
    expect(operationId).toMatch(/^op_/)
    expect(pollCommandStatus).toHaveBeenCalledWith(operationId, expect.anything())
    expect(leadApi.createLead).toHaveBeenCalledTimes(1)
    expect(toast.success).toHaveBeenCalledWith('线索创建成功')
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the form and the same operation while the outcome stays unknown', async () => {
    vi.mocked(leadApi.createLead)
      .mockRejectedValueOnce(networkError())
      .mockResolvedValue(succeeded())
    vi.mocked(pollCommandStatus).mockResolvedValueOnce(succeeded({ status: 'PENDING', data: null }))
    const wrapper = await openAndFill()

    await submit(wrapper)

    expect(toast.warning).toHaveBeenCalledTimes(1)
    expect(toast.warning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(toast.warning.mock.calls[0]?.[1]?.description).toContain('新建线索')
    expect(wrapper.emitted('success')).toBeUndefined()
    expect(wrapper.emitted('update:open')).toBeUndefined()
    // The next submit carries the same operation, so the server answers from its record instead of writing again.
    await submit(wrapper)
    const operations = vi.mocked(leadApi.createLead).mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })

  const httpError = (status: number, data: unknown): Error & { isAxiosError: true } =>
    Object.assign(new Error(`Request failed with status code ${status}`), { isAxiosError: true as const, response: { status, data } })

  it('stays unknown and keeps the operation when the earlier result cannot be read just now', async () => {
    vi.mocked(leadApi.createLead).mockRejectedValueOnce(
      httpError(409, { detail: { operation_id: 'op_lead_lost', message: '幂等键已用于其他请求' } }),
    )
    vi.mocked(getCommandStatus).mockRejectedValueOnce(new Error('Network Error'))
    vi.mocked(pollCommandStatus).mockResolvedValue(succeeded())
    const wrapper = await openAndFill()

    await submit(wrapper)

    // A refused submit is never reported as this attempt's success; the next one carries the same operation.
    expect(toast.warning.mock.calls[0]?.[0]).toBe('登记结果暂未确认')
    expect(toast.success).not.toHaveBeenCalled()
    expect(wrapper.emitted('success')).toBeUndefined()
    await submit(wrapper)
    const operations = vi.mocked(leadApi.createLead).mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    wrapper.unmount()
  })

  it('keeps the operation when the server definitely refuses the create', async () => {
    vi.mocked(leadApi.createLead)
      .mockRejectedValueOnce(httpError(422, { detail: [{ loc: ['body', 'city'], msg: 'Field required' }] }))
      .mockResolvedValueOnce(succeeded())
    const wrapper = await openAndFill()

    await submit(wrapper)
    expect(toast.error).toHaveBeenCalledWith('创建线索失败')
    expect(wrapper.emitted('success')).toBeUndefined()

    // Nothing landed under the operation, so the retry under it is a fresh attempt; had the first one
    // landed, the server would point back to it instead of writing twice.
    await submit(wrapper)
    const operations = vi.mocked(leadApi.createLead).mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).toBe(operations[0])
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })

  it('says the earlier submit already created a record and keeps this edit unsaved', async () => {
    vi.mocked(leadApi.createLead)
      .mockRejectedValueOnce(httpError(409, { detail: { operation_id: 'op_lead_lost', message: '幂等键已用于其他请求' } }))
      .mockResolvedValueOnce(succeeded())
    vi.mocked(getCommandStatus).mockResolvedValueOnce(succeeded({ data: { id: 'lead-0', public_id: 'LEAD-000', lead_name: '上一次建成的线索' } }))
    const wrapper = await openAndFill()

    await submit(wrapper)

    // The server refused this content and named the record the operation already wrote. That record is
    // spelled out; this edit stays in the form and is not reported as created.
    expect(getCommandStatus).toHaveBeenCalledWith('op_lead_lost')
    expect(toast.warning).toHaveBeenCalledTimes(1)
    expect(toast.warning.mock.calls[0]?.[0]).toBe('上次提交已经创建，这次修改的内容没有保存')
    expect(toast.warning.mock.calls[0]?.[1]?.description).toContain('上一次建成的线索')
    expect(wrapper.emitted('success')).toBeUndefined()
    expect(toast.success).not.toHaveBeenCalled()

    // The next submit is a new operation: what the person is still looking at has not been written.
    await submit(wrapper)
    const operations = vi.mocked(leadApi.createLead).mock.calls.map(call => call[1]?.operationId)
    expect(operations).toHaveLength(2)
    expect(operations[1]).not.toBe(operations[0])
    expect(wrapper.emitted('success')).toHaveLength(1)
    wrapper.unmount()
  })
})
