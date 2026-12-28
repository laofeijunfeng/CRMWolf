import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type PropType, type VNode } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import SettingsMetricRequestsPage from '@/views/settings/SettingsMetricRequestsPage.vue'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const {
  toastError,
  toastSuccess,
  listMetricRequests,
  approveMetricRequest,
  rejectMetricRequest,
  retireMetricRequest,
  confirmDiscardChanges,
} = vi.hoisted(() => ({
  toastError: vi.fn<(title: string, options?: { description?: string }) => void>(),
  toastSuccess: vi.fn(),
  listMetricRequests: vi.fn(),
  approveMetricRequest: vi.fn(),
  rejectMetricRequest: vi.fn(),
  retireMetricRequest: vi.fn(),
  confirmDiscardChanges: vi.fn<(kind?: 'close' | 'leave') => Promise<boolean>>(),
}))

vi.mock('vue-sonner', () => ({ toast: { success: toastSuccess, error: toastError } }))
vi.mock('@/api/assistantMetricRequests', () => ({
  listMetricRequests,
  approveMetricRequest,
  rejectMetricRequest,
  retireMetricRequest,
}))
vi.mock('@/utils/confirmDialog', () => ({
  confirmDiscardChanges,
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

const DataTableStub = defineComponent({
  name: 'DataTable',
  props: {
    data: { type: Array as PropType<Row[]>, default: () => [] },
    fields: { type: Array as PropType<{ key: string; column?: unknown }[]>, default: () => [] },
    getRowActions: {
      type: Function as PropType<(row: Row) => TableRowActionSet>,
      default: undefined,
    },
  },
  setup(props, { slots }): () => VNode {
    return () =>
      h('div', { class: 'data-table-stub' }, [
        h('div', { class: 'toolbar-left' }, slots['toolbarLeft']?.()),
        h(
          'header',
          { class: 'columns' },
          props.fields.map(field =>
            h(
              'span',
              { key: field.key },
              `${field.key}:${field.column === undefined || field.column === false ? 'off' : 'on'}`
            )
          )
        ),
        ...props.data.map(item => {
          const actionSet = props.getRowActions?.(item)
          const actions: ActionConfig[] = [
            ...(actionSet?.primaryActions ?? []),
            ...(actionSet?.secondaryActions ?? []),
          ]
          return h('div', { key: item.public_id, class: 'row' }, [
            slots['cell-status']?.({ row: item }),
            slots['cell-created_time']?.({ row: item }),
            h(
              'div',
              { class: 'row-actions' },
              actions.map(action =>
                h(
                  'button',
                  {
                    type: 'button',
                    'data-action-id': action.id ?? action.label,
                    disabled: action.disabled === true,
                    onClick: () => action.handler(item as unknown as Record<string, unknown>),
                  },
                  action.label
                )
              )
            ),
            h('div', { class: 'mobile-card' }, slots['mobile-card']?.({ row: item })),
          ])
        }),
      ])
  },
})

const stubs = {
  SettingsContent: { template: '<main><slot /></main>' },
  DataTable: DataTableStub,
  TopBarTabs: defineComponent({
    props: {
      tabs: { type: Array as PropType<{ key: string; label: string }[]>, default: () => [] },
      activeTab: { type: String, default: '' },
    },
    emits: ['change'],
    setup(props, { emit }): () => VNode {
      return () =>
        h(
          'div',
          { class: 'top-bar-tabs' },
          props.tabs.map(tab =>
            h(
              'button',
              {
                key: tab.key,
                type: 'button',
                'data-tab': tab.key,
                onClick: () => emit('change', tab.key),
              },
              tab.label
            )
          )
        )
    },
  }),
  LoadingSkeleton: true,
  StatusBadge: { props: ['label'], template: '<span class="badge">{{ label }}</span>' },
  ErrorState: true,
  Dialog: defineComponent({
    props: { open: { type: Boolean, default: false } },
    emits: ['update:open'],
    setup(props, { slots }): () => VNode | null {
      return () => (props.open ? h('div', { role: 'dialog' }, slots['default']?.()) : null)
    },
  }),
  DialogContent: { props: ['size'], template: '<div :data-size="size"><slot /></div>' },
  DialogHeader: true,
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: true,
  DialogFooter: { template: '<div><slot /></div>' },
  TextareaField: defineComponent({
    inheritAttrs: false,
    props: {
      modelValue: { type: [String, Number], default: '' },
      label: { type: String, default: '' },
      error: { type: String, default: '' },
      id: { type: String, default: undefined },
    },
    emits: ['update:modelValue'],
    setup(props, { emit, attrs }): () => VNode {
      return () =>
        h('div', { class: 'textarea-field' }, [
          h('label', { for: props.id }, props.label),
          h('textarea', {
            ...attrs,
            id: props.id,
            value: props.modelValue,
            onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLTextAreaElement).value),
          }),
          props.error !== '' ? h('p', { role: 'alert' }, props.error) : null,
        ])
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
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('lists the caliber as a person reads it in its own column and filters by TopBarTabs', async () => {
    const wrapper = await mountPage([
      row({ public_id: 'amr_pending', status: 'PENDING' }),
      row({ public_id: 'amr_approved', status: 'APPROVED' }),
    ])

    expect(wrapper.get('.columns').text()).toContain('definition_text:on')
    expect(listMetricRequests).toHaveBeenCalledTimes(1)
    expect(wrapper.findAll('.row')).toHaveLength(2)

    await wrapper.get('[data-tab="APPROVED"]').trigger('click')
    expect(wrapper.findAll('.row')).toHaveLength(1)
    expect(wrapper.get('.row .badge').text()).toBe('已生效')
    wrapper.unmount()
  })

  it('tells the admin why an approval was refused and leaves the request pending', async () => {
    approveMetricRequest.mockRejectedValue(refused(422, '这条口径不能通过：合同 没有登记金额或数量字段：total_amount'))
    const wrapper = await mountPage([row()])

    await wrapper.get('[data-action-id="approve"]').trigger('click')
    await flushPromises()

    expect(toastError).toHaveBeenCalledTimes(1)
    expect(toastError.mock.calls[0]?.[0]).toBe('没能通过这条口径')
    expect(toastError.mock.calls[0]?.[1]?.description).toBe('这条口径不能通过：合同 没有登记金额或数量字段：total_amount')
    expect(wrapper.get('.row').text()).toContain('待处理')
    expect(wrapper.findAll('[data-action-id="approve"]')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the reason dialog open and shows the server\'s words when a decision is refused', async () => {
    const approved = row({ public_id: 'amr_2', status: 'APPROVED' })
    // The admin's permission went away between loading the page and deciding (the route answers 403).
    retireMetricRequest.mockRejectedValue(refused(403, '缺少指标登记处理权限'))
    const wrapper = await mountPage([approved])

    await wrapper.get('[data-action-id="invalidate"]').trigger('click')
    expect(wrapper.get('[data-size]').attributes('data-size')).toBe('sm')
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

    await wrapper.get('[data-action-id="reject"]').trigger('click')
    await wrapper.get('[data-testid="metric-request-reason"]').setValue('门槛写法没确认')
    await wrapper.get('[data-testid="metric-request-decision-confirm"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(listMetricRequests).toHaveBeenCalledTimes(2)
    expect(toastError.mock.calls[0]?.[0]).toBe('这个申请已经处理过。')
    wrapper.unmount()
  })

  it('records a rejection with its reason and guards dirty dialog close', async () => {
    confirmDiscardChanges.mockResolvedValueOnce(false)
    rejectMetricRequest.mockResolvedValue(row({ status: 'REJECTED', admin_note: '门槛写法没确认' }))
    const wrapper = await mountPage([row()])

    await wrapper.get('[data-action-id="reject"]').trigger('click')
    await wrapper.get('[data-testid="metric-request-reason"]').setValue('  门槛写法没确认 ')

    const cancelButton = wrapper.findAll('[role="dialog"] button').find(btn => btn.text() === '取消')
    if (!cancelButton) throw new Error('expected cancel button')
    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)

    await wrapper.get('[data-testid="metric-request-decision-confirm"]').trigger('click')
    await flushPromises()

    expect(rejectMetricRequest).toHaveBeenCalledWith('amr_1', '门槛写法没确认')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.get('.row').text()).toContain('未通过')
    wrapper.unmount()
  })
})
