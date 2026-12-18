import { afterEach, describe, expect, it } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import RenameDialog from '@/components/crmwolf/RenameDialog.vue'
import { renameDialog } from '@/utils/renameDialog'

const activeField = (): HTMLInputElement => {
  const field = document.activeElement
  if (!(field instanceof HTMLInputElement)) throw new Error('the name field did not receive focus')
  return field
}

const submit = async (): Promise<void> => {
  const form = document.body.querySelector('form')
  if (form === null) throw new Error('form not rendered')
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await flushPromises()
}

describe('RenameDialog', () => {
  let wrapper: VueWrapper | undefined

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
    document.body.innerHTML = ''
  })

  it('focuses the name field with the current name selected and labels it as the caller asks', async () => {
    wrapper = mount(RenameDialog, { attachTo: document.body })
    const result = renameDialog({ title: '重命名会话', initialName: '旧名字', fieldLabel: '会话名称' })
    await flushPromises()

    const field = activeField()
    expect(field.value).toBe('旧名字')
    expect([field.selectionStart, field.selectionEnd]).toEqual([0, 3])
    expect(field.getAttribute('aria-label')).toBe('会话名称')
    expect(field.getAttribute('placeholder')).toBe('请输入会话名称')

    await submit()
    await expect(result).resolves.toBe('旧名字')
  })

  it('keeps the saved-view wording when the caller names no field', async () => {
    wrapper = mount(RenameDialog, { attachTo: document.body })
    const result = renameDialog({ initialName: '跟进中的我的客户' })
    await flushPromises()

    expect(activeField().getAttribute('aria-label')).toBe('视图名称')

    await submit()
    await expect(result).resolves.toBe('跟进中的我的客户')
  })
})
