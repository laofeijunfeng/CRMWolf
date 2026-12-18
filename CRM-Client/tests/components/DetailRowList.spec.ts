import { describe, expect, it } from 'vitest'
import { h } from 'vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import DetailRowList from '@/components/ui/detail-sheet/DetailRowList.vue'

interface TestItem {
  id: number
  name: string
}

// 三个用例共用同一批夹具，行数由用例自己决定。
const items = (count: number): TestItem[] =>
  Array.from({ length: count }, (_, index) => ({ id: index + 1, name: `商机 ${index + 1}` }))

const itemMain = ({ item }: { item: TestItem }): string => item.name

const rowIds = (wrapper: VueWrapper): (string | undefined)[] =>
  wrapper.findAll('[data-list-card-row-id]').map((row) => row.attributes('data-list-card-row-id'))

describe('DetailRowList collapse', () => {
  it('shows the first four rows behind a "还有 N 个" toggle and expands on click', async () => {
    const wrapper = mount(DetailRowList<TestItem>, {
      props: { title: '联系人', items: items(6) },
      slots: { itemMain },
    })

    expect(rowIds(wrapper)).toEqual(['1', '2', '3', '4'])
    expect(wrapper.get('.list-card-count').text()).toBe('6')
    expect(wrapper.get('.list-card-more').text()).toBe('还有 2 个')

    await wrapper.get('.list-card-more').trigger('click')

    expect(rowIds(wrapper)).toEqual(['1', '2', '3', '4', '5', '6'])
    expect(wrapper.find('.list-card-more').exists()).toBe(false)
  })

  it('renders every row without a toggle when collapse is disabled or the list fits', () => {
    const expanded = mount(DetailRowList<TestItem>, {
      props: { title: '跟进记录', items: items(9), collapse: false },
      slots: { itemMain },
    })
    expect(rowIds(expanded)).toHaveLength(9)
    expect(expanded.find('.list-card-more').exists()).toBe(false)

    const fitting = mount(DetailRowList<TestItem>, {
      props: { title: '联系人', items: items(4) },
      slots: { itemMain },
    })
    expect(rowIds(fitting)).toHaveLength(4)
    expect(fitting.find('.list-card-more').exists()).toBe(false)
  })

  it('keeps row actions in the tab order so keyboard focus can reveal them', () => {
    const wrapper = mount(DetailRowList<TestItem>, {
      attachTo: document.body,
      props: { title: '联系人', items: items(1) },
      slots: {
        itemMain,
        itemActions: () => h('button', { type: 'button', 'aria-label': '编辑联系人' }, '编辑'),
      },
    })

    try {
      const action = wrapper.get('.list-card-item-actions button')
      expect(action.attributes('tabindex')).toBeUndefined()
      ;(action.element as HTMLButtonElement).focus()
      expect(document.activeElement).toBe(action.element)
      expect(wrapper.get('.list-card-item-actions').element.contains(document.activeElement)).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })
})
