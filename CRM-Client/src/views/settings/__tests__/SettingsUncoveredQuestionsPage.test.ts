import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type VNode } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import SettingsUncoveredQuestionsPage from '@/views/settings/SettingsUncoveredQuestionsPage.vue'
import type { UncoveredView } from '@/schemas/assistantUncovered'
import { usePermissionStore } from '@/stores/permissions'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'

const { toastError, toastSuccess, listUncoveredQuestions, transitionUncoveredQuestion } = vi.hoisted(() => ({
  toastError: vi.fn<(title: string, options?: { description?: string }) => void>(),
  toastSuccess: vi.fn(),
  listUncoveredQuestions: vi.fn(),
  transitionUncoveredQuestion: vi.fn(),
}))

vi.mock('vue-sonner', () => ({ toast: { success: toastSuccess, error: toastError } }))
vi.mock('@/api/assistantUncoveredQuestions', () => ({
  listUncoveredQuestions,
  transitionUncoveredQuestion,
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

const stubs = {
  SettingsContent: { template: '<main><slot /></main>' },
  DataTable: {
    props: ['data', 'fields'],
    template:
      '<div><div class="toolbar-left"><slot name="toolbarLeft" /></div><div v-for="item in data" :key="item.id" class="row"><slot name="cell-detail" :row="item" /> <slot name="cell-status" :row="item" /> <slot name="cell-resolution" :row="item" /> <slot name="cell-actions" :row="item" /></div></div>',
  },
  LoadingSkeleton: true,
  StatusBadge: { props: ['label'], template: '<span class="badge">{{ label }}</span>' },
  ErrorState: { props: ['title'], template: '<div class="error-state">{{ title }}</div>' },
  Dialog: { props: ['open'], template: '<div v-if="open" role="dialog"><slot /></div>' },
  DialogContent: { template: '<div><slot /></div>' },
  DialogHeader: { template: '<div><slot /></div>' },
  DialogTitle: { template: '<h2><slot /></h2>' },
  DialogDescription: true,
  DialogFooter: { template: '<div><slot /></div>' },
  Label: { template: '<label><slot /></label>' },
  Input: defineComponent({
    props: { modelValue: { type: String, default: '' } },
    emits: ['update:modelValue'],
    setup(props, { emit, attrs }): () => VNode {
      return () =>
        h('input', {
          ...attrs,
          value: props.modelValue,
          onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
        })
    },
  }),
  Textarea: defineComponent({
    props: { modelValue: { type: String, default: '' } },
    emits: ['update:modelValue'],
    setup(props, { emit, attrs }): () => VNode {
      return () =>
        h('textarea', {
          ...attrs,
          value: props.modelValue,
          onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLTextAreaElement).value),
        })
    },
  }),
}

const mountPage = async (
  rows: UncoveredView[],
  permissions = [{ id: 1, code: 'ai:manage', name: '管理 AI', resource: 'ai', action: 'manage' }]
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
  listUncoveredQuestions.mockResolvedValue({ items: rows, total: rows.length })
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

  it('starts progress on an OPEN uncovered question', async () => {
    const initial = sampleRow({ id: 101, status: 'OPEN' })
    const updated = sampleRow({ id: 101, status: 'IN_PROGRESS', handler_user_id: 42 })
    transitionUncoveredQuestion.mockResolvedValue(updated)

    const wrapper = await mountPage([initial])
    await wrapper.get('[data-testid="uncovered-start"]').trigger('click')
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
    await wrapper.get('[data-testid="uncovered-resolve"]').trigger('click')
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
    expect(wrapper.get('.row').text()).toContain('gc_contract_margin')
    wrapper.unmount()
  })
})
