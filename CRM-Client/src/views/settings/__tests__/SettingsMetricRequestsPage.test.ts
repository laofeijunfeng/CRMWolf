import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type VNode } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import SettingsMetricRequestsPage from '@/views/settings/SettingsMetricRequestsPage.vue'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const { toastError, toastSuccess, listMetricRequests, approveMetricRequest, rejectMetricRequest, retireMetricRequest } = vi.hoisted(() => ({
  toastError: vi.fn<(title: string, options?: { description?: string }) => void>(),
  toastSuccess: vi.fn(),
  listMetricRequests: vi.fn(),
  approveMetricRequest: vi.fn(),
  rejectMetricRequest: vi.fn(),
  retireMetricRequest: vi.fn(),
}))

vi.mock('vue-sonner', () => ({ toast: { success: toastSuccess, error: toastError } }))
vi.mock('@/api/assistantMetricRequests', () => ({
  listMetricRequests,
  approveMetricRequest,
  rejectMetricRequest,
  retireMetricRequest,
}))
vi.mock('vue-router', () => ({
  useRoute: (): { meta: { title: string }; query: Record<string, never> } => ({ meta: { title: '指标登记申请' }, query: {} }),
}))

interface Row {
  public_id: string
  title: string
  definition_text: string
  resource: string
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'RETIRED'
  threshold_field: string | null
  threshold_value: string | null
  admin_note: string | null
  created_time: string
  updated_time: string
}

const row = (overrides: Partial<Row> = {}): Row => ({
  public_id: 'amr_1',
  title: '大合同占比',
  definition_text: '合同 · 大合同占比 · 合同金额 ≥ ¥100万',
  resource: 'contract',
  status: 'PENDING',
  threshold_field: 'total_amount',
  threshold_value: '≥ 1000000',
  admin_note: null,
  created_time: '2026-12-01T00:00:00Z',
  updated_time: '2026-12-01T00:00:00Z',
  ...overrides,
})

/** What the decision endpoints answer: a plain string `detail`, which the generic feedback reader drops. */
const refused = (status: number, detail: string): Error & { isAxiosError: true; response: { status: number; data: { detail: string } } } =>
  Object.assign(new Error(`Request failed with status code ${status}`), {
    isAxiosError: true as const,
    response: { status, data: { detail } },
  })

// The table stub renders the action cell of every row so the page's own buttons are the ones clicked.
const stubs = {
  SettingsContent: { template: '<main><slot /></main>' },
  DataTable: {
    props: ['data', 'fields'],
    // A field is a table column only when it opts in with `column` (listFieldCatalog.isEnabled).
    template: '<div><header class="columns"><span v-for="field in fields" :key="field.key">{{ field.key }}:{{ field.column === undefined || field.column === false ? \'off\' : \'on\' }}</span></header><div v-for="item in data" :key="item.public_id" class="row"><slot name="cell-status" :row="item" /> <slot name="cell-actions" :row="item" /></div></div>',
  },
  LoadingSkeleton: true,
  StatusBadge: { props: ['label'], template: '<span>{{ label }}</span>' },
  ErrorState: true,
  Dialog: { props: ['open'], template: '<div v-if="open" role="dialog"><slot /></div>' },
  DialogContent: { template: '<div><slot /></div>' },
  DialogHeader: true,
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: true,
  DialogFooter: { template: '<div><slot /></div>' },
  Textarea: defineComponent({
    props: { modelValue: { type: String, default: '' } },
    emits: ['update:modelValue'],
    setup(props, { emit }): () => VNode {
      return () => h('textarea', {
        'data-testid': 'metric-request-reason',
        value: props.modelValue,
        onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLTextAreaElement).value),
      })
    },
  }),
}

const mountPage = async (rows: Row[]): Promise<VueWrapper<InstanceType<typeof SettingsMetricRequestsPage>>> => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useTeamStore().currentTeam = { id: 7, name: '演示团队', code: 'DEMO', owner_id: '42', created_at: '2026-01-01T00:00:00Z' }
  useUserStore().userInfo = { id: 42, name: '团队所有者', email: 'owner@example.com', status: 'active', created_at: null, updated_at: null }
  const permissionStore = usePermissionStore()
  permissionStore.loadState = 'ready'
  permissionStore.permissions = [{ id: 1, code: 'ai:manage', name: '管理 AI', resource: 'ai', action: 'manage' }]
  listMetricRequests.mockResolvedValue(rows)
  const wrapper = mount(SettingsMetricRequestsPage, { global: { plugins: [pinia], stubs } })
  await flushPromises()
  return wrapper
}

describe('SettingsMetricRequestsPage', () => {
  it('lists the caliber as a person reads it in its own column', async () => {
    const wrapper = await mountPage([row()])

    expect(wrapper.get('.columns').text()).toContain('definition_text:on')
    expect(listMetricRequests).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('tells the admin why an approval was refused and leaves the request pending', async () => {
    approveMetricRequest.mockRejectedValue(refused(422, '这条口径不能通过：合同 没有登记金额或数量字段：total_amount'))
    const wrapper = await mountPage([row()])

    await wrapper.get('[data-testid="metric-request-approve"]').trigger('click')
    await flushPromises()

    expect(toastError).toHaveBeenCalledTimes(1)
    expect(toastError.mock.calls[0]?.[0]).toBe('没能通过这条口径')
    expect(toastError.mock.calls[0]?.[1]?.description).toBe('这条口径不能通过：合同 没有登记金额或数量字段：total_amount')
    expect(wrapper.get('.row').text()).toContain('待处理')
    expect(wrapper.findAll('[data-testid="metric-request-approve"]')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the reason dialog open and shows the server\'s words when a decision is refused', async () => {
    const approved = row({ public_id: 'amr_2', status: 'APPROVED' })
    // The admin's permission went away between loading the page and deciding (the route answers 403).
    retireMetricRequest.mockRejectedValue(refused(403, '缺少指标登记处理权限'))
    const wrapper = await mountPage([approved])

    await wrapper.get('[data-testid="metric-request-retire"]').trigger('click')
    await wrapper.get('[data-testid="metric-request-reason"]').setValue('团队改口径了')
    await wrapper.get('[data-testid="metric-request-decision-confirm"]').trigger('click')
    await flushPromises()

    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('缺少指标登记处理权限')
    expect((dialog.get('[data-testid="metric-request-reason"]').element as HTMLTextAreaElement).value).toBe('团队改口径了')
    wrapper.unmount()
  })

  it('closes the dialog and rereads the list when the request was already handled elsewhere', async () => {
    rejectMetricRequest.mockRejectedValue(refused(409, '这个申请已经处理过。'))
    const wrapper = await mountPage([row()])
    expect(listMetricRequests).toHaveBeenCalledTimes(1)

    await wrapper.get('[data-testid="metric-request-reject"]').trigger('click')
    await wrapper.get('[data-testid="metric-request-reason"]').setValue('门槛写法没确认')
    await wrapper.get('[data-testid="metric-request-decision-confirm"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(listMetricRequests).toHaveBeenCalledTimes(2)
    expect(toastError.mock.calls[0]?.[0]).toBe('这个申请已经处理过。')
    wrapper.unmount()
  })

  it('records a rejection with its reason', async () => {
    rejectMetricRequest.mockResolvedValue(row({ status: 'REJECTED', admin_note: '门槛写法没确认' }))
    const wrapper = await mountPage([row()])

    await wrapper.get('[data-testid="metric-request-reject"]').trigger('click')
    await wrapper.get('[data-testid="metric-request-reason"]').setValue('  门槛写法没确认 ')
    await wrapper.get('[data-testid="metric-request-decision-confirm"]').trigger('click')
    await flushPromises()

    expect(rejectMetricRequest).toHaveBeenCalledWith('amr_1', '门槛写法没确认')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.get('.row').text()).toContain('未通过')
    wrapper.unmount()
  })
})
