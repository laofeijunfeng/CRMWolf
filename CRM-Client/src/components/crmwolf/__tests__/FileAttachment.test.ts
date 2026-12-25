import { afterEach, describe, expect, it, vi, type MockInstance } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import FileAttachment from '../FileAttachment.vue'
import type { FileAttachmentItem } from '@/types/fileAttachment'

let wrapper: VueWrapper | null = null

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

const mountAttachment = (props: Record<string, unknown> = {}): VueWrapper =>
  mount(FileAttachment, { props: { files: [], ...props }, attachTo: document.body })

const picker = (attachment: VueWrapper): { input: HTMLInputElement; click: MockInstance<HTMLInputElement['click']> } => {
  const input = attachment.get('input[type="file"]').element as HTMLInputElement
  return { input, click: vi.spyOn(input, 'click') }
}

/** The user picks `file` in the OS dialog; the hidden input then reports it through `change`. */
const choose = async (attachment: VueWrapper, input: HTMLInputElement, file: File): Promise<void> => {
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await attachment.get('input[type="file"]').trigger('change')
}

const chosen = (): FileAttachmentItem => ({ id: 'a.pdf', name: 'a.pdf', size: 2048, status: 'idle' })

describe('FileAttachment upload entry', () => {
  it('with no file the grey box is the only upload entry: a native button that opens the picker', async () => {
    wrapper = mountAttachment({ mode: 'manage', emptyText: '点击上传合同邮件附件' })
    const { click } = picker(wrapper)
    const box = wrapper.get('.file-attachment__empty')

    expect(box.element.tagName).toBe('BUTTON')
    expect((box.element as HTMLButtonElement).type).toBe('button')
    expect(box.text()).toBe('点击上传合同邮件附件')
    expect(wrapper.findAll('button')).toHaveLength(1)
    // Keyboard users go straight to the box: the hidden picker input is skipped by Tab.
    expect(wrapper.get('input[type="file"]').attributes('tabindex')).toBe('-1')

    await box.trigger('click')
    expect(click).toHaveBeenCalledTimes(1)
  })

  it('with a file the row offers 更换, which opens the picker and hands the newly chosen file to upload', async () => {
    wrapper = mountAttachment({ mode: 'manage', files: [chosen()], emptyText: '点击上传合同邮件附件' })
    const { input, click } = picker(wrapper)
    expect(wrapper.find('.file-attachment__empty').exists()).toBe(false)
    const replace = wrapper.findAll('button').find(button => button.text() === '更换')
    expect(replace).toBeDefined()

    await replace?.trigger('click')
    expect(click).toHaveBeenCalledTimes(1)

    const next = new File(['x'], 'b.pdf', { type: 'application/pdf' })
    await choose(wrapper, input, next)
    expect(wrapper.emitted('upload')).toEqual([[[next]]])
    expect(wrapper.emitted('remove')).toBeUndefined()
  })

  it('while disabled the grey box is disabled and does not open the picker', async () => {
    wrapper = mountAttachment({ mode: 'manage', disabled: true, emptyText: '点击上传合同邮件附件' })
    const { click } = picker(wrapper)
    const box = wrapper.get('.file-attachment__empty')

    expect((box.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.get('input[type="file"]').attributes('disabled')).toBeDefined()
    await box.trigger('click')
    expect(click).not.toHaveBeenCalled()
  })

  it('while disabled 更换 is disabled and does not open the picker', async () => {
    wrapper = mountAttachment({ mode: 'manage', disabled: true, files: [chosen()] })
    const { click } = picker(wrapper)
    const replace = wrapper.get('.file-attachment__replace')

    expect((replace.element as HTMLButtonElement).disabled).toBe(true)
    await replace.trigger('click')
    expect(click).not.toHaveBeenCalled()
  })

  it('read-only stays a plain empty state: no button, no picker, no 更换', async () => {
    wrapper = mountAttachment({ mode: 'readonly', emptyText: '还没有合同附件' })
    const box = wrapper.get('.file-attachment__empty')
    expect(box.element.tagName).toBe('DIV')
    expect(wrapper.find('input[type="file"]').exists()).toBe(false)
    expect(wrapper.findAll('button')).toHaveLength(0)
    wrapper.unmount()

    wrapper = mountAttachment({ mode: 'readonly', files: [chosen()] })
    expect(wrapper.findAll('button').map(button => button.attributes('aria-label'))).toEqual(['下载a.pdf'])
  })

  it('an invalid file only reports the problem, so the caller keeps the file it already holds', async () => {
    wrapper = mountAttachment({ mode: 'manage', files: [chosen()], accept: '.pdf', maxSizeMb: 1 })
    const { input } = picker(wrapper)
    const oversized = new File(['12345'], 'big.pdf', { type: 'application/pdf' })
    Object.defineProperty(oversized, 'size', { value: 2 * 1024 * 1024 })

    await choose(wrapper, input, oversized)
    expect(wrapper.emitted('upload')).toBeUndefined()
    expect(wrapper.emitted('error')).toEqual([['big.pdf 超过 1MB 限制']])

    const valid = new File(['x'], 'b.pdf', { type: 'application/pdf' })
    await choose(wrapper, input, valid)
    expect(wrapper.emitted('upload')).toEqual([[[valid]]])
  })
})
