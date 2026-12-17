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

  it('renames 金额 to 商机金额 and adds three read-only metric columns right after it', () => {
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

    // 本期只读：不参与筛选、排序、导出。
    for (const key of ['contract_amount', 'payment_remaining_amount', 'payment_progress']) {
      expect(filterFields.some((field) => field.key === key)).toBe(false)
      expect(sortFields.some((field) => field.key === key)).toBe(false)
      expect(exportFields.some((field) => field.key === key)).toBe(false)
    }
  })
})
