/** Chinese names of the registered list routes an answer's numbers can be checked against. */
export const VERIFY_ROUTE_LABELS: Readonly<Record<string, string>> = {
  Contracts: '去合同列表核对',
  Customers: '去客户列表核对',
  Opportunities: '去商机列表核对',
  Leads: '去线索列表核对',
  PaymentPlans: '去回款计划核对',
  PaymentRecords: '去回款记录核对',
}

/** The list route's name for people, or null when the route is not one of the registered names. */
export const verifyRouteLabel = (name: string): string | null => VERIFY_ROUTE_LABELS[name] ?? null
