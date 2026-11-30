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
})
