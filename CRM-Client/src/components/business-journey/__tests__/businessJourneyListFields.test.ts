import { describe, expect, it } from 'vitest'
import { projectListFieldCatalog } from '@/components/crmwolf/listFieldCatalog'
import {
  businessJourneyStageOptions,
  createBusinessJourneyListFields,
} from '../businessJourneyListFields'

describe('businessJourneyListFields', () => {
  it('aligns stage filter options with canonical labels and exposes cumulative_progress_percent range', () => {
    expect(businessJourneyStageOptions.map((item) => item.label)).toEqual([
      '初期交流',
      '持续推进',
      '即将签约',
      '签约中',
      '回款中',
      '开票中',
      '已完成',
      '已输单',
      '已驳回',
    ])

    const { filterFields } = projectListFieldCatalog(createBusinessJourneyListFields([]))
    const projectedProgress = filterFields.find((field) => field.key === 'cumulative_progress_percent')
    expect(projectedProgress).toEqual({
      key: 'cumulative_progress_percent',
      label: '累计进度',
      type: 'number',
      operators: ['between'],
      range: {
        min: 0,
        max: 100,
        step: 1,
        unit: '%',
        ticks: [0, 25, 50, 75, 100],
      },
    })
  })

  it('offers the three metric columns right after 商机金额 as filterable, sortable, non-exportable columns', () => {
    const { columns, filterFields, sortFields, exportFields } = projectListFieldCatalog(createBusinessJourneyListFields([]))
    const keys = columns.map((column) => column.key)
    const amountIndex = keys.indexOf('amount')

    expect(keys.slice(amountIndex, amountIndex + 4)).toEqual([
      'amount',
      'contract_amount',
      'payment_remaining_amount',
      'payment_progress',
    ])
    expect(columns.find((column) => column.key === 'amount')).toMatchObject({ title: '商机金额', width: '132px', align: 'right' })
    expect(columns.find((column) => column.key === 'contract_amount')).toMatchObject({ title: '合同金额', width: '132px', align: 'right' })
    expect(columns.find((column) => column.key === 'payment_remaining_amount')).toMatchObject({ title: '待回款金额', width: '132px', align: 'right' })
    expect(columns.find((column) => column.key === 'payment_progress')).toMatchObject({ title: '回款进度', width: '96px' })

    // Q3=A：三列可筛选、可排序（与助手同一份 SQL 口径）；导出仍不包含这三个派生金额。
    for (const key of ['contract_amount', 'payment_remaining_amount', 'payment_progress']) {
      expect(filterFields.some((field) => field.key === key)).toBe(true)
      expect(sortFields.some((field) => field.key === key)).toBe(true)
      expect(exportFields.some((field) => field.key === key)).toBe(false)
    }
    const contract = filterFields.find((field) => field.key === 'contract_amount')
    expect(contract?.type).toBe('number')
  })
})

describe('metric column access without the module view permission', () => {
  it('closes the filter and sort entry of the metric columns the viewer may not see, with the reason', () => {
    const paymentOnly = projectListFieldCatalog(
      createBusinessJourneyListFields([], { contractView: false, paymentView: true })
    )
    expect(paymentOnly.filterFields.map((field) => field.key)).not.toContain('contract_amount')
    expect(paymentOnly.sortFields.map((field) => field.key)).not.toContain('contract_amount')
    expect(paymentOnly.filterFields.map((field) => field.key)).toEqual(
      expect.arrayContaining(['payment_remaining_amount', 'payment_progress'])
    )

    const none = projectListFieldCatalog(
      createBusinessJourneyListFields([], { contractView: false, paymentView: false })
    )
    for (const key of ['contract_amount', 'payment_remaining_amount', 'payment_progress']) {
      expect(none.filterFields.map((field) => field.key)).not.toContain(key)
      expect(none.sortFields.map((field) => field.key)).not.toContain(key)
    }
    // 列本身照常显示（没有权限时单元格是「-」），只是不能筛、不能排。
    expect(none.columns.map((column) => column.key)).toEqual(
      expect.arrayContaining(['contract_amount', 'payment_remaining_amount', 'payment_progress'])
    )
  })
})

