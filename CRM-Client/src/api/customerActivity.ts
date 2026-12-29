/* eslint-disable crmwolf/require-zod-schema */
import request from '@/utils/request'

export interface OwnerInfo {
  id: string
  name: string
  avatar_url: string | null
}

export interface CustomerBasicInfo {
  id: string
  public_id?: string
  account_name: string
}

export interface CustomerActivityAttachedTodoCreate {
  title: string
  business_type?: string
  assignee_id?: string | null
  due_at: string
  grant_collaborator?: boolean
  member_role?: string | null
}

export interface CustomerActivityDeleteImpactResponse {
  activity_id: number
  comment_count: number
  derived_todo_count: number
}

export interface CustomerActivityCreate {
  activity_kind: string
  source_content: string
  title?: string | null
  occurred_at?: string | null
  next_follow_time?: string | null
  next_follow_time_source?: 'UI_DEFAULT' | 'USER' | 'AI_EXTRACTED' | 'AGENT' | 'MIGRATED' | null
  next_action?: string | null
  deal_journey_public_id?: string | null
  deal_journey_binding_mode?: 'auto' | 'explicit' | 'customer_only'
  mentioned_user_ids?: number[]
  grant_collaborator_user_ids?: number[]
  attached_todo?: CustomerActivityAttachedTodoCreate | null
}

export interface CustomerActivityResponse {
  id: number
  customer_id: string | null
  original_lead_id: string | null
  deal_journey_id?: number | null
  activity_kind: string
  activity_category: string
  activity_label: string
  title?: string | null
  source_content: string
  content_json?: Record<string, unknown> | null
  summary?: string | null
  brief_summary?: string | null
  processing_status?: 'PENDING' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | string
  processing_error?: string | null
  processed_at?: string | null
  content: string
  method: string
  next_follow_time: string | null
  next_follow_time_source?: 'UI_DEFAULT' | 'USER' | 'AI_EXTRACTED' | 'AGENT' | 'MIGRATED' | null
  next_action: string | null
  occurred_at?: string
  creator_id: string
  creator_info?: OwnerInfo
  customer_info?: CustomerBasicInfo
  created_time: string
  effectiveness_score?: number | null
  effectiveness_is_valid?: boolean | null
  effectiveness_reason?: string | null
  effectiveness_detail_json?: string | null
  effectiveness_status?: 'PENDING' | 'GENERATING' | 'COMPLETED' | 'FAILED' | string | null
  effectiveness_evaluated_time?: string | null
  effectiveness_error_message?: string | null
  source_task_id?: number | null
  mentioned_user_ids?: number[] | null
  created_todo_public_id?: string | null
  granted_collaborator_user_ids?: number[] | null
}

export interface CustomerActivityCreateAndCompleteTrackingResponse {
  activity: CustomerActivityResponse
  completed_task_public_id: string
}

const customerActivityApi = {
  createActivity: (customerId: string, data: CustomerActivityCreate): Promise<CustomerActivityResponse> => {
    return request.post<CustomerActivityResponse>(`/v1/customer-activities/${customerId}`, data)
      .then(normalizeActivity)
  },

  createActivityAndCompleteTracking: (
    customerId: string,
    taskPublicId: string,
    activity: CustomerActivityCreate,
  ): Promise<CustomerActivityCreateAndCompleteTrackingResponse> => {
    return request.post<CustomerActivityCreateAndCompleteTrackingResponse>(
      `/v1/customer-activities/${customerId}/submit-and-complete-tracking`,
      { task_public_id: taskPublicId, activity },
    ).then((response) => ({
      ...response,
      activity: normalizeActivity(response.activity),
    }))
  },

  getActivities: (customerId: string): Promise<CustomerActivityResponse[]> => {
    return request.get<CustomerActivityResponse[]>(`/v1/customer-activities/${customerId}`)
      .then((items) => items.map(normalizeActivity))
  },

  deleteActivity: (activityId: number): Promise<{ message: string }> => {
    return request.delete<{ message: string }>(`/v1/customer-activities/${activityId}`)
  },
  getDeleteImpact: (activityId: number): Promise<CustomerActivityDeleteImpactResponse> => {
    return request.get<CustomerActivityDeleteImpactResponse>(`/v1/customer-activities/${activityId}/delete-impact`)
  },


  retryActivityAI: (activityId: number): Promise<CustomerActivityResponse> => {
    return request.post<CustomerActivityResponse>(`/v1/customer-activities/${activityId}/retry-ai`)
      .then(normalizeActivity)
  },

  getKinds: (): Promise<{ value: string; category: string; label: string; agent_schema: string; score_rule: string }[]> => {
    return request.get<{ value: string; category: string; label: string; agent_schema: string; score_rule: string }[]>('/v1/customer-activities/kinds')
  }
}

/** 列表/时间线共用的展示映射：content 取 AI 整理稿，否则原文；method 取中文标签。 */
export function normalizeActivity<T extends Omit<CustomerActivityResponse, 'content' | 'method'>>(
  activity: T
): T & Pick<CustomerActivityResponse, 'content' | 'method'> {
  return {
    ...activity,
    content: activity.summary !== null && activity.summary !== undefined && activity.summary.length > 0 ? activity.summary : activity.source_content,
    method: activity.activity_label.length > 0 ? activity.activity_label : activity.activity_kind,
    created_time: activity.occurred_at !== undefined && activity.occurred_at.length > 0 ? activity.occurred_at : activity.created_time
  }
}

export default customerActivityApi
