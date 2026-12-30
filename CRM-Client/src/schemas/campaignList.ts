import { z } from 'zod'

export const CampaignEntityTypeSchema = z.enum(['LEAD', 'CUSTOMER', 'DEAL_JOURNEY'])
export type CampaignEntityType = z.infer<typeof CampaignEntityTypeSchema>

export const CampaignScopeSchema = z.enum(['PERSONAL', 'TEAM'])
export type CampaignScope = z.infer<typeof CampaignScopeSchema>

export const CampaignStatusSchema = z.enum(['ACTIVE', 'ARCHIVED'])
export type CampaignStatus = z.infer<typeof CampaignStatusSchema>

export const CampaignColumnTypeSchema = z.enum(['SINGLE_SELECT', 'SHORT_TEXT', 'TEAM_MEMBER'])
export type CampaignColumnType = z.infer<typeof CampaignColumnTypeSchema>

export const CampaignOptionToneSchema = z.enum(['neutral', 'info', 'success', 'warning', 'danger'])
export type CampaignOptionTone = z.infer<typeof CampaignOptionToneSchema>

export const CampaignColumnOptionSchema = z.object({
  value: z.string(),
  label: z.string(),
  tone: z.string().default('neutral'),
})
export type CampaignColumnOption = z.infer<typeof CampaignColumnOptionSchema>

export const CampaignColumnSchema = z.object({
  id: z.string(),
  column_key: z.string(),
  name: z.string(),
  field_type: CampaignColumnTypeSchema,
  sort_order: z.number(),
  options: z.array(CampaignColumnOptionSchema).default([]),
  summary_mode: z.string().nullable().optional(),
})
export type CampaignColumn = z.infer<typeof CampaignColumnSchema>

export const CampaignColumnInputSchema = z.object({
  column_key: z.string().nullable().optional(),
  name: z.string(),
  field_type: CampaignColumnTypeSchema,
  options: z.array(CampaignColumnOptionSchema).nullable().optional(),
  summary_mode: z.string().nullable().optional(),
})
export type CampaignColumnInput = z.infer<typeof CampaignColumnInputSchema>

export const CampaignTemplateSchema = z.object({
  template_key: z.string(),
  name: z.string(),
  entity_type: CampaignEntityTypeSchema,
  entity_type_label: z.string(),
  description: z.string(),
  columns: z.array(CampaignColumnInputSchema),
})
export type CampaignTemplate = z.infer<typeof CampaignTemplateSchema>

export const CampaignListSchema = z.object({
  id: z.string(),
  public_id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional(),
  entity_type: CampaignEntityTypeSchema,
  entity_type_label: z.string(),
  scope: CampaignScopeSchema,
  scope_label: z.string(),
  status: CampaignStatusSchema,
  template_key: z.string().nullable().optional(),
  owner_user_id: z.string(),
  owner_name: z.string().nullable().optional(),
  visible_item_count: z.number(),
  columns: z.array(CampaignColumnSchema).default([]),
  can_manage: z.boolean(),
  can_add_items: z.boolean(),
  can_edit_cells: z.boolean(),
  can_export: z.boolean(),
  archived_at: z.string().nullable().optional(),
  created_time: z.string(),
  updated_time: z.string(),
})
export type CampaignList = z.infer<typeof CampaignListSchema>

export const CampaignListCollectionSchema = z.object({
  items: z.array(CampaignListSchema),
  active_count: z.number(),
  archived_count: z.number(),
  can_manage_team_lists: z.boolean(),
  allowed_entity_types: z.array(CampaignEntityTypeSchema),
})
export type CampaignListCollection = z.infer<typeof CampaignListCollectionSchema>

export const CampaignBatchAddItemResultSchema = z.object({
  entity_id: z.string(),
  status: z.enum(['added', 'skipped', 'rejected']),
  reason: z.string().nullable().optional(),
})
export type CampaignBatchAddItemResult = z.infer<typeof CampaignBatchAddItemResultSchema>

export const CampaignBatchAddResponseSchema = z.object({
  campaign_list_id: z.string(),
  campaign_list_name: z.string(),
  entity_type: CampaignEntityTypeSchema,
  total_requested: z.number(),
  added_count: z.number(),
  skipped_count: z.number(),
  rejected_count: z.number(),
  visible_item_count: z.number(),
  results: z.array(CampaignBatchAddItemResultSchema).default([]),
})
export type CampaignBatchAddResponse = z.infer<typeof CampaignBatchAddResponseSchema>

export const CampaignListCreateResponseSchema = CampaignListSchema.extend({
  initial_add_result: CampaignBatchAddResponseSchema.nullable().optional(),
})
export type CampaignListCreateResponse = z.infer<typeof CampaignListCreateResponseSchema>

export const CampaignMemberBriefSchema = z.object({
  id: z.string(),
  name: z.string(),
  avatar_url: z.string().nullable().optional(),
  is_active: z.boolean().default(true),
})
export type CampaignMemberBrief = z.infer<typeof CampaignMemberBriefSchema>

export const CampaignEntitySnapshotSchema = z.object({
  public_id: z.string(),
  entity_type: CampaignEntityTypeSchema,
  name: z.string(),
  subtitle: z.string().nullable().optional(),
  status: z.number().nullable().optional(),
  status_label: z.string().nullable().optional(),
  status_tone: z.string().default('neutral'),
  owner_id: z.string().nullable().optional(),
  owner_name: z.string().nullable().optional(),
  owner_avatar_url: z.string().nullable().optional(),
  contact_name: z.string().nullable().optional(),
  contact_phone: z.string().nullable().optional(),
  source: z.string().nullable().optional(),
  is_converted: z.boolean().default(false),
  city: z.string().nullable().optional(),
  industry_name: z.string().nullable().optional(),
  license_expiry_date: z.string().nullable().optional(),
  license_is_permanent: z.boolean().default(false),
  days_until_license_expiry: z.number().nullable().optional(),
  license_expiry_label: z.string().nullable().optional(),
  license_expiry_tone: z.string().default('neutral'),
  open_opportunity_amount: z.number().nullable().optional(),
  open_opportunity_amount_masked: z.boolean().default(false),
  customer_public_id: z.string().nullable().optional(),
  customer_name: z.string().nullable().optional(),
  board_stage: z.string().nullable().optional(),
  board_stage_label: z.string().nullable().optional(),
  cumulative_progress_percent: z.number().nullable().optional(),
  opportunity_amount: z.number().nullable().optional(),
  contract_count: z.number().nullable().optional(),
  contract_amount: z.number().nullable().optional(),
  contract_amount_masked: z.boolean().default(false),
  payment_plan_count: z.number().nullable().optional(),
  payment_remaining_amount: z.number().nullable().optional(),
  payment_remaining_masked: z.boolean().default(false),
  is_active_journey: z.boolean().default(false),
})
export type CampaignEntitySnapshot = z.infer<typeof CampaignEntitySnapshotSchema>

export const CampaignColumnValueDisplaySchema = z.object({
  raw_value: z.string().nullable().optional(),
  label: z.string().nullable().optional(),
  tone: z.string().default('neutral'),
  is_legacy_option: z.boolean().default(false),
  member: CampaignMemberBriefSchema.nullable().optional(),
})
export type CampaignColumnValueDisplay = z.infer<typeof CampaignColumnValueDisplaySchema>

export const CampaignListItemRowSchema = z.object({
  id: z.string(),
  public_id: z.string(),
  entity_type: CampaignEntityTypeSchema,
  entity_public_id: z.string(),
  entity: CampaignEntitySnapshotSchema,
  custom_values: z.record(z.string(), z.string().nullable()).default({}),
  custom_displays: z.record(z.string(), CampaignColumnValueDisplaySchema).default({}),
  added_by: z.string(),
  added_by_name: z.string().nullable().optional(),
  created_time: z.string(),
  updated_time: z.string(),
})
export type CampaignListItemRow = z.infer<typeof CampaignListItemRowSchema>

export const CampaignColumnOptionCountSchema = z.object({
  value: z.string(),
  label: z.string(),
  tone: z.string().default('neutral'),
  count: z.number(),
})
export type CampaignColumnOptionCount = z.infer<typeof CampaignColumnOptionCountSchema>

export const CampaignColumnSummarySchema = z.object({
  column_key: z.string(),
  name: z.string(),
  field_type: CampaignColumnTypeSchema,
  filled_count: z.number(),
  empty_count: z.number(),
  highlight_label: z.string(),
  highlight_tone: z.string().default('neutral'),
  counts_by_value: z.array(CampaignColumnOptionCountSchema).default([]),
})
export type CampaignColumnSummary = z.infer<typeof CampaignColumnSummarySchema>

export const CampaignListSummarySchema = z.object({
  total_visible_count: z.number(),
  total_raw_count: z.number(),
  unit_label: z.string(),
  expiring_30d_count: z.number().nullable().optional(),
  open_opportunity_amount_total: z.number().nullable().optional(),
  open_opportunity_amount_masked: z.boolean().default(false),
  converted_count: z.number().nullable().optional(),
  active_lead_count: z.number().nullable().optional(),
  active_journey_count: z.number().nullable().optional(),
  owner_count: z.number().nullable().optional(),
  average_progress_percent: z.number().nullable().optional(),
  total_opportunity_amount: z.number().nullable().optional(),
  total_contract_amount: z.number().nullable().optional(),
  contract_amount_masked: z.boolean().default(false),
  total_payment_remaining_amount: z.number().nullable().optional(),
  payment_remaining_masked: z.boolean().default(false),
  columns: z.array(CampaignColumnSummarySchema).default([]),
  status_chips: z.array(CampaignColumnOptionCountSchema).default([]),
})
export type CampaignListSummary = z.infer<typeof CampaignListSummarySchema>

export const CampaignExportFieldSchema = z.object({
  key: z.string(),
  label: z.string(),
  cell_type: z.string(),
})
export type CampaignExportField = z.infer<typeof CampaignExportFieldSchema>

export const CampaignListItemsResponseSchema = z.object({
  campaign_list: CampaignListSchema,
  items: z.array(CampaignListItemRowSchema),
  total: z.number(),
  page: z.number(),
  page_size: z.number(),
  focus_found: z.boolean().default(false),
  focus_page: z.number().nullable().optional(),
  focus_item_id: z.string().nullable().optional(),
  summary: CampaignListSummarySchema,
  team_members: z.array(CampaignMemberBriefSchema).default([]),
  export_fields: z.array(CampaignExportFieldSchema).default([]),
})
export type CampaignListItemsResponse = z.infer<typeof CampaignListItemsResponseSchema>

export const CampaignListCellPatchResponseSchema = z.object({
  item: CampaignListItemRowSchema,
  summary: CampaignListSummarySchema,
})
export type CampaignListCellPatchResponse = z.infer<typeof CampaignListCellPatchResponseSchema>

export const CampaignBacklinkTagSchema = z.object({
  column_key: z.string(),
  column_name: z.string(),
  label: z.string(),
  tone: z.string().default('neutral'),
})

export const EntityCampaignBacklinkItemSchema = z.object({
  campaign_list_id: z.string(),
  campaign_list_name: z.string(),
  entity_type: CampaignEntityTypeSchema,
  scope: CampaignScopeSchema,
  item_id: z.string(),
  entity_public_id: z.string(),
  primary_status_label: z.string().nullable().optional(),
  primary_status_tone: z.string().default('neutral'),
  secondary_tag_label: z.string().nullable().optional(),
  secondary_tag_tone: z.string().default('neutral'),
  blocker_text: z.string().nullable().optional(),
  blocker_column_name: z.string().nullable().optional(),
  tags: z.array(CampaignBacklinkTagSchema).default([]),
  updated_time: z.string(),
})
export type EntityCampaignBacklinkItem = z.infer<typeof EntityCampaignBacklinkItemSchema>

export const EntityCampaignBacklinksResponseSchema = z.object({
  entity_type: CampaignEntityTypeSchema,
  entity_public_id: z.string(),
  active_lists: z.array(EntityCampaignBacklinkItemSchema).default([]),
  archived_count: z.number().default(0),
})
export type EntityCampaignBacklinksResponse = z.infer<typeof EntityCampaignBacklinksResponseSchema>

export const CampaignCandidateEntityItemSchema = z.object({
  public_id: z.string(),
  name: z.string(),
  subtitle: z.string().nullable().optional(),
  owner_name: z.string().nullable().optional(),
  status_label: z.string().nullable().optional(),
  already_in_list: z.boolean().default(false),
})
export type CampaignCandidateEntityItem = z.infer<typeof CampaignCandidateEntityItemSchema>

export const CampaignCandidateEntitiesResponseSchema = z.object({
  items: z.array(CampaignCandidateEntityItemSchema),
  total: z.number(),
})
export type CampaignCandidateEntitiesResponse = z.infer<typeof CampaignCandidateEntitiesResponseSchema>
