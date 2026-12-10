import request from '@/utils/request'
import { normalizeActivity, type CustomerActivityResponse } from '@/api/customerActivity'
import {
  CustomerTimelineResponseSchema,
  type CustomerTimelineActivityPayload,
  type CustomerTimelineJourney,
  type CustomerTimelineJourneyEventItem,
  type CustomerTimelineResponsePayload,
  type CustomerTimelineType
} from '@/schemas/customerTimeline'

export type CustomerTimelineActivity = CustomerActivityResponse & { display_summary: string }

export interface CustomerTimelineActivityItem {
  kind: 'activity'
  id: string
  occurred_at: string
  activity: CustomerTimelineActivity
  journey: CustomerTimelineJourney | null
}

export type CustomerTimelineItem = CustomerTimelineActivityItem | CustomerTimelineJourneyEventItem

export type CustomerTimelinePage = Omit<CustomerTimelineResponsePayload, 'items'> & {
  items: CustomerTimelineItem[]
}

export interface CustomerTimelineQuery {
  type: CustomerTimelineType
  dealJourneyId: string | null
  keyword: string
  skip: number
  limit: number
}

// Only reshapes the nested infos; display fields come from the shared normalizeActivity.
const toActivity = (activity: CustomerTimelineActivityPayload): CustomerTimelineActivity => {
  const { creator_info: creatorInfo, customer_info: customerInfo, ...rest } = activity
  return normalizeActivity({
    ...rest,
    ...(creatorInfo !== null
      ? { creator_info: { id: creatorInfo.id, name: creatorInfo.name, avatar_url: creatorInfo.avatar_url ?? null } }
      : {}),
    ...(customerInfo !== null
      ? {
          customer_info: {
            id: customerInfo.id,
            account_name: customerInfo.account_name,
            ...(customerInfo.public_id !== undefined && customerInfo.public_id !== null
              ? { public_id: customerInfo.public_id }
              : {})
          }
        }
      : {})
  })
}

const customerTimelineApi = {
  getCustomerTimeline: async (customerPublicId: string, query: CustomerTimelineQuery): Promise<CustomerTimelinePage> => {
    const params = {
      type: query.type,
      skip: query.skip,
      limit: query.limit,
      ...(query.dealJourneyId !== null ? { deal_journey_id: query.dealJourneyId } : {}),
      ...(query.keyword !== '' ? { keyword: query.keyword } : {})
    }
    const parsed = CustomerTimelineResponseSchema.parse(
      await request.get(`/v1/customers/${customerPublicId}/timeline`, { params })
    )
    return {
      ...parsed,
      items: parsed.items.map((item): CustomerTimelineItem =>
        item.kind === 'activity' ? { ...item, activity: toActivity(item.activity) } : item
      )
    }
  }
}

export default customerTimelineApi
