import { describe, expect, it } from 'vitest'
import type { ViewPreferenceColumn } from '@/api/viewPreference'
import type { BusinessJourneyContractSummary, BusinessJourneyPaymentSummary } from '@/schemas/dealJourney'
import {
  ensureBusinessJourneyMetricColumns,
  hasJourneyPaymentMetricsSection,
  resolveJourneyPaymentMetrics,
} from '../businessJourneyMetrics'

const contract = (count: number, amount: number): BusinessJourneyContractSummary => ({ count, signed_count: 0, amount })
const payment = (
  planCount: number,
  recordCount: number,
  planned: number,
  paid: number,
  remaining: number,
): BusinessJourneyPaymentSummary => ({
  plan_count: planCount,
  record_count: recordCount,
  planned_amount: planned,
  paid_amount: paid,
  remaining_amount: remaining,
})
const NOTHING = { contractAmount: null, remainingAmount: null, paymentProgress: null }

describe('resolveJourneyPaymentMetrics', () => {
  it('shows a dash (null) when there is no contract or no payment plan to base a percentage on', () => {
    expect(resolveJourneyPaymentMetrics(undefined)).toEqual(NOTHING)
    // 只有回款记录、没有回款计划：没有计划基数，不臆造百分比。
    expect(resolveJourneyPaymentMetrics({ payment_summary: payment(0, 1, 0, 90000, 0) })).toEqual(NOTHING)
    // 有合同、没排回款计划（广西时顺）：合同金额有值，待回款与进度是「-」。
    expect(resolveJourneyPaymentMetrics({ contract_summary: contract(1, 100000) })).toEqual({
      contractAmount: 100000,
      remainingAmount: null,
      paymentProgress: null,
    })
  })

  it('derives remaining amount and rounded progress from the payment plan', () => {
    // 宁德时代：合同 54.8 万，已回 35.6 万，进度 64.96% → 65%。
    expect(resolveJourneyPaymentMetrics({
      contract_summary: contract(1, 548000),
      payment_summary: payment(2, 1, 548000, 356000, 192000),
    })).toEqual({ contractAmount: 548000, remainingAmount: 192000, paymentProgress: 65 })
    // 比亚迪：72 万合同，已回 80%。
    expect(resolveJourneyPaymentMetrics({
      contract_summary: contract(1, 720000),
      payment_summary: payment(3, 2, 720000, 576000, 144000),
    })).toEqual({ contractAmount: 720000, remainingAmount: 144000, paymentProgress: 80 })
    // 深圳矽递：已全额收回，待回款是 0 而不是「-」。
    expect(resolveJourneyPaymentMetrics({
      contract_summary: contract(1, 14300),
      payment_summary: payment(1, 1, 14300, 14300, 0),
    })).toEqual({ contractAmount: 14300, remainingAmount: 0, paymentProgress: 100 })
    // 上海叠纸：已排计划、一分未回，进度 0%。
    expect(resolveJourneyPaymentMetrics({
      contract_summary: contract(1, 50000),
      payment_summary: payment(1, 0, 50000, 0, 50000),
    })).toEqual({ contractAmount: 50000, remainingAmount: 50000, paymentProgress: 0 })
  })

  it('clamps overpayment to 100% and refuses to divide by a zero plan total', () => {
    expect(resolveJourneyPaymentMetrics({ payment_summary: payment(1, 1, 1000, 1200, 0) })).toEqual({
      contractAmount: null,
      remainingAmount: 0,
      paymentProgress: 100,
    })
    expect(resolveJourneyPaymentMetrics({ payment_summary: payment(1, 0, 0, 0, 0) })).toEqual({
      contractAmount: null,
      remainingAmount: 0,
      paymentProgress: null,
    })
  })
})

describe('hasJourneyPaymentMetricsSection', () => {
  it('hides the card section only when there is no contract, plan or record', () => {
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(0, 0), payment_summary: payment(0, 0, 0, 0, 0) })).toBe(false)
    expect(hasJourneyPaymentMetricsSection({ payment_summary: payment(0, 1, 0, 90000, 0) })).toBe(true)
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(1, 100000) })).toBe(true)
  })
})

describe('ensureBusinessJourneyMetricColumns', () => {
  const saved: ViewPreferenceColumn[] = [
    { key: 'name', order: 0, visible: true },
    { key: 'progress', order: 30, visible: true },
    { key: 'amount', order: 40, visible: true },
    { key: 'owner_id', order: 50, visible: true },
    { key: 'product_name', order: 60, visible: false },
  ]
  const byOrder = (columns: ViewPreferenceColumn[]): string[] =>
    [...columns].sort((a, b) => (a.order ?? 0) - (b.order ?? 0)).map((column) => column.key)

  it('leaves the default (empty) config and already-migrated configs untouched', () => {
    expect(ensureBusinessJourneyMetricColumns([])).toEqual([])
    const migrated: ViewPreferenceColumn[] = [
      ...saved,
      { key: 'contract_amount', order: 45, visible: false },
      { key: 'payment_remaining_amount', order: 47, visible: false },
      { key: 'payment_progress', order: 49, visible: false },
    ]
    expect(ensureBusinessJourneyMetricColumns(migrated)).toBe(migrated)
    expect(migrated).toHaveLength(8)
  })

  it('inserts the three metric columns right after 商机金额 in a saved view, without mutating it', () => {
    const result = ensureBusinessJourneyMetricColumns(saved)

    expect(byOrder(result)).toEqual([
      'name', 'progress', 'amount', 'contract_amount', 'payment_remaining_amount', 'payment_progress', 'owner_id', 'product_name',
    ])
    expect(result.filter((column) => column.key.endsWith('_amount') || column.key === 'payment_progress').every((column) => column.visible === true)).toBe(true)
    expect(saved.map((column) => column.key)).toEqual(['name', 'progress', 'amount', 'owner_id', 'product_name'])
  })

  it('falls back to 累计进度, then to the end, when the saved view has no 商机金额', () => {
    const withoutAmount = saved.filter((column) => column.key !== 'amount')
    expect(byOrder(ensureBusinessJourneyMetricColumns(withoutAmount))).toEqual([
      'name', 'progress', 'contract_amount', 'payment_remaining_amount', 'payment_progress', 'owner_id', 'product_name',
    ])
    const tailOnly: ViewPreferenceColumn[] = [{ key: 'name', order: 0, visible: true }, { key: 'owner_id', order: 50, visible: true }]
    expect(byOrder(ensureBusinessJourneyMetricColumns(tailOnly)).slice(-3)).toEqual([
      'contract_amount', 'payment_remaining_amount', 'payment_progress',
    ])
  })
})
