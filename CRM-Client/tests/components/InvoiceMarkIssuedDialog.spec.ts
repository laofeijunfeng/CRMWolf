import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h, nextTick, type VNode } from 'vue'
import InvoiceMarkIssuedDialog from '@/components/dialogs/InvoiceMarkIssuedDialog.vue'

vi.mock('vue-sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

vi.mock('@/api/invoice', () => ({
  default: { markIssued: vi.fn() },
}))

vi.mock('@/utils/confirmDialog', () => ({
  confirmDiscardChanges: vi.fn(),
}))

vi.mock('@/utils/errorHandler', () => ({
  handleApiError: vi.fn(),
}))

vi.mock('@/components/ui/dialog', () => {
  const passthrough = (tag = 'div'): ReturnType<typeof defineComponent> => defineComponent({
    setup: (_props, { slots, attrs }): (() => VNode) => () => h(tag, attrs, slots['default']?.()),
  })

  return {
    Dialog: defineComponent({
      props: { open: Boolean },
      emits: ['update:open'],
      setup: (props, { slots }): (() => VNode | null) => () =>
        (props.open ? h('section', { role: 'dialog' }, slots['default']?.()) : null),
    }),
    DialogContent: passthrough(),
    DialogHeader: passthrough(),
    DialogTitle: passthrough('h2'),
    DialogDescription: passthrough('p'),
    DialogFooter: passthrough(),
  }
})

let wrapper: VueWrapper | null = null

beforeEach(() => {
  Object.defineProperty(window.URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:invoice') })
  Object.defineProperty(window.URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

const mountDialog = async (): Promise<VueWrapper> => {
  wrapper = mount(InvoiceMarkIssuedDialog, {
    props: { open: true, applicationId: 7 },
    attachTo: document.body,
    global: { stubs: { FilePreviewDialog: true } },
  })
  await flushPromises()
  return wrapper
}

/** The user picks `file` in the OS dialog; the hidden input then reports it through `change`. */
const pick = async (dialog: VueWrapper, file: File): Promise<void> => {
  const input = dialog.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
  await nextTick()
}

const pdf = (name: string): File => new File(['x'], name, { type: 'application/pdf' })
const shownFileNames = (dialog: VueWrapper): string[] => dialog.findAll('.file-attachment__name').map(name => name.text())
const alertText = (dialog: VueWrapper): string => (dialog.find('[role="alert"]').exists()
  ? dialog.get('[role="alert"]').text()
  : '')

describe('InvoiceMarkIssuedDialog attachment', () => {
  it('keeps the chosen file when the replacement picked through 更换 is invalid', async () => {
    const dialog = await mountDialog()
    await pick(dialog, pdf('first.pdf'))
    expect(shownFileNames(dialog)).toEqual(['first.pdf'])

    await pick(dialog, new File(['x'], 'second.exe', { type: 'application/octet-stream' }))
    expect(shownFileNames(dialog)).toEqual(['first.pdf'])
    expect(alertText(dialog)).toBe('second.exe 文件类型不支持')
  })

  it('replaces the file and clears the message once a valid file is chosen', async () => {
    const dialog = await mountDialog()
    await pick(dialog, pdf('first.pdf'))
    await pick(dialog, new File(['x'], 'second.exe', { type: 'application/octet-stream' }))
    expect(alertText(dialog)).not.toBe('')

    await pick(dialog, pdf('second.pdf'))
    expect(shownFileNames(dialog)).toEqual(['second.pdf'])
    expect(alertText(dialog)).toBe('')
  })
})
