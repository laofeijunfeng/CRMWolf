/* eslint-disable crmwolf/require-zod-schema */
import { z } from 'zod'
import request, { type RequestConfig } from '@/utils/request'
import type { CommandRequestOptions, CommandStatus } from '@/api/command'
import { postListExport, type ListExportPayload } from '@/api/listExport'

export type FollowUpTaskStatus = 'OPEN' | 'COMPLETED' | 'CANCELLED' | string
export type FollowUpTaskKind = 'FOLLOW_UP' | 'COLLABORATION'
export type FollowUpTaskKindFilter = 'all' | 'follow_up' | 'collaboration'
export type FollowUpTaskBusinessType =
  | 'CUSTOMER_FOLLOW_UP'
  | 'PRESALES_SUPPORT'
  | 'DELIVERY_AFTERSALES'
  | 'RENEWAL_CALLBACK'
  | 'CONTRACT_LEGAL'
  | 'FINANCE_PAYMENT'
  | 'OTHER_COLLABORATION'

export type FollowUpTaskCompletionMode = 'ACTIVITY' | 'INTERNAL_NOTE'

export type FollowUpTaskLinkedEntityType =
  | 'LEAD'
  | 'CUSTOMER'
  | 'OPPORTUNITY'
  | 'CONTRACT'
  | 'PAYMENT_PLAN'
  | 'INVOICE'
  | 'DEAL_JOURNEY'
export type FollowUpTaskStatusFilter =
  | 'open'
  | 'needs_confirm'
  | 'assigned_by_me'
  | 'completed'
  | 'cancelled'
  | 'all'
export type FollowUpTaskExportTab = FollowUpTaskStatusFilter
export type FollowUpTaskTransitionAction = 'complete' | 'cancel' | 'postpone'
export type FollowUpTaskConfirmationAction = 'COMPLETE' | 'POSTPONE' | 'CANCEL' | 'KEEP_OPEN' | 'UNKNOWN'

export interface FollowUpTaskLinkedEntity {
  entity_type: FollowUpTaskLinkedEntityType | string
  entity_type_label: string
  entity_id?: string | null
  public_id?: string | null
  customer_public_id?: string | null
  customer_name?: string | null
  number?: string | null
  title?: string | null
  display_label: string
  can_view: boolean
  link_mode: 'entity_drawer' | 'masked_todo' | string
  entity_deleted: boolean
  entity_status_warning?: string | null
}
export interface FollowUpTaskCustomer {
  id: string
  public_id: string
  name: string
  account_name: string
  product_name?: string | null
}

export interface FollowUpTaskSourceActivity {
  customer?: FollowUpTaskCustomer | null
  activity_kind?: string | null
  title?: string | null
  summary?: string | null
  next_action?: string | null
  next_follow_time?: string | null
  occurred_at?: string | null
  owner_id?: string | null
  owner_info?: FollowUpTaskUser | null
}

export interface FollowUpTaskUser {
  id: string
  name: string
  avatar_url?: string | null
}

export interface FollowUpTaskPendingConfirmation {
  public_id: string
  question_text: string
  suggested_action: FollowUpTaskConfirmationAction
  created_time: string | null
}

export interface FollowUpTaskItem {
  id: string
  public_id: string
  task_kind?: FollowUpTaskKind | string
  source_label?: string | null
  business_type?: FollowUpTaskBusinessType | string
  business_type_label?: string | null
  source_activity_id?: number | null
  source_discussion_public_id?: string | null
  completion_mode?: FollowUpTaskCompletionMode | string | null
  completion_note?: string | null
  completed_by?: string | null
  completed_activity_id?: number | null
  is_external_business_type?: boolean
  can_create_activity_on_customer?: boolean
  linked_entity?: FollowUpTaskLinkedEntity | null
  can_operate?: boolean
  reminder_suppressed_reason?: string | null
  overdue_reminded_at?: string | null
  customer: FollowUpTaskCustomer | null
  owner_id: string
  owner_info?: FollowUpTaskUser | null
  creator_id: string
  creator_info?: FollowUpTaskUser | null
  title: string
  description?: string | null
  status: FollowUpTaskStatus
  due_at: string | null
  due_at_text?: string | null
  due_at_granularity?: string | null
  due_at_timezone?: string | null
  overdue_days?: number
  source_type?: string | null
  source_public_id?: string | null
  confidence?: number | null
  completed_at?: string | null
  cancelled_at?: string | null
  created_time?: string | null
  updated_time?: string | null
  semantic_evidence?: Record<string, unknown>[]
  pending_confirmations?: FollowUpTaskPendingConfirmation[]
  source_activity?: FollowUpTaskSourceActivity | null
}
export interface FollowUpTaskListResponse {
  items: FollowUpTaskItem[]
  total: number
  overdue_count?: number | null
  due_today_count?: number | null
  filters?: Record<string, unknown>
  customer_summary?: Record<string, unknown>[]
}

export interface FollowUpTaskTransitionResponse {
  executed: boolean
  result: Record<string, unknown>
  task: FollowUpTaskItem
  operation_id?: string
  status?: CommandStatus
}

export interface FollowUpTaskListParams {
  skip?: number
  filters?: string
  sorts?: string
  search?: string
  status?: FollowUpTaskStatusFilter
  tab?: FollowUpTaskStatusFilter
  task_kind?: FollowUpTaskKindFilter
  linked_entity_type?: FollowUpTaskLinkedEntityType | string
  business_type?: FollowUpTaskBusinessType | string
  linked_entity_id?: string | number
  journey_chain_id?: string | number
  due_window?: string
  customer_id?: string
  owner_scope?: 'mine' | 'customer'
  limit?: number
}

export interface FollowUpTaskListExportPayload extends ListExportPayload<FollowUpTaskExportTab> {
  task_kind?: FollowUpTaskKindFilter
  business_type?: FollowUpTaskBusinessType | string
  due_window?: string
}

export interface CollaborationTodoCreatePayload {
  title: string
  description?: string | null
  due_at: string
  assignee_id: string
  linked_entity_type: FollowUpTaskLinkedEntityType
  linked_entity_id: string | number
  business_type?: FollowUpTaskBusinessType | string
  source_activity_id?: number | null
  source_discussion_public_id?: string | null
  grant_collaborator?: boolean
  member_role?: string | null
}

export interface CollaborationTodoUpdatePayload {
  title?: string
  description?: string | null
  due_at?: string
  assignee_id?: string
  business_type?: FollowUpTaskBusinessType | string
  grant_collaborator?: boolean
  member_role?: string | null
}

export interface TodoCompleteNextTodoPayload {
  title: string
  business_type?: FollowUpTaskBusinessType | string
  assignee_id?: string | null
  due_at: string
  grant_collaborator?: boolean
  member_role?: string | null
}

export interface TodoCompletePayload {
  mode: 'activity' | 'internal_note'
  activity_kind?: string
  source_content?: string | null
  occurred_at?: string | null
  deal_journey_public_id?: string | null
  deal_journey_binding_mode?: 'auto' | 'explicit' | 'customer_only'
  mentioned_user_ids?: number[]
  grant_collaborator_user_ids?: number[]
  next_todo?: TodoCompleteNextTodoPayload | null
  completion_note?: string | null
}

export interface TodoCompleteResponse {
  task: FollowUpTaskItem
  activity_id: number | null
  next_todo_public_id: string | null
  granted_collaborator_user_ids: number[]
}
export const TodoUrgentSummarySchema = z.object({
  urgent_count: z.number().int().nonnegative(),
  pending_confirmation_count: z.number().int().nonnegative(),
  overdue_count: z.number().int().nonnegative(),
  due_today_count: z.number().int().nonnegative(),
  unhandled_mention_count: z.number().int().nonnegative().optional().default(0),
  open_total: z.number().int().nonnegative(),
  open_follow_up_count: z.number().int().nonnegative(),
  open_collaboration_count: z.number().int().nonnegative(),
  assigned_by_me_open_count: z.number().int().nonnegative(),
})
export type TodoUrgentSummary = z.infer<typeof TodoUrgentSummarySchema>

export const TodoAssigneeCandidateSchema = z.object({
  id: z.string(),
  name: z.string(),
  avatar_url: z.string().nullable().optional(),
  role_names: z.array(z.string()).default([]),
  primary_role_name: z.string().nullable().optional(),
  can_view_entity: z.boolean(),
  is_owner: z.boolean().default(false),
  is_customer_collaborator: z.boolean().optional().default(false),
  is_recommended: z.boolean().optional().default(false),
  can_grant_collaborator: z.boolean().optional().default(false),
  recommended_member_role: z.string().nullable().optional(),
  recommendation_reason: z.string().nullable().optional(),
  access_tag: z.string().nullable().optional(),
})

export type TodoAssigneeCandidate = z.infer<typeof TodoAssigneeCandidateSchema>

export const TodoAssigneeCandidatesResponseSchema = z.object({
  entity_type: z.string(),
  entity_type_label: z.string(),
  entity_label: z.string(),
  can_manage_customer_members: z.boolean().optional().default(false),
  recommended: z.array(TodoAssigneeCandidateSchema).optional().default([]),
  authorized: z.array(TodoAssigneeCandidateSchema),
  masked: z.array(TodoAssigneeCandidateSchema),
})
export type TodoAssigneeCandidatesResponse = z.infer<typeof TodoAssigneeCandidatesResponseSchema>

export interface FollowUpTaskTransitionPayload {
  action: FollowUpTaskTransitionAction
  proposed_due_at?: string | null
  reason?: string | null
}

export const followUpTaskApi = {
  list(params: FollowUpTaskListParams = {}): Promise<FollowUpTaskListResponse> {
    return request.get<FollowUpTaskListResponse>('/v1/follow-up-tasks', { params })
  },

  async getUrgentSummary(): Promise<TodoUrgentSummary> {
    const raw = await request.get<unknown>('/v1/follow-up-tasks/urgent-summary')
    return TodoUrgentSummarySchema.parse(raw)
  },

  async listAssigneeCandidates(
    entityType: FollowUpTaskLinkedEntityType | string,
    entityId: string | number,
    businessType?: FollowUpTaskBusinessType | string | null,
  ): Promise<TodoAssigneeCandidatesResponse> {
    const raw = await request.get<unknown>('/v1/follow-up-tasks/assignee-candidates', {
      params: {
        entity_type: entityType,
        entity_id: String(entityId),
        ...(businessType !== undefined && businessType !== null && businessType !== ''
          ? { business_type: businessType }
          : {}),
      },
    })
    return TodoAssigneeCandidatesResponseSchema.parse(raw)
  },
  createCollaborationTodo(payload: CollaborationTodoCreatePayload): Promise<FollowUpTaskItem> {
    return request.post<FollowUpTaskItem>('/v1/follow-up-tasks', payload)
  },

  updateCollaborationTodo(
    taskId: string,
    payload: CollaborationTodoUpdatePayload,
  ): Promise<FollowUpTaskItem> {
    return request.patch<FollowUpTaskItem>(`/v1/follow-up-tasks/${taskId}`, payload)
  },

  exportFollowUpTasks(payload: FollowUpTaskListExportPayload): Promise<Blob> {
    return postListExport('/v1/follow-up-tasks/export', payload)
  },

  getDetail(taskId: string): Promise<FollowUpTaskItem> {
    return request.get<FollowUpTaskItem>(`/v1/follow-up-tasks/${taskId}`)
  },

  transition(
    taskId: string,
    payload: FollowUpTaskTransitionPayload,
    commandOptions?: CommandRequestOptions,
  ): Promise<FollowUpTaskTransitionResponse> {
    const config: RequestConfig | undefined = commandOptions
    return request.post<FollowUpTaskTransitionResponse>(`/v1/follow-up-tasks/${taskId}/transition`, payload, config)
  },

  completeDualPath(
    taskId: string,
    payload: TodoCompletePayload,
  ): Promise<TodoCompleteResponse> {
    return request.post<TodoCompleteResponse>(`/v1/follow-up-tasks/${taskId}/complete`, payload)
  },
}


const NullableDateTimeSchema = z.string().datetime({ offset: true, local: true }).nullable()

export const FollowUpConfirmationCustomerSchema = z.object({
  id: z.string(),
  public_id: z.string(),
  name: z.string(),
  account_name: z.string()
})

export const FollowUpConfirmationTaskSchema = z.object({
  id: z.string(),
  public_id: z.string(),
  title: z.string(),
  description: z.string().nullable().optional(),
  status: z.string(),
  due_at: NullableDateTimeSchema,
  due_at_text: z.string().nullable().optional(),
  source_type: z.string().nullable().optional(),
  source_public_id: z.string().nullable().optional()
})

export const FollowUpConfirmationCaseSchema = z.object({
  id: z.string(),
  public_id: z.string(),
  status: z.string(),
  question_text: z.string(),
  suggested_action: z.string(),
  owner_id: z.string(),
  creator_id: z.string(),
  customer: FollowUpConfirmationCustomerSchema.nullable(),
  task: FollowUpConfirmationTaskSchema.nullable(),
  expires_at: NullableDateTimeSchema,
  prompt_count: z.number().int().nonnegative(),
  last_prompted_at: NullableDateTimeSchema,
  unresolved_reply_count: z.number().int().nonnegative(),
  last_unresolved_reply_text: z.string().nullable(),
  last_unresolved_reply_at: NullableDateTimeSchema,
  resolved_action: z.string().nullable(),
  resolved_due_at: NullableDateTimeSchema,
  resolved_due_at_text: z.string().nullable(),
  expired_at: NullableDateTimeSchema,
  application_status: z.string().nullable(),
  application_skip_reason: z.string().nullable(),
  applied_at: NullableDateTimeSchema,
  created_time: NullableDateTimeSchema
})

export const FollowUpConfirmationPendingCountResponseSchema = z.object({
  count: z.number().int().nonnegative()
})

const FollowUpConfirmationDecisionSchema = z.object({
  action: z.string(),
  confidence: z.number(),
  reason: z.string(),
  resolved: z.boolean(),
  proposed_due_at: NullableDateTimeSchema,
  proposed_due_at_text: z.string().nullable()
})

const FollowUpConfirmationApplicationSchema = z.object({
  status: z.string(),
  case_public_id: z.string().nullable(),
  task_public_id: z.string().nullable(),
  action: z.string().nullable(),
  skip_reason: z.string().nullable(),
  execution_results: z.array(z.object({
    status: z.string(),
    action: z.string(),
    task_public_id: z.string().nullable(),
    previous_status: z.string().nullable(),
    new_status: z.string().nullable(),
    skip_reason: z.string().nullable(),
    event_type: z.string().nullable(),
    payload_json: z.record(z.unknown()).nullable()
  }))
})

export const FollowUpConfirmationResolveResponseSchema = z.object({
  case: FollowUpConfirmationCaseSchema.nullable(),
  decision: FollowUpConfirmationDecisionSchema,
  application: FollowUpConfirmationApplicationSchema,
  assistant_follow_up_prompt: z.string().nullable(),
  usage_policy: z.object({
    case_state_source: z.string().nullable().optional(),
    task_state_source: z.string().nullable().optional(),
    mutation_gate: z.string().nullable().optional(),
    rule: z.string()
  })
})

export type FollowUpConfirmationResolveResponse = z.infer<typeof FollowUpConfirmationResolveResponseSchema>

export interface FollowUpConfirmationResolvePayload {
  reply_text: string
}

export const followUpConfirmationApi = {
  async getPendingCount(): Promise<number> {
    const raw = await request.get<unknown>('/v1/follow-up-tasks/confirmation-cases/pending-count')
    return FollowUpConfirmationPendingCountResponseSchema.parse(raw).count
  },

  async resolve(
    caseId: string,
    payload: FollowUpConfirmationResolvePayload
  ): Promise<FollowUpConfirmationResolveResponse> {
    const raw = await request.post<unknown>(
      `/v1/follow-up-tasks/confirmation-cases/${caseId}/resolve`,
      payload
    )
    return FollowUpConfirmationResolveResponseSchema.parse(raw)
  }
}
