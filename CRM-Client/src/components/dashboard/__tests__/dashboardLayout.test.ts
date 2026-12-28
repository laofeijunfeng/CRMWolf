import { describe, expect, it } from 'vitest'
import { formatCompactCurrency, formatCompactNumber } from '@/utils/format'
import {
  buildSummaryCsvBlob,
  groupWidgetsIntoRows,
  moveWidgetInLayout,
  normalizeRowSpans,
  resizeAdjacentWidgetsInRow,
  GRID_COLUMNS,
  MIN_COL_SPAN,
} from '@/utils/dashboardLayout'
import type { DashboardWidgetResponse } from '@/schemas/dashboard'

function makeWidget(
  id: string,
  overrides: Partial<DashboardWidgetResponse> = {},
): DashboardWidgetResponse {
  return {
    public_id: id,
    title: `图表 ${id}`,
    widget_kind: 'chart',
    chart_type: 'bar',
    config: {
      object_key: 'contract',
      analysis_mode: 'current_distribution',
      metric_op: 'count',
      metric_field: null,
      standard_metric: null,
      base_rule: null,
      primary_dimension: 'signing_date',
      time_grain: 'month',
      secondary_dimension: null,
      chart_type: 'bar',
      filters: { logic: 'and', conditions: [] },
      stacked: false,
      compare_previous: false,
      target_value: null,
      target_label: null,
      kpi_viz: 'none',
      subtitle: null,
      stage_field: null,
      stage_keys: [],
      funnel_terminal_stage: null,
      dwell_agg: 'avg',
      dwell_only_active: false,
      snapshot_split_mode: 'none',
    },
    row_index: 0,
    col_order: 0,
    col_span: 6,
    height_px: 260,
    source_template_key: null,
    created_time: '2026-12-01T00:00:00Z',
    updated_time: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

describe('dashboardLayout 12-column row engine', () => {
  it('fills every row to exactly 12 columns with no empty gaps', () => {
    const single = normalizeRowSpans([makeWidget('w1', { col_span: 4 })])
    expect(single.map((w) => w.col_span)).toEqual([GRID_COLUMNS])

    const pair = normalizeRowSpans([
      makeWidget('w1', { col_span: 5 }),
      makeWidget('w2', { col_span: 4 }),
    ])
    expect(pair.reduce((sum, w) => sum + w.col_span, 0)).toBe(GRID_COLUMNS)
    expect(pair.every((w) => w.col_span >= MIN_COL_SPAN)).toBe(true)
  })

  it('caps KPI rows at 4 widgets and chart rows at 3 widgets', () => {
    const kpis = Array.from({ length: 5 }, (_, i) =>
      makeWidget(`k${i}`, { widget_kind: 'kpi', chart_type: 'kpi', row_index: 0, col_order: i, col_span: 3 }),
    )
    const kpiRows = groupWidgetsIntoRows(kpis)
    expect(kpiRows).toHaveLength(2)
    expect(kpiRows[0]?.widgets).toHaveLength(4)
    expect(kpiRows[1]?.widgets).toHaveLength(1)
    expect(kpiRows[1]?.widgets[0]?.col_span).toBe(12)

    const charts = Array.from({ length: 4 }, (_, i) =>
      makeWidget(`c${i}`, { widget_kind: 'chart', row_index: 0, col_order: i, col_span: 4 }),
    )
    const chartRows = groupWidgetsIntoRows(charts)
    expect(chartRows).toHaveLength(2)
    expect(chartRows[0]?.widgets).toHaveLength(3)
    expect(chartRows[1]?.widgets).toHaveLength(1)
  })

  it('reorders widgets cleanly via drag-drop before/after and new-row-below', () => {
    const widgets = [
      makeWidget('a', { row_index: 0, col_order: 0, col_span: 6 }),
      makeWidget('b', { row_index: 0, col_order: 1, col_span: 6 }),
      makeWidget('c', { row_index: 1, col_order: 0, col_span: 12 }),
    ]

    const movedBefore = groupWidgetsIntoRows(moveWidgetInLayout(widgets, 'c', 'a', 'before'))
    expect(movedBefore).toHaveLength(1)
    expect(movedBefore[0]?.widgets.map((w) => w.public_id)).toEqual(['c', 'a', 'b'])
    expect(movedBefore[0]?.widgets.reduce((s, w) => s + w.col_span, 0)).toBe(12)

    const movedBelow = groupWidgetsIntoRows(moveWidgetInLayout(widgets, 'a', 'c', 'new-row-below'))
    expect(movedBelow).toHaveLength(3)
    expect(movedBelow[2]?.widgets.map((w) => w.public_id)).toEqual(['a'])
    expect(movedBelow[2]?.widgets[0]?.col_span).toBe(12)
  })

  it('resizes adjacent widgets in a row while clamping both to MIN_COL_SPAN and preserving sum=12', () => {
    const widgets = [
      makeWidget('left', { row_index: 0, col_order: 0, col_span: 6 }),
      makeWidget('right', { row_index: 0, col_order: 1, col_span: 6 }),
    ]

    const resized = resizeAdjacentWidgetsInRow(widgets, 'left', 'right', 2)
    const left = resized.find((w) => w.public_id === 'left')
    const right = resized.find((w) => w.public_id === 'right')
    expect(left?.col_span).toBe(8)
    expect(right?.col_span).toBe(4)

    // Extreme delta must never shrink right card below MIN_COL_SPAN (3)
    const clamped = resizeAdjacentWidgetsInRow(widgets, 'left', 'right', 10)
    expect(clamped.find((w) => w.public_id === 'left')?.col_span).toBe(9)
    expect(clamped.find((w) => w.public_id === 'right')?.col_span).toBe(3)
  })

  it('neutralizes spreadsheet formula prefixes in exported summary CSV with UTF-8 BOM', async () => {
    const blob = buildSummaryCsvBlob(
      [
        { key: 'label', label: '分组', align: 'left', kind: 'dimension' },
        { key: 'val', label: '数值', align: 'right', kind: 'total' },
      ],
      [
        {
          bucket_key: 'k1',
          bucket_label: '=CMD|calc',
          cells: { label: '=CMD|calc', val: '+120万' },
          numeric_cells: {},
          target_rate: null,
          target_met: null,
        },
        {
          bucket_key: 'k2',
          bucket_label: '普通"分组",测试',
          cells: { label: '普通"分组",测试', val: '80万' },
          numeric_cells: {},
          target_rate: null,
          target_met: null,
        },
      ],
    )
    const buffer = await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = (): void => resolve(reader.result as ArrayBuffer)
      reader.onerror = (): void => reject(reader.error)
      reader.readAsArrayBuffer(blob)
    })
    const bytes = new Uint8Array(buffer)
    expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf])
    const text = new TextDecoder('utf-8').decode(bytes)
    expect(text).toContain("'=CMD|calc")
    expect(text).toContain("'+120万")
    expect(text).toContain('"普通""分组"",测试"')
  })

  it('formats compact numbers and currency cleanly across rounding boundaries without -¥0 or ¥10,000万', () => {
    expect(formatCompactCurrency(0)).toBe('¥0')
    expect(formatCompactCurrency(-0.4)).toBe('¥0')
    expect(formatCompactNumber(-0.4)).toBe('0')
    expect(formatCompactCurrency(9999.99)).toBe('¥1万')
    expect(formatCompactCurrency(480000)).toBe('¥48万')
    expect(formatCompactCurrency(18450000)).toBe('¥1,845万')
    expect(formatCompactCurrency(99999999)).toBe('¥1亿')
    expect(formatCompactCurrency(-99999999)).toBe('-¥1亿')
    expect(formatCompactCurrency(125000000)).toBe('¥1.3亿')
  })
})
