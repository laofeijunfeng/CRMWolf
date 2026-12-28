import { nextTick } from 'vue'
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
  it('keeps active filter chips visible and excludes sort/hidden-column summaries', () => {
    const wrapper = mount(ListViewStateSummary, { props: baseProps })

    expect(wrapper.text()).not.toContain('当前视图')
    expect(wrapper.text()).not.toContain('重点客户')
    expect(wrapper.text()).not.toContain('排序：')
    expect(wrapper.text()).not.toContain('已隐藏')
    expect(wrapper.get('.list-view-state-summary-filter').attributes('aria-label')).toBe('客户名称 包含 “Acme”')
    expect(wrapper.get('.list-view-state-summary-chip-body').text()).toContain('客户名称')
    expect(wrapper.get('.list-view-state-summary-chip-body').text()).toContain('包含')
    expect(wrapper.get('.list-view-state-summary-chip-body').text()).toContain('Acme')
  })

  it('scopes each removable delete control and edit trigger to its filter chip', async () => {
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
    expect(chips.map((chip) => chip.get('.list-view-state-summary-remove').attributes('aria-label'))).toEqual([
      '移除筛选：客户名称',
      '移除筛选：当前阶段',
    ])

    await chips[1]?.get('.list-view-state-summary-chip-body').trigger('click')
    expect(wrapper.emitted('edit-filter')).toEqual([['stage']])
  })

  it('emits single-filter removal and clear-filters actions without a trailing add control', async () => {
    const wrapper = mount(ListViewStateSummary, { props: baseProps })

    expect(wrapper.find('[aria-label="添加筛选条件"]').exists()).toBe(false)

    await wrapper.get('[aria-label="移除筛选：客户名称"]').trigger('click')
    expect(wrapper.emitted('remove-filter')).toEqual([['filter:name:contains:0']])

    const clearButton = wrapper.findAll('button').find((button) => button.text() === '清除')
    expect(clearButton).toBeDefined()
    await clearButton?.trigger('click')
    expect(wrapper.emitted('clear-filters')).toEqual([[]])
  })

  it('announces applying state for screen readers without inserting a visible banner and shows failure retry feedback', async () => {
    const applyingWrapper = mount(ListViewStateSummary, {
      props: { filters: [], sorts: [], hiddenColumnCount: 0, applying: true },
    })
    expect(applyingWrapper.find('.list-view-state-summary').exists()).toBe(false)
    expect(applyingWrapper.get('[role="status"]').classes()).toContain('sr-only')
    expect(applyingWrapper.get('[role="status"]').text()).toContain('正在应用视图…')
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

  it('places clear and save actions in order and emits save-view', async () => {
    const wrapper = mount(ListViewStateSummary, {
      props: { ...baseProps, saveViewEnabled: true },
    })

    const labels = wrapper.findAll('button').map((button) => button.text())
    const clearIndex = labels.indexOf('清除')
    const saveIndex = labels.indexOf('另存为视图')
    expect(clearIndex).toBeGreaterThan(-1)
    expect(saveIndex).toBe(clearIndex + 1)

    await wrapper.findAll('button').find((button) => button.text() === '另存为视图')?.trigger('click')
    expect(wrapper.emitted('save-view')).toEqual([[]])
  })

  it('collapses completely when no active filters remain, even if sorts or hidden columns exist', () => {
    const idle = mount(ListViewStateSummary, {
      props: { filters: [], sorts: [], hiddenColumnCount: 0, saveViewEnabled: true },
    })
    expect(idle.find('.list-view-state-summary').exists()).toBe(false)

    const sortAndHiddenOnly = mount(ListViewStateSummary, {
      props: { filters: [], sorts: baseProps.sorts, hiddenColumnCount: 2, saveViewEnabled: true },
    })
    expect(sortAndHiddenOnly.find('.list-view-state-summary').exists()).toBe(false)
    expect(sortAndHiddenOnly.text()).toBe('')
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
    expect(pill.attributes('aria-label')).toBe('累计进度 50% – 80%')
    expect(pill.get('.list-view-state-summary-chip-body').text()).toContain('累计进度')
    expect(pill.get('.list-view-state-summary-chip-body').text()).toContain('50% – 80%')
    await wrapper.get('.list-view-state-summary-remove').trigger('click')
    expect(wrapper.emitted('remove-filter')).toEqual([['filter:0:cumulative_progress_percent:between']])
  })

  it('collapses overflowing filter chips into a +N popover trigger when width is constrained', async () => {
    const manyFilters = Array.from({ length: 4 }, (_, idx) => ({
      id: `filter:field_${idx}:contains:${idx}`,
      field: `field_${idx}`,
      fieldLabel: `字段${idx + 1}`,
      operator: 'contains' as const,
      operatorLabel: '包含',
      valueLabel: `示例筛选值${idx + 1}`,
      removable: true,
    }))

    const wrapper = mount(ListViewStateSummary, {
      props: {
        filters: manyFilters,
        sorts: [],
        hiddenColumnCount: 0,
      },
    })

    const container = wrapper.get('.list-view-state-summary-filters').element as HTMLElement
    Object.defineProperty(container, 'clientWidth', { configurable: true, value: 320 })
    const measureItems = wrapper.findAll('.list-view-state-summary-measure-item')
    for (const item of measureItems) {
      ;(item.element as HTMLElement).getBoundingClientRect = (): DOMRect =>
        ({ width: 140, height: 26, top: 0, left: 0, right: 140, bottom: 26, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect
    }

    // Trigger recalculation by updating filters prop
    await wrapper.setProps({ filters: [...manyFilters] })
    await nextTick()
    await nextTick()

    const visibleChips = wrapper.findAll('.list-view-state-summary-filter')
    expect(visibleChips).toHaveLength(1)
    const overflowTrigger = wrapper.get('[data-testid="list-view-state-summary-overflow-trigger"]')
    expect(overflowTrigger.text()).toContain('+3')
  })

  it('renders the team shared view badge even when there are zero active filters', () => {
    const wrapper = mount(ListViewStateSummary, {
      props: {
        filters: [],
        sorts: [],
        hiddenColumnCount: 0,
        activeViewScope: 'team',
        activeViewName: '全队重点客户',
      },
    })

    expect(wrapper.find('.list-view-state-summary').exists()).toBe(true)
    const badge = wrapper.get('[data-testid="list-summary-team-badge"]')
    expect(badge.text()).toContain('团队共享视图')
  })

  it('shows update-team-view and save-view actions for managers and hides update-team-view for non-managers', async () => {
    const manager = mount(ListViewStateSummary, {
      props: {
        filters: [],
        sorts: [],
        hiddenColumnCount: 0,
        activeViewScope: 'team',
        activeViewName: '全队商机池',
        canManageTeamView: true,
        teamViewDirty: false,
      },
    })

    const updateBtn = manager.get('[data-testid="list-summary-update-team-view"]')
    const saveBtn = manager.get('[data-testid="list-summary-save-view"]')
    expect(updateBtn.text()).toContain('更新团队视图')
    expect(saveBtn.text()).toContain('另存为视图')

    await updateBtn.trigger('click')
    await saveBtn.trigger('click')
    expect(manager.emitted('update-team-view')).toEqual([[]])
    expect(manager.emitted('save-view')).toEqual([[]])

    const member = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        activeViewScope: 'team',
        activeViewName: '全队商机池',
        canManageTeamView: false,
        teamViewDirty: false,
        saveViewEnabled: true,
      },
    })

    expect(member.find('[data-testid="list-summary-update-team-view"]').exists()).toBe(false)
    expect(member.get('[data-testid="list-summary-save-view"]').text()).toContain('另存为视图')
  })

  it('renders role-appropriate anti-overwrite dirty banner actions and emits the corresponding events', async () => {
    const memberWrapper = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        activeViewScope: 'team',
        activeViewName: '华东商机',
        canManageTeamView: false,
        teamViewDirty: true,
        teamViewDirtySummary: '筛选条件、列底汇总',
      },
    })

    const memberBanner = memberWrapper.get('[data-testid="team-view-dirty-banner"]')
    expect(memberBanner.text()).toContain('华东商机')
    expect(memberBanner.text()).toContain('筛选条件、列底汇总')
    expect(memberBanner.find('[data-testid="team-view-update"]').exists()).toBe(false)
    expect(memberBanner.get('[data-testid="team-view-save-personal"]').text()).toContain('另存为我的视图')
    expect(memberBanner.get('[data-testid="team-view-restore"]').text()).toContain('恢复团队原版')

    await memberBanner.get('[data-testid="team-view-save-personal"]').trigger('click')
    await memberBanner.get('[data-testid="team-view-restore"]').trigger('click')
    expect(memberWrapper.emitted('save-personal-view')).toEqual([[]])
    expect(memberWrapper.emitted('restore-team-view')).toEqual([[]])

    const managerWrapper = mount(ListViewStateSummary, {
      props: {
        ...baseProps,
        activeViewScope: 'team',
        activeViewName: '华东商机',
        canManageTeamView: true,
        teamViewDirty: true,
        teamViewDirtySummary: '筛选条件',
      },
    })

    const managerBanner = managerWrapper.get('[data-testid="team-view-dirty-banner"]')
    expect(managerBanner.find('[data-testid="team-view-save-personal"]').exists()).toBe(false)
    expect(managerBanner.get('[data-testid="team-view-update"]').text()).toContain('更新团队视图')
    expect(managerBanner.get('[data-testid="team-view-save-as"]').text()).toContain('另存为视图')
    expect(managerBanner.get('[data-testid="team-view-restore"]').text()).toContain('恢复团队原版')

    await managerBanner.get('[data-testid="team-view-update"]').trigger('click')
    await managerBanner.get('[data-testid="team-view-save-as"]').trigger('click')
    await managerBanner.get('[data-testid="team-view-restore"]').trigger('click')
    expect(managerWrapper.emitted('update-team-view')).toEqual([[]])
    expect(managerWrapper.emitted('save-view')).toEqual([[]])
    expect(managerWrapper.emitted('restore-team-view')).toEqual([[]])
  })
})
