import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import type { VNode } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import SettingsRolesPage from '@/views/settings/SettingsRolesPage.vue'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permissions'

interface TopBarAction { id: string, visible?: boolean, handler: () => void }

const mocks = vi.hoisted(() => ({
  getRoles: vi.fn(),
  createRole: vi.fn(),
  deleteRole: vi.fn(),
  confirmDelete: vi.fn(),
  confirmDialog: vi.fn(),
  push: vi.fn(),
  query: {} as Record<string, string | undefined>,
  topBarActions: (): TopBarAction[] => [],
}))

vi.mock('@/api/role', () => ({
  default: {
    getRoles: mocks.getRoles,
    createRole: mocks.createRole,
    deleteRole: mocks.deleteRole,
  },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDelete: mocks.confirmDelete,
  confirmDialog: mocks.confirmDialog,
}))

vi.mock('@/composables/useTopBarRegistration', () => ({
  useTopBarRegistration: (options: { actions: () => TopBarAction[] }): void => {
    mocks.topBarActions = options.actions
  },
}))

vi.mock('vue-router', () => ({
  useRoute: (): { meta: { title: string }; query: Record<string, string | undefined> } => ({
    meta: { title: '角色管理' },
    query: mocks.query,
  }),
  useRouter: (): { push: typeof mocks.push } => ({ push: mocks.push }),
}))

interface RowAction { id?: string, visible?: boolean, handler?: (value: Record<string, unknown>) => void }

const DataTableStub = defineComponent({
  name: 'DataTable',
  props: {
    data: { type: Array, default: () => [] },
    getRowActions: { type: Function, required: true },
    rowInteractive: { type: Boolean, default: false },
  },
  emits: ['row-click'],
  setup(props, { emit }): () => VNode {
    const getRowActions = props.getRowActions as (row: Record<string, unknown>) => {
      primaryActions?: RowAction[]
      secondaryActions?: RowAction[]
    }
    return () => h('div', { 'data-testid': 'roles-table' },
      (props.data as Record<string, unknown>[]).flatMap((row) => {
        const actions = getRowActions(row)
        return [
          h('button', { 'data-testid': `row-${row['id']}`, onClick: () => { if (props.rowInteractive) emit('row-click', row, 0) } }, String(row['name'])),
          ...[...(actions.primaryActions ?? []), ...(actions.secondaryActions ?? [])]
            .filter(action => action.visible !== false)
            .map(action => h('button', {
              'data-testid': `${action.id}-${row['id']}`,
              onClick: () => action.handler?.(row),
            }, action.id)),
        ]
      }),
    )
  },
})

const SelectFieldStub = defineComponent({
  name: 'SelectField',
  props: { modelValue: { type: String, default: '' }, error: { type: String, default: '' } },
  emits: ['update:modelValue'],
  setup(props, { emit }): () => VNode {
    return () => h('div', [
      h('button', { type: 'button', 'data-testid': 'pick-blank', onClick: () => emit('update:modelValue', 'blank') }, '空白角色'),
      h('span', props.error),
    ])
  },
})

const role = (overrides: Record<string, unknown>): Record<string, unknown> => ({
  id: 3, team_id: 7, template_key: 'sales', template_pending_count: 0, member_count: 0,
  name: '销售', description: null,
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

const mountPage = (options: { owner?: boolean, permissions?: string[], roles?: Record<string, unknown>[] } = {}): VueWrapper => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useTeamStore().currentTeam = {
    id: 7, name: '演示团队', code: 'DEMO', owner_id: '42',
    created_at: '2026-01-01T00:00:00Z',
  }
  useUserStore().userInfo = {
    id: options.owner === false ? 43 : 42, name: '成员', email: 'member@example.com',
    status: 'active', created_at: null, updated_at: null,
  }
  const permissionStore = usePermissionStore()
  permissionStore.loadState = 'ready'
  permissionStore.permissions = (options.permissions ?? []).map(code => ({
    id: 1, code, name: code, resource: code.split(':')[0] ?? code, action: 'view',
  }))
  mocks.getRoles.mockResolvedValue(options.roles ?? [role({})])
  return mount(SettingsRolesPage, {
    global: {
      plugins: [pinia],
      stubs: {
        DataTable: DataTableStub,
        SelectField: SelectFieldStub,
        RolePermissionSheet: true,
        SettingsContent: { template: '<main><slot /></main>' },
        Dialog: { template: '<div><slot /></div>' },
        DialogContent: { template: '<div><slot /></div>' },
        DialogHeader: true, DialogTitle: true, DialogDescription: true,
        DialogFooter: { template: '<div><slot /></div>' },
      },
    },
  })
}

interface SheetProps { open: boolean, roleId: number | null, canEditPermissions: boolean, canManageRoles: boolean }

const sheetProps = (wrapper: VueWrapper): SheetProps =>
  wrapper.findComponent({ name: 'RolePermissionSheet' }).props() as SheetProps

describe('SettingsRolesPage', () => {
  afterEach(() => {
    vi.clearAllMocks()
    mocks.query = {}
  })

  it('opens the permission drawer for the clicked role', async () => {
    const wrapper = mountPage()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="row-3"]').exists()).toBe(true))

    await wrapper.get('[data-testid="row-3"]').trigger('click')

    expect(sheetProps(wrapper)).toMatchObject({ open: true, roleId: 3, canEditPermissions: true, canManageRoles: true })
    wrapper.unmount()
  })

  it('lets a view-only member browse roles but hides every change action', async () => {
    const wrapper = mountPage({ owner: false, permissions: ['role:view'] })
    await vi.waitFor(() => expect(wrapper.find('[data-testid="row-3"]').exists()).toBe(true))

    expect(wrapper.find('[data-testid="edit-3"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="copy-3"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="delete-3"]').exists()).toBe(false)
    expect(mocks.topBarActions().find(action => action.id === 'create-role')?.visible).toBe(false)
    expect(sheetProps(wrapper)).toMatchObject({ canEditPermissions: false, canManageRoles: false })
    wrapper.unmount()
  })

  it('blocks deleting a role that still has members and offers the jump to member management', async () => {
    mocks.confirmDialog.mockResolvedValue(true)
    const wrapper = mountPage({ roles: [role({ member_count: 2 })] })
    await vi.waitFor(() => expect(wrapper.find('[data-testid="delete-3"]').exists()).toBe(true))

    await wrapper.get('[data-testid="delete-3"]').trigger('click')
    await flushPromises()

    expect(mocks.confirmDialog.mock.calls[0]?.[0]).toContain('该角色仍有 2 名成员')
    expect(mocks.confirmDialog.mock.calls[0]?.[2]).toMatchObject({ confirmText: '去调整成员' })
    expect(mocks.confirmDelete).not.toHaveBeenCalled()
    expect(mocks.deleteRole).not.toHaveBeenCalled()
    expect(mocks.push).toHaveBeenCalledWith('/settings/members')
    wrapper.unmount()
  })

  it('keeps the role when delete confirmation is cancelled', async () => {
    mocks.confirmDelete.mockResolvedValue(false)
    const wrapper = mountPage()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="delete-3"]').exists()).toBe(true))

    await wrapper.get('[data-testid="delete-3"]').trigger('click')
    await flushPromises()

    expect(mocks.confirmDelete).toHaveBeenCalledWith('角色"销售"')
    expect(mocks.deleteRole).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('deletes an empty role and reloads the list after confirmation', async () => {
    mocks.confirmDelete.mockResolvedValue(true)
    mocks.deleteRole.mockResolvedValue(undefined)
    const wrapper = mountPage()
    await vi.waitFor(() => expect(wrapper.find('[data-testid="delete-3"]').exists()).toBe(true))

    await wrapper.get('[data-testid="delete-3"]').trigger('click')
    await flushPromises()

    expect(mocks.deleteRole).toHaveBeenCalledWith(3)
    expect(mocks.getRoles).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('requires a base template before creating a role', async () => {
    mocks.query = { action: 'create' }
    const wrapper = mountPage()
    await wrapper.get('#role-name').setValue('华东销售')

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper.text()).toContain('请选择基础模板'))
    expect(mocks.createRole).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('creates the role from the chosen template and opens its drawer', async () => {
    mocks.query = { action: 'create' }
    mocks.createRole.mockResolvedValue(role({ id: 9, name: '华东销售', template_key: null }))
    const wrapper = mountPage()
    await wrapper.get('#role-name').setValue('华东销售')
    await wrapper.get('[data-testid="pick-blank"]').trigger('click')

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(mocks.createRole).toHaveBeenCalled())
    await flushPromises()

    expect(mocks.createRole.mock.calls[0]?.[0]).toMatchObject({ name: '华东销售', base_template: 'blank' })
    expect(sheetProps(wrapper)).toMatchObject({ open: true, roleId: 9 })
    wrapper.unmount()
  })
})
