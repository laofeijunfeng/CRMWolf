import type { RouteLocationRaw } from 'vue-router'

import type { EntityRef } from '@/schemas/agent-contracts'
import type { ConversationLink } from '@/schemas/assistant-contracts'
import { customerDetailRoute } from '@/utils/customerRoutes'
import { isOpportunityPublicId } from '@/utils/opportunityRoutes'

/**
 * Agent only turns references into buttons when the host shell has a stable
 * detail surface for that resource. Other references stay readable so that a
 * missing deep-link target never looks like a broken click action.
 */
export const isAgentEntityOpenable = (entityRef: Pick<EntityRef, 'resource'>): boolean => (
  entityRef.resource === 'customer'
  || entityRef.resource === 'opportunity'
  || entityRef.resource === 'contract'
  || entityRef.resource === 'follow_up_task'
)

/**
 * Contract detail APIs currently use the numeric database id while Agent
 * references intentionally use strings. Keep the conversion strict and
 * bounded so malformed or unsafe ids cannot silently open the wrong record.
 */
export const parseAgentContractId = (publicId: string): number | null => {
  const normalized = publicId.trim()
  if (!/^\d+$/.test(normalized)) return null

  const parsed = Number(normalized)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

const isCustomerEntityId = (value: unknown): value is string =>
  typeof value === 'string' && /^cus_[0-9a-f]{32}$/.test(value)

/** Routes only references bound to a customer by the server. */
export const assistantEntityDetailRoute = (ref: EntityRef): RouteLocationRaw | null => {
  if (ref.resource === 'customer' && isCustomerEntityId(ref.public_id)) {
    // Activity receipts point at the customer and ask for its activity panel.
    return ref.attributes?.['customer_tab'] === 'activities'
      ? customerDetailRoute(ref.public_id, { tab: 'followup' })
      : customerDetailRoute(ref.public_id)
  }
  if (ref.resource === 'opportunity' && isOpportunityPublicId(ref.public_id)) {
    const customerId = ref.attributes?.['customer_public_id']
    if (isCustomerEntityId(customerId)) {
      return customerDetailRoute(customerId, { tab: 'opportunities', opportunityId: ref.public_id })
    }
  }
  if (ref.resource === 'follow_up_task' && ref.public_id.trim() !== '') {
    const customerId = ref.attributes?.['customer_public_id']
    if (isCustomerEntityId(customerId)) {
      return { name: 'CustomerTracking', query: { customerId, taskId: ref.public_id } }
    }
  }
  if (ref.resource === 'contract') {
    const contractId = parseAgentContractId(ref.public_id)
    if (contractId !== null) {
      return { name: 'Contracts', query: { contractId: String(contractId) } }
    }
  }
  return null
}

/** The server names the page; the host owns the route for it. */
const LIST_PAGE_ROUTES = {
  leads: { name: 'Leads' },
  payments: { name: 'PaymentRecords' },
  invoices: { name: 'Invoices' },
  contracts: { name: 'Contracts' },
  opportunities: { name: 'Opportunities' }
} as const satisfies Partial<Record<ConversationLink['page'], RouteLocationRaw>>

export const assistantPageRoute = (link: ConversationLink): RouteLocationRaw | null => {
  if (link.page === 'leads' || link.page === 'payments' || link.page === 'invoices'
    || link.page === 'contracts' || link.page === 'opportunities') {
    return LIST_PAGE_ROUTES[link.page]
  }
  if (link.page === 'customers') {
    return link.customer_public_id != null && isCustomerEntityId(link.customer_public_id)
      ? customerDetailRoute(link.customer_public_id)
      : { path: '/customers' }
  }
  return link.customer_public_id != null && isCustomerEntityId(link.customer_public_id)
    ? { name: 'CustomerTracking', query: { customerId: link.customer_public_id } }
    : { name: 'CustomerTracking' }
}
