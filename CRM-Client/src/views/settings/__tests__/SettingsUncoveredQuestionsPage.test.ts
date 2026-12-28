import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type PropType, type VNode } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import SettingsUncoveredQuestionsPage from '@/views/settings/SettingsUncoveredQuestionsPage.vue'
import type { ActionConfig, TableRowActionSet } from '@/components/crmwolf'
import type { UncoveredView } from '@/schemas/assistantUncovered'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const {
  toastError,
  toastSuccess,
  listUncoveredQuestions,
  transitionUncoveredQuestion,
  confirmDiscardChanges,
} = vi.hoisted(() => ({
  toastError: vi.fn<(title: string, options?: { description?: string }) => void>(),
  toastSuccess: vi.fn(),
  listUncoveredQuestions: vi.fn(),
  transitionUncoveredQuestion: vi.fn(),
  confirmDiscardChanges: vi.fn<(kind?: 'close' | 'leave') => Promise<boolean>>(),
}))

vi.mock('vue-sonner', () => ({ toast: { success: toastSuccess, error: toastError } }))
vi.mock('@/api/assistantUncoveredQuestions', () => ({
  listUncoveredQuestions,
  transitionUncoveredQuestion,
}))
vi.mock('@/utils/confirmDialog', () => ({
  confirmDiscardChanges,
}))
vi.mock('vue-router', () => ({
  useRoute: (): { meta: { title: string }; query: Record<string, never> } => ({
    meta: { title: '待补问题闭环' },
    query: {},
  }),
}))

const sampleRow = (overrides: Partial<UncoveredView> = {}): UncoveredView => ({
  id: 101,
  entry_public_id: 'acm_entry_101',
  week: '2026-W52',
  reason: 'not_in_crm',
  detail: '缺少客户毛利率字段',
  tags: {
    objects: ['contract'],
    fields: ['contract.total_amount'],
    calibers: ['rule:valid_contract'],
    permissions: [],
  },
  status: 'OPEN',
  resolution_kind: null,
  resolution_ref: null,
  resolution_case: null,
  resolution_note: null,
  handler_user_id: null,
  created_time: '2026-12-25T10:00:00Z',
  updated_time: null,
  resolved_time: null,
  ...overrides,
})

const DataTableStub = defineComponent({
  name: 'DataTable',
  props: {
    data: { type: Array as PropType<UncoveredView[]>, default: () => [] },
    fields: { type: Array, default: () => [] },
    page: { type: Number, default: 1 },
    pageSize: { type: Number, default: 20 },
    total: { type: Number, default: 0 },
    search: { type: String, default: '' },
    getRowActions: {
      type: Function as PropType<(row: UncoveredView) => TableRowActionSet>,
      default: undefined,
    },
  },
  emits: ['update:page', 'update:page-size', 'search-apply', 'search-clear', 'filter-reset', 'retry'],
  setup(props, { slots }): () => VNode {
    return () =>
      h('div', { class: 'data-table-stub' }, [
        h('div', { class: 'toolbar-left' }, slots['toolbarLeft']?.()),
        ...props.data.map(item => {
          const actionSet = props.getRowActions?.(item)
          const actions: ActionConfig[] = [
            ...(actionSet?.primaryActions ?? []),
            ...(actionSet?.secondaryActions ?? []),
          ]
          return h('div', { key: item.id, class: 'row' }, [
            slots['cell-detail']?.({ row: item }),
            slots['cell-status']?.({ row: item }),
            slots['cell-resolution']?.({ row: item }),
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
                'data-active': String(props.activeTab === tab.key),
                onClick: () => emit('change', tab.key),
              },
              tab.label
            )
          )
        )
    },
  }),
  CopyableText: { props: ['value', 'label'], template: '<span class="copyable">{{ value }}</span>' },
  LoadingSkeleton: true,
  StatusBadge: { props: ['label'], template: '<span class="badge">{{ label }}</span>' },
  ErrorState: { props: ['title'], template: '<div class="error-state">{{ title }}<slot name="action" /></div>' },
  Dialog: defineComponent({
    props: { open: { type: Boolean, default: false } },
    emits: ['update:open'],
    setup(props, { slots }): () => VNode | null {
      return () => (props.open ? h('div', { role: 'dialog' }, slots['default']?.()) : null)
    },
  }),
  DialogContent: { props: ['size'], template: '<div :data-size="size"><slot /></div>' },
  DialogHeader: { template: '<div><slot /></div>' },
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: true,
  DialogFooter: { template: '<div><slot /></div>' },
  SegmentedChoiceControl: defineComponent({
    props: {
      modelValue: { type: String, default: '' },
      options: { type: Array as PropType<{ value: string; label: string }[]>, default: () => [] },
    },
    emits: ['update:modelValue'],
    setup(props, { emit }): () => VNode {
      return () =>
        h(
          'div',
          { class: 'segmented-choice' },
          props.options.map(option =>
            h(
              'button',
              {
                key: option.value,
                type: 'button',
                'data-choice': option.value,
                onClick: () => emit('update:modelValue', option.value),
              },
              option.label
            )
          )
        )
    },
  }),
  InputField: defineComponent({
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
        h('div', { class: 'input-field' }, [
          h('label', { for: props.id }, props.label),
          h('input', {
            ...attrs,
            id: props.id,
            value: props.modelValue,
            onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
          }),
          props.error !== '' ? h('p', { role: 'alert' }, props.error) : null,
        ])
    },
  }),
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

const mountPage = async (
  rows: UncoveredView[],
  permissions = [{ id: 1, code: 'ai:manage', name: '管理 AI', resource: 'ai', action: 'manage' }],
  total = rows.length
): Promise<VueWrapper<InstanceType<typeof SettingsUncoveredQuestionsPage>>> => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useTeamStore().currentTeam = {
    id: 7,
    name: '演示团队',
    code: 'DEMO',
    owner_id: '42',
    created_at: '2026-01-01T00:00:00Z',
  }
  useUserStore().userInfo = {
    id: 42,
    name: '团队管理员',
    email: 'admin@example.com',
    status: 'active',
    created_at: null,
    updated_at: null,
  }
  const permissionStore = usePermissionStore()
  permissionStore.loadState = 'ready'
  permissionStore.permissions = permissions
  listUncoveredQuestions.mockResolvedValue({ items: rows, total })
  const wrapper = mount(SettingsUncoveredQuestionsPage, { global: { plugins: [pinia], stubs } })
  await flushPromises()
  return wrapper
}

describe('SettingsUncoveredQuestionsPage', () => {
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('denies access without ai:manage or system:config permission', async () => {
    const wrapper = await mountPage([sampleRow()], [])
    expect(wrapper.get('.error-state').text()).toContain('暂无访问权限')
    expect(listUncoveredQuestions).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('starts progress on an OPEN uncovered question via row actions', async () => {
    const initial = sampleRow({ id: 101, status: 'OPEN' })
    const updated = sampleRow({ id: 101, status: 'IN_PROGRESS', handler_user_id: 42 })
    transitionUncoveredQuestion.mockResolvedValue(updated)

    const wrapper = await mountPage([initial])
    await wrapper.get('[data-action-id="advance-stage"]').trigger('click')
    await flushPromises()

    expect(transitionUncoveredQuestion).toHaveBeenCalledWith(101, {
      status: 'IN_PROGRESS',
      note: '',
    })
    expect(wrapper.get('.badge').text()).toBe('处理中')
    expect(toastSuccess).toHaveBeenCalledWith('已标记为处理中')
    wrapper.unmount()
  })

  it('requires resolution_ref and resolution_case before submitting RESOLVED', async () => {
    const initial = sampleRow({ id: 102, status: 'IN_PROGRESS' })
    const resolved = sampleRow({
      id: 102,
      status: 'RESOLVED',
      resolution_kind: 'registry',
      resolution_ref: 'contract.gross_margin',
      resolution_case: 'gc_contract_margin',
    })
    transitionUncoveredQuestion.mockResolvedValue(resolved)

    const wrapper = await mountPage([initial])
    await wrapper.get('[data-action-id="complete"]').trigger('click')
    await flushPromises()

    // Submit without required fields -> client validation blocks request.
    await wrapper.get('[data-testid="uncovered-action-confirm"]').trigger('click')
    expect(transitionUncoveredQuestion).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alert"]').text()).toContain('请填写补充的字段')

    await wrapper.get('[data-testid="uncovered-resolution-ref"]').setValue('contract.gross_margin')
    await wrapper.get('[data-testid="uncovered-resolution-case"]').setValue('gc_contract_margin')
    await wrapper.get('[data-testid="uncovered-action-confirm"]').trigger('click')
    await flushPromises()

    expect(transitionUncoveredQuestion).toHaveBeenCalledWith(102, {
      status: 'RESOLVED',
      resolution_kind: 'registry',
      resolution_ref: 'contract.gross_margin',
      resolution_case: 'gc_contract_margin',
      note: '',
    })
    expect(wrapper.get('.badge').text()).toBe('已解决')
    expect(wrapper.get('.copyable').text()).toBe('contract.gross_margin')
    expect(wrapper.get('.row').text()).toContain('gc_contract_margin')
    wrapper.unmount()
  })

  it('uses server-side q search and limit/offset pagination instead of a 200-row client cap', async () => {
    const wrapper = await mountPage([sampleRow()], undefined, 260)
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({ limit: 20, offset: 0 })

    const table = wrapper.findComponent(DataTableStub)
    table.vm.$emit('update:page', 2)
    await flushPromises()
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({ limit: 20, offset: 20 })

    table.vm.$emit('update:page-size', 50)
    await flushPromises()
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({ limit: 50, offset: 0 })

    table.vm.$emit('search-apply', '  毛利率 ')
    await flushPromises()
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({ limit: 50, offset: 0, q: '毛利率' })

    await wrapper.get('[data-tab="OPEN"]').trigger('click')
    await flushPromises()
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({
      limit: 50,
      offset: 0,
      status: 'OPEN',
      q: '毛利率',
    })

    table.vm.$emit('search-clear')
    await flushPromises()
    expect(listUncoveredQuestions).toHaveBeenLastCalledWith({
      limit: 50,
      offset: 0,
      status: 'OPEN',
    })
    wrapper.unmount()
  })

  it('guards unsaved dialog changes with confirmDiscardChanges', async () => {
    confirmDiscardChanges.mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    const wrapper = await mountPage([sampleRow({ id: 103, status: 'OPEN' })])

    await wrapper.get('[data-action-id="mark-invalid"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-size]').attributes('data-size')).toBe('sm')

    await wrapper.get('[data-testid="uncovered-dismiss-note"]').setValue('不在业务范围')
    const cancelButton = wrapper.findAll('[role="dialog"] button').find(btn => btn.text() === '取消')
    if (!cancelButton) throw new Error('expected cancel button')

    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)

    await cancelButton.trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
