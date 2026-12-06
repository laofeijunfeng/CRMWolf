import { describe, expect, it } from 'vitest'
import type { ColumnConfigOption } from '../columnConfigTypes'
import {
  buildFilterSummaryItems,
  buildSortSummaryItems,
  countColumnConfigDiffs,
  countHiddenColumns,
  formatFilterValue,
} from '../listViewState'
import type { ListFilterField } from '../listFilterTypes'
import type { ListSortField } from '../listSortTypes'

describe('list view state summaries', () => {
  const filterFields: ListFilterField[] = [
    {
      key: 'status',
      label: '客户状态',
      type: 'enum',
      options: [
        { value: 'active', label: '跟进中' },
        { value: 'won', label: '已签约' },
      ],
    },
    { key: 'name', label: '客户名称', type: 'text' },
    { key: 'amount', label: '合同金额', type: 'number' },
    { key: 'created_at', label: '创建时间', type: 'date' },
  ]

  it('summarizes text, enum, number, date, and empty-value conditions', () => {
    expect(buildFilterSummaryItems([
      { field: 'name', op: 'contains', value: 'Acme' },
      { field: 'status', op: 'in', value: ['active', 'won'] },
      { field: 'amount', op: 'gt', value: 10000 },
      { field: 'created_at', op: 'is_empty', value: null },
    ], filterFields)).toEqual([
      expect.objectContaining({
        fieldLabel: '客户名称',
        operatorLabel: '包含',
        valueLabel: 'Acme',
      }),
      expect.objectContaining({
        fieldLabel: '客户状态',
        operatorLabel: '属于',
        valueLabel: '跟进中、已签约',
      }),
      expect.objectContaining({
        fieldLabel: '合同金额',
        operatorLabel: '大于',
        valueLabel: '10,000',
      }),
      expect.objectContaining({
        fieldLabel: '创建时间',
        operatorLabel: '为空',
      }),
    ])
  })

  it('normalizes legacy enum eq/neq operators so saved custom views still render filter summaries', () => {
    expect(buildFilterSummaryItems([
      { field: 'status', op: 'eq', value: ['active'] },
      { field: 'status', op: 'neq', value: ['won'] },
    ], filterFields)).toEqual([
      expect.objectContaining({
        field: 'status',
        fieldLabel: '客户状态',
        operator: 'eq',
        operatorLabel: '属于',
        valueLabel: '跟进中',
      }),
      expect.objectContaining({
        field: 'status',
        fieldLabel: '客户状态',
        operator: 'neq',
        operatorLabel: '不属于',
        valueLabel: '已签约',
      }),
    ])
  })

  it('formats a date range with 至 and drops an incomplete range', () => {
    const [item] = buildFilterSummaryItems([
      { field: 'created_at', op: 'between', value: ['2026-10-20', '2026-10-01'] },
    ], filterFields)
    expect(item?.operatorLabel).toBe('介于')
    expect(item?.valueLabel).toBe('2026-10-01 至 2026-10-20')

    const [sameDay] = buildFilterSummaryItems([
      { field: 'created_at', op: 'between', value: ['2026-10-01', '2026-10-01'] },
    ], filterFields)
    expect(sameDay?.valueLabel).toBe('2026-10-01 至 2026-10-01')

    expect(buildFilterSummaryItems([
      { field: 'created_at', op: 'between', value: ['2026-10-01'] },
    ], filterFields)).toEqual([])
  })

  it('labels a date preset without inventing a date value', () => {
    const [item] = buildFilterSummaryItems([
      { field: 'created_at', op: 'past_1_week', value: null },
    ], filterFields)
    expect(item?.fieldLabel).toBe('创建时间')
    expect(item?.operatorLabel).toBe('过去 1 周')
    expect(item).not.toHaveProperty('valueLabel')
  })

  it('ignores invalid fields and incomplete conditions', () => {
    expect(buildFilterSummaryItems([
      { field: 'missing', op: 'eq', value: 'x' },
      { field: 'name', op: 'contains', value: '' },
      { field: 'status', op: 'in', value: [] },
    ], filterFields)).toEqual([])
  })

  it('formats enum labels while retaining readable primitive values', () => {
    const enumField = filterFields[0]
    expect(enumField).toBeDefined()
    if (!enumField) return

    expect(formatFilterValue(enumField, 'active')).toBe('跟进中')
    expect(formatFilterValue(enumField, ['active', 'unknown'])).toBe('跟进中、unknown')
    const dateField = filterFields.find((field) => field.key === 'created_at')
    expect(dateField).toBeDefined()
    if (!dateField) return
    expect(formatFilterValue(dateField, '2026-09-04')).toBe('2026-09-04')
  })

  it('summarizes sort priority and direction', () => {
    const sortFields: ListSortField[] = [
      { key: 'updated_at', label: '更新时间', type: 'date' },
      { key: 'amount', label: '合同金额', type: 'number' },
    ]

    expect(buildSortSummaryItems([
      { field: 'updated_at', direction: 'desc' },
      { field: 'amount', direction: 'asc' },
    ], sortFields)).toEqual([
      expect.objectContaining({
        fieldLabel: '更新时间',
        directionLabel: '最晚-最早',
        priority: 1,
      }),
      expect.objectContaining({
        fieldLabel: '合同金额',
        directionLabel: '从小到大',
        priority: 2,
      }),
    ])
  })

  it('counts only hidden configurable columns', () => {
    const columns: ColumnConfigOption[] = [
      { key: 'name', title: '名称', visible: false, configurable: true, hideable: true },
      { key: 'status', title: '状态', visible: false, configurable: false, hideable: false },
      { key: 'actions', title: '操作', visible: true, configurable: false, hideable: false },
      { key: 'owner', title: '负责人', visible: true, configurable: true, hideable: true },
    ]

    expect(countHiddenColumns(columns)).toBe(1)
  })

  it('excludes default-hidden columns from hidden column summary count', () => {
    const columns: ColumnConfigOption[] = [
      { key: 'name', title: '名称', visible: true, defaultVisible: true, configurable: true, hideable: true },
      { key: 'ltv', title: '累计签约额', visible: false, defaultVisible: false, configurable: true, hideable: true },
      { key: 'city', title: '城市', visible: false, defaultVisible: true, configurable: true, hideable: true },
    ]

    expect(countHiddenColumns(columns)).toBe(1)
  })

  it('counts visibility and order diffs against defaults without counting unchanged default-hidden columns', () => {
    const nameCol: ColumnConfigOption = { key: 'name', title: '名称', visible: true, defaultVisible: true, configurable: false, hideable: false }
    const ownerCol: ColumnConfigOption = { key: 'owner', title: '负责人', visible: true, defaultVisible: true, configurable: true, hideable: true }
    const cityCol: ColumnConfigOption = { key: 'city', title: '城市', visible: true, defaultVisible: true, configurable: true, hideable: true }
    const ltvCol: ColumnConfigOption = { key: 'ltv', title: '累计签约额', visible: false, defaultVisible: false, configurable: true, hideable: true }
    const defaults: ColumnConfigOption[] = [nameCol, ownerCol, cityCol, ltvCol]

    expect(countColumnConfigDiffs(defaults, defaults)).toBe(0)

    // Showing one default-hidden column counts as 1 diff
    expect(countColumnConfigDiffs([
      nameCol,
      ownerCol,
      cityCol,
      { ...ltvCol, visible: true },
    ], defaults)).toBe(1)

    // Moving a column AND flipping its visibility counts each affected column key once
    expect(countColumnConfigDiffs([
      nameCol,
      { ...cityCol, visible: false },
      ownerCol,
      ltvCol,
    ], defaults)).toBe(2)
  })

  it('generates stable unique ids for duplicate field conditions', () => {
    const first = buildFilterSummaryItems([
      { field: 'name', op: 'contains', value: 'a' },
      { field: 'name', op: 'contains', value: 'b' },
    ], filterFields)
    const second = buildFilterSummaryItems([
      { field: 'name', op: 'contains', value: 'a' },
      { field: 'name', op: 'contains', value: 'b' },
    ], filterFields)

    expect(first.map((item) => item.id)).toEqual(second.map((item) => item.id))
    expect(new Set(first.map((item) => item.id)).size).toBe(2)
  })

  it('formats numeric range between filters with plainValue and unit', () => {
    const rangeFields: ListFilterField[] = [
      {
        key: 'cumulative_progress_percent',
        label: '累计进度',
        type: 'number',
        operators: ['between'],
        range: { min: 0, max: 100, step: 1, unit: '%', ticks: [0, 25, 50, 75, 100] },
      },
    ]

    expect(buildFilterSummaryItems([
      { field: 'cumulative_progress_percent', op: 'between', value: [50, 80] },
    ], rangeFields)).toEqual([
      expect.objectContaining({
        field: 'cumulative_progress_percent',
        fieldLabel: '累计进度',
        operator: 'between',
        operatorLabel: '',
        valueLabel: '50% – 80%',
        plainValue: true,
        removable: true,
      }),
    ])
  })
})
