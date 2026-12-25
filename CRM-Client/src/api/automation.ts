import request from '@/utils/request'
import {
  AutomationCatalogSchema,
  AutomationConfirmationSchema,
  AutomationDetailSchema,
  AutomationListItemSchema,
  AutomationRecipientsSchema,
  AutomationRunDetailSchema,
  AutomationRunListItemSchema,
  AutomationRunsListSchema,
  AutomationTemplateSchema,
  type AutomationCatalog,
  type AutomationConfig,
  type AutomationConfirmation,
  type AutomationDetail,
  type AutomationListItem,
  type AutomationRecipients,
  type AutomationRunDetail,
  type AutomationRunListItem,
  type AutomationRunsList,
  type AutomationTemplate,
} from '@/schemas/automation'

export interface AutomationCreatePayload {
  name: string
  template_key: string
  config: AutomationConfig
}

export interface AutomationUpdatePayload {
  name: string
  config: AutomationConfig
  expected_draft_revision: number
}

export interface AutomationManualRunPayload {
  object_type?: string | null
  object_id?: string | null
}

export interface AutomationRunsQuery {
  status?: string
  trigger_source?: string
  include_dry_run?: boolean
  days?: number
}

const automationApi = {
  templates: async (): Promise<AutomationTemplate[]> => {
    return AutomationTemplateSchema.array().parse(await request.get('/v1/automations/templates'))
  },
  catalog: async (): Promise<AutomationCatalog> => {
    return AutomationCatalogSchema.parse(await request.get('/v1/automations/catalog'))
  },
  recipients: async (): Promise<AutomationRecipients> => {
    return AutomationRecipientsSchema.parse(await request.get('/v1/automations/recipients'))
  },
  list: async (): Promise<AutomationListItem[]> => {
    return AutomationListItemSchema.array().parse(await request.get('/v1/automations'))
  },
  get: async (id: string): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.get(`/v1/automations/${id}`))
  },
  create: async (payload: AutomationCreatePayload): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post('/v1/automations', payload))
  },
  update: async (id: string, payload: AutomationUpdatePayload): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.put(`/v1/automations/${id}`, payload))
  },
  remove: async (id: string): Promise<void> => {
    await request.delete(`/v1/automations/${id}`)
  },
  publish: async (id: string): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post(`/v1/automations/${id}/publish`))
  },
  pause: async (id: string): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post(`/v1/automations/${id}/pause`))
  },
  resume: async (id: string): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post(`/v1/automations/${id}/resume`))
  },
  restoreVersion: async (id: string, version: number): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post(`/v1/automations/${id}/versions/${version}/restore`))
  },
  transferOwner: async (id: string, ownerId: number): Promise<AutomationDetail> => {
    return AutomationDetailSchema.parse(await request.post(`/v1/automations/${id}/transfer-owner`, { owner_id: ownerId }))
  },
  dryRun: async (id: string, payload?: AutomationManualRunPayload): Promise<AutomationRunListItem> => {
    return AutomationRunListItemSchema.parse(await request.post(`/v1/automations/${id}/dry-run`, payload ?? {}))
  },
  manualRun: async (id: string, payload?: AutomationManualRunPayload): Promise<AutomationRunListItem> => {
    return AutomationRunListItemSchema.parse(await request.post(`/v1/automations/${id}/runs`, payload ?? {}))
  },
  listRuns: async (id: string, params?: AutomationRunsQuery): Promise<AutomationRunsList> => {
    return AutomationRunsListSchema.parse(await request.get(`/v1/automations/${id}/runs`, { params }))
  },
  getRun: async (runId: string): Promise<AutomationRunDetail> => {
    return AutomationRunDetailSchema.parse(await request.get(`/v1/automations/runs/${runId}`))
  },
  getConfirmation: async (publicId: string): Promise<AutomationConfirmation> => {
    return AutomationConfirmationSchema.parse(await request.get(`/v1/automations/confirmations/${publicId}`))
  },
  editConfirmation: async (
    publicId: string,
    expectedVersion: number,
    payload: Record<string, unknown>,
  ): Promise<AutomationConfirmation> => {
    return AutomationConfirmationSchema.parse(
      await request.put(`/v1/automations/confirmations/${publicId}`, {
        expected_version: expectedVersion,
        payload,
      }),
    )
  },
  confirmCard: async (publicId: string): Promise<AutomationConfirmation> => {
    return AutomationConfirmationSchema.parse(await request.post(`/v1/automations/confirmations/${publicId}/confirm`))
  },
  cancelCard: async (publicId: string): Promise<AutomationConfirmation> => {
    return AutomationConfirmationSchema.parse(await request.post(`/v1/automations/confirmations/${publicId}/cancel`))
  },
}

export default automationApi
