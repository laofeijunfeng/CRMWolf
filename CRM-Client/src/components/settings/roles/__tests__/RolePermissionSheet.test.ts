import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, type Component, type VNode } from 'vue'
import RolePermissionSheet from '../RolePermissionSheet.vue'
import type { PermissionCatalogGroup } from '@/schemas/role'
import type { RoleUserResponse, RoleWithPermissions } from '@/api/role'

const mocks = vi.hoisted(() => ({
  getCatalog: vi.fn(),
  getRole: vi.fn(),
  getRoleUsers: vi.fn(),
  getTemplateSync: vi.fn(),
  updateRolePermissions: vi.fn(),
  syncTemplate: vi.fn(),
  push: vi.fn(),
}))

vi.mock('@/api/permissions', () => ({
  default: {
    getCatalog: mocks.getCatalog,
  },
}))

vi.mock('@/api/role', () => ({
  default: {
    getRole: mocks.getRole,
    getRoleUsers: mocks.getRoleUsers,
    getTemplateSync: mocks.getTemplateSync,
    updateRolePermissions: mocks.updateRolePermissions,
    syncTemplate: mocks.syncTemplate,
  },
}))

vi.mock('vue-router', () => ({
  useRouter: (): { push: typeof mocks.push } => ({ push: mocks.push }),
}))

const passthrough = (name: string): Component =>
  defineComponent({
    name,
    inheritAttrs: true,
    setup(_, { slots, attrs }) {
      return (): VNode => h('div', attrs, slots['default']?.())
    },
  })

const TabsStub = defineComponent({
  name: 'TabsStub',
  props: {
    modelValue: { type: String, default: 'permissions' },
  },
  emits: ['update:modelValue'],
  setup(_, { slots }) {
    return (): VNode => h('div', { 'data-testid': 'tabs' }, slots['default']?.())
  },
})

const TabsTriggerStub = defineComponent({
  name: 'TabsTrigger',
  props: {
    value: { type: String, required: true },
  },
  setup(props, { slots }) {
    return (): VNode =>
      h(
        'button',
        {
          type: 'button',
          'data-tab': props.value,
          onClick: () => {
            // Handled via Tabs modelValue update in test helper when needed.
          },
        },
        slots['default']?.(),
      )
  },
})

const InputFieldStub = defineComponent({
  name: 'InputField',
  props: {
    id: { type: String, default: undefined },
    modelValue: { type: String, default: '' },
    placeholder: { type: String, default: '' },
  },
  emits: ['update:modelValue'],
  setup(props, { emit, attrs }) {
    return (): VNode =>
      h('input', {
        ...attrs,
        id: props.id,
        value: props.modelValue,
        placeholder: props.placeholder,
        onInput: (event: Event) => {
          emit('update:modelValue', (event.target as HTMLInputElement).value)
        },
      })
  },
})

const CATALOG: PermissionCatalogGroup[] = [
  {
    key: 'customer',
    name: '客户',
    permissions: [
      { id: 1, code: 'customer:view:own', name: '查看自己的客户', kind: 'scope', description: null, requires: [] },
      { id: 2, code: 'customer:view:all', name: '查看所有客户', kind: 'scope', description: null, requires: [] },
      { id: 3, code: 'customer:create', name: '创建客户', kind: 'feature', description: '新增客户资料', requires: [] },
      { id: 4, code: 'customer:export', name: '导出客户', kind: 'feature', description: '导出客户列表', requires: [] },
    ],
  },
  {
    key: 'settings',
    name: '设置',
    permissions: [
      { id: 5, code: 'settings:roles:view', name: '查看角色管理', kind: 'feature', description: '查看角色列表', requires: [] },
      { id: 6, code: 'settings:members:view', name: '查看成员管理', kind: 'feature', description: '查看成员列表', requires: [] },
    ],
  },
]

const ROLE_DETAIL: RoleWithPermissions = {
  id: 10,
  name: '销售成员',
  description: null,
  is_system: false,
  template_key: 'sales_member',
  template_pending_count: 0,
  member_count: 2,
  team_id: 1,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
  permissions: [
    { id: 1, code: 'customer:view:own', name: '查看自己的客户', resource: 'customer', action: 'view', scope: 'own', description: null, is_active: true, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' },
    { id: 3, code: 'customer:create', name: '创建客户', resource: 'customer', action: 'create', scope: null, description: '新增客户资料', is_active: true, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' },
  ],
}

const ROLE_USERS: RoleUserResponse[] = [
  { id: 1, name: '张明', email: 'zhangming@example.com', status: 'active' },
  { id: 2, name: '李华', email: 'lihua@example.com', status: 'inactive' },
]

const mountSheet = async (): Promise<VueWrapper> => {
  mocks.getCatalog.mockResolvedValue(CATALOG)
  mocks.getRole.mockResolvedValue(ROLE_DETAIL)
  mocks.getRoleUsers.mockResolvedValue(ROLE_USERS)
  mocks.getTemplateSync.mockResolvedValue({ pending: [] })

  const wrapper = mount(RolePermissionSheet, {
    props: {
      open: true,
      roleId: 10,
      canEditPermissions: true,
      canManageRoles: true,
    },
    global: {
      stubs: {
        DetailSheetSurface: passthrough('DetailSheetSurface'),
        SheetHeader: passthrough('SheetHeader'),
        SheetTitle: passthrough('SheetTitle'),
        SheetDescription: passthrough('SheetDescription'),
        SheetFooter: passthrough('SheetFooter'),
        ScrollArea: defineComponent({
          name: 'ScrollArea',
          inheritAttrs: true,
          setup(_, { slots, attrs }) {
            return (): VNode => h('div', { ...attrs, 'data-testid': 'preview-scroll-area' }, slots['default']?.())
          },
        }),
        Tabs: TabsStub,
        TabsList: passthrough('TabsList'),
        TabsTrigger: TabsTriggerStub,
        InputField: InputFieldStub,
        SegmentedChoiceControl: passthrough('SegmentedChoiceControl'),
        Switch: passthrough('Switch'),
        StatusBadge: passthrough('StatusBadge'),
        Badge: passthrough('Badge'),
      },
    },
  })

  await flushPromises()
  return wrapper
}

describe('RolePermissionSheet independent card scroll', () => {
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('resets the permission list card scrollTop to 0 when switching modules', async () => {
    const wrapper = await mountSheet()
    const listCard = wrapper.get('[data-testid="role-permission-list-card"]').element as HTMLElement

    listCard.scrollTop = 240
    expect(listCard.scrollTop).toBe(240)

    const settingsBtn = wrapper.findAll('nav[aria-label="权限模块"] button')
      .find(btn => btn.text().includes('设置'))
    if (settingsBtn === undefined) {
      throw new Error('Expected settings module button')
    }

    await settingsBtn.trigger('click')
    await flushPromises()

    expect(listCard.scrollTop).toBe(0)
    expect(wrapper.text()).toContain('查看角色管理')
  })

  it('resets the permission list card scrollTop to 0 when search query changes', async () => {
    const wrapper = await mountSheet()
    const listCard = wrapper.get('[data-testid="role-permission-list-card"]').element as HTMLElement

    listCard.scrollTop = 180
    const searchInput = wrapper.get('#role-permission-search')
    await searchInput.setValue('导出')
    await flushPromises()

    expect(listCard.scrollTop).toBe(0)
    expect(wrapper.text()).toContain('导出客户')
  })

  it('uses desktop independent card scrolling for permissions and members tabs, and keeps ScrollArea for preview tab', async () => {
    const wrapper = await mountSheet()

    const body = wrapper.get('[data-testid="role-sheet-body"]')
    expect(body.classes()).toEqual(expect.arrayContaining(['overflow-y-auto', 'md:overflow-hidden', 'min-h-0']))

    const permissionCard = wrapper.get('[data-testid="role-permission-list-card"]')
    expect(permissionCard.classes()).toEqual(expect.arrayContaining(['md:flex-1', 'md:min-h-0', 'md:overflow-y-auto']))

    const tabs = wrapper.findComponent(TabsStub)
    tabs.vm.$emit('update:modelValue', 'members')
    await flushPromises()

    const memberCard = wrapper.get('[data-testid="role-member-list-card"]')
    expect(memberCard.classes()).toEqual(expect.arrayContaining(['md:flex-1', 'md:min-h-0', 'md:overflow-y-auto']))
    expect(wrapper.find('[data-testid="preview-scroll-area"]').exists()).toBe(false)

    tabs.vm.$emit('update:modelValue', 'preview')
    await flushPromises()

    expect(wrapper.find('[data-testid="preview-scroll-area"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="role-sheet-body"]').exists()).toBe(false)
  })
})
