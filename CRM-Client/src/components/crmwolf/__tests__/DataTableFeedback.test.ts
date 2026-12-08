import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DataTable from '../DataTable.vue'
import MobileInfiniteSentinel from '../MobileInfiniteSentinel.vue'

const fields = [
  {
    key: 'name',
    label: '名称',
    type: 'text' as const,
    column: true,
  },
]

const baseProps = {
  fields,
  total: 1,
  page: 1,
  pageSize: 20,
  height: '400px',
}

describe('DataTable feedback states', () => {
  it('shows the initial loading skeleton without rendering an empty table', () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [],
        loading: true,
      },
    })

    expect(wrapper.findComponent({ name: 'LoadingSkeleton' }).exists()).toBe(true)
    expect(wrapper.find('.data-table-content').exists()).toBe(false)
    expect(wrapper.find('table').exists()).toBe(false)
  })

  it('shows a blocking error and emits retry when no previous data exists', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [],
        loadError: {
          title: '列表加载失败',
          description: '请重试',
        },
      },
    })

    expect(wrapper.text()).toContain('列表加载失败')
    const retry = wrapper.get('[data-testid="data-table-retry"]')
    await retry.trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })

  it('keeps previous rows visible and shows an inline retry for refresh errors', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [{ name: 'Acme' }],
        loadError: {
          title: '刷新失败',
          description: '当前显示旧数据',
        },
      },
    })

    expect(wrapper.text()).toContain('Acme')
    expect(wrapper.find('[data-testid="data-table-refresh-retry"]').exists()).toBe(true)
    await wrapper.get('[data-testid="data-table-refresh-retry"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })

  it('uses the not-created copy when an unfiltered business list is empty', () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [],
        emptyTitle: '暂无客户',
        emptyReason: 'not-created',
      },
    })

    expect(wrapper.text()).toContain('暂无客户')
    expect(wrapper.text()).toContain('创建第一条记录后，它会显示在这里')
  })

  it('uses the filtered empty-state copy when filters are active', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [],
        filters: [{ field: 'name', op: 'contains', value: 'missing' }],
      },
    })

    expect(wrapper.text()).toContain('未找到匹配结果')
    expect(wrapper.text()).toContain('请调整筛选条件或清除筛选后重试')
    const clearFilters = wrapper.get('[data-testid="data-table-clear-filters"]')
    await clearFilters.trigger('click')
    expect(wrapper.emitted('filter-reset')).toHaveLength(1)
  })

  it('does not leak custom no-data emptyTitle into filtered empty state', () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [],
        emptyTitle: '暂无客户',
        filters: [{ field: 'name', op: 'contains', value: 'missing' }],
      },
    })

    expect(wrapper.text()).toContain('未找到匹配结果')
    expect(wrapper.text()).not.toContain('暂无客户')
    expect(wrapper.text()).toContain('请调整筛选条件或清除筛选后重试')
  })

  it('keeps the explicit fixed height when fill strategy is used', () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [{ name: 'Acme' }],
        heightStrategy: 'fill',
        compactPagination: true,
      },
    })

    expect(wrapper.get('.data-table-card').classes()).toContain('data-table-card--fill')
    expect(wrapper.get('.data-table-card').attributes('style')).toContain('height: 400px')
    expect(wrapper.get('.data-table-footer').classes()).toContain('data-table-footer--compact')
  })

  it('moves vertical scrolling to the page when using the page strategy', () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [{ name: 'Acme' }],
        heightStrategy: 'page',
      },
    })

    expect(wrapper.get('.data-table-card').classes()).toContain('data-table-card--page')
    expect(wrapper.get('.data-table-card').attributes('style')).toBeUndefined()
    expect(wrapper.get('.data-table-content').classes()).toContain('data-table-content--page')
  })

  it('keeps fixed card height in chart and board modes so only the replacement region scrolls', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [{ name: 'Acme' }],
        heightStrategy: 'fill',
        viewDisplayMode: 'chart',
      },
      slots: {
        replacement: '<div data-testid="chart-replacement">Chart</div>',
      },
    })

    const card = wrapper.get('.data-table-card').element as HTMLElement
    expect(card.style.height).toBe('400px')
    expect(wrapper.find('.data-table-replacement [data-testid="chart-replacement"]').exists()).toBe(true)

    await wrapper.setProps({ viewDisplayMode: 'board' })
    expect(card.style.height).toBe('400px')

    await wrapper.setProps({ heightStrategy: 'page' })
    expect(card.style.height).toBe('')
  })

  it('supports selecting eligible rows and selecting the current page', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        data: [{ id: 1, name: 'Acme' }, { id: 2, name: 'Locked' }],
        selectable: true,
        getRowSelectable: (row: Record<string, unknown>) => row['name'] !== 'Locked',
      },
    })

    const rowCheckboxes = wrapper.findAll('.data-table tbody [role="checkbox"]')
    const headerCheckbox = wrapper.get('.data-table thead [role="checkbox"]')
    expect(rowCheckboxes).toHaveLength(2)
    const lockedCheckbox = rowCheckboxes[1]
    const eligibleCheckbox = rowCheckboxes[0]
    expect(lockedCheckbox?.attributes('disabled')).toBeDefined()
    expect(eligibleCheckbox).toBeDefined()

    await eligibleCheckbox?.trigger('click')
    const selectionEvents = wrapper.emitted('update:selectedRowKeys') ?? []
    expect(selectionEvents[selectionEvents.length - 1]?.[0]).toEqual([1])

    await headerCheckbox.trigger('click')
    const finalSelectionEvents = wrapper.emitted('update:selectedRowKeys') ?? []
    expect(finalSelectionEvents[finalSelectionEvents.length - 1]?.[0]).toEqual([1])
  })

})

describe('DataTable list-state summary actions', () => {
  it('removes the matching effective filter without using the effective-list index', async () => {
    const wrapper = mount(DataTable, {
      props: {
        ...baseProps,
        fields: [
          {
            key: 'status',
            label: '状态',
            type: 'enum' as const,
            column: true,
            options: [{ value: 'open', label: '处理中' }],
          },
          { key: 'name', label: '名称', type: 'text' as const, column: true },
        ],
        data: [{ status: 'open', name: 'Acme' }],
        filters: [
          { field: 'status', op: 'eq', value: 'open' },
          { field: 'name', op: 'contains', value: 'Acme' },
        ],
        effectiveFilters: [
          { field: 'name', op: 'contains', value: 'Acme' },
        ],
      },
    })

    await wrapper.get('[aria-label="移除筛选：名称"]').trigger('click')
    expect(wrapper.emitted('update:filters')?.[0]?.[0]).toEqual([
      { field: 'status', op: 'eq', value: 'open' },
    ])
    expect(wrapper.emitted('filter-apply')?.[0]?.[0]).toEqual([
      { field: 'status', op: 'eq', value: 'open' },
    ])
  })
})

describe('DataTable mobile infinite scroll', () => {
  it('infers mobile has-more from loaded rows versus total unless the caller overrides it', async () => {
    const wrapper = mount(DataTable, {
      props: { ...baseProps, total: 5, data: [{ name: 'Acme' }], mobileInfiniteScroll: true },
    })
    expect(wrapper.getComponent(MobileInfiniteSentinel).props('hasMore')).toBe(true)

    await wrapper.setProps({ total: 1 })
    expect(wrapper.getComponent(MobileInfiniteSentinel).props('hasMore')).toBe(false)

    await wrapper.setProps({ total: 5, mobileHasMore: false })
    expect(wrapper.getComponent(MobileInfiniteSentinel).props('hasMore')).toBe(false)
  })
})
