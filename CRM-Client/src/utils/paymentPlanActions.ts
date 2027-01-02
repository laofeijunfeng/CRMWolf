import type { PaymentPlanResponse } from '@/api/payment'

/**
 * 回款计划什么时候能改、能删：旅程里的行尾按钮和计划详情底栏共用一套（权限码由调用方判断）。
 * 已结清、已作废的不能动；登记过回款的只能改不能删。
 */
type PlanState = Pick<PaymentPlanResponse, 'status' | 'payment_records'>

export const isPaymentPlanEditable = (plan: PlanState): boolean =>
  plan.status !== 'COMPLETED' && plan.status !== 'INVALIDATED'

export const isPaymentPlanDeletable = (plan: PlanState): boolean =>
  isPaymentPlanEditable(plan) && plan.payment_records.length === 0
