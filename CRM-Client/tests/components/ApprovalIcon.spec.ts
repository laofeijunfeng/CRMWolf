/**
 * ApprovalIcon 单元测试
 *
 * 测试覆盖：
 * - Badge 显示：pendingCount > 0 时显示
 * - Badge 隐藏：pendingCount === 0 时隐藏
 * - 点击跳转：点击按钮跳转到 /approvals
 * - aria-label：含待办数量
 */

import { mount } from '@vue/test-utils'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import ApprovalIcon from '@/components/ApprovalIcon.vue'
import { useApprovalStore } from '@/stores/approval'
import { usePermissionStore } from '@/stores/permissions'

const routerPush = vi.hoisted(() => vi.fn())

// Mock vue-router
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerPush }),
}))


/**
 * Helper: 设置审批权限
 * permissionSet 是 computed（readonly），必须通过 permissions 数组设置
 */
function setApprovalPermissions(permissionStore: { loadState: string; permissions: { id: number; code: string; name: string; resource: string; action: string }[] }, codes: string[]): void {
  permissionStore.loadState = 'ready'
  permissionStore.permissions = codes.map((code, index) => ({
    id: index + 1,
    code,
    name: code,
    resource: code.split(':')[0] ?? code,
    action: code.split(':')[1] ?? 'unknown',
  }))
}

describe('ApprovalIcon', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    routerPush.mockReset()
  })

  it('renders when user has approval permissions', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // 应该渲染
    expect(wrapper.find('[data-testid="approval-button"]').exists()).toBe(true)
  })

  it('does not render when user has no approval permissions', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, []) // 无审批权限

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // 不应该渲染
    expect(wrapper.find('[data-testid="approval-button"]').exists()).toBe(false)
  })

  it('shows badge when pendingCount > 0', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const approvalStore = useApprovalStore()
    approvalStore.pendingCount = 5

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // Badge 应该显示（pendingCount > 0）
    const badge = wrapper.find('[data-testid="approval-badge"]')
    expect(badge.exists()).toBe(true)
  })

  it('hides badge when pendingCount === 0', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const approvalStore = useApprovalStore()
    approvalStore.pendingCount = 0

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // Badge 在无待办时不渲染
    const badge = wrapper.find('[data-testid="approval-badge"]')
    expect(badge.exists()).toBe(false)
  })

  it('navigates to /approvals when clicked', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // 点击按钮
    await wrapper.find('[data-testid="approval-button"]').trigger('click')

    // 应该跳转到 /approvals
    expect(routerPush).toHaveBeenCalledWith('/approvals')
  })

  it('has aria-label with pending count', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const approvalStore = useApprovalStore()
    approvalStore.pendingCount = 3

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // aria-label 应该含待办数量
    const button = wrapper.find('[data-testid="approval-button"]')
    expect(button.attributes('aria-label')).toContain('待办 3 条')
  })

  it('has aria-label with "无待办" when pendingCount === 0', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['invoice:mark_issued'])

    const approvalStore = useApprovalStore()
    approvalStore.pendingCount = 0

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // aria-label 应该显示"无待办"
    const button = wrapper.find('[data-testid="approval-button"]')
    expect(button.attributes('aria-label')).toContain('无待办')
  })

  it('renders for payment confirmers', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)

    // 回款确认人能看到
    const permissionStore = usePermissionStore()
    setApprovalPermissions(permissionStore, ['payment:confirm'])

    const wrapper = mount(ApprovalIcon, {
      global: {
        plugins: [pinia],
      },
    })

    // 应该渲染（回款确认人能看到）
    expect(wrapper.find('[data-testid="approval-button"]').exists()).toBe(true)
  })

})
