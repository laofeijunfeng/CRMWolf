/**
 * 单据抬头「所属业务旅程」链接（v2）
 *
 * 合同、回款计划、回款记录、发票的详情响应带四个只读字段；这里收成宿主直接能用的完整链接：
 * 两把钥匙（客户 + 旅程）决定去哪条旅程，两个名字给并排路径抬头用。
 * 独立抽屉在电脑端把它开在右栏，手机按客户路由跳转。
 */
import type { DealJourneyLink, DealJourneyLinkPayload } from '@/types/dealJourneyLink'

export type { DealJourneyLink, DealJourneyLinkPayload }

interface DealJourneyRefFields {
  deal_journey_public_id?: string | null
  deal_journey_name?: string | null
  deal_journey_customer_public_id?: string | null
  deal_journey_customer_name?: string | null
}

/** 没有旅程、或旅程没有可见客户时返回 null：不渲染链接 */
export const toDealJourneyLink = (record: DealJourneyRefFields): DealJourneyLink | null => {
  const journeyPublicId = record.deal_journey_public_id
  const customerId = record.deal_journey_customer_public_id
  if (journeyPublicId === undefined || journeyPublicId === null || journeyPublicId === '') return null
  if (customerId === undefined || customerId === null || customerId === '') return null
  return {
    customerId,
    journeyPublicId,
    journeyName: record.deal_journey_name ?? '',
    customerName: record.deal_journey_customer_name ?? '',
  }
}
