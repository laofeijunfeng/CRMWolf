import request from '@/utils/request'
import type { CustomerActivityResponse } from '@/api/customerActivity'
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
  skip: number
  limit: number
}

// Same display mapping as customerActivity.normalizeActivity, so timeline cards and
// retry/create responses share one shape.
const toActivity = (activity: CustomerTimelineActivityPayload): CustomerTimelineActivity => {
  const { creator_info: creatorInfo, customer_info: customerInfo, ...rest } = activity
  const summary = activity.summary ?? ''
  return {
    ...rest,
    content: summary.length > 0 ? summary : activity.source_content,
    method: activity.activity_label.length > 0 ? activity.activity_label : activity.activity_kind,
    created_time: activity.occurred_at,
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
  }
}

const customerTimelineApi = {
  getCustomerTimeline: async (customerPublicId: string, query: CustomerTimelineQuery): Promise<CustomerTimelinePage> => {
    const params = {
      type: query.type,
      skip: query.skip,
      limit: query.limit,
      ...(query.dealJourneyId !== null ? { deal_journey_id: query.dealJourneyId } : {})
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
