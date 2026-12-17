import type { ViewPreferenceColumn } from '@/api/viewPreference'
import type { BusinessJourneyContractSummary, BusinessJourneyPaymentSummary } from '@/schemas/dealJourney'

/** 列表、看板卡片、详情头部共用的取值来源：服务端已按查看权限裁剪过的两份汇总。 */
export interface JourneyPaymentMetricsSource {
  contract_summary?: BusinessJourneyContractSummary | null | undefined
  payment_summary?: BusinessJourneyPaymentSummary | null | undefined
}

export interface JourneyPaymentMetrics {
  /** 合同总额；没有合同或没有查看权限时为 null，界面显示「-」。 */
  contractAmount: number | null
  /** 按回款计划还差多少；没排计划或没有查看权限时为 null（全部收回为 0）。 */
  remainingAmount: number | null
  /** 已回款 ÷ 回款计划总额，取整并夹在 0–100；没有计划基数时为 null。 */
  paymentProgress: number | null
}

/** 四个数的取值规则只有这一份，三处界面共用。 */
export function resolveJourneyPaymentMetrics(
  source: JourneyPaymentMetricsSource | null | undefined
): JourneyPaymentMetrics {
  const contract = source?.contract_summary ?? null
  const payment = source?.payment_summary ?? null
  const hasPlan = payment !== null && payment.plan_count > 0
  const plannedAmount = hasPlan && payment !== null ? payment.planned_amount : 0
  const paidAmount = hasPlan && payment !== null ? payment.paid_amount : 0
  return {
    contractAmount: contract !== null && contract.count > 0 ? contract.amount : null,
    remainingAmount: hasPlan && payment !== null ? payment.remaining_amount : null,
    paymentProgress: hasPlan && plannedAmount > 0
      ? Math.min(100, Math.max(0, Math.round((paidAmount / plannedAmount) * 100)))
      : null
  }
}

/** 看板卡片与手机列表卡片：没有合同、也没有回款计划或记录（或没有查看权限）时整节不渲染。 */
export function hasJourneyPaymentMetricsSection(source: JourneyPaymentMetricsSource | null | undefined): boolean {
  return (source?.contract_summary?.count ?? 0) > 0
    || (source?.payment_summary?.plan_count ?? 0) > 0
    || (source?.payment_summary?.record_count ?? 0) > 0
}

export const BUSINESS_JOURNEY_PAYMENT_METRIC_COLUMN_KEYS = ['contract_amount', 'payment_remaining_amount', 'payment_progress'] as const

const columnOrder = (column: ViewPreferenceColumn): number => column.order ?? 0

/**
 * 已保存的列偏好里缺新增的三个金额列时，把它们插在「商机金额」之后（可见）。
 * 空配置走默认列、已包含新列的配置原样返回同一个引用（DataTable 会把传入的列回显回来，
 * 引用不变才不会被当成一次字段配置修改）；不修改入参，也不回写视图。
 */
export function ensureBusinessJourneyMetricColumns(columns: ViewPreferenceColumn[]): ViewPreferenceColumn[] {
  if (columns.length === 0) return columns
  const present = new Set(columns.map((column) => column.key))
  const missing = BUSINESS_JOURNEY_PAYMENT_METRIC_COLUMN_KEYS.filter((key) => !present.has(key))
  if (missing.length === 0) return columns

  const next = columns.map((column) => ({ ...column }))
  const anchorIndex = [next.findIndex((column) => column.key === 'amount'), next.findIndex((column) => column.key === 'progress')]
    .find((index) => index >= 0)
  const insertAfter = anchorIndex ?? next.length - 1
  const anchorOrder = columnOrder(next[insertAfter] as ViewPreferenceColumn)
  const nextOrder = next.slice(insertAfter + 1).map(columnOrder).find((order) => order > anchorOrder)
  const gap = nextOrder === undefined ? 10 : nextOrder - anchorOrder
  const step = gap / (missing.length + 1)
  next.splice(insertAfter + 1, 0, ...missing.map((key, index) => ({ key, order: anchorOrder + step * (index + 1), visible: true })))
  return next
}
