import type { LocationQueryRaw, RouteLocationRaw } from 'vue-router'
import type { DealJourneyLinkPayload } from '@/types/dealJourneyLink'

export const isCustomerPublicId = (customerId: string): boolean => customerId.startsWith('cus_')

export interface CustomerDetailRouteQuery extends LocationQueryRaw {
  tab?: string
  journeyId?: string
  opportunityId?: string
}

/**
 * Opens /customers with customerId in the query.
 * Optional keys: tab ('journeys' | leftover 'opportunities' | other panels),
 * journeyId (djy_ + 32 hex), leftover opportunityId.
 */
export const customerDetailRoute = (
  customerId: string,
  query: CustomerDetailRouteQuery = {}
): RouteLocationRaw => {
  if (!isCustomerPublicId(customerId)) {
    throw new Error(`Customer detail route requires customer public_id, got "${customerId}"`)
  }

  return {
    path: '/customers',
    query: {
      ...query,
      customerId,
    },
  }
}

/**
 * 单据抬头「所属旅程」：关掉单据抽屉后去客户详情的旅程页签（v2 在右栏打开这条旅程）。
 */
export const dealJourneyRoute = (payload: DealJourneyLinkPayload): RouteLocationRaw =>
  customerDetailRoute(payload.customerId, { tab: 'journeys', journeyId: payload.journeyPublicId })
