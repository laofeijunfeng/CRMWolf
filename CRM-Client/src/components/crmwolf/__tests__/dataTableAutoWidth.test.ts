import { describe, expect, it } from 'vitest'
import type { DataTableColumn } from '../listFieldCatalog'
import {
  INLINE_EDIT_HOVER_RESERVE_PX,
  inferAdaptiveColumnBounds,
  parseWidthPx,
  resolveAdaptiveColumnWidths,
  type MeasuredColumnMetrics,
} from '../dataTableAutoWidth'

function makeMeasured(
  entries: {
    key: string
    headerWidth: number
    contentWidth: number
    summaryWidth?: number
    hasInlineEdit?: boolean
  }[],
): Record<string, MeasuredColumnMetrics> {
  const result: Record<string, MeasuredColumnMetrics> = {}
  for (const entry of entries) {
    result[entry.key] = entry
  }
  return result
}

describe('dataTableAutoWidth', () => {
  it('parses pixel widths safely and ignores invalid/non-px strings', () => {
    expect(parseWidthPx(148)).toBe(148)
    expect(parseWidthPx('224px')).toBe(224)
    expect(parseWidthPx('132.4px')).toBe(132)
    expect(parseWidthPx('auto')).toBeNull()
    expect(parseWidthPx('50%')).toBeNull()
    expect(parseWidthPx('')).toBeNull()
    expect(parseWidthPx(0)).toBeNull()
    expect(parseWidthPx(undefined)).toBeNull()
  })

  it('keeps short columns snug, gives compound status & license columns full width, and caps ultra-long customer names', () => {
    const columns: DataTableColumn[] = [
      { key: 'account_name', title: '客户名称', width: '224px', fixed: 'left' },
      { key: 'status', title: '状态', width: '152px' },
      { key: 'owner', title: '负责人', width: '148px' },
      { key: 'city', title: '城市', width: '96px', inlineEditable: true },
      { key: 'company_scale', title: '规模', width: '136px', inlineEditable: true },
      { key: 'industry', title: '行业', width: '132px', inlineEditable: true },
      { key: 'source', title: '来源', width: '132px', inlineEditable: true },
      { key: 'license_expiry_date', title: '授权', width: '224px' },
    ]

    const measuredByKey = makeMeasured([
      { key: 'account_name', headerWidth: 88, contentWidth: 340 },
      { key: 'status', headerWidth: 64, contentWidth: 204 },
      { key: 'owner', headerWidth: 74, contentWidth: 102 },
      { key: 'city', headerWidth: 74, contentWidth: 64, hasInlineEdit: true },
      { key: 'company_scale', headerWidth: 74, contentWidth: 94, hasInlineEdit: true },
      { key: 'industry', headerWidth: 74, contentWidth: 88, hasInlineEdit: true },
      { key: 'source', headerWidth: 74, contentWidth: 92, hasInlineEdit: true },
      { key: 'license_expiry_date', headerWidth: 64, contentWidth: 212 },
    ])

    const result = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey,
      containerWidth: 1280,
      selectionWidth: 40,
      actionsWidth: 176,
    })

    // Status (204) and license (212) must receive full measured width without clipping
    expect(result.widthsByKey['status']).toBeGreaterThanOrEqual(204)
    expect(result.widthsByKey['license_expiry_date']).toBeGreaterThanOrEqual(212)

    // Inline editable columns include the hover pencil reserve (+18px)
    expect(result.widthsByKey['city']).toBeGreaterThanOrEqual(64 + INLINE_EDIT_HOVER_RESERVE_PX)
    expect(result.widthsByKey['industry']).toBeGreaterThanOrEqual(88 + INLINE_EDIT_HOVER_RESERVE_PX)
    expect(result.widthsByKey['company_scale']).toBeGreaterThanOrEqual(94 + INLINE_EDIT_HOVER_RESERVE_PX)

    // Short columns remain far tighter than their old static 132-148px widths
    expect(result.widthsByKey['city']).toBeLessThan(96)
    expect(result.widthsByKey['owner']).toBeLessThan(120)

    // Ultra-long customer name is soft-capped at 240px when tight, and reported as clipped
    expect(result.widthsByKey['account_name']).toBe(240)
    expect(result.clippedKeys).toContain('account_name')
  })

  it('Q2=A: expands clipped long-text columns first on wide screens before gently filling remaining surplus', () => {
    const columns: DataTableColumn[] = [
      { key: 'account_name', title: '客户名称', fixed: 'left' },
      { key: 'city', title: '城市', inlineEditable: true },
      { key: 'status', title: '状态' },
    ]
    const measuredByKey = makeMeasured([
      { key: 'account_name', headerWidth: 88, contentWidth: 360 },
      { key: 'city', headerWidth: 74, contentWidth: 64, hasInlineEdit: true },
      { key: 'status', headerWidth: 64, contentWidth: 160 },
    ])

    const result = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey,
      containerWidth: 1000,
      selectionWidth: 40,
      actionsWidth: 176,
    })

    // Available data width = 1000 - 40 - 176 = 784
    // Base widths: account_name=240 (clipped by 120), city=82, status=160 -> sum=482, surplus=302
    // Step 2a gives account_name all 120px to reach 360px first; Step 2b distributes remaining 182px heavily toward primary col
    expect(result.isOverflowing).toBe(false)
    expect(result.totalTableWidth).toBe(1000)
    const expandedAccountWidth = result.widthsByKey['account_name'] ?? 0
    const expandedCityWidth = result.widthsByKey['city'] ?? 0
    expect(expandedAccountWidth).toBeGreaterThan(360)
    expect(result.clippedKeys).not.toContain('account_name')
    // Short inline-editable city gets only a small share of leftover surplus
    expect(expandedCityWidth - 82).toBeLessThan(expandedAccountWidth - 360)
  })

  it('never squashes readable columns on narrow/overflowing viewports and signals isOverflowing=true', () => {
    const columns: DataTableColumn[] = [
      { key: 'account_name', title: '客户名称', fixed: 'left' },
      { key: 'status', title: '状态' },
      { key: 'city', title: '城市', inlineEditable: true },
      { key: 'industry', title: '行业', inlineEditable: true },
      { key: 'license_expiry_date', title: '授权' },
      { key: 'last_touchpoint_at', title: '最近触达' },
      { key: 'days_since_last_touchpoint', title: '未触达天数' },
    ]
    const measuredByKey = makeMeasured([
      { key: 'account_name', headerWidth: 88, contentWidth: 280 },
      { key: 'status', headerWidth: 64, contentWidth: 200 },
      { key: 'city', headerWidth: 74, contentWidth: 64, hasInlineEdit: true },
      { key: 'industry', headerWidth: 74, contentWidth: 96, hasInlineEdit: true },
      { key: 'license_expiry_date', headerWidth: 64, contentWidth: 210 },
      { key: 'last_touchpoint_at', headerWidth: 88, contentWidth: 112 },
      { key: 'days_since_last_touchpoint', headerWidth: 100, contentWidth: 80 },
    ])

    const result = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey,
      containerWidth: 960,
      selectionWidth: 40,
      actionsWidth: 176,
    })

    expect(result.isOverflowing).toBe(true)
    expect(result.totalTableWidth).toBeGreaterThan(960)
    expect(result.widthsByKey['status']).toBe(200)
    expect(result.widthsByKey['license_expiry_date']).toBe(210)
    expect(result.widthsByKey['days_since_last_touchpoint']).toBe(100) // respects headerWidth floor
  })

  it('Q1=A: recalculates cleanly per page so short page 2 shrinks back from long page 1', () => {
    const columns: DataTableColumn[] = [
      { key: 'account_name', title: '客户名称', fixed: 'left' },
      { key: 'industry', title: '行业', inlineEditable: true },
      { key: 'license_expiry_date', title: '授权' },
    ]

    const page1 = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey: makeMeasured([
        { key: 'account_name', headerWidth: 88, contentWidth: 240 },
        { key: 'industry', headerWidth: 74, contentWidth: 170, hasInlineEdit: true },
        { key: 'license_expiry_date', headerWidth: 64, contentWidth: 220 },
      ]),
      containerWidth: 600,
      actionsWidth: 160,
    })

    const page2 = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey: makeMeasured([
        { key: 'account_name', headerWidth: 88, contentWidth: 180 },
        { key: 'industry', headerWidth: 74, contentWidth: 70, hasInlineEdit: true },
        { key: 'license_expiry_date', headerWidth: 64, contentWidth: 150 },
      ]),
      containerWidth: 600,
      actionsWidth: 160,
    })

    expect(page1.widthsByKey['industry']).toBe(188)
    expect(page2.widthsByKey['industry']).toBeLessThan(120)
  })

  it('enforces floor widths for progress bars, summary metrics, multiline caps, and explicit bounds', () => {
    const columns: DataTableColumn[] = [
      { key: 'name', title: '旅程名称', fixed: 'left' },
      { key: 'progress', title: '累计进度' },
      { key: 'amount', title: '金额', align: 'right', summary: { apiKey: 'amount', kind: 'currency', defaultMetric: 'sum' } },
      { key: 'last_run', title: '最近运行', multiline: true },
      { key: 'code', title: '编码', width: '96px', widthBehavior: 'fixed' },
      { key: 'custom', title: '备注', minWidth: 140, maxWidth: 200 },
    ]

    const measuredByKey = makeMeasured([
      { key: 'name', headerWidth: 88, contentWidth: 160 },
      { key: 'progress', headerWidth: 76, contentWidth: 44 }, // flex-1 bar collapsed during max-content
      { key: 'amount', headerWidth: 64, contentWidth: 96, summaryWidth: 158 },
      { key: 'last_run', headerWidth: 88, contentWidth: 500 },
      { key: 'code', headerWidth: 60, contentWidth: 200 },
      { key: 'custom', headerWidth: 60, contentWidth: 420 },
    ])

    const result = resolveAdaptiveColumnWidths({
      columns,
      measuredByKey,
      containerWidth: 900,
      actionsWidth: 140,
    })

    expect(result.widthsByKey['progress']).toBeGreaterThanOrEqual(108)
    expect(result.widthsByKey['amount']).toBeGreaterThanOrEqual(158)
    expect(result.widthsByKey['last_run']).toBe(320)
    expect(result.widthsByKey['code']).toBe(96)
    expect(result.widthsByKey['custom']).toBe(200)

    const fixedCol = columns[4]
    expect(fixedCol).toBeDefined()
    if (fixedCol !== undefined) {
      const fixedBounds = inferAdaptiveColumnBounds(fixedCol)
      expect(fixedBounds.fixed).toBe(true)
      expect(fixedBounds.minWidth).toBe(96)
    }
  })
})
