import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ListViewStateSummary from '../ListViewStateSummary.vue'

const baseProps = {
  filters: [{
    id: 'filter:name:contains:0',
    field: 'name',
    fieldLabel: '客户名称',
    operator: 'contains' as const,
    operatorLabel: '包含',
    valueLabel: 'Acme',
    removable: true,
  }],
  sorts: [{
    id: 'sort:0:updated_at:desc',
    field: 'updated_at',
    fieldLabel: '更新时间',
    direction: 'desc' as const,
    directionLabel: '最晚-最早',
    priority: 1,
  }],
  hiddenColumnCount: 2,
}

describe('ListViewStateSummary', () => {
  it('keeps the active list state visible after tools are closed', () => {
    const wrapper = mount(ListViewStateSummary, { props: baseProps })

    expect(wrapper.text()).not.toContain('当前视图')
    expect(wrapper.text()).not.toContain('重点客户')
    expect(wrapper.text()).toContain('客户名称 包含')
    expect(wrapper.text()).toContain('“Acme”')
    expect(wrapper.text()).toContain('排序：更新时间 ↓')
    expect(wrapper.text()).toContain('已隐藏 2 列')
    expect(wrapper.get('.list-view-state-summary-filter').attributes('aria-label')).toBe('客户名称 包含 “Acme”')
    expect(wrapper.get('.list-view-state-summary-filter').attributes('tabindex')).toBe('0')
  })
  it('scopes each removable delete control to its filter chip', () => {
    const wrapper = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        filters: [
          ...baseProps.filters,
          {
            id: 'filter:stage:not_in:1',
            field: 'stage',
            fieldLabel: '当前阶段',
            operator: 'not_in' as const,
            operatorLabel: '不属于',
            valueLabel: '已完成',
            removable: true,
          },
        ],
      },
    })

    const chips = wrapper.findAll('.list-view-state-summary-filter')

    expect(chips).toHaveLength(2)
    expect(chips.map(chip => chip.find('button').attributes('aria-label'))).toEqual([
      '移除筛选：客户名称',
      '移除筛选：当前阶段',
    ])
  })


  it('emits a single-filter removal and clear-filters actions', async () => {
    const wrapper = mount(ListViewStateSummary, { props: baseProps })

    await wrapper.get('[aria-label="移除筛选：客户名称"]').trigger('click')
    expect(wrapper.emitted('remove-filter')).toEqual([['filter:name:contains:0']])

    const clearButton = wrapper.findAll('button').find((button) => button.text() === '清除筛选')
    expect(clearButton).toBeDefined()
    await clearButton?.trigger('click')
    expect(wrapper.emitted('clear-filters')).toEqual([[]])
  })

  it('shows applying feedback and failure retry feedback', async () => {
    const applyingWrapper = mount(ListViewStateSummary, {
      props: { ...baseProps, applying: true },
    })
    expect(applyingWrapper.text()).toContain('正在应用视图…')
    expect(applyingWrapper.find('[role="alert"]').exists()).toBe(false)

    const errorWrapper = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        applying: false,
        applyError: {
          title: '视图应用失败',
          description: '当前仍显示上一次成功加载的列表，可重试应用该视图',
          retryable: true,
        },
      },
    })
    expect(errorWrapper.get('[role="alert"]').text()).toContain('当前仍显示上一次成功加载的列表')
    await errorWrapper.get('[role="alert"] button').trigger('click')
    expect(errorWrapper.emitted('retry-view-apply')).toEqual([[]])
  })

  it('places clear and save after filters, sorts, and hidden columns', async () => {
    const wrapper = mount(ListViewStateSummary, {
      props: { ...baseProps, saveViewEnabled: true },
    })

    const labels = wrapper.findAll('button').map((button) => button.text())
    const clearIndex = labels.indexOf('清除筛选')
    const saveIndex = labels.indexOf('另存为视图')
    expect(clearIndex).toBeGreaterThan(-1)
    expect(saveIndex).toBe(clearIndex + 1)

    await wrapper.findAll('button').find((button) => button.text() === '另存为视图')?.trigger('click')
    expect(wrapper.emitted('save-view')).toEqual([[]])
  })

  it('hides both actions when only the default list state remains', () => {
    const wrapper = mount(ListViewStateSummary, {
      props: { filters: [], sorts: [], hiddenColumnCount: 0, saveViewEnabled: true },
    })

    expect(wrapper.text()).toContain('无额外筛选')
    expect(wrapper.text()).not.toContain('清除筛选')
    expect(wrapper.text()).not.toContain('另存为视图')
  })

  it('shows both actions when only a sort or a hidden column remains', () => {
    const sortOnly = mount(ListViewStateSummary, {
      props: { filters: [], sorts: baseProps.sorts, hiddenColumnCount: 0, saveViewEnabled: true },
    })
    expect(sortOnly.text()).toContain('清除筛选')
    expect(sortOnly.text()).toContain('另存为视图')

    const hiddenOnly = mount(ListViewStateSummary, {
      props: { filters: [], sorts: [], hiddenColumnCount: 1, saveViewEnabled: true },
    })
    expect(hiddenOnly.text()).toContain('清除筛选')
    expect(hiddenOnly.text()).toContain('另存为视图')
  })

  it('keeps sort-only and hidden-only saves when those details are not drawn', () => {
    const chartSortOnly = mount(ListViewStateSummary, {
      props: {
        filters: [],
        sorts: baseProps.sorts,
        hiddenColumnCount: 2,
        saveViewEnabled: true,
        showSorts: false,
        showHiddenColumns: false,
        clearScope: 'filters',
      },
    })

    expect(chartSortOnly.text()).toContain('无额外筛选')
    expect(chartSortOnly.text()).not.toContain('排序：')
    expect(chartSortOnly.text()).not.toContain('已隐藏')
    expect(chartSortOnly.text()).not.toContain('清除筛选')
    expect(chartSortOnly.text()).toContain('另存为视图')

    const chartWithFilter = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        saveViewEnabled: true,
        showSorts: false,
        showHiddenColumns: false,
        clearScope: 'filters',
      },
    })
    expect(chartWithFilter.text()).toContain('客户名称 包含')
    expect(chartWithFilter.text()).not.toContain('排序：')
    expect(chartWithFilter.text()).not.toContain('已隐藏')
    expect(chartWithFilter.text()).toContain('清除筛选')
    expect(chartWithFilter.text()).toContain('另存为视图')
  })

  it('shows the sort on a board summary and clears only when a filter or sort is present', () => {
    const sortOnly = mount(ListViewStateSummary, {
      props: {
        filters: [],
        sorts: baseProps.sorts,
        hiddenColumnCount: 2,
        saveViewEnabled: true,
        showHiddenColumns: false,
        clearScope: 'filters-and-sorts',
      },
    })

    expect(sortOnly.text()).toContain('无额外筛选')
    expect(sortOnly.text()).toContain('排序：更新时间 ↓')
    expect(sortOnly.text()).not.toContain('已隐藏')
    expect(sortOnly.text()).toContain('清除筛选')
    expect(sortOnly.text()).toContain('另存为视图')

    const hiddenOnly = mount(ListViewStateSummary, {
      props: {
        filters: [],
        sorts: [],
        hiddenColumnCount: 2,
        saveViewEnabled: true,
        showHiddenColumns: false,
        clearScope: 'filters-and-sorts',
      },
    })
    expect(hiddenOnly.text()).toContain('无额外筛选')
    expect(hiddenOnly.text()).not.toContain('清除筛选')
    expect(hiddenOnly.text()).toContain('另存为视图')
  })

  it('renders plainValue range summary pills without operator label or quotes', async () => {
    const wrapper = mount(ListViewStateSummary, {
      props: {
        filters: [
          {
            id: 'filter:0:cumulative_progress_percent:between',
            field: 'cumulative_progress_percent',
            fieldLabel: '累计进度',
            operator: 'between',
            operatorLabel: '',
            valueLabel: '50% – 80%',
            value: [50, 80],
            plainValue: true,
            removable: true,
          },
        ],
        sorts: [],
        hiddenColumnCount: 0,
      },
    })

    const pill = wrapper.get('.list-view-state-summary-filter')
    expect(pill.text()).toBe('累计进度 50% – 80%')
    expect(pill.attributes('title')).toBe('累计进度 50% – 80%')
    await wrapper.get('.list-view-state-summary-remove').trigger('click')
    expect(wrapper.emitted('remove-filter')).toEqual([['filter:0:cumulative_progress_percent:between']])
  })
})
