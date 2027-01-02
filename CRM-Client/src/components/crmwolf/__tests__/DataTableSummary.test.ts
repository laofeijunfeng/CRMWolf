import { ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'vue-sonner'
import DataTable from '../DataTable.vue'
import DataTableSummaryRow from '../DataTableSummaryRow.vue'
import MobileListSummaryBar, { type MobileSummaryMetricConfig } from '../MobileListSummaryBar.vue'
import type { DataTableColumn, ListFieldDefinition } from '../listFieldCatalog'
import { listSummaryApi, serializeListSummaryRequest, type ListSummaryResponse } from '@/api/listSummary'
import { viewPreferenceApi, type ViewPreferenceConfig } from '@/api/viewPreference'
import { useListSummary } from '@/composables/useListSummary'
import { sanitizeTeamViewFiltersByPermission } from '@/utils/teamViewSanitizer'

vi.mock('vue-sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
}))

const sampleSummaryData: ListSummaryResponse = {
  total: 128,
  columns: {
    opportunity_name: {
      kind: 'text',
      sum: null,
      avg: null,
      max: null,
      min: null,
      empty_count: 0,
      filled_count: 128,
    },
    total_amount: {
      kind: 'currency',
      sum: 24860000,
      avg: 194218.75,
      max: 2500000,
      min: 10000,
      empty_count: 3,
      filled_count: 125,
    },
    expected_closing_date: {
      kind: 'date',
      sum: null,
      avg: null,
      max: null,
      min: null,
      empty_count: 5,
      filled_count: 123,
    },
    win_probability: {
      kind: 'percent',
      sum: null,
      avg: 62.5,
      max: 100,
      min: 10,
      empty_count: 0,
      filled_count: 128,
    },
    secret_margin: {
      kind: 'currency',
      sum: 880000,
      avg: 6875,
      max: 50000,
      min: 1000,
      empty_count: 0,
      filled_count: 128,
    },
  },
  hidden_columns: ['secret_margin'],
}

const summaryColumns: DataTableColumn[] = [
  {
    key: 'opportunity_name',
    title: '商机名称',
    summary: { apiKey: 'opportunity_name', kind: 'text', defaultMetric: 'none' },
  },
  {
    key: 'total_amount',
    title: '预计金额',
    align: 'right',
    summary: { apiKey: 'total_amount', kind: 'currency', defaultMetric: 'sum' },
  },
  {
    key: 'expected_closing_date',
    title: '预计结单日期',
    summary: { apiKey: 'expected_closing_date', kind: 'date', defaultMetric: 'empty_count', warnWhenEmpty: true },
  },
  {
    key: 'secret_margin',
    title: '毛利额',
    align: 'right',
    summary: { apiKey: 'secret_margin', kind: 'currency', defaultMetric: 'sum' },
  },
]

const mountedWrappers: VueWrapper[] = []

function trackMount<T extends VueWrapper>(wrapper: T): T {
  mountedWrappers.push(wrapper)
  return wrapper
}

afterEach(() => {
  while (mountedWrappers.length > 0) {
    mountedWrappers.pop()?.unmount()
  }
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('DataTableSummaryRow', () => {
  function mountSummaryRow(propsOverrides: Record<string, unknown> = {}): VueWrapper {
    return trackMount(
      mount(DataTableSummaryRow, {
        attachTo: document.body,
        props: {
          columns: summaryColumns,
          selectable: false,
          hasDesktopRowActions: false,
          showLeftShadow: false,
          showRightShadow: false,
          getFixedOffset: () => undefined,
          summaryData: sampleSummaryData,
          loading: false,
          error: null,
          summaryPreferences: {},
          total: 128,
          unit: '条',
          ...propsOverrides,
        },
      }),
    )
  }

  it('renders dataset scope badge, currency pill, warning tone for empty_count, and suppresses hidden_columns', () => {
    const wrapper = mountSummaryRow()

    const firstCell = wrapper.get('.summary-first-cell')
    expect(firstCell.text()).toContain('全部 128 条汇总')
    expect(firstCell.text()).not.toContain('翻页不变')
    expect(wrapper.text()).not.toContain('点列切换')
    const amountCell = wrapper.get('[data-testid="summary-cell-total_amount"]')
    expect(amountCell.classes()).toContain('summary-metric-trigger--currency')
    expect(amountCell.text()).toContain('合计')
    expect(amountCell.text()).toContain('¥24,860,000.00')

    const dateCell = wrapper.get('[data-testid="summary-cell-expected_closing_date"]')
    expect(dateCell.classes()).toContain('summary-metric-trigger--warning')
    expect(dateCell.text()).toContain('未填')
    expect(dateCell.text()).toContain('5 条')

    // hidden_columns entry must not render an interactive summary button
    expect(wrapper.find('[data-testid="summary-cell-secret_margin"]').exists()).toBe(false)
  })

  it('opens precomputed metric popover on click and emits select-metric for metric and none selections', async () => {
    const wrapper = mountSummaryRow()

    const amountTrigger = wrapper.get('[data-testid="summary-cell-total_amount"]')
    await amountTrigger.trigger('click')
    await flushPromises()

    const popover = document.body.querySelector('[data-testid="summary-popover-total_amount"]')
    expect(popover).not.toBeNull()
    expect(popover?.textContent).toContain('合计')
    expect(popover?.textContent).toContain('¥24,860,000.00')
    expect(popover?.textContent).toContain('平均值')
    expect(popover?.textContent).toContain('¥194,218.75')
    expect(popover?.textContent).toContain('最大值')
    expect(popover?.textContent).toContain('最小值')
    expect(popover?.textContent).toContain('未填数')
    expect(popover?.textContent).toContain('不显示此列汇总')

    popover?.querySelector<HTMLButtonElement>('[data-testid="summary-option-total_amount-avg"]')?.click()
    await flushPromises()
    expect(wrapper.emitted('select-metric')).toEqual([['total_amount', 'avg']])

    // Reopen and choose "不显示此列汇总"
    await amountTrigger.trigger('click')
    await flushPromises()
    document.body
      .querySelector<HTMLButtonElement>('[data-testid="summary-option-total_amount-none"]')
      ?.click()
    await flushPromises()
    expect(wrapper.emitted('select-metric')).toEqual([
      ['total_amount', 'avg'],
      ['total_amount', 'none'],
    ])
  })

  it('renders loading skeleton and error retry banner states', async () => {
    const skeletonWrapper = mountSummaryRow({
      summaryData: null,
      loading: true,
    })
    expect(skeletonWrapper.get('tr[aria-busy="true"]').findAll('.summary-skeleton').length).toBeGreaterThan(0)
    expect(skeletonWrapper.find('[data-testid="summary-cell-total_amount"]').exists()).toBe(false)

    const errorWrapper = mountSummaryRow({
      summaryData: null,
      loading: false,
      error: '服务端超时',
    })
    const alertRow = errorWrapper.get('tr[role="alert"]')
    expect(alertRow.text()).toContain('汇总计算失败')
    await errorWrapper.get('[data-testid="data-table-summary-retry"]').trigger('click')
    expect(errorWrapper.emitted('retry')).toEqual([[]])
  })
  it('keeps zero currency/numeric summary metrics in neutral tone without blue/brand highlight (CRM-338)', () => {
    const zeroSummary: ListSummaryResponse = {
      total: 3,
      columns: {
        total_amount: { kind: 'currency', sum: 0, avg: 0, min: 0, max: 0, filled_count: 3, empty_count: 0 },
      },
      hidden_columns: [],
    }
    const wrapper = mountSummaryRow({
      total: 3,
      summaryData: zeroSummary,
    })
    const amountCell = wrapper.get('[data-testid="summary-cell-total_amount"]')
    expect(amountCell.classes()).not.toContain('summary-metric-trigger--currency')

    const selectedWrapper = mountSummaryRow({
      total: 3,
      summaryData: zeroSummary,
      selectable: true,
      selectedRows: [{ id: 1, opportunity_name: '项目零', total_amount: 0, owner_name: '张三' }],
    })
    expect(selectedWrapper.get('[data-testid="data-table-selected-subtotal-badge"]').text()).toBe('已选小计')
    expect(selectedWrapper.get('.summary-first-cell').text()).toContain('全量 3 条')
    const selectedAmountCell = selectedWrapper.get('[data-testid="summary-cell-total_amount"]')
    expect(selectedAmountCell.classes()).not.toContain('!text-brand')
    expect(selectedAmountCell.classes()).not.toContain('summary-metric-trigger--currency')
  })

  it("counts empty records in the list's own unit, in both the dataset and the selection subtotal (CRM-338)", () => {
    const dateCell = '[data-testid="summary-cell-expected_closing_date"]'
    expect(mountSummaryRow({ unit: '份' }).get(dateCell).text()).toContain('5 份')

    const selection = mountSummaryRow({ unit: '份', selectable: true, selectedRows: [{ id: 1, expected_closing_date: null }] })
    expect(selection.get(dateCell).text()).toContain('1 份')
  })
})

describe('MobileListSummaryBar', () => {
  const mobileMetrics: MobileSummaryMetricConfig[] = [
    { apiKey: 'total_amount', label: '预计总额', metric: 'sum', compact: true },
    { apiKey: 'secret_margin', label: '毛利总额', metric: 'sum', compact: true },
    { apiKey: 'expected_closing_date', label: '未填日期', metric: 'empty_count', warnWhenPositive: true },
  ]

  it('formats compact currency, strips hidden_columns, and applies warning tone', () => {
    const wrapper = trackMount(
      mount(MobileListSummaryBar, {
        props: {
          summaryData: sampleSummaryData,
          loading: false,
          error: null,
          metrics: mobileMetrics,
          total: 128,
          unit: '条',
        },
      }),
    )

    expect(wrapper.get('.mobile-summary-bar__total').text()).toBe('共 128 条')
    const tiles = wrapper.findAll('.mobile-summary-bar__tile')
    expect(tiles).toHaveLength(2)
    expect(tiles[0]?.text()).toContain('预计总额')
    expect(tiles[0]?.text()).toContain('¥2,486.0万')
    expect(tiles[1]?.text()).toContain('未填日期')
    expect(tiles[1]?.text()).toContain('5 条')
    expect(tiles[1]?.get('.mobile-summary-bar__value').classes()).toContain('is-warning')
    expect(wrapper.text()).not.toContain('毛利总额')
  })

  it('auto-hides when total is 0 and renders error retry when error is present', async () => {
    const emptyWrapper = trackMount(
      mount(MobileListSummaryBar, {
        props: {
          summaryData: { total: 0, columns: {}, hidden_columns: [] },
          loading: false,
          error: null,
          metrics: mobileMetrics,
          total: 0,
        },
      }),
    )
    expect(emptyWrapper.find('[data-testid="mobile-list-summary-bar"]').exists()).toBe(false)

    const errorWrapper = trackMount(
      mount(MobileListSummaryBar, {
        props: {
          summaryData: null,
          loading: false,
          error: '网络错误',
          metrics: mobileMetrics,
          total: 0,
        },
      }),
    )
    expect(errorWrapper.get('[role="alert"]').text()).toContain('汇总计算失败')
    await errorWrapper.get('[data-testid="mobile-summary-retry"]').trigger('click')
    expect(errorWrapper.emitted('retry')).toEqual([[]])
  })
})

describe('DataTable summary integration', () => {
  const tableFields: ListFieldDefinition[] = [
    { key: 'opportunity_name', label: '商机名称', type: 'text', column: true },
    {
      key: 'total_amount',
      label: '预计金额',
      type: 'number',
      column: { align: 'right' },
      summary: { kind: 'currency', defaultMetric: 'sum' },
    },
    { key: 'owner_name', label: '负责人', type: 'text', column: true },
  ]

  const tableRows = [
    { id: 1, opportunity_name: '项目 A', total_amount: 100000, owner_name: '张三' },
  ]

  it('omits redundant total-text in pagination footer when summary row is visible (CRM-338)', () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 120,
          page: 2,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: sampleSummaryData,
        },
      }),
    )

    expect(wrapper.find('.total-text').exists()).toBe(false)
    expect(wrapper.find('.data-table-pagination').exists()).toBe(true)
    expect(wrapper.get('.data-table-card').classes()).toContain('data-table-card--has-summary')
  })

  it('reports the total in the footer and mobile list end again when the summary fails (CRM-338)', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 120,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: sampleSummaryData,
          mobileInfiniteScroll: true,
          mobileHasMore: false,
        },
      }),
    )
    expect(wrapper.find('.total-text').exists()).toBe(false)
    expect(wrapper.get('.mobile-infinite-caption--done').text()).toBe('已加载全部')

    await wrapper.setProps({ summaryError: '汇总计算失败', summaryData: null })

    expect(wrapper.get('[data-testid="data-table-summary-row"]').text()).toContain('汇总计算失败')
    expect(wrapper.get('.total-text').text()).toBe('共 120 条')
    expect(wrapper.get('.mobile-infinite-caption--done').text()).toBe('已展示全部 120 条')
  })

  it('hides desktop summary row when no visible numeric/currency/percent column exists or all are hidden_columns (1A)', async () => {
    const nonNumericFields: ListFieldDefinition[] = [
      { key: 'name', label: '名称', type: 'text', column: true, summary: { kind: 'text', defaultMetric: 'none' } },
      { key: 'city', label: '城市', type: 'text', column: true },
    ]
    const nonNumericWrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: nonNumericFields,
          data: [{ id: 1, name: '客户 A', city: '上海' }],
          rowKey: 'id',
          total: 10,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: { total: 10, columns: {}, hidden_columns: [] },
        },
      }),
    )
    expect(nonNumericWrapper.find('[data-testid="data-table-summary-row"]').exists()).toBe(false)
    expect(nonNumericWrapper.get('.data-table-card').classes()).not.toContain('data-table-card--has-summary')

    const permissionHiddenWrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 120,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: { ...sampleSummaryData, hidden_columns: ['total_amount'] },
        },
      }),
    )
    expect(permissionHiddenWrapper.find('[data-testid="data-table-summary-row"]').exists()).toBe(false)
    expect(permissionHiddenWrapper.get('.data-table-card').classes()).not.toContain('data-table-card--has-summary')
  })

  it('preserves columns when saving summary preference and preserves summaries when saving columns (Edge Case #8)', async () => {
    const storedColumns = [
      { key: 'total_amount', order: 0, visible: true },
      { key: 'owner_name', order: 10, visible: false },
    ]
    const initialConfig: ViewPreferenceConfig = {
      version: 1,
      columns: storedColumns,
      summaries: { total_amount: 'sum' },
    }

    vi.spyOn(viewPreferenceApi, 'get').mockResolvedValue({
      view_key: 'opportunities.list',
      personal: null,
      team: null,
      effective_scope: 'personal',
      effective_config: initialConfig,
    })

    const saveSpy = vi.spyOn(viewPreferenceApi, 'save').mockImplementation(async (_viewKey, request) => ({
      view_key: 'opportunities.list',
      personal: null,
      team: null,
      effective_scope: request.scope,
      effective_config: request.config,
    }))

    const wrapper = trackMount(
      mount(DataTable, {
        attachTo: document.body,
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 128,
          page: 1,
          pageSize: 20,
          viewKey: 'opportunities.list',
          columnConfigEnabled: true,
          columnPreferenceMode: 'default',
          summaryEnabled: true,
          summaryData: sampleSummaryData,
        },
      }),
    )
    await flushPromises()

    // Step 1: Selecting a summary metric in default mode must preserve existing columns
    await wrapper.get('[data-testid="summary-cell-total_amount"]').trigger('click')
    await flushPromises()
    document.body
      .querySelector<HTMLButtonElement>('[data-testid="summary-option-total_amount-avg"]')
      ?.click()
    await flushPromises()

    expect(saveSpy).toHaveBeenCalledTimes(1)
    expect(saveSpy.mock.calls[0]?.[1]?.config.columns).toEqual(storedColumns)
    expect(saveSpy.mock.calls[0]?.[1]?.config.summaries).toEqual({ total_amount: 'avg' })

    // Step 2: Saving columns via 字段配置 must preserve the updated summaries
    const colConfigTrigger = Array.from(document.body.querySelectorAll('button')).find((button) => (
      button.textContent?.includes('字段配置') === true
      || button.getAttribute('aria-label')?.includes('字段配置') === true
    ))
    expect(colConfigTrigger).toBeDefined()
    colConfigTrigger?.click()
    await flushPromises()
    const saveColumnsBtn = Array.from(document.body.querySelectorAll('button')).find((button) => (
      button.textContent?.replace(/\s+/g, '') === '保存'
    ))
    expect(saveColumnsBtn).toBeDefined()
    saveColumnsBtn?.click()
    await flushPromises()

    expect(saveSpy).toHaveBeenCalledTimes(2)
    expect(saveSpy.mock.calls[1]?.[1]?.config.summaries).toEqual({ total_amount: 'avg' })
    expect(saveSpy.mock.calls[1]?.[1]?.config.columns).toEqual(storedColumns)
  })

  it('rolls back optimistic localDefaultSummaries when viewPreferenceApi.save rejects', async () => {
    const initialConfig: ViewPreferenceConfig = {
      version: 1,
      columns: [{ key: 'total_amount', order: 0, visible: true }],
      summaries: { total_amount: 'sum' },
    }

    vi.spyOn(viewPreferenceApi, 'get').mockResolvedValue({
      view_key: 'opportunities.list',
      personal: null,
      team: null,
      effective_scope: 'personal',
      effective_config: initialConfig,
    })
    vi.spyOn(viewPreferenceApi, 'save').mockRejectedValueOnce(new Error('network error'))

    const wrapper = trackMount(
      mount(DataTable, {
        attachTo: document.body,
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 128,
          page: 1,
          pageSize: 20,
          viewKey: 'opportunities.list',
          columnConfigEnabled: true,
          columnPreferenceMode: 'default',
          summaryEnabled: true,
          summaryData: sampleSummaryData,
        },
      }),
    )
    await flushPromises()

    const amountCell = wrapper.get('[data-testid="summary-cell-total_amount"]')
    expect(amountCell.text()).toContain('合计')
    expect(amountCell.text()).toContain('¥24,860,000.00')

    await amountCell.trigger('click')
    await flushPromises()
    document.body
      .querySelector<HTMLButtonElement>('[data-testid="summary-option-total_amount-avg"]')
      ?.click()
    await flushPromises()

    expect(toast.error).toHaveBeenCalledWith('汇总设置保存失败')
    expect(wrapper.get('[data-testid="summary-cell-total_amount"]').text()).toContain('合计')
    expect(wrapper.get('[data-testid="summary-cell-total_amount"]').text()).toContain('¥24,860,000.00')
    const summaryChanges = wrapper.emitted('summary-change')
    expect(summaryChanges?.[summaryChanges.length - 1]).toEqual([{ total_amount: 'sum' }])
  })

  it('docks the summary bar outside the main scrolling table between scroll stage and footer, with batch bar above it', () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          selectable: true,
          selectedRowKeys: [1],
          total: 1,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: { ...sampleSummaryData, total: 1 },
        },
        slots: {
          'batch-bar': '<div data-testid="batch-bar-stub">已选 1 条</div>',
        },
      }),
    )

    // Main scrolling table must NOT contain the summary row (no sticky tfoot)
    expect(wrapper.get('table.data-table').find('[data-testid="data-table-summary-row"]').exists()).toBe(false)

    // Three-tier structure: scroll-stage -> summary-dock -> footer
    const cardChildren = Array.from(wrapper.get('.data-table-card').element.children)
    const stageIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-scroll-stage'))
    const summaryIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-summary-dock'))
    const footerIdx = cardChildren.findIndex((el) => el.classList.contains('data-table-footer'))
    expect(stageIdx).toBeGreaterThanOrEqual(0)
    expect(summaryIdx).toBe(stageIdx + 1)
    expect(footerIdx).toBe(summaryIdx + 1)

    // Summary row lives inside the dedicated docked table
    expect(wrapper.find('.data-table-summary-dock [data-testid="data-table-summary-row"]').exists()).toBe(true)

    // Batch action bar lives inside scroll-stage (above summary dock, never between summary and footer)
    expect(wrapper.find('.data-table-scroll-stage .data-table-batch-bar [data-testid="batch-bar-stub"]').exists()).toBe(true)
    expect(wrapper.get('.data-table-summary-dock').find('[data-testid="batch-bar-stub"]').exists()).toBe(false)
  })

  it('synchronizes horizontal scrollLeft bidirectionally between body and docked summary scroller', async () => {
    const wrapper = trackMount(
      mount(DataTable, {
        props: {
          fields: tableFields,
          data: tableRows,
          rowKey: 'id',
          total: 120,
          page: 1,
          pageSize: 20,
          summaryEnabled: true,
          summaryData: sampleSummaryData,
          getRowActions: () => ({
            primaryActions: [{ label: '编辑', handler: vi.fn() }],
            secondaryActions: [],
          }),
        },
      }),
    )
    await flushPromises()

    const contentEl = wrapper.get('.data-table-content').element as HTMLElement
    const summaryEl = wrapper.get('.data-table-summary-scroller').element as HTMLElement
    Object.defineProperty(contentEl, 'scrollWidth', { configurable: true, value: 1200 })
    Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 800 })

    // Body scroll -> summary scroll + left/right fixed shadows
    contentEl.scrollLeft = 180
    await wrapper.get('.data-table-content').trigger('scroll')
    expect(summaryEl.scrollLeft).toBe(180)
    expect(wrapper.get('.data-table-summary-cell--first').classes()).toContain('has-shadow')
    expect(wrapper.get('.data-table-summary-actions-cell').classes()).toContain('has-shadow')

    // Summary scroll -> body scroll + clear right shadow at max scroll
    summaryEl.scrollLeft = 400
    await wrapper.get('.data-table-summary-scroller').trigger('scroll')
    expect(contentEl.scrollLeft).toBe(400)
    expect(wrapper.get('.data-table-summary-cell--first').classes()).toContain('has-shadow')
    expect(wrapper.get('.data-table-summary-actions-cell').classes()).not.toContain('has-shadow')
  })

  it('syncs summary colgroup widths and scrollbar gutter width from rendered header cells', async () => {
    const resizeCallbacks: ResizeObserverCallback[] = []
    class MockResizeObserver {
      constructor(cb: ResizeObserverCallback) {
        resizeCallbacks.push(cb)
      }
      observe = vi.fn()
      unobserve = vi.fn()
      disconnect = vi.fn()
    }
    vi.stubGlobal('ResizeObserver', MockResizeObserver)

    try {
      const wrapper = trackMount(
        mount(DataTable, {
          props: {
            fields: tableFields,
            data: tableRows,
            rowKey: 'id',
            selectable: true,
            total: 120,
            page: 1,
            pageSize: 20,
            summaryEnabled: true,
            summaryData: sampleSummaryData,
            getRowActions: () => ({
              primaryActions: [{ label: '编辑', handler: vi.fn() }],
              secondaryActions: [],
            }),
          },
        }),
      )
      await flushPromises()

      const contentEl = wrapper.get('.data-table-content').element as HTMLElement
      const tableEl = wrapper.get('table.data-table').element as HTMLTableElement
      const headerCells = Array.from(tableEl.querySelectorAll<HTMLTableCellElement>('thead > tr > th'))
      const measuredWidths = [40, 210.5, 145.25, 160, 176]
      expect(headerCells).toHaveLength(measuredWidths.length)

      Object.defineProperty(contentEl, 'offsetWidth', { configurable: true, value: 808 })
      Object.defineProperty(contentEl, 'clientWidth', { configurable: true, value: 800 })
      vi.spyOn(tableEl, 'getBoundingClientRect').mockReturnValue({
        width: 731.75,
        height: 120,
        top: 0,
        left: 0,
        right: 731.75,
        bottom: 120,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      })
      headerCells.forEach((cell, idx) => {
        const width = measuredWidths[idx] ?? 100
        vi.spyOn(cell, 'getBoundingClientRect').mockReturnValue({
          width,
          height: 36,
          top: 0,
          left: 0,
          right: width,
          bottom: 36,
          x: 0,
          y: 0,
          toJSON: () => ({}),
        })
      })

      expect(resizeCallbacks.length).toBeGreaterThan(0)
      resizeCallbacks.forEach((cb) => cb([], {} as ResizeObserver))
      await flushPromises()

      expect(wrapper.get('.data-table-summary-dock').attributes('style')).toContain('--data-table-scrollbar-width: 8px')
      // When the summary scroller already reserves its own scrollbar-gutter, avoid double padding
      const summaryEl = wrapper.get('.data-table-summary-scroller').element as HTMLElement
      Object.defineProperty(summaryEl, 'offsetWidth', { configurable: true, value: 808 })
      Object.defineProperty(summaryEl, 'clientWidth', { configurable: true, value: 800 })
      resizeCallbacks.forEach((cb) => cb([], {} as ResizeObserver))
      await flushPromises()
      expect(wrapper.get('.data-table-summary-dock').attributes('style')).toContain('--data-table-scrollbar-width: 0px')
      expect(wrapper.get('.data-table-summary-table').attributes('style')).toContain('width: 731.75px')
      const colWidths = wrapper.findAll('.data-table-summary-table colgroup col').map((col) => col.attributes('style'))
      expect(colWidths).toEqual([
        'width: 40px;',
        'width: 210.5px;',
        'width: 145.25px;',
        'width: 160px;',
        'width: 176px;',
      ])
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('useListSummary', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('skips refetch on pagination when query key is unchanged and refetches when force is true', async () => {
    const tab = ref('all')
    const search = ref('')
    const filters = ref([{ field: 'status', op: 'eq', value: 'OPEN' }])
    const fetchSpy = vi.spyOn(listSummaryApi, 'fetchSummary').mockResolvedValue(sampleSummaryData)

    const summary = useListSummary({
      resource: 'opportunities',
      getRequest: () => ({ tab: tab.value, search: search.value, filters: filters.value }),
    })

    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(summary.data.value?.total).toBe(128)

    // Simulating pagination change: (tab, search, filters) unchanged -> must NOT refetch
    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(1)

    // Mutation force refresh -> MUST refetch
    await summary.refresh({ force: true })
    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })

  it('aborts superseded request and discards out-of-order stale responses', async () => {
    const search = ref('alpha')
    let resolveFirst: (value: ListSummaryResponse) => void = () => undefined
    let resolveSecond: (value: ListSummaryResponse) => void = () => undefined
    const signals: (AbortSignal | undefined)[] = []

    vi.spyOn(listSummaryApi, 'fetchSummary')
      .mockImplementationOnce((_resource, _payload, config) => {
        signals.push(config?.signal as AbortSignal | undefined)
        return new Promise<ListSummaryResponse>((resolve) => {
          resolveFirst = resolve
        })
      })
      .mockImplementationOnce((_resource, _payload, config) => {
        signals.push(config?.signal as AbortSignal | undefined)
        return new Promise<ListSummaryResponse>((resolve) => {
          resolveSecond = resolve
        })
      })

    const summary = useListSummary({
      resource: 'opportunities',
      getRequest: () => ({ tab: 'all', search: search.value, filters: [] }),
    })

    const firstPromise = summary.refresh()
    search.value = 'beta'
    const secondPromise = summary.refresh()

    expect(signals[0]?.aborted).toBe(true)
    expect(signals[1]?.aborted).toBe(false)

    // Second request resolves first, then first resolves late with stale total
    resolveSecond({ ...sampleSummaryData, total: 20 })
    await secondPromise
    expect(summary.data.value?.total).toBe(20)

    resolveFirst({ ...sampleSummaryData, total: 999 })
    await firstPromise
    expect(summary.data.value?.total).toBe(20)
  })

  it('refetches and sends customer_id when customer_id changes', async () => {
    const customerId = ref<string | null>(null)
    const fetchSpy = vi.spyOn(listSummaryApi, 'fetchSummary').mockResolvedValue(sampleSummaryData)

    const summary = useListSummary({
      resource: 'follow_up_tasks',
      getRequest: () => ({
        tab: 'open',
        search: null,
        customer_id: customerId.value ?? undefined,
        filters: [],
      }),
    })

    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(fetchSpy.mock.calls[0]?.[1]?.customer_id).toBeUndefined()

    // Unchanged customer_id -> skips refetch
    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(1)

    // Scoping to a customer -> refetches with customer_id
    customerId.value = 'CUST-20260101-0001'
    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(fetchSpy.mock.calls[1]?.[1]?.customer_id).toBe('CUST-20260101-0001')

    // Switching to another customer -> refetches again
    customerId.value = 'CUST-20260101-0002'
    await summary.refresh()
    expect(fetchSpy).toHaveBeenCalledTimes(3)
    expect(fetchSpy.mock.calls[2]?.[1]?.customer_id).toBe('CUST-20260101-0002')
    expect(serializeListSummaryRequest({ tab: 'open', customer_id: '  CUST-20260101-0002  ', filters: [] }).customer_id).toBe('CUST-20260101-0002')
    expect(serializeListSummaryRequest({ tab: 'open', customer_id: '   ', filters: [] })).not.toHaveProperty('customer_id')
  })
})

describe('useListSummary urgent quick filter (CRM-338)', () => {
  it('refetches when only due_window changes', async () => {
    const dueWindow = ref<string | null>(null)
    const fetchSpy = vi.spyOn(listSummaryApi, 'fetchSummary').mockResolvedValue(sampleSummaryData)
    const summary = useListSummary({
      resource: 'follow_up_tasks',
      getRequest: () => ({ tab: 'open', due_window: dueWindow.value, search: null, filters: [] }),
    })

    await summary.refresh()
    dueWindow.value = 'overdue'
    await summary.refresh()
    await summary.refresh()

    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(fetchSpy.mock.calls[1]?.[1]?.due_window).toBe('overdue')
  })
})

describe('sanitizeTeamViewFiltersByPermission', () => {
  const fields: ListFieldDefinition[] = [
    { key: 'status', label: '状态', type: 'enum', column: true },
    { key: 'owner', label: '负责人', type: 'enum', column: true, filter: { apiKey: 'owner_id' } },
    { key: 'disabled_col', label: '不可筛', type: 'text', column: true, filter: false, filterDisabledReason: 'disabled' },
  ]

  it('drops unauthorized fields and intersects owner_id with current user when hasViewAll is false', () => {
    const result = sanitizeTeamViewFiltersByPermission(
      [
        { field: 'status', op: 'eq', value: 'OPEN' },
        { field: 'total_amount', op: 'gte', value: 500000 },
        { field: 'disabled_col', op: 'contains', value: 'x' },
        { field: 'owner_id', op: 'in', value: [101, 202] },
      ],
      { fields, hasViewAll: false, currentUserId: 101 },
    )

    expect(result.filters).toEqual([
      { field: 'status', op: 'eq', value: 'OPEN' },
      { field: 'owner_id', op: 'in', value: [101] },
    ])
    expect(result.trimmedReasons).toEqual([
      '已跳过无权查看的字段筛选条件',
      '已按本人可见范围调整负责人筛选条件',
    ])
  })

  it('omits non-overlapping owner_id without crashing when hasViewAll is false', () => {
    const result = sanitizeTeamViewFiltersByPermission(
      [
        { field: 'owner_id', op: 'in', value: [202, 303] },
        { field: 'owner_id', op: 'eq', value: 202 },
        { field: 'status', op: 'eq', value: 'OPEN' },
      ],
      { fields, hasViewAll: false, currentUserId: 101 },
    )

    expect(result.filters).toEqual([
      { field: 'status', op: 'eq', value: 'OPEN' },
    ])
    expect(result.trimmedReasons).toEqual([
      '已按本人可见范围调整负责人筛选条件',
    ])
  })

  it('keeps all permitted filters untouched when hasViewAll is true', () => {
    const input = [
      { field: 'status', op: 'eq' as const, value: 'OPEN' },
      { field: 'owner_id', op: 'in' as const, value: [202, 303] },
    ]
    const result = sanitizeTeamViewFiltersByPermission(input, {
      fields,
      hasViewAll: true,
      currentUserId: 101,
    })

    expect(result.filters).toEqual(input)
    expect(result.trimmedReasons).toEqual([])
  })
})
