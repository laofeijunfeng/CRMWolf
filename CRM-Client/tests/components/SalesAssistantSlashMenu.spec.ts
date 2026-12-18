// @vitest-environment happy-dom
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type * as ConfirmDialogModule from '@/utils/confirmDialog'
import type { AssistantCapabilities } from '@/schemas/assistant-contracts'
import type { SavedQuestionView } from '@/schemas/assistantSettings'
import { answer, message, mocks, show, stores, view } from './assistantChatHarness'
import SalesAssistantChat from '@/components/sales-assistant/SalesAssistantChat.vue'

const confirmDialog = vi.hoisted(() => vi.fn())
// The dialogs also read their discard confirmations from this module, so only `confirmDialog` is replaced.
vi.mock('@/utils/confirmDialog', async (importOriginal) => ({
  ...(await importOriginal<typeof ConfirmDialogModule>()),
  confirmDialog,
}))

const ACTIONS: AssistantCapabilities['actions'] = [
  { kind: 'customer_activity', business_action: 'record_activity', label: '记跟进', description: '记录客户沟通、技术排查或会议跟进', keywords: ['跟进'], abbr: 'JGJ' },
  { kind: 'contact_create', business_action: 'create_contact', label: '新建联系人', description: '为客户新增联系人信息', keywords: ['联系人'], abbr: 'XJLXR' },
  { kind: 'deployment_create', business_action: 'create_deployment', label: '新建部署信息', description: '记录客户环境或部署配置', keywords: ['部署'] },
]
const QUESTIONS: SavedQuestionView[] = [
  { public_id: 'asq_1', title: '逾期客户', content: '哪些客户逾期超过 30 天', last_modified_time: '2026-12-18T09:00:00' },
  { public_id: 'asq_2', title: '回款口径', content: '本月回款率按合同口径怎么算', last_modified_time: '2026-12-18T09:00:00' },
]

let wrapper: VueWrapper | undefined

const mountChat = async (state = view()): Promise<VueWrapper> => {
  show(state)
  wrapper = mount(SalesAssistantChat, {
    attachTo: document.body,
    global: { plugins: [stores()], stubs: { Teleport: { template: '<slot />' } } },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  window.localStorage.clear()
  mocks.capabilities.mockResolvedValue({ team_id: 1, fingerprint: 'a'.repeat(64), actions: ACTIONS })
  mocks.savedQuestions.mockResolvedValue(QUESTIONS)
  confirmDialog.mockReset()
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  window.localStorage.clear()
})

const composer = (mounted: VueWrapper): HTMLTextAreaElement => mounted.get('textarea[aria-label="客户沟通内容"]').element as HTMLTextAreaElement
const openMenu = async (mounted: VueWrapper): Promise<void> => {
  await mounted.get('[data-assistant-slash-trigger]').trigger('click')
  await flushPromises()
}
const popoverText = (mounted: VueWrapper): string => mounted.get('[data-assistant-slash-popover]').text()
const savedTitles = (mounted: VueWrapper): string[] => mounted.findAll('[data-assistant-saved-question]').map((item) => item.text())

describe('SalesAssistantChat / menu (CRM-294)', () => {
  it('lists the role actions with their abbreviations above 我的问法, loaded when the menu first opens', async () => {
    const mounted = await mountChat()
    expect(mocks.savedQuestions).not.toHaveBeenCalled()
    await openMenu(mounted)

    expect(mocks.savedQuestions).toHaveBeenCalledTimes(1)
    expect(mounted.get('[data-assistant-slash-popover]').attributes('aria-label')).toBe('操作与我的问法')
    expect(popoverText(mounted)).toContain('输入关键词筛选（↑↓ 选择，Enter 确认）')
    const text = popoverText(mounted)
    expect(text.indexOf('操作')).toBeLessThan(text.indexOf('记跟进'))
    expect(text.indexOf('新建部署信息')).toBeLessThan(text.indexOf('我的问法'))
    expect(text.indexOf('我的问法')).toBeLessThan(text.indexOf('逾期客户'))
    expect(mounted.findAll('[data-assistant-slash-abbr]').map((abbr) => abbr.text())).toEqual(['JGJ', 'XJLXR'])
    expect(mounted.get('[data-assistant-slash-option="deployment_create"]').find('[data-assistant-slash-abbr]').exists()).toBe(false)
    expect(savedTitles(mounted)).toEqual(['逾期客户哪些客户逾期超过 30 天', '回款口径本月回款率按合同口径怎么算'])
    // 我的问法 is one named group holding the saved questions and the way to save another one.
    const mine = mounted.get('[role="group"][aria-label="我的问法"]')
    expect(mine.findAll('[data-assistant-saved-question]')).toHaveLength(2)
    expect(mine.get('[data-assistant-save-question]').text()).toBe('把这次提问存为问法')
  })

  it('says the saved questions could not be loaded and retries, instead of showing an empty list', async () => {
    mocks.savedQuestions.mockRejectedValueOnce(new Error('offline'))
    const mounted = await mountChat()
    await openMenu(mounted)

    const failed = mounted.get('[data-assistant-saved-error]')
    expect(failed.text()).toContain('问法加载失败')
    expect(failed.attributes('role')).toBe('alert')
    expect(mounted.find('[data-assistant-saved-empty]').exists()).toBe(false)

    mocks.savedQuestions.mockResolvedValue(QUESTIONS)
    await failed.get('button').trigger('click')
    await flushPromises()

    expect(mocks.savedQuestions).toHaveBeenCalledTimes(2)
    expect(mounted.find('[data-assistant-saved-error]').exists()).toBe(false)
    expect(savedTitles(mounted)).toEqual(['逾期客户哪些客户逾期超过 30 天', '回款口径本月回款率按合同口径怎么算'])
  })

  it('filters the actions and the saved questions by the typed keyword', async () => {
    const mounted = await mountChat()
    await openMenu(mounted)
    await mounted.get('textarea[aria-label="客户沟通内容"]').setValue('/逾期')
    await flushPromises()

    expect(mounted.get('[data-assistant-slash-empty]').text()).toBe('未找到匹配的操作')
    expect(savedTitles(mounted)).toEqual(['逾期客户哪些客户逾期超过 30 天'])

    await mounted.get('textarea[aria-label="客户沟通内容"]').setValue('/联系人')
    await flushPromises()
    expect(mounted.findAll('[data-assistant-slash-option]').map((option) => option.attributes('data-assistant-slash-option'))).toEqual(['contact_create'])
  })

  it('says there are no saved questions yet and still offers to save one', async () => {
    mocks.savedQuestions.mockResolvedValue([])
    const mounted = await mountChat()
    await openMenu(mounted)

    expect(mounted.get('[data-assistant-saved-empty]').text()).toBe('还没有问法')
    expect(mounted.get('[data-assistant-save-question]').text()).toBe('把这次提问存为问法')
  })

  it('fills the composer from a saved question without sending', async () => {
    const mounted = await mountChat()
    await openMenu(mounted)
    // Enter / Space on a focused row fires click; the menu must act on it, not only on a mouse press.
    await mounted.get('[data-assistant-saved-question]').trigger('click')
    await flushPromises()
    expect(mounted.find('[data-assistant-slash-popover]').exists()).toBe(false)
    expect(composer(mounted).value).toBe('哪些客户逾期超过 30 天')
    expect(document.activeElement).toBe(composer(mounted))
    expect(mocks.text).not.toHaveBeenCalled()
  })

  it('opens the save dialog with the last asked question, or with what is typed', async () => {
    const mounted = await mountChat(view({ messages: [message('u', '本月回款率多少', null, 'user'), answer('acm_a:reply', '本月回款率 62%。')] }))
    await openMenu(mounted)
    await mounted.get('[data-assistant-save-question]').trigger('click')
    await flushPromises()

    expect(mounted.find('[data-assistant-slash-popover]').exists()).toBe(false)
    const dialog = mounted.get('[role="dialog"]')
    expect(dialog.text()).toContain('把这次提问存为问法')
    expect((dialog.get('#saved-question-content').element as HTMLTextAreaElement).value).toBe('本月回款率多少')
    // Typing a question and saving it from the menu offers the typed text instead.
    const cancel = dialog.findAll('button').find((button) => button.text() === '取消')
    if (cancel === undefined) throw new Error('missing dialog cancel button')
    await cancel.trigger('click')
    await flushPromises()
    expect(mounted.find('[role="dialog"]').exists()).toBe(false)
    await mounted.get('textarea[aria-label="客户沟通内容"]').setValue('刚输入的问题')
    await openMenu(mounted)
    await mounted.get('[data-assistant-save-question]').trigger('click')
    await flushPromises()
    expect((mounted.get('#saved-question-content').element as HTMLTextAreaElement).value).toBe('刚输入的问题')
  })

  it('asks before deleting a saved question and removes it only once confirmed', async () => {
    confirmDialog.mockResolvedValue(false)
    const mounted = await mountChat()
    await openMenu(mounted)
    await mounted.get('button[aria-label="删除问法 逾期客户"]').trigger('click')
    await flushPromises()

    expect(confirmDialog).toHaveBeenCalledWith('删掉问法「逾期客户」？', '删除问法', { confirmText: '删除', cancelText: '取消', variant: 'destructive' })
    expect(mocks.deleteSavedQuestion).not.toHaveBeenCalled()
    expect(savedTitles(mounted)).toHaveLength(2)

    confirmDialog.mockResolvedValue(true)
    await mounted.get('button[aria-label="删除问法 逾期客户"]').trigger('click')
    await flushPromises()
    expect(mocks.deleteSavedQuestion).toHaveBeenCalledWith('asq_1')
    expect(savedTitles(mounted)).toEqual(['回款口径本月回款率按合同口径怎么算'])
  })
})
