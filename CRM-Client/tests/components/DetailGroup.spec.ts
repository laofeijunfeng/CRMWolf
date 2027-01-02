import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ListChecks, Plus } from 'lucide-vue-next'
import DetailGroup from '@/components/ui/detail-sheet/DetailGroup.vue'

afterEach(() => vi.unstubAllGlobals())

describe('DetailGroup', () => {
  it('renders a tone chip before the title when icon and tone are given, and no chip without an icon', () => {
    const withChip = mount(DetailGroup, { props: { title: '审批进度', icon: ListChecks, tone: 'info' } })
    expect(withChip.get('.grp__icon').attributes('data-tone')).toBe('info')
    expect(withChip.get('.grp__icon svg').exists()).toBe(true)
    expect(withChip.get('.grp__title').text()).toBe('审批进度')

    expect(mount(DetailGroup, { props: { title: '档案', tone: 'neutral' } }).find('.grp__icon').exists()).toBe(false)
  })

  it('squeezes an empty collection into the header line and keeps the add button', async () => {
    const wrapper = mount(DetailGroup, {
      props: { title: '关联客户', count: 0, countTestId: 'n', emptyText: '还没有关联客户', actionLabel: '添加关联客户', actionIcon: Plus },
      slots: { default: '<p data-testid="body">列表</p>' },
    })

    expect(wrapper.get('[role="status"]').text()).toBe('还没有关联客户')
    expect(wrapper.get('[data-testid="n"]').text()).toBe('0')
    expect(wrapper.find('[data-testid="body"]').exists()).toBe(false)

    await wrapper.get('.grp__btn').trigger('click')
    expect(wrapper.emitted('action')).toHaveLength(1)
  })

  it('does not report a count it has not loaded: loading and failure replace it, failure offers a retry', async () => {
    const wrapper = mount(DetailGroup, {
      props: { title: '开票信息', count: 0, countTestId: 'n', emptyText: '还没有开票信息', state: 'loading' },
      slots: { default: '<p data-testid="body">列表</p>' },
    })
    expect(wrapper.get('[role="status"]').text()).toBe('加载中…')
    expect(wrapper.find('[data-testid="n"]').exists()).toBe(false)

    await wrapper.setProps({ state: 'error' })
    expect(wrapper.get('[role="status"]').text()).toBe('加载失败')
    expect(wrapper.find('[data-testid="n"]').exists()).toBe(false)
    await wrapper.get('[aria-label="重试加载开票信息"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)

    await wrapper.setProps({ state: 'ready', count: 1 })
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="body"]').text()).toBe('列表')
  })

  it('leaves the empty state to the list on a phone', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === '(max-width: 767px)',
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }))
    const wrapper = mount(DetailGroup, {
      props: { title: '关联客户', count: 0, emptyText: '还没有关联客户' },
      slots: { default: '<p data-testid="body">列表自己的空态</p>' },
    })
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="body"]').text()).toBe('列表自己的空态')
  })
})
