import { afterEach, describe, expect, it, vi } from 'vitest'
import { h } from 'vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import DetailRowList from '@/components/ui/detail-sheet/DetailRowList.vue'

interface TestItem {
  id: number
  name: string
}

// 各用例共用同一批夹具，行数由用例自己决定。
const items = (count: number): TestItem[] =>
  Array.from({ length: count }, (_, index) => ({ id: index + 1, name: `联系人 ${index + 1}` }))

const itemMain = ({ item }: { item: TestItem }): string => item.name

const rowIds = (wrapper: VueWrapper): (string | undefined)[] =>
  wrapper.findAll('[data-list-card-row-id]').map((row) => row.attributes('data-list-card-row-id'))

const moreBar = '[data-testid="detail-more-bar"]'

/** 手机视口：只有 (max-width: 767px) 命中 */
const stubMobileViewport = (): void => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === '(max-width: 767px)',
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }))
}

afterEach(() => vi.unstubAllGlobals())

describe('DetailRowList collapse', () => {
  it('shows two rows and folds the rest in place: the bar says how many, expands, then collapses back', async () => {
    const wrapper = mount(DetailRowList<TestItem>, {
      props: { items: items(5), unit: '位联系人' },
      slots: { itemMain },
    })

    expect(rowIds(wrapper)).toEqual(['1', '2'])
    expect(wrapper.get(moreBar).text()).toBe('展开其余 3 位联系人')
    expect(wrapper.get(moreBar).attributes('aria-expanded')).toBe('false')

    await wrapper.get(moreBar).trigger('click')
    expect(rowIds(wrapper)).toEqual(['1', '2', '3', '4', '5'])
    expect(wrapper.get(moreBar).text()).toBe('收起')
    expect(wrapper.get(moreBar).attributes('aria-expanded')).toBe('true')

    await wrapper.get(moreBar).trigger('click')
    expect(rowIds(wrapper)).toEqual(['1', '2'])
  })

  it('renders every row without a bar when collapse is disabled or the list fits', () => {
    const expanded = mount(DetailRowList<TestItem>, {
      props: { items: items(9), collapse: false },
      slots: { itemMain },
    })
    expect(rowIds(expanded)).toHaveLength(9)
    expect(expanded.find(moreBar).exists()).toBe(false)

    const fitting = mount(DetailRowList<TestItem>, {
      props: { items: items(2) },
      slots: { itemMain },
    })
    expect(rowIds(fitting)).toHaveLength(2)
    expect(fitting.find(moreBar).exists()).toBe(false)
  })

  it('opens itself when the record shown in the right pane is folded away, and can still be collapsed by hand', async () => {
    const wrapper = mount(DetailRowList<TestItem>, {
      props: { items: items(4), highlightedItemId: 1 },
      slots: { itemMain },
    })
    expect(rowIds(wrapper)).toEqual(['1', '2'])

    await wrapper.setProps({ highlightedItemId: 4 })
    expect(rowIds(wrapper)).toEqual(['1', '2', '3', '4'])
    expect(wrapper.get('[data-list-card-row-id="4"]').attributes('data-highlighted')).toBe('true')

    await wrapper.get(moreBar).trigger('click')
    expect(rowIds(wrapper)).toEqual(['1', '2'])
  })

  it('never folds on a phone', () => {
    stubMobileViewport()
    const wrapper = mount(DetailRowList<TestItem>, {
      props: { items: items(5) },
      slots: { itemMain },
    })
    expect(rowIds(wrapper)).toHaveLength(5)
    expect(wrapper.find(moreBar).exists()).toBe(false)
  })

  it('keeps row actions in the tab order', () => {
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
    } finally {
      wrapper.unmount()
    }
  })
})
