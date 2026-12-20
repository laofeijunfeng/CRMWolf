/** 单据抬头「所属业务旅程」链接的载荷（v2）：客户 + 旅程两把钥匙 */
export interface DealJourneyLinkPayload {
  customerId: string
  journeyPublicId: string
}

/** 链接自己要显示的文字 */
export interface DealJourneyLink extends DealJourneyLinkPayload {
  journeyName: string
  customerName: string
}
