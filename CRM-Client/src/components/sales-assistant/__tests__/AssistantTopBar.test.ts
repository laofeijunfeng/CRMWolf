import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type VNode } from 'vue'

const apiMocks = vi.hoisted(() => ({
  renameConversation: vi.fn(),
  deleteConversation: vi.fn(),
  listConversations: vi.fn(),
}))
const renameDialog = vi.hoisted(() => vi.fn())
const confirmDialog = vi.hoisted(() => vi.fn())
const copyToClipboard = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))
const permissionStore = vi.hoisted(() => ({ hasPermission: vi.fn((): boolean => false) }))

vi.mock('@/api/assistantConversations', () => ({ assistantConversationsApi: apiMocks }))
vi.mock('@/utils/renameDialog', () => ({ renameDialog }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDialog }))
vi.mock('@/utils/clipboard', () => ({ copyToClipboard }))
vi.mock('vue-sonner', () => ({ toast }))
vi.mock('@/stores/permissions', () => ({ usePermissionStore: (): typeof permissionStore => permissionStore }))
vi.mock('../AssistantPreferencesDialog.vue', () => ({
  default: defineComponent({
    name: 'AssistantPreferencesDialog',
    props: { open: Boolean, canManageConventions: Boolean },
    emits: ['update:open', 'changed'],
    setup: (props, { emit }): (() => VNode | null) => () => (props.open
      ? h('div', { 'data-testid': 'preferences-stub', 'data-can-manage': String(props.canManageConventions) }, [
          h('button', {
            type: 'button', 'data-testid': 'report-changed', onClick: () => emit('changed')
          }, 'report change'),
          h('button', {
            type: 'button', 'data-testid': 'close-preferences', onClick: () => emit('update:open', false)
          }, 'close')
        ])
      : null)
  })
}))

import AssistantTopBar from '../AssistantTopBar.vue'

const CONVERSATION_ID = 'asc_1'
const DELETE_CONFIRMATION = '删除后不可恢复，里面还没处理的草稿会一并作废；已经写进 CRM 的记录不受影响。'

const httpError = (status: number, detail?: string): Error => Object.assign(new Error(`Request failed with status code ${status}`), {
  isAxiosError: true,
  response: { status, data: detail === undefined ? {} : { detail } }
})

let wrapper: VueWrapper | undefined

const mountTopBar = async (props: { title?: string | null; pendingTotal?: number } = {}): Promise<VueWrapper> => {
  wrapper = mount(AssistantTopBar, {
    props: { conversationId: CONVERSATION_ID, title: props.title ?? null, version: 3, pendingTotal: props.pendingTotal ?? 0 },
    attachTo: document.body,
  })
  await flushPromises()
  return wrapper
}

const getButtonByLabel = (mounted: VueWrapper, label: string): DOMWrapper<Element> => {
  const button = mounted.findAll('button').find(candidate => candidate.attributes('aria-label') === label)
  if (button === undefined) throw new Error(`button not rendered: ${label}`)
  return button
}

const getMenuItem = (label: string): HTMLButtonElement => {
  const item = Array.from(document.body.querySelectorAll<HTMLButtonElement>('[role="menuitem"]'))
    .find(candidate => candidate.textContent?.trim() === label)
  if (item === undefined) throw new Error(`menu item not rendered: ${label}`)
  return item
}

const chooseMenuItem = async (label: string): Promise<void> => {
  await wrapper?.get('[aria-label="会话菜单"]').trigger('click')
  await flushPromises()
  getMenuItem(label).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
  await flushPromises()
}

const getBodyButtonByTestId = (testId: string): DOMWrapper<Element> => {
  const element = document.body.querySelector(`[data-testid="${testId}"]`)
  if (element === null) throw new Error(`element not rendered: ${testId}`)
  return new DOMWrapper(element)
}

beforeEach(() => {
  vi.clearAllMocks()
  setActivePinia(createPinia())
  apiMocks.listConversations.mockResolvedValue({ items: [], next_cursor: null })
  copyToClipboard.mockResolvedValue(true)
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('AssistantTopBar', () => {
  it('shows the title as the rename entry and falls back to 新会话 when it is empty', async () => {
    const mounted = await mountTopBar({ title: '云杉科技跟进' })
    expect(mounted.get('[data-assistant-title]').text()).toBe('云杉科技跟进')

    await mounted.setProps({ title: '  ' })
    expect(mounted.get('[data-assistant-title]').text()).toBe('新会话')

    await mounted.setProps({ title: null })
    expect(mounted.get('[data-assistant-title]').text()).toBe('新会话')
  })

  it('renames through PATCH with the version fence and reports the new title', async () => {
    renameDialog.mockResolvedValue('新名字')
    apiMocks.renameConversation.mockResolvedValue({})
    const mounted = await mountTopBar({ title: '旧名字' })

    await mounted.get('[data-assistant-title]').trigger('click')
    await flushPromises()

    expect(renameDialog).toHaveBeenCalledWith({ title: '重命名会话', initialName: '旧名字', maxLength: 80, fieldLabel: '会话名称' })
    expect(apiMocks.renameConversation).toHaveBeenCalledWith(CONVERSATION_ID, { title: '新名字', expected_version: 3 })
    expect(mounted.emitted('renamed')).toEqual([['新名字']])
  })

  it('leaves the conversation untouched when the rename is cancelled', async () => {
    renameDialog.mockResolvedValue(null)
    const mounted = await mountTopBar({ title: '旧名字' })

    await mounted.get('[data-assistant-title]').trigger('click')
    await flushPromises()

    expect(apiMocks.renameConversation).not.toHaveBeenCalled()
    expect(mounted.emitted('renamed')).toBeUndefined()
  })

  it('toasts the server explanation when the rename is rejected', async () => {
    renameDialog.mockResolvedValue('新名字')
    apiMocks.renameConversation.mockRejectedValue(httpError(409, '会话已被其他窗口更新'))
    const mounted = await mountTopBar({ title: '旧名字' })

    await mounted.get('[data-assistant-title]').trigger('click')
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('会话已被其他窗口更新')
    expect(mounted.emitted('renamed')).toBeUndefined()
  })

  it('renames from the conversation menu as well', async () => {
    renameDialog.mockResolvedValue('菜单里改的名字')
    apiMocks.renameConversation.mockResolvedValue({})
    const mounted = await mountTopBar({ title: '旧名字' })

    await chooseMenuItem('重命名')

    expect(apiMocks.renameConversation).toHaveBeenCalledWith(CONVERSATION_ID, { title: '菜单里改的名字', expected_version: 3 })
    expect(mounted.emitted('renamed')).toEqual([['菜单里改的名字']])
  })

  it('copies the conversation id from the conversation menu', async () => {
    await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('复制对话编号')

    expect(copyToClipboard).toHaveBeenCalledWith(CONVERSATION_ID, '对话编号')
  })

  it('asks for confirmation before deleting and only deletes once confirmed', async () => {
    confirmDialog.mockResolvedValue(false)
    apiMocks.deleteConversation.mockResolvedValue(undefined)
    const mounted = await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('删除会话')
    expect(confirmDialog).toHaveBeenCalledWith(DELETE_CONFIRMATION, '删除这段对话？', {
      confirmText: '删除', cancelText: '取消', variant: 'destructive'
    })
    expect(apiMocks.deleteConversation).not.toHaveBeenCalled()
    expect(mounted.emitted('deleted')).toBeUndefined()

    confirmDialog.mockResolvedValue(true)
    await chooseMenuItem('删除会话')

    expect(apiMocks.deleteConversation).toHaveBeenCalledOnce()
    expect(apiMocks.deleteConversation).toHaveBeenCalledWith(CONVERSATION_ID)
    expect(mounted.emitted('deleted')).toEqual([[]])
  })

  it('explains with the server detail why the conversation cannot be deleted yet', async () => {
    confirmDialog.mockResolvedValue(true)
    apiMocks.deleteConversation.mockRejectedValue(httpError(409, '这条对话还有写入结果待核对'))
    const mounted = await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('删除会话')

    expect(toast.error).toHaveBeenLastCalledWith('这条对话还有写入结果待核对')
    expect(mounted.emitted('deleted')).toBeUndefined()
  })

  it('falls back to its own wording when the 409 carries no explanation', async () => {
    confirmDialog.mockResolvedValue(true)
    apiMocks.deleteConversation.mockRejectedValue(httpError(409))
    const mounted = await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('删除会话')

    expect(toast.error).toHaveBeenLastCalledWith('这段对话还有正在处理或待核对的内容，处理后再删除')
    expect(mounted.emitted('deleted')).toBeUndefined()
  })

  it('opens preferences from both menu entries and forwards a reported change', async () => {
    permissionStore.hasPermission.mockReturnValue(true)
    const mounted = await mountTopBar({ title: '云杉科技跟进' })

    for (const [index, label] of ['我的偏好', '团队约定'].entries()) {
      await chooseMenuItem(label)
      expect(document.body.querySelector('[data-testid="preferences-stub"]')?.getAttribute('data-can-manage')).toBe('true')

      await getBodyButtonByTestId('report-changed').trigger('click')
      expect(mounted.emitted('preferences-changed')).toHaveLength(index + 1)

      await getBodyButtonByTestId('close-preferences').trigger('click')
      await flushPromises()
      expect(document.body.querySelector('[data-testid="preferences-stub"]')).toBeNull()
    }
  })

  it('keeps convention management closed while permissions are not loaded or Pinia is absent', async () => {
    permissionStore.hasPermission.mockReturnValue(false)
    await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('我的偏好')
    expect(document.body.querySelector('[data-testid="preferences-stub"]')?.getAttribute('data-can-manage')).toBe('false')

    // 没有 Pinia 的宿主（既有测试夹具）也能挂载顶栏，权限一律按未授予处理。
    setActivePinia(undefined)
    permissionStore.hasPermission.mockReturnValue(true)
    await mountTopBar({ title: '云杉科技跟进' })

    await chooseMenuItem('我的偏好')
    expect(document.body.querySelector('[data-testid="preferences-stub"]')?.getAttribute('data-can-manage')).toBe('false')
  })

  it('emits the conversation actions and hides the pending entry when there is nothing pending', async () => {
    const mounted = await mountTopBar({ title: '云杉科技跟进', pendingTotal: 0 })
    expect(mounted.findAll('button').some(button => (button.attributes('aria-label') ?? '').startsWith('待处理'))).toBe(false)

    await mounted.setProps({ pendingTotal: 4 })
    await getButtonByLabel(mounted, '待处理 4 条').trigger('click')
    expect(mounted.emitted('open-pending')).toEqual([['all']])

    await mounted.setProps({ pendingTotal: 120 })
    expect(getButtonByLabel(mounted, '待处理 120 条').text()).toBe('待处理99+')

    await getButtonByLabel(mounted, '新建会话').trigger('click')
    expect(mounted.emitted('new-conversation')).toEqual([[]])
  })

  it('toggles the history popover from its trigger, marks the open conversation and forwards the picked one', async () => {
    const pending = { confirm: 0, supplement: 0, reconcile: 0 }
    apiMocks.listConversations.mockResolvedValue({
      items: [
        { public_id: 'asc_2', title: '另一段会话', preview: '', last_active_time: '2026-12-18T09:30:00', version: 1, pending },
        { public_id: CONVERSATION_ID, title: '云杉科技跟进', preview: '', last_active_time: '2026-12-18T09:00:00', version: 3, pending }
      ],
      next_cursor: null
    })
    const mounted = await mountTopBar({ title: '云杉科技跟进' })
    const trigger = getButtonByLabel(mounted, '历史会话')

    await trigger.trigger('click')
    await flushPromises()
    expect(trigger.attributes('aria-expanded')).toBe('true')
    // The open conversation is the selected option, as the list shows it.
    const rows = Array.from(document.body.querySelectorAll<HTMLButtonElement>('[role="option"]'))
    expect(rows.map(row => [row.firstElementChild?.textContent?.trim(), row.getAttribute('aria-selected')])).toEqual([
      ['另一段会话', 'false'],
      ['云杉科技跟进', 'true']
    ])

    const other = rows[0]
    if (other === undefined) throw new Error('history option not rendered')
    await new DOMWrapper(other).trigger('click')
    await flushPromises()

    expect(mounted.emitted('select')).toEqual([['asc_2']])
    expect(trigger.attributes('aria-expanded')).toBe('false')
  })
})
