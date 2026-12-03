import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { PermissionResponse } from '@/schemas/auth'
import { usePermissionStore } from '@/stores/permissions'
import router from '@/router'

const toastError = vi.hoisted(() => vi.fn())
const getUserPermissions = vi.hoisted(() => vi.fn())
const RouteStub = vi.hoisted(() => ({ default: { template: '<div />' } }))

vi.mock('vue-sonner', () => ({ toast: { error: toastError } }))
vi.mock('@/api/permissions', () => ({ default: { getUserPermissions } }))
const signedInWithTeam = vi.hoisted(() => ({
  useUserStore: (): { isLoggedIn: () => boolean } => ({ isLoggedIn: (): boolean => true }),
  useTeamStore: (): { hasTeam: () => boolean } => ({ hasTeam: (): boolean => true }),
}))
vi.mock('@/stores/user', () => signedInWithTeam)
vi.mock('@/stores/team', () => signedInWithTeam)
vi.mock('@/AppLayout.vue', () => RouteStub)
vi.mock('@/views/SalesAssistant.vue', () => RouteStub)
vi.mock('@/views/Customers.vue', () => RouteStub)
vi.mock('@/views/Invoices.vue', () => RouteStub)
vi.mock('@/views/Contracts.vue', () => RouteStub)

const permission = (code: string): PermissionResponse => ({
  id: 1,
  code,
  name: code,
  resource: code.split(':')[0] ?? code,
  action: 'view',
})

const navigate = async (path: string): Promise<string> => {
  await router.push(path)
  return router.currentRoute.value.path
}

describe('business route permission guard', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    await router.push('/assistant')
  })

  it('denies finance direct links to a customer:view:all role without finance permissions', async () => {
    const store = usePermissionStore()
    store.permissions = [permission('customer:view:all')]
    store.loadState = 'ready'

    expect(await navigate('/invoices')).toBe('/assistant')
    expect(toastError).toHaveBeenCalledWith('没有访问该页面的权限')
    expect(await navigate('/contracts')).toBe('/assistant')
    expect(await navigate('/customers')).toBe('/customers')
  })

  it('waits for permissions before deciding a direct link', async () => {
    getUserPermissions.mockResolvedValue({ permissions: [permission('invoice:view:own')] })

    expect(await navigate('/invoices')).toBe('/invoices')
    expect(getUserPermissions).toHaveBeenCalledTimes(1)
  })

  it('fails closed when permissions cannot be loaded', async () => {
    getUserPermissions.mockRejectedValue(new Error('offline'))

    expect(await navigate('/invoices')).toBe('/assistant')
    expect(toastError).toHaveBeenCalledWith('权限加载失败，请刷新后重试')
  })
})
