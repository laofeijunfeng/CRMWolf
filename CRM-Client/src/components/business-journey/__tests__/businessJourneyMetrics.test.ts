import { describe, expect, it } from 'vitest'
import type { ViewPreferenceColumn } from '@/api/viewPreference'
import type { BusinessJourneyContractSummary, BusinessJourneyPaymentSummary } from '@/schemas/dealJourney'
import { BusinessJourneyListItemSchema } from '@/schemas/dealJourney'
import {
  ensureBusinessJourneyMetricColumns,
  hasJourneyPaymentMetricsSection,
  resolveJourneyPaymentMetrics,
  type JourneyPaymentMetricsSource,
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
const server = (
  contractAmount: number | null,
  remainingAmount: number | null,
  paymentProgress: number | null,
): JourneyPaymentMetricsSource => ({
  contract_amount: contractAmount,
  payment_remaining_amount: remainingAmount,
  payment_progress: paymentProgress,
  hidden_metrics: [],
})

describe('resolveJourneyPaymentMetrics', () => {
  it('reads the three values from the server and never recomputes them from the summaries', () => {
    // 宁德时代：服务端给合同 54.8 万、待回款 19.2 万、进度 65；即使汇总里的数字能算出别的值也照读不误。
    const source = {
      ...server(548000, 192000, 65),
      contract_summary: contract(1, 999999),
      payment_summary: payment(2, 1, 548000, 1, 999),
    }
    expect(resolveJourneyPaymentMetrics(source)).toEqual({
      contractAmount: 548000,
      remainingAmount: 192000,
      paymentProgress: 65,
    })
  })

  it('keeps server nulls as a dash instead of guessing from counts', () => {
    // 有合同、没排回款计划（广西时顺）：合同金额有值，待回款与进度为空。
    const shishun = {
      ...server(100000, null, null),
      contract_summary: contract(1, 100000),
      payment_summary: payment(0, 0, 0, 0, 0),
    }
    expect(resolveJourneyPaymentMetrics(shishun)).toEqual({
      contractAmount: 100000,
      remainingAmount: null,
      paymentProgress: null,
    })
    // 没有查看权限：三个值都为空，前端不再从汇总里推一个数。
    const hidden = {
      ...server(null, null, null),
      contract_summary: contract(1, 548000),
      payment_summary: payment(2, 1, 548000, 356000, 192000),
      hidden_metrics: ['contract', 'payment'] as ('contract' | 'payment')[],
    }
    expect(resolveJourneyPaymentMetrics(hidden)).toEqual({
      contractAmount: null,
      remainingAmount: null,
      paymentProgress: null,
    })
  })

  it('parses a response without the four metric keys (old backend) instead of failing the list', () => {
    const parsed = BusinessJourneyListItemSchema.safeParse({
      id: '1',
      public_id: 'djy_1',
      name: '宁德时代',
      status: 'WON',
      current_board_stage: 'payment_processing',
      current_board_stage_label: '回款中',
      amount: 480000,
      cumulative_progress_percent: 80,
      purchase_type: 'NEW',
      started_at: null,
      closed_at: null,
      last_event_at: null,
      primary_opportunity: null,
      customer_id: 'cus_1',
      customer_name: '宁德时代',
      owner: null,
      primary_opportunity_name: null,
      product_name: null,
      created_time: null,
      expected_closing_date: null,
      contract_summary: contract(0, 0),
      payment_summary: payment(0, 0, 0, 0, 0)
    })

    expect(parsed.success).toBe(true)
    if (!parsed.success) return
    expect(parsed.data).toMatchObject({
      contract_amount: null,
      payment_remaining_amount: null,
      payment_progress: null,
      hidden_metrics: []
    })
  })

  it('treats a response without the three fields (old backend) as empty, not zero', () => {
    const legacy = { contract_summary: contract(1, 548000), payment_summary: payment(2, 1, 548000, 356000, 192000) }
    expect(resolveJourneyPaymentMetrics(legacy)).toEqual({
      contractAmount: null,
      remainingAmount: null,
      paymentProgress: null,
    })
    expect(resolveJourneyPaymentMetrics(undefined)).toEqual({
      contractAmount: null,
      remainingAmount: null,
      paymentProgress: null,
    })
  })

  it('shows a fully repaid journey as 0 remaining and 100 percent when the server says so', () => {
    expect(resolveJourneyPaymentMetrics(server(14300, 0, 100))).toEqual({
      contractAmount: 14300,
      remainingAmount: 0,
      paymentProgress: 100,
    })
  })
})

describe('hasJourneyPaymentMetricsSection', () => {
  it('hides the card section only when there is no contract, plan or record', () => {
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(0, 0), payment_summary: payment(0, 0, 0, 0, 0) })).toBe(false)
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(1, 100), payment_summary: payment(0, 0, 0, 0, 0) })).toBe(true)
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(0, 0), payment_summary: payment(1, 0, 100, 0, 100) })).toBe(true)
    expect(hasJourneyPaymentMetricsSection({ contract_summary: contract(0, 0), payment_summary: payment(0, 1, 0, 90000, 0) })).toBe(true)
    expect(hasJourneyPaymentMetricsSection(undefined)).toBe(false)
  })
})

describe('ensureBusinessJourneyMetricColumns', () => {
  const saved: ViewPreferenceColumn[] = [
    { key: 'name', order: 0, visible: true },
    { key: 'amount', order: 4, visible: true },
    { key: 'progress', order: 8, visible: true },
    { key: 'owner_id', order: 12, visible: true },
  ]
  const byOrder = (columns: ViewPreferenceColumn[]): string[] =>
    [...columns].sort((a, b) => (a.order ?? 0) - (b.order ?? 0)).map((column) => column.key)

  it('leaves the default (empty) config and already-migrated configs untouched', () => {
    const empty: ViewPreferenceColumn[] = []
    expect(ensureBusinessJourneyMetricColumns(empty)).toBe(empty)

    const migrated: ViewPreferenceColumn[] = [
      ...saved,
      { key: 'contract_amount', order: 5, visible: true },
      { key: 'payment_remaining_amount', order: 6, visible: true },
      { key: 'payment_progress', order: 7, visible: true },
    ]
    expect(ensureBusinessJourneyMetricColumns(migrated)).toBe(migrated)
  })

  it('inserts the three metric columns right after 商机金额 in a saved view, without mutating it', () => {
    const snapshot = JSON.parse(JSON.stringify(saved)) as ViewPreferenceColumn[]
    const next = ensureBusinessJourneyMetricColumns(saved)
    expect(saved).toEqual(snapshot)
    expect(byOrder(next)).toEqual([
      'name',
      'amount',
      'contract_amount',
      'payment_remaining_amount',
      'payment_progress',
      'progress',
      'owner_id',
    ])
  })

  it('falls back to 累计进度, then to the end, when the saved view has no 商机金额', () => {
    const noAmount: ViewPreferenceColumn[] = [
      { key: 'name', order: 0, visible: true },
      { key: 'progress', order: 4, visible: true },
    ]
    expect(byOrder(ensureBusinessJourneyMetricColumns(noAmount))).toEqual([
      'name',
      'progress',
      'contract_amount',
      'payment_remaining_amount',
      'payment_progress',
    ])

    const onlyName: ViewPreferenceColumn[] = [{ key: 'name', order: 0, visible: true }]
    expect(byOrder(ensureBusinessJourneyMetricColumns(onlyName))).toEqual([
      'name',
      'contract_amount',
      'payment_remaining_amount',
      'payment_progress',
    ])
  })
})
