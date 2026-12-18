import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SavedQuestionView } from '@/schemas/assistantSettings'

const apiMocks = vi.hoisted(() => ({
  createSavedQuestion: vi.fn(),
}))
const confirmDiscardChanges = vi.hoisted(() => vi.fn())

vi.mock('@/api/assistantSettings', () => ({ assistantSettingsApi: apiMocks }))
vi.mock('@/utils/confirmDialog', () => ({ confirmDiscardChanges }))

import SavedQuestionsDialog from '../SavedQuestionsDialog.vue'

const CONTENT = '本月回款率比上月降了多少，主要差在哪几个客户'
const QUESTION: SavedQuestionView = {
  public_id: 'asq_1', title: '本月回款率比上月降了多少', content: CONTENT, last_modified_time: '2026-12-18T09:30:00'
}

const httpError = (status: number, detail?: string): Error => Object.assign(new Error(`Request failed with status code ${status}`), {
  isAxiosError: true,
  response: { status, data: detail === undefined ? {} : { detail } }
})

let wrapper: VueWrapper | undefined

const mountDialog = async (initialContent: string): Promise<VueWrapper> => {
  wrapper = mount(SavedQuestionsDialog, { props: { open: true, initialContent }, attachTo: document.body })
  await flushPromises()
  return wrapper
}

const field = (id: string): HTMLElement => {
  const element = document.getElementById(id)
  if (element === null) throw new Error(`field not rendered: ${id}`)
  return element
}

const buttonByText = (label: string): HTMLButtonElement => {
  const button = Array.from(document.body.querySelectorAll<HTMLButtonElement>('button'))
    .find(candidate => candidate.textContent?.trim() === label)
  if (button === undefined) throw new Error(`button not rendered: ${label}`)
  return button
}

const submit = async (): Promise<void> => {
  const form = document.body.querySelector('form')
  if (form === null) throw new Error('form not rendered')
  await new DOMWrapper(form).trigger('submit')
  await flushPromises()
}

beforeEach(() => {
  vi.clearAllMocks()
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('SavedQuestionsDialog', () => {
  it('prefills the title with the first 12 characters of the question and the content in full', async () => {
    await mountDialog(CONTENT)

    expect((field('saved-question-title') as HTMLInputElement).value).toBe('本月回款率比上月降了多少')
    expect((field('saved-question-content') as HTMLTextAreaElement).value).toBe(CONTENT)
    expect(document.body.textContent).toContain('把这次提问存为问法')
  })

  it('saves the question with a retry-safe request id and hands the result back', async () => {
    apiMocks.createSavedQuestion.mockResolvedValue(QUESTION)
    const mounted = await mountDialog(CONTENT)

    await submit()

    expect(apiMocks.createSavedQuestion).toHaveBeenCalledOnce()
    const payload = apiMocks.createSavedQuestion.mock.calls[0]?.[0] as { title?: string; content?: string; client_request_id?: string } | undefined
    expect(payload).toMatchObject({ title: '本月回款率比上月降了多少', content: CONTENT })
    expect(typeof payload?.client_request_id).toBe('string')
    expect(mounted.emitted('saved')).toEqual([[QUESTION]])
    expect(mounted.emitted('update:open')).toEqual([[false]])
  })

  it('shows the server explanation inline when the limit is reached', async () => {
    apiMocks.createSavedQuestion.mockRejectedValue(httpError(422, '问法最多保存 50 条，请先删除一些'))
    const mounted = await mountDialog(CONTENT)

    await submit()

    const alert = document.body.querySelector('[role="alert"]')
    expect(alert?.textContent).toBe('问法最多保存 50 条，请先删除一些')
    expect(alert?.id).toBe('saved-question-error')
    // The explanation is announced by receiving focus, which only exists once it is on screen.
    expect(document.activeElement).toBe(alert)
    expect(mounted.emitted('saved')).toBeUndefined()
  })

  it('refuses to save an empty question without calling the server', async () => {
    const mounted = await mountDialog('')

    await submit()

    expect(document.body.textContent).toContain('请填写标题')
    expect(document.body.textContent).toContain('请填写内容')
    expect(apiMocks.createSavedQuestion).not.toHaveBeenCalled()
    expect(mounted.emitted('saved')).toBeUndefined()
  })

  it('closes an untouched dialog right away but guards edits with a discard confirmation', async () => {
    confirmDiscardChanges.mockResolvedValue(false)
    const mounted = await mountDialog(CONTENT)

    await new DOMWrapper(buttonByText('取消')).trigger('click')
    await flushPromises()
    expect(confirmDiscardChanges).not.toHaveBeenCalled()
    expect(mounted.emitted('update:open')).toEqual([[false]])
  })

  it('keeps the dialog open when the user decides to keep editing', async () => {
    confirmDiscardChanges.mockResolvedValue(false)
    const mounted = await mountDialog(CONTENT)
    await new DOMWrapper(field('saved-question-title')).setValue('回款率为什么降了')

    await new DOMWrapper(buttonByText('取消')).trigger('click')
    await flushPromises()

    expect(confirmDiscardChanges).toHaveBeenCalledWith('close')
    expect(mounted.emitted('update:open')).toBeUndefined()

    confirmDiscardChanges.mockResolvedValue(true)
    await new DOMWrapper(buttonByText('取消')).trigger('click')
    await flushPromises()
    expect(mounted.emitted('update:open')).toEqual([[false]])
  })
})
