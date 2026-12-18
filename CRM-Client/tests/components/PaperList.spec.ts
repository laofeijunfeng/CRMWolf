import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { mount } from '@vue/test-utils'
import PaperList from '@/components/ui/detail-sheet/PaperList.vue'

interface Contact {
  id: number
  name: string
  phone: string
  role: string
}

const columns = [
  { key: 'name', label: '姓名', width: 'minmax(0,1fr)' },
  { key: 'phone', label: '联系方式', width: 'minmax(0,1.4fr)' },
  { key: 'role', label: '角色', width: 'minmax(0,1fr)' },
  { key: 'acts', label: '操作', width: 'auto' },
]

const contacts: Contact[] = [
  { id: 1, name: '周远', phone: '13800000000', role: '决策人' },
  { id: 2, name: '林晓', phone: '13900000000', role: '使用者' },
]

const row = ({ item }: { item: Contact }) =>
  h('span', { 'data-name': item.name }, [item.name, item.phone, item.role])

const mountList = (props: Record<string, unknown> = {}) =>
  mount(PaperList<Contact>, { props: { columns, items: contacts, ...props }, slots: { row } })

describe('PaperList', () => {
  it('prints one column-header row and aligns every row to the same tracks', () => {
    const wrapper = mountList()

    expect(wrapper.findAll('.plist__hcell').map((cell) => cell.text())).toEqual(['姓名', '联系方式', '角色', '操作'])
    const tracks = wrapper.get('.plist__head').attributes('style')
    expect(tracks).toContain('minmax(0,1fr) minmax(0,1.4fr) minmax(0,1fr) auto')
    expect(wrapper.findAll('.plist__row').map((item) => item.attributes('style'))).toEqual([tracks, tracks])
    expect(wrapper.findAll('[data-name]').map((item) => item.text())).toEqual(['周远13800000000决策人', '林晓13900000000使用者'])
  })

  it('interactive rows act as buttons and ignore clicks that start in a nested control', async () => {
    const wrapper = mountList({
      interactive: (item: Contact) => item.id === 1,
      rowAriaLabel: (item: Contact) => `打开 ${item.name}`,
    })
    const rows = wrapper.findAll('.plist__row')

    expect(rows[0]!.attributes('role')).toBe('button')
    expect(rows[0]!.attributes('aria-label')).toBe('打开 周远')
    expect(rows[1]!.attributes('role')).toBeUndefined()

    await rows[0]!.trigger('keydown', { key: 'Enter' })
    await rows[1]!.trigger('click')
    expect(wrapper.emitted('row-click')).toEqual([[contacts[0]]])
  })

  it('keeps a click inside a nested button from opening the row', async () => {
    const wrapper = mount(PaperList<Contact>, {
      props: { columns, items: contacts, interactive: true },
      slots: { row: () => h('button', { type: 'button', class: 'edit' }, '编辑') },
    })

    await wrapper.get('.plist__row .edit').trigger('click')

    expect(wrapper.emitted('row-click')).toBeUndefined()
  })

  it('marks the highlighted row and leaves the empty state as a single line', () => {
    const highlighted = mountList({ highlightedItemId: 2 })
    expect(highlighted.get('[data-paper-row-id="2"]').attributes('aria-current')).toBe('true')
    expect(highlighted.get('[data-paper-row-id="2"]').classes()).toContain('is-highlighted')

    const empty = mountList({ items: [] })
    expect(empty.get('.plist__empty[role="status"]').text()).toBe('还没有')
    expect(empty.find('.plist__row').exists()).toBe(false)
  })
})
