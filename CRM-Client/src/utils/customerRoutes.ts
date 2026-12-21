import type { LocationQueryRaw, RouteLocationRaw } from 'vue-router'
import type { DealJourneyLink } from '@/types/dealJourneyLink'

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
 * 单据抬头「所属旅程」（手机路径）：去客户详情的旅程页签。电脑端由单据抽屉开在右栏。
 */
export const dealJourneyRoute = (link: Pick<DealJourneyLink, 'customerId' | 'journeyPublicId'>): RouteLocationRaw =>
  customerDetailRoute(link.customerId, { tab: 'journeys', journeyId: link.journeyPublicId })
